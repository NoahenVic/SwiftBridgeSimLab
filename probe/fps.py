"""Measure SimLab locally on the runner. Only numbers leave the machine."""
import io
import json
import math
import os
from pathlib import Path
import re
import resource
import subprocess as sp
import sys
import threading
import time

sys.path.insert(0, str(Path(".github/swiftbridge").resolve()))
import sim_agent as agent

clock = time.monotonic
ROI = "scale=256:512:flags=fast_bilinear,crop=200:128:28:352,format=gray"
SIZE = 200 * 128
WARM = 2


def usage():
    r = resource.getrusage(resource.RUSAGE_CHILDREN)
    return r.ru_utime + r.ru_stime


def marker(frame):
    # The moving white circle in the lower part of the red test screen.
    mass = total = 0
    for hit in re.finditer(rb"[\xc0-\xff]{3,30}", frame):
        a, b = hit.span()
        x = a % 200
        if x + b - a <= 200:
            mass += b - a
            total += (b - a) * (x + (b - a - 1) / 2)
    if 24 <= mass <= 540:
        return total / mass
    return None


def report(name, events, start, duration):
    offsets = [t - start for t in events if start <= t < start + duration]
    bins = [0] * duration
    for t in offsets:
        bins[int(t)] += 1
    gaps = sorted(1000 * (b - a) for a, b in zip([0] + offsets, offsets + [duration]))
    return {name: bins, name + "_fps": round(len(offsets) / duration, 2),
            name + "_40": sum(x >= 40 for x in bins),
            name + "_p95_ms": round(gaps[math.ceil(.95 * len(gaps)) - 1], 1),
            name + "_max_ms": round(gaps[-1], 1)}


def command(kind, win):
    crop = f"crop={win.width}:{win.height}:{win.left}:{win.top}"
    src = ["-f", "avfoundation", "-framerate", "60", "-capture_cursor", "0",
           "-pixel_format", "nv12", "-i", "Capture screen 0:none", "-vf", crop]
    if kind == "raw":
        return ["ffmpeg", "-hide_banner", "-loglevel", "error", "-fflags", "nobuffer",
                *src[:-1], crop + "," + ROI, "-an", "-fps_mode", "passthrough",
                "-threads:v", "1", "-f", "rawvideo", "pipe:1"]
    cmd = agent.encoder_command(src, 120)
    if kind in ("single", "fixed"):
        cmd[1:1] = ["-filter_threads", "1"]
        at = cmd.index("-preset")
        cmd[at:at] = ["-threads:v", "1"]
    return cmd


def trace_helper(path):
    # Compile a temporary copy of the public helper with counters around
    # activation. The input commands, activation and sleep times are unchanged.
    code = Path(".github/swiftbridge/sim_screen.swift").read_text()
    edits = [
        ("func bringForward() {", r"""func bringForward() {
    var flags = 0
    let began = ProcessInfo.processInfo.systemUptime
    defer {
        let spent = ProcessInfo.processInfo.systemUptime - began
        note("FOCUS \(flags) \(Int(spent * 1000))")
    }"""),
        ("        guard let window = deviceWindow() else { return }",
         "        flags += 1\n        guard let window = deviceWindow() else { return }"),
        ("    usleep(150_000)", "    flags += 2\n    usleep(150_000)"),
    ]
    for before, after in edits:
        assert code.count(before) == 1
        code = code.replace(before, after)
    Path(path).write_text(code)


def heartbeat(stop, beats):
    # Independent of the pipe reader and the touch helper. Rough measure of
    # how long this process sometimes fails to run even a timer callback.
    while not stop.wait(.02):
        beats.append(clock())


BLOCK = 8
PRESS = (.7, 1.9, 3.1, 4.3, 5.5, 6.7)


def tap_series(win, start, order, stop, log):
    for index, active in enumerate(order):
        if not active:
            continue
        for offset in PRESS:
            due = start + BLOCK * index + offset
            if stop.wait(max(0, due - clock())):
                return
            began = clock()
            if began - due > .35:
                continue  # never replay missed presses in a burst
            win.mouse("down", .5, .52)
            pressed = clock()
            # In live mode the release is sent 60 ms from pointer down,
            # while the down command may still be running on the Mac.
            time.sleep(max(0, .06 - (pressed - began)))
            release = clock()
            win.mouse("up", .5, .52)
            log.append((began, clock(), pressed, release))


def read_stats(pipe, before, after):
    # The clock is read in the agent when the FFmpeg diagnostic arrives.
    # Presentation times are separate and do not measure encoding time.
    for row in pipe:
        now = clock()
        fields = row.split()
        try:
            if len(fields) == 3 and fields[0] == b"IN":
                before.append((now, int(fields[1]), float(fields[2])))
            if len(fields) == 4 and fields[0] == b"OUT":
                after.append((now, int(fields[1]), float(fields[2]), int(fields[3])))
        except (ValueError, OverflowError):
            continue


