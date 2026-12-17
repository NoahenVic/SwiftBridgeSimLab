"""Simulator inventory, boot and window selection for SwiftBridge's Mac jobs."""
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import time


class SimulatorError(RuntimeError):
    """The runner or the simulator failed, independent of the app's code."""


class DeviceLost(SimulatorError):
    """A readable inventory shows that the selected simulator is gone or stopped."""


class CommandTimeout(SimulatorError):
    """A command may have taken effect before we stopped waiting for it."""


def deadline_wait(args, timeout, cancelled, **kwargs):
    """Include process startup in the wait budget. A busy runner can
    spend seconds just starting xcrun. Always reap our own child."""
    from concurrent.futures import CancelledError

    if cancelled is not None and cancelled.is_set():
        raise CancelledError()
    deadline = time.monotonic() + timeout
    with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, errors="replace", **kwargs) as process:
        while cancelled is None or not cancelled.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0 and process.poll() is None:
                break
            try:
                # Only background work needs cancellation polls.
                interval = remaining if cancelled is None else min(remaining, 1)
                if remaining <= 0:
                    interval = None  # The child exited while we were being scheduled.
                out, err = process.communicate(timeout=interval)
                return subprocess.CompletedProcess(args, process.returncode, out, err)
            except subprocess.TimeoutExpired:
                if cancelled is None:
                    break
        process.kill()
        out, _ = process.communicate()
        if cancelled is not None and cancelled.is_set():
            raise CancelledError()
        raise subprocess.TimeoutExpired(args, timeout, output=out)


def command(args, timeout, *, cancelled=None, include_spawn=False, report=False, **kwargs):
    try:
        if cancelled is None and not include_spawn:
            result = subprocess.run(args, text=True, errors="replace", capture_output=True,
                                    timeout=timeout, **kwargs)
        else:
            result = deadline_wait(args, timeout, cancelled, **kwargs)
    except subprocess.TimeoutExpired as exc:
        message = f"{' '.join(args[:3])} timed out after {timeout} seconds"
        if args[:3] == ["xcrun", "simctl", "bootstatus"] and isinstance(exc.output, str):
            # Only expose the last numeric status, never raw simulator output.
            statuses = re.findall(r"\bStatus=\d{1,10}\b", exc.output)
            if statuses:
                message += f" (last {statuses[-1]})"
        raise CommandTimeout(message) from exc
    except OSError as exc:
        raise SimulatorError(f"could not start {args[0]}: {exc}") from exc
    if report and result.stdout:
        print(result.stdout.strip(), flush=True)
    if result.returncode:
        reason = (result.stderr or result.stdout).strip().splitlines()
        raise SimulatorError(f"{' '.join(args[:3])} failed: {reason[-1][:300] if reason else result.returncode}")
    return result.stdout.strip()


def inventory(timeout=60, *, verifying=False):
    try:
        data = json.loads(command(["xcrun", "simctl", "list", "-j"], timeout, include_spawn=verifying))
    except ValueError as exc:
        raise SimulatorError("simctl returned an unreadable device list") from exc
    if not (isinstance(data, dict) and isinstance(data.get("runtimes"), list)
            and isinstance(data.get("devices"), dict)):
        raise SimulatorError("simctl returned an incomplete device list")
    # Discovery can skip incomplete records. A check for a particular UDID
    # needs a complete list before concluding that it disappeared.
    if verifying:
        def complete(entry, key):
            return (isinstance(entry, dict) and isinstance(entry.get(key), str) and entry[key]
                    and isinstance(entry.get("isAvailable"), bool))

        if not all(complete(r, "identifier") for r in data["runtimes"]) or not all(
                isinstance(group, list) and all(complete(d, "udid") for d in group)
                for group in data["devices"].values()):
            raise SimulatorError("simctl returned incomplete simulator records")
    return available(data)


def available(data):
    """Match devices to installed iOS runtimes, newest first."""
    runtimes = {}
    for entry in data.get("runtimes", []):
        key = entry.get("identifier", "")
        # Some Xcode images have a separate iOS runtime for a particular
        # model, e.g. iOS-27-2-iPhone19-4. Keep its full key for the device
        # lookup but only the OS version for sorting and reporting.
        match = re.fullmatch(r"com\.apple\.CoreSimulator\.SimRuntime\.iOS-([0-9]+(?:-[0-9]+)*)(?:-iPhone[0-9]+-[0-9]+)?", key)
        if match and entry.get("isAvailable"):
            runtimes[key] = tuple(map(int, match[1].split("-")))
    if not runtimes:
        raise DeviceLost("no available iOS runtime. Check 'xcrun simctl list runtimes' on the Mac or retry on a fresh runner.")
    devices = []
    for key in sorted(runtimes, key=runtimes.get, reverse=True):
        for device in data.get("devices", {}).get(key, []):
            if device.get("isAvailable"):
                devices.append((device, "iOS " + ".".join(map(str, runtimes[key]))))
    if not devices:
        raise DeviceLost("no simulators are available for the installed iOS runtimes. Retry on a fresh runner.")
    return devices


