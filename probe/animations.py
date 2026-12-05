"""A lab experiment, not part of SwiftBridge.

Plays the simulator's big animations (Home, the app switcher, Control Center)
while the screen is recorded the way a session records it, and counts how many
different pictures a second the recording really holds. It does that under a
few conditions, to find out what makes those animations stutter on a runner.

    animations.py HELPER UDID OUT_FOLDER
"""
import os
import statistics
import subprocess
import sys
import threading
import time

HELPER, UDID, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
os.makedirs(OUT, exist_ok=True)
SECONDS = 12


def run(command, timeout=60):
    try:
        return subprocess.run(command, shell=True, capture_output=True, text=True, timeout=timeout).stdout
    except subprocess.TimeoutExpired as error:
        return (error.stdout or b"").decode("utf-8", "replace") if isinstance(error.stdout, bytes) else (error.stdout or "")


def window():
    _, x, y, width, height, across, down = (int(v) for v in run(f'"{HELPER}" window').split())
    return x, y, width // 2 * 2, height // 2 * 2


def animate(seconds, box):
    """Keeps the simulator's big animations going for a while."""
    x, y, width, height = box
    helper = subprocess.Popen([HELPER, "serve"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, text=True)

    def send(line, pause=0.0):
        helper.stdin.write(line + "\n")
        helper.stdin.flush()
        time.sleep(pause)

    def drag(x1, y1, x2, y2):
        send(f"down {x1} {y1}", 0.05)
        for step in range(1, 13):
            send(f"move {x1 + (x2 - x1) * step / 12:.0f} {y1 + (y2 - y1) * step / 12:.0f}", 0.025)
        send(f"up {x2} {y2}")

    end = time.time() + seconds
    while time.time() < end:
        send("key 4 cmd+shift", 1.2)                       # Home
        send("key 4 cmd+shift", 0.25)
        send("key 4 cmd+shift", 1.2)                       # the app switcher
        send(f"down {x + width / 2:.0f} {y + height / 2:.0f}", 0.08)
        send(f"up {x + width / 2:.0f} {y + height / 2:.0f}", 1.2)   # back into the app
        drag(x + width - 70, y + 100, x + width - 70, y + 520)      # Control Center
        time.sleep(1.0)
        drag(x + width / 2, y + height - 45, x + width / 2, y + height - 420)  # and away
        time.sleep(1.0)
    helper.stdin.close()
    helper.wait(timeout=5)


def busiest():
    out = run("top -l 2 -s 4 -n 11 -o cpu -stats command,cpu", timeout=30)
    last = out.split("Processes:")[-1].splitlines()
    usage = next((line for line in last if line.startswith("CPU usage")), "").replace("CPU usage: ", "")
    rows, started = [], False
    for line in last:
        if line.startswith("COMMAND"):
            started = True
        elif started and line.strip():
            parts = line.rsplit(None, 1)
            if len(parts) == 2:
                rows.append(parts[0].strip().replace(" ", "_")[:16] + "=" + parts[1])
    return f"{usage} | {' '.join(rows)}"


# What a person looks at: the Mac's window server, the Simulator and the parts
# of iOS that draw the screen, the app in front, and the recording.
SEEN = ["WindowServer", "Simulator.app/Contents/MacOS/Simulator", "SimMetalHost", "SimRenderServer",
        "/backboardd", "/SpringBoard", "Preferences.app/Preferences", "ffmpeg", "sim_screen"]
# Busy in the background on a new simulator, and nothing an app waits for.
NOISY = ["/diagnosticd", "BackgroundShortcutRunner", "WidgetRenderer", "iconservicesagent",
         "PasswordBreachAgent", "/mobileassetd", "/searchd", "/remindd", "/suggestd",
         "photoanalysisd", "mediaanalysisd", "/healthd", "StatusKitAgent", "/callservicesd"]
BOOSTED = False


def pids(pattern):
    return run(f"pgrep -f '{pattern}'").split()


def boost(on):
    for pattern in SEEN:
        for pid in pids(pattern):
            run(f"sudo -n renice -n {-20 if on else 0} -p {pid}")


def quieten():
    count = 0
    for pattern in NOISY:
        for pid in pids(pattern):
            run(f"sudo -n taskpolicy -b -p {pid}")
            count += 1
    return count


def measure(name, rate=60, encode=True):
    box = window()
    x, y, width, height = box
    marks = os.path.join(OUT, f"{name}.md5")
    video = ["-map", "[a]", "-an", "-pix_fmt", "yuv420p", "-fps_mode", "passthrough",
             "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
             "-g", "120", "-bf", "0", "-crf", "25", "-f", "h264", "-y", "/dev/null"]
    command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-fflags", "nobuffer",
               "-f", "avfoundation", "-framerate", str(rate), "-capture_cursor", "0",
               "-pixel_format", "nv12", "-t", str(SECONDS), "-i", "Capture screen 0:none",
               "-filter_complex", f"[0:v]crop={width}:{height}:{x}:{y},split[a][b]",
               *(video if encode else ["-map", "[a]", "-f", "null", "-"]),
               "-map", "[b]", "-fps_mode", "passthrough", "-f", "framemd5", "-y", marks]
    recorder = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if BOOSTED:
        boost(True)
    load = {}
    threading.Thread(target=lambda: load.update(top=busiest()), daemon=True).start()
    time.sleep(1.0)
    animate(SECONDS - 1.5, box)
    try:
        _, complaints = recorder.communicate(timeout=40)
    except subprocess.TimeoutExpired:
        recorder.kill()
        complaints = b"the recording had to be stopped"
    time.sleep(1)

    base, frames = 1_000_000, []
    try:
        for line in open(marks):
            if line.startswith("#tb"):
                base = int(line.split("/")[-1])
            elif line.strip() and not line.startswith("#"):
                parts = [part.strip() for part in line.split(",")]
                frames.append((int(parts[2]) / base, parts[-1]))
    except OSError:
        pass
    if len(frames) < 2:
        print(f"{name}: no frames; {complaints.decode('utf-8', 'replace')[-200:]}", flush=True)
        return
    start = frames[0][0]
    total, changed = {}, {}
    previous = None
    for at, mark in frames:
        second = int(at - start)
        total[second] = total.get(second, 0) + 1
        if mark != previous:
            changed[second] = changed.get(second, 0) + 1
        previous = mark
    seconds = sorted(total)[1:-1] or sorted(total)
    totals = [total[s] for s in seconds]
    changes = [changed.get(s, 0) for s in seconds]
    print(f"{name}: frames/s median {statistics.median(totals):.0f} min {min(totals)}; "
          f"changed pictures/s median {statistics.median(changes):.0f} min {min(changes)} "
          f"all {sum(changes)}; each second {' '.join(str(c) for c in changes)}", flush=True)
    print(f"{name}: cpu {load.get('top', 'not sampled')}", flush=True)
    run(f'screencapture -x -R {x},{y},{width},{height} -t jpg "{OUT}/{name}.jpg"')