def pixels(frames, raw):
    if raw:
        chunks = [data for _, data in frames]
    else:
        data = sp.check_output(
            ["ffmpeg", "-v", "error", "-threads", "1", "-f", "h264", "-i", "pipe:0",
             "-filter_threads", "1", "-vf", ROI, "-fps_mode", "passthrough",
             "-pix_fmt", "gray", "-threads", "1", "-f", "rawvideo", "pipe:1"],
            input=b"".join(data for _, data in frames), timeout=60)
        if len(data) != SIZE * len(frames):
            raise RuntimeError("unmatched decoded frame count")
        chunks = (data[i:i+SIZE] for i in range(0, len(data), SIZE))
    moved, changed, valid = [], [], []
    last = shade = None
    for (t, _), frame in zip(frames, chunks):
        x = marker(frame)
        if x is None:
            continue
        valid.append(t)
        if last is None or abs(x-last) >= .5:
            if last is not None:
                moved.append(t)
            last = x
        if shade is not None and abs(frame[100] - shade) >= 14:
            changed.append(t)
        shade = frame[100]
    return moved, changed, valid


def numbers(values):
    seq = sorted(values)
    return [round(seq[math.ceil(q*len(seq))-1], 1) for q in (.5, .95, 1)] if seq else []


def summary(start, order, before, after, frames, touches, raw, beats):
    moved, changed, valid = pixels(frames, raw)
    entered = {i: (t, pts) for t, i, pts in before}
    delays = [(t, (t - entered[i][0])*1000) for t, i, pts, _ in after
              if i in entered and abs(entered[i][1]-pts) < .001]
    blocks = []
    for index, active in enumerate(order):
        a = start + index*BLOCK
        b = a + BLOCK

        def within(t):
            return a <= t < b

        src = [(t, pts) for t, _, pts in before if within(t)]
        pre_pts = [p for _, p in src]
        src_gaps = [(v-u)*1000 for u,v in zip(pre_pts,pre_pts[1:])]
        tap = [(t, done) for t, done, _, _ in touches if within(t)]
        def ms(t):
            return round((t - a) * 1000, 1)
        stages = [[ms(t), ms(pressed), ms(release), ms(done)]
                  for t, done, pressed, release in touches if within(t)]
        beat = [a] + [t for t in beats if within(t)] + [b]
        gaps = [1000*(v-u) for u, v in zip(beat, beat[1:])]
        reply = []
        for began, done in tap:
            hits = [t for t in changed if began <= t < began+1 and t<b]
            if len(hits) == 1:
                reply.append(round(1000*(hits[0]-began), 1))
        blocks.append(dict(
            press=active, sent=len(tap), flips=sum(within(t) for t in changed),
            stages_ms=stages, changes_ms=[ms(t) for t in changed if within(t)],
            heartbeat_ms=numbers(gaps), beats100=sum(v >= 100 for v in gaps),
            touch_ms=numbers([(v-u)*1000 for u,v in tap]), responses_ms=reply,
            pre=len(src), post=sum(within(t) for t, *_ in after),
            pts_gap_ms=numbers(src_gaps), encode_read_ms=numbers([v for t,v in delays if within(t)]),
            bytes=sum(size for t, _, _, size in after if within(t)),
            valid=sum(within(t) for t in valid),
            **report("frames", [t for t,_ in frames], a, BLOCK),
            **report("motion", moved, a, BLOCK)))
    return blocks