def select(devices, want):
    if want:
        # Inventory is newest first. Return the original record so Xcode's
        # spelling survives in SIM_NAME, the device picker and build metadata.
        requested = want.lower()
        for device, runtime in devices:
            if device["name"].lower() == requested:
                return device, runtime
        if requested == "iphone duo":
            raise SimulatorError("iPhone Duo is unavailable. Use an xcode-27 runner with the iOS 27.1 or later simulator.")
        print("Requested simulator unavailable. Choosing another iPhone.")
    phones = [pair for pair in devices if pair[0]["name"].startswith("iPhone")]
    pros = [pair for pair in phones if re.fullmatch(r"iPhone [0-9]+ Pro", pair[0]["name"])]
    if pros:
        latest = [pair for pair in pros if pair[1] == pros[0][1]]
        return max(latest, key=lambda pair: int(pair[0]["name"].split()[1]))
    if phones:
        return phones[0]
    raise SimulatorError("no iPhone simulator is available on this runner.")


def export(**fields):
    with open(os.environ["GITHUB_ENV"], "a", encoding="utf-8") as file:
        for key, value in fields.items():
            if not value.isprintable():
                raise SimulatorError(f"invalid {key} on the runner")
            print(f"{key}={value}", file=file)


def pick():
    devices = inventory()
    device, runtime = select(devices, os.environ.get("DEVICE", ""))
    names = list(dict.fromkeys(d["name"] for d, _ in devices))
    (Path(os.environ["RUNNER_TEMP"]) / "simulators.json").write_text(json.dumps(names), encoding="utf-8")
    export(SIM_UDID=device["udid"], SIM_NAME=device["name"], SIM_RUNTIME=runtime)
    print(f"Using {device['name']} ({runtime})")


def check_device(udid, *, booted=True, timeout=45):
    for device, runtime in inventory(timeout=timeout, verifying=True):
        if device["udid"] == udid:
            if booted and device.get("state") in ("Shutdown", "Shutting Down"):
                raise DeviceLost(f"{runtime} simulator stopped. Start a new session on a fresh runner.")
            if booted and device.get("state") != "Booted":
                raise SimulatorError(f"{runtime} simulator has not reported a booted state")
            return
    raise DeviceLost("the selected simulator or its runtime disappeared. Retry on a fresh runner.")


def verify_device(udid):
    """Only stop after two readings agree. A busy Mac can still run the next command."""
    for attempt in range(2):
        try:
            check_device(udid, timeout=5)
            return
        except DeviceLost:
            if attempt:
                raise
            time.sleep(2)
        except SimulatorError as error:
            print(f"Could not verify simulator state ({error}). Continuing.", file=sys.stderr)
            return


def boot(udid, *, live=False):
    # Cold boots on a small Mac can take over three minutes. Keep watching
    # the same bootstatus process and leave 30 s of the live step for cleanup.
    timeout = 270 if live else 180
    print(f"Waiting up to {timeout} seconds for the simulator to finish booting.", flush=True)
    try:
        args = ["xcrun", "simctl", "bootstatus", udid, "-b"]
        command(args, timeout, include_spawn=live)
    except SimulatorError as error:
        if live and isinstance(error, CommandTimeout):
            # A full inventory cannot rescue a timeout and may itself hang.
            raise
        try:
            check_device(udid, booted=False, timeout=5 if live else 45)
        except SimulatorError as reason:
            raise SimulatorError(f"{error}. {reason}") from error
        raise SimulatorError(f"{error}. Retry on a fresh runner.") from error
    print("Simulator is ready.", flush=True)


def host(developer, udid):
    """Use only the applications belonging to the selected Xcode."""
    developer = Path(developer).resolve()
    if developer.suffix == ".app":
        developer = developer / "Contents" / "Developer"
    for folder in (developer.parent, developer):
        hub = folder / "Applications" / "DeviceHub.app"
        if hub.is_dir():
            return "hub", ["open", "-a", str(hub), f"devices://device/open?id={udid}"]
    legacy = developer / "Applications" / "Simulator.app"
    if legacy.is_dir():
        return "simulator", ["open", "-a", str(legacy), "--args", "-CurrentDeviceUDID", udid]
    raise SimulatorError("this Xcode has neither Device Hub nor Simulator.app")