def chatter(name, command):
    """Which processes write the most log lines in four seconds."""
    lines = run(command, timeout=25).splitlines()
    counts = {}
    for line in lines:
        parts = line.split()
        if len(parts) > 3:
            who = parts[3].split("[")[0].rstrip(":")
            counts[who] = counts.get(who, 0) + 1
    top = sorted(counts.items(), key=lambda item: -item[1])[:9]
    print(f"{name}: {len(lines)} log lines in 4 s; " + " ".join(f"{who}={count}" for who, count in top), flush=True)


def sim(command, timeout=60):
    return run(f'xcrun simctl spawn "{UDID}" {command}', timeout=timeout)


print("load:", run("uptime").strip(), "| cores", run("sysctl -n hw.ncpu").strip(), flush=True)
print("window:", window(), flush=True)
print("sudo:", run("sudo -n true && echo allowed || echo refused").strip(), flush=True)

# Once without measuring, so the simulator has done each animation before.
animate(8, window())

for turn in (1, 2):
    BOOSTED = False
    boost(False)
    measure(f"{turn}a-as-a-session-records")
    BOOSTED = True
    measure(f"{turn}b-display-path-first")
    print("priorities:", run("ps -Ao nice,pcpu,comm -r | head -n 9 | awk '{n=split($3,a,\"/\"); printf \"%s(%s)=%s \", a[n], $1, $2}'").strip(), flush=True)

# What is the push service saying, a thousand times a second?
lines = run(f'xcrun simctl spawn "{UDID}" log stream --style compact --timeout 2 --predicate \'process == "apsd"\'', timeout=20).splitlines()
print(f"apsd: {len(lines)} lines in 2 s, such as:", flush=True)
for line in lines[5:9]:
    print("   ", line[:230], flush=True)

print("stop apsd:", sim("launchctl bootout system/com.apple.apsd 2>&1").strip()[:160] or "no complaint", flush=True)
time.sleep(3)
if pids("RuntimeRoot.*/apsd"):
    print("apsd is back, so it is paused instead", flush=True)
    run("pkill -STOP -f 'RuntimeRoot.*/apsd'")
print("quietened:", quieten(), "background processes", flush=True)
time.sleep(4)

for turn in (3, 4):
    BOOSTED = False
    boost(False)
    measure(f"{turn}c-quiet-daemons-only")
    BOOSTED = True
    measure(f"{turn}d-quiet-daemons-and-display-first")
print("load:", run("uptime").strip(), flush=True)