def measure(win, kind, order):
    rect = win.look()
    raw = kind == "raw"
    frames, before, after, touches = [], [], [], []
    agent.VIDEO = video = agent.Video()
    publish = video.publish
    moved, stop = threading.Event(), threading.Event()
    total = BLOCK * len(order)
    start = None
    control = None
    status = ["-stats_enc_pre", "pipe:2", "-stats_enc_pre_fmt", "IN {n} {t}",
              "-stats_enc_post", "pipe:2", "-stats_enc_post_fmt", "OUT {n} {t} {size}"]
    args = command(kind, win)
    args[-1:-1] = status
    beats = []
    threading.Thread(target=heartbeat, args=(stop, beats), daemon=True).start()
    began, child = clock(), usage()
    with sp.Popen(args, stdin=sp.DEVNULL, stdout=sp.PIPE, stderr=sp.PIPE,
                  bufsize=-1 if raw else 0) as encoder:
        stats = threading.Thread(target=read_stats, args=(
            encoder.stderr if raw else io.BufferedReader(encoder.stderr), before, after), daemon=True)
        stats.start()
        checks = []
        if kind != "fixed":
            observer = agent.Window()

            def find():
                now = clock()
                try:
                    return win.find()
                finally:
                    checks.append((now, clock()))

            observer.find = find
            threading.Thread(target=observer.watch_window, args=(encoder, rect, moved), daemon=True).start()
        limit = threading.Timer(35, encoder.kill)
        limit.start()

        def save(data):
            nonlocal start, control, limit
            t = clock()
            if not raw:
                n = video.number
                publish(data)
                if video.number == n:
                    return
            if start is None:
                start = t + WARM
                limit.cancel()
                limit = threading.Timer(WARM + total + .3, encoder.kill)
                limit.start()
                control = threading.Thread(target=tap_series, args=(win, start, order, stop, touches), daemon=True)
                control.start()
            frames.append((t, data))

        video.publish = save
        try:
            if raw:
                while True:
                    data = encoder.stdout.read(SIZE)
                    if len(data) != SIZE:
                        break
                    save(data)
            else:
                agent.publish_stream(encoder.stdout)
        finally:
            limit.cancel()
            stop.set()
            encoder.kill()
            encoder.wait(timeout=5)
            del video.publish
            stats.join(timeout=3)
            if control:
                control.join(timeout=3)
    end = clock()
    if not start or moved.is_set() or end < start+total or control.is_alive() or stats.is_alive():
        raise RuntimeError("capture interrupted")
    if min(len(before), len(after)) < len(frames)*.95:
        raise RuntimeError("missing encoder diagnostics")
    cost = round(100*(usage()-child)/(end-began), 1)
    if win.find() != rect:
        raise RuntimeError("window changed during test")
    measured = [[round(1000*(a-start), 1), round(1000*(b-a), 1)]
                for a, b in checks if a < end and b <= end]
    paired = min(len(after), len(frames))
    mismatches = sum(after[i][3] != len(frames[i][1]) for i in range(paired))
    return dict(test=kind, checks_ms=measured, wall=round(end-began, 2), size=rect[3:], child_pct=cost,
                load1=round(os.getloadavg()[0], 1),
                counts=[len(before),len(after),len(frames)], size_mismatches=mismatches,
                blocks=summary(start, order, before, after, frames, touches, raw, beats))


def memory():
    # One snapshot between runs. Keep only the virtual memory counters.
    try:
        lines = sp.check_output(["/usr/bin/vm_stat"], timeout=4, text=True)
        page = int(re.search(r"page size of (\d+) bytes", lines).group(1))
        values = {k: int(v) for k,v in re.findall(r"^([^:\n]+):\s+(\d+)", lines, re.M)}
        keys = ["Pages free", "Pages occupied by compressor", "Pageins",
                "Pageouts", "Swapins", "Swapouts", "Compressions", "Decompressions"]
        return {key: round(values[key] * page / 1048576, 1)
                for key in keys if key in values}
    except (OSError, sp.SubprocessError, ValueError, AttributeError):
        return {}


def workload():
    # A single aggregate sample between recordings. No arguments or paths
    # leave the process. Record only the listed names and a combined total.
    wanted = {"WindowServer", "diagnosticd", "Simulator", "SimLab", "SpringBoard",
              "SimMetalHost", "backboardd", "kernel_task", "launchd_sim", "apsd",
              "CoreSimulatorService", "simdiskimaged", "mds", "mdworker_shared"}
    try:
        table = sp.check_output(["/bin/ps", "-A", "-o", "pcpu=,comm="],
                                timeout=6, text=True, errors="replace")
        result = {}
        for row in table.splitlines():
            fields = row.split(None, 1)
            if len(fields) != 2:
                continue
            name = Path(fields[1]).name
            name = name if name in wanted else "other"
            result[name] = round(result.get(name, 0) + float(fields[0]), 1)
        return result
    except (OSError, sp.SubprocessError, ValueError):
        return {}


def main():
    if os.environ.get("SCREEN_ROUTE") != "window":
        raise RuntimeError("Simulator window required")
    print("HOST", os.getenv("SCREEN_HOST"), os.getenv("SIM_NAME"), os.cpu_count())
    win = agent.Window()
    win.start_input()
    seen = set()
    try:
        # Each route gets both orderings twice, with the same block pattern
        # on adjacent runs. Invert which route goes first in the second pair.
        for i, kind in enumerate(("single", "fixed", "fixed", "single",
                                  "fixed", "single", "single", "fixed")):
            if time.time() - int(os.environ["START"]) > 780:
                break
            order = [0,1,0] if i in (0,1,4,5) else [1,0,1]
            print("BEGIN", i, kind, flush=True)
            snapshot = workload()
            initial = memory()
            result = measure(win, kind, order)
            result.update(cpu_at_start=snapshot, memory_mib=[initial, memory()])
            print("TOUCH_RESULT", json.dumps(result, separators=(",",":")), flush=True)
            signed = [b for b in result["blocks"] if b["press"]]
            if all(b["sent"] >= 4 and b["flips"] >= 3 for b in signed):
                seen.add(kind)
    finally:
        if win.input:
            win.input.kill()
            win.input.wait(timeout=5)
    if not {"fixed","single"}.issubset(seen):
        raise SystemExit("Insufficient confirmed input in the two capture paths")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--trace-helper":
        trace_helper(sys.argv[2])
    else:
        main()