def window(helper, udid):
    developer = os.environ.get("DEVELOPER_DIR") or command(["xcode-select", "-p"], 10)
    kind, launch = host(developer, udid)
    env = dict(os.environ, SCREEN_HOST=kind)
    # Device Hub only opens the device's compact window after boot completes.
    try:
        command(launch, 15)
    except CommandTimeout:
        # Launch Services may already have accepted the request. Check for
        # the window without opening a second copy or sending any keys yet.
        if kind != "simulator":
            raise
        print("Simulator.app is slow to open. Waiting for its window.", flush=True)
    deadline = time.monotonic() + (45 if kind == "hub" else 90)

    def read_bounds():
        # A busy Mac can also time out after a resize. Repeat only the
        # read, sharing the original deadline across all measurements.
        timeout = 5
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise SimulatorError("no matching device window appeared before the timeout")
            try:
                return command([helper, "window"], min(timeout, remaining), include_spawn=True, env=env)
            except CommandTimeout:
                timeout = 15
            except SimulatorError:
                pass
            time.sleep(min(1, max(0, deadline - time.monotonic())))

    bounds = read_bounds()
    if kind == "simulator":
        # Device Hub fits its compact window to the available display itself.
        command([helper, "serve"], 5, input="key 19 cmd\n", env=env)
        time.sleep(2)
        bounds = read_bounds()
        _, x, y, w, h, across, down = map(int, bounds.split())
        if x < 0 or y < 0 or x + w > across or y + h > down:
            command([helper, "serve"], 5, input="key 21 cmd\n", env=env)
            time.sleep(2)
            bounds = read_bounds()
    print(f"Using {'Device Hub' if kind == 'hub' else 'Simulator.app'} ({bounds})")
    export(SCREEN_HOST=kind)


def scheme_product(apps, settings, previous=None):
    """Resolve ambiguous bundles by target and verify the actual built plist."""
    import plistlib
    from xml.parsers.expat import ExpatError

    try:
        products = [t["buildSettings"] for t in json.loads(settings)]
        products = [s for s in products if s.get("PRODUCT_TYPE") == "com.apple.product-type.application"]
    except (ValueError, TypeError, KeyError, AttributeError):
        raise SimulatorError("Could not read the app target from Xcode's build settings.") from None
    if len(products) > 1 and previous:
        products = [s for s in products if s.get("PRODUCT_BUNDLE_IDENTIFIER") == previous]
    if len(products) != 1:
        raise SimulatorError("Check that the selected scheme builds exactly one iOS app.")
    expected = products[0].get("PRODUCT_BUNDLE_IDENTIFIER")
    name = products[0].get("WRAPPER_NAME")
    matches = [app for app in apps if Path(app).name == name]
    if len(matches) != 1 or not isinstance(expected, str) or not expected or not expected.isprintable():
        raise SimulatorError("The app produced by the selected scheme is missing. Check its product name.")
    try:
        with (Path(matches[0]) / "Info.plist").open("rb") as file:
            bundle = plistlib.load(file)["CFBundleIdentifier"]
    except (OSError, ValueError, TypeError, KeyError, plistlib.InvalidFileException, ExpatError):
        raise SimulatorError("Could not read the app's bundle identifier.") from None
    if bundle != expected:
        raise SimulatorError("The built app does not match the selected scheme's bundle identifier.")
    return matches[0], bundle


def product_path(configuration, sdk, project=None):
    folder = Path("build/Build/Products") / f"{configuration}-{sdk}"
    apps = [app for app in folder.glob("*.app") if app.is_dir()]
    if not apps:
        raise SimulatorError("the build produced no .app bundle")
    if len(apps) == 1:
        return apps[0]
    if not project:
        projects = sorted(Path(".").glob("*.xcodeproj"))
        if not projects:
            raise SimulatorError("no Xcode project found in the repository root")
        project = str(projects[0])
    target = "generic/platform=iOS" if sdk == "iphoneos" else "id=" + os.environ["SIM_UDID"]
    query = ["xcodebuild", "-project", project, "-scheme", os.environ["SCHEME"],
             "-configuration", configuration, "-destination", target,
             "-derivedDataPath", "build", "-showBuildSettings", "-json"]
    try:
        settings = command(query, 120)
    except SimulatorError:
        raise SimulatorError("Xcode could not list the products of the selected scheme.") from None
    return scheme_product(apps, settings)[0]


