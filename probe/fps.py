"""Measure SimLab locally on the runner. Only numbers leave the machine."""
import ctypes as ct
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
WARM = 3


def cpu():
    # USER, SYSTEM, IDLE, NICE ticks, across CPUs.
    try:
        lib = ct.CDLL(None)
        ticks = (ct.c_uint32 * 4)()
        n = ct.c_uint32(4)
        if not lib.host_statistics(lib.mach_host_self(), 3, ticks, ct.byref(n)):
            return list(ticks)
    except (AttributeError, OSError):
        pass
    return None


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


def pixels(frames, raw, start, duration):
    if not raw:
        run = sp.run(["ffmpeg", "-v", "error", "-threads", "1", "-f", "h264", "-i", "pipe:0",
                      "-filter_threads", "1", "-vf", ROI, "-fps_mode", "passthrough",
                      "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1"],
                     input=b"".join(data for _, data in frames), stdout=sp.PIPE, timeout=60)
        data = run.stdout
        if run.returncode or len(data) != SIZE * len(frames):
            return {"decode_count": len(data) // SIZE, "expected": len(frames)}
    last = None
    valid, moved, xs = [], [], []
    for i, (t, chunk) in enumerate(frames):
        x = marker(chunk if raw else data[i*SIZE:(i+1)*SIZE])
        if x is None:
            continue
        if start <= t < start + duration:
            xs.append(x)
            valid.append(t)
        if last is not None and abs(x - last) >= .5:
            moved.append(t)
        if last is None or abs(x - last) >= .5:
            last = x
    return {"valid": len(valid), "span": round(max(xs) - min(xs), 1) if xs else 0,
            **report("motion", moved, start, duration)}


def command(kind, win):
    if kind == "window":
        return [agent.HELPER, "stream", str(win.id), "60", "1400"]
    crop = f"crop={win.width}:{win.height}:{win.left}:{win.top}"
    src = ["-f", "avfoundation", "-framerate", "60", "-capture_cursor", "0",
           "-pixel_format", "nv12", "-i", "Capture screen 0:none", "-vf", crop]
    if kind == "raw":
        return ["ffmpeg", "-hide_banner", "-loglevel", "error", "-fflags", "nobuffer",
                *src[:-1], crop + "," + ROI, "-an", "-fps_mode", "passthrough",
                "-threads:v", "1", "-f", "rawvideo", "pipe:1"]
    cmd = agent.encoder_command(src, 120)
    if kind == "single":
        cmd[1:1] = ["-filter_threads", "1"]
        at = cmd.index("-preset")
        cmd[at:at] = ["-threads:v", "1"]
    return cmd


def measure(label, kind, seconds, watch=True):
    win = agent.Window()
    rect = win.look()
    frames, calls = [], []
    agent.VIDEO = video = agent.Video()
    publish = video.publish
    moved = threading.Event()
    raw = kind == "raw"
    before, child = cpu(), usage()
    began = clock()
    print("BEGIN", label, rect, flush=True)
    with sp.Popen(command(kind, win), stdin=sp.DEVNULL, stdout=sp.PIPE,
                  bufsize=-1 if raw or kind == "window" else 0) as encoder:
        limit = threading.Timer(45, encoder.kill)
        limit.start()

        def save(data):
            nonlocal limit
            t = clock()
            calls.append(t)
            if not raw:
                n = video.number
                publish(data)
                if video.number == n:
                    return
            if not frames:
                limit.cancel()
                limit = threading.Timer(WARM + seconds + .25, encoder.kill)
                limit.start()
            frames.append((t, data))

        video.publish = save
        if watch and kind != "window":
            threading.Thread(target=win.watch_window, args=(encoder, rect, moved), daemon=True).start()
        try:
            if kind == "window":
                while True:
                    win.read_frame(encoder.stdout)
            elif raw:
                while True:
                    frame = encoder.stdout.read(SIZE)
                    if len(frame) != SIZE:
                        break
                    save(frame)
            else:
                agent.publish_stream(encoder.stdout)
        except (RuntimeError, ValueError):
            if kind != "window" or not frames:
                raise
        finally:
            limit.cancel()
            encoder.kill()
    end, after = clock(), cpu()
    if not frames:
        raise RuntimeError("no picture")
    first = frames[0][0]
    start = first + WARM
    result = dict(test=label, size=rect[3:], first_ms=round((first-began)*1000),
                  elapsed=round(end-first, 2), complete=end >= start + seconds,
                  watch=watch and kind != "window", resized=moved.is_set(),
                  child_pct=round(100*(usage()-child)/(end-began), 1))
    if before and after:
        delta = [y - x for x, y in zip(before, after)]
        result["idle_pct"] = round(100*delta[2]/max(1, sum(delta)), 1)
    result["pre_publish"] = sum(start <= t < start+seconds for t in calls)
    result.update(report("frames", [t for t, _ in frames], start, seconds))
    try:
        result.update(pixels(frames, raw, start, seconds))
    except Exception as e:
        result["pixel_error"] = type(e).__name__
    print("FPS_RESULT", json.dumps(result, separators=(",", ":")), flush=True)
    return result


def main():
    print("HOST", os.getenv("SCREEN_HOST"), os.getenv("SIM_NAME"), os.getenv("SIM_RUNTIME"), os.cpu_count())
    # Warm-up is excluded in each case. Reverse the order in the second pair.
    cases = [("av-1", "av", 30, True), ("window-1", "window", 30, False),
             ("raw", "raw", 20, False), ("av-no-watch", "av", 20, False),
             ("single", "single", 20, True), ("window-2", "window", 30, False),
             ("av-2", "av", 30, True), ("smaller-display", "av", 25, True)]
    success = 0
    for label, kind, seconds, watch in cases:
        if time.time() - int(os.environ["START"]) > 1370 - seconds:
            print("Stopping before job timeout")
            break
        time.sleep(2)
        try:
            if label == "smaller-display":
                if sp.call([agent.HELPER, "display", "1280", "1024"]):
                    print("Display mode unavailable")
                    continue
                time.sleep(4)
                print("DISPLAY", sp.check_output([agent.HELPER, "window"], text=True).strip())
            result = measure(label, kind, seconds, watch)
            if result["complete"] and label in ("av-1", "av-2", "window-1", "window-2"):
                success += 1
        except Exception as e:
            print("FPS_ERROR", label, type(e).__name__, str(e)[:140], flush=True)
    if success < 2:
        raise SystemExit("Insufficient complete trials")


if __name__ == "__main__":
    main()