def alive(pid):
    """The simulator runs each app as a process on the host Mac."""
    if os.name != "posix":
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def duo_shot(helper, udid, bundle, folder, name, port, size):
    """Wait for a live panel, then bring the selected app forward on it."""
    pose = "Closed" if name == "outer" else "Open"
    command([helper, "pose", pose], 20, env=dict(os.environ, SCREEN_HOST="hub"))
    target = folder / f"screenshot-{name}.png"
    pending = folder / f".pending-{name}.png"
    deadline = time.monotonic() + 45
    launched = False
    pid = None
    reason = "no picture"
    while time.monotonic() < deadline:
        try:
            pending.unlink(missing_ok=True)
            command(["xcrun", "simctl", "io", udid, "screenshot", f"--display={port}", str(pending)], 12)
            with pending.open("rb") as file:
                header = file.read(24)
            if len(header) != 24 or not header.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"):
                raise SimulatorError("invalid PNG")
            width, height = struct.unpack(">II", header[16:24])
            if (min(width, height), max(width, height)) != size:
                raise SimulatorError(f"expected {size[0]} × {size[1]} or landscape, got {width} × {height}")
            # simctl succeeds even on a powered-off display. Check pixels
            # before and after foregrounding the app, including in landscape.
            command([helper, "lit", str(pending)], 8)
        except (OSError, SimulatorError) as error:
            reason = str(error)
            time.sleep(1)
            continue
        if not launched:
            output = command(["xcrun", "simctl", "launch", udid, bundle], 20)
            # Only trust the selected bundle's launch reply. Older output
            # formats can lack a PID and retain the existing pixel check.
            found = re.fullmatch(re.escape(bundle) + r":\s*([1-9]\d{0,8})", output or "")
            pid = int(found[1]) if found else None
            launched = True
            time.sleep(2)
            continue
        if pid is not None and not alive(pid):
            pending.unlink(missing_ok=True)
            raise SimulatorError(f"the app exited before the iPhone Duo {name} capture. Check the app log.")
        pending.replace(target)
        print(f"Captured {name} display ({width} × {height})", flush=True)
        return target
    raise SimulatorError(f"no usable iPhone Duo {name} screenshot ({reason})")


def screenshot(helper, udid, folder):
    duo = os.environ.get("SIM_NAME") == "iPhone Duo"
    both = os.environ.get("BOTH_DISPLAYS") == "true"
    if both and not duo:
        raise SimulatorError("two displays require iPhone Duo")
    verify_device(udid)
    if not both:
        # Older runtimes reject port arguments, Duo requires one.
        port = ["--display=1"] if duo else []
        command(["xcrun", "simctl", "io", udid, "screenshot", *port, str(folder / "screenshot.png")], 90)
        return
    bundle = os.environ["APP_BUNDLE_ID"]
    window(helper, udid)
    outer = duo_shot(helper, udid, bundle, folder, "outer", 1, (1398, 2034))
    shutil.copyfile(outer, folder / "screenshot.png")
    verify_device(udid)
    duo_shot(helper, udid, bundle, folder, "inner", 3, (2007, 2853))


def main(action):
    if action == "pick":
        pick()
    elif action == "product":
        path = product_path(*sys.argv[2:])
        if not path.as_posix().isprintable():
            raise SimulatorError("invalid app product path")
        print(path.as_posix())
    elif action in ("boot", "boot-live"):
        boot(os.environ["SIM_UDID"], live=action == "boot-live")
    elif action == "check-device":
        verify_device(os.environ["SIM_UDID"])
    elif action == "status-bar":
        try:
            command(["xcrun", "simctl", "status_bar", os.environ["SIM_UDID"], "override",
                     "--time", "9:41", "--batteryState", "charged", "--batteryLevel", "100"], 20)
        except SimulatorError as error:
            print(f"Leaving the status bar unchanged ({error}).")
    elif action == "window":
        window(sys.argv[2], os.environ["SIM_UDID"])
    elif action == "screenshot":
        screenshot(sys.argv[2], os.environ["SIM_UDID"], Path("out"))
    else:
        raise SimulatorError(f"unknown command {action}")


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except SimulatorError as error:
        if sys.argv[1] == "window":
            print(f"Cannot use the device window ({error}). Trying WebDriverAgent.", file=sys.stderr)
        else:
            print(f"error: Simulator on the Mac: {error}", file=sys.stderr)
        sys.exit(1)
