#!/usr/bin/env python3
"""SwiftBridge simulator agent.

Runs on the macOS runner next to the iOS Simulator. It gives the SwiftBridge
CLI a small HTTP API for seeing the simulator's screen and sending it touches,
and refuses every request that does not carry the session's secret token.

The screen and the touches come from WebDriverAgent, which must already be
running on its default ports. The screen is offered in two ways: single
pictures that a viewer asks for one at a time, and, once ffmpeg is available,
an H.264 video stream pushed over a WebSocket. Only public tools are used, so
none of this depends on the insides of Xcode.

Apart from ffmpeg, only the Python standard library is needed.
"""

import base64
import hashlib
import hmac
import json
import os
import queue
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

PORT = 8787
WDA = "http://127.0.0.1:8100"
MJPEG = "http://127.0.0.1:9100"

TOKEN = os.environ.get("SESSION_TOKEN", "")
# Creating this file tells the workflow to end the session.
STOP_FILE = os.environ.get("STOP_FILE", "/tmp/swiftbridge-stop")
SESSION_ENDS = float(os.environ.get("SESSION_ENDS", "0"))

# With nobody connected for this long, the session ends to save runner time.
IDLE_SECONDS = 180
MAX_BODY = 4096
MAX_TEXT = 200
MAX_COORDINATE = 10000

# The video's frame rate, as told to the encoder.
FRAME_RATE = 30
# How WebDriverAgent captures the screen to begin with: the frames a second
# it aims for, each picture's size as a percentage, and its JPEG quality.
CAPTURE = {"rate": 30, "scale": 50, "quality": 45}
# A key frame this often lets a viewer that joins or falls behind catch up.
KEY_FRAME_EVERY = FRAME_RATE * 2
# Video frames a viewer may fall behind before it is cut off to reconnect.
VIEWER_BACKLOG = 240

WEBSOCKET_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
# The start of a unit inside an H.264 stream, with the byte that says its kind.
UNIT_START = re.compile(b"\x00\x00\x01(.)", re.S)
# The unit ffmpeg is told to put at the start of every frame.
FRAME_START = b"\x00\x00\x01\x09"


def log(message):
    print(time.strftime("%H:%M:%S"), message, flush=True)


def wda(method, path, body=None, timeout=20):
    """Calls WebDriverAgent and returns its JSON reply."""
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        WDA + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read() or b"{}")


class Frames:
    """The newest picture of the screen, numbered so viewers can ask for the next."""

    def __init__(self):
        self.changed = threading.Condition()
        self.data = b""
        self.kind = "image/jpeg"
        self.number = 0

    def put(self, data, kind="image/jpeg"):
        with self.changed:
            self.data, self.kind = data, kind
            self.number += 1
            self.changed.notify_all()
        PICTURES.tick()
        if kind == "image/jpeg":
            # The same pictures feed the video. If the encoder is behind,
            # the oldest waiting picture makes way for this one.
            try:
                TO_ENCODE.put_nowait(data)
            except queue.Full:
                try:
                    TO_ENCODE.get_nowait()
                except queue.Empty:
                    pass
                try:
                    TO_ENCODE.put_nowait(data)
                except queue.Full:
                    pass

    def after(self, number, wait):
        """Returns (number, kind, data) once a frame newer than `number` exists."""
        with self.changed:
            if self.number <= number:
                self.changed.wait(wait)
            if self.number <= number:
                return None
            return self.number, self.kind, self.data


class Rate:
    """Counts how often something happens per second, over the last few seconds."""

    WINDOW = 4.0

    def __init__(self):
        self.lock = threading.Lock()
        self.times = []

    def tick(self):
        now = time.time()
        with self.lock:
            self.times.append(now)
            while self.times and self.times[0] < now - self.WINDOW:
                self.times.pop(0)

    def per_second(self):
        now = time.time()
        with self.lock:
            recent = [t for t in self.times if t >= now - self.WINDOW]
        return round(len(recent) / self.WINDOW, 1)


class Viewer:
    """One connection that is watching the video."""

    def __init__(self):
        self.waiting = queue.Queue(maxsize=VIEWER_BACKLOG)
        self.dropped = False


class Video:
    """The H.264 stream, and who is watching it.

    H.264 frames build on the frames before them, back to the last key frame.
    So the frames since that key frame are kept, and a viewer that joins is
    first sent those, which lets it start decoding straight away.
    """

    def __init__(self):
        self.lock = threading.Lock()
        self.group = []
        self.codec = None
        self.viewers = set()
        self.began = time.time()

    def publish(self, frame):
        """Takes one encoded frame and passes it to every viewer."""
        key = False
        for unit in UNIT_START.finditer(frame):
            kind = unit.group(1)[0] & 0x1F
            if kind == 7:
                # The stream's settings: profile, constraints and level. The
                # browser's decoder is configured with exactly these.
                at = unit.end()
                self.codec = "avc1.%02x%02x%02x" % tuple(frame[at:at + 3])
            elif kind == 5:
                key = True

        ENCODED.tick()
        microseconds = int((time.time() - self.began) * 1_000_000)
        message = bytes([1 if key else 0]) + struct.pack(">Q", microseconds) + frame
        with self.lock:
            if key:
                self.group = []
            elif not self.group:
                return  # Nothing can be decoded before the first key frame.
            self.group.append(message)
            for viewer in list(self.viewers):
                try:
                    viewer.waiting.put_nowait(message)
                except queue.Full:
                    viewer.dropped = True
                    self.viewers.discard(viewer)

    def join(self):
        viewer = Viewer()
        with self.lock:
            for message in self.group:
                viewer.waiting.put_nowait(message)
            self.viewers.add(viewer)
        return viewer

    def leave(self, viewer):
        with self.lock:
            self.viewers.discard(viewer)


class Device:
    """The simulator, as seen through WebDriverAgent."""

    def __init__(self):
        self.lock = threading.Lock()
        self.session = None
        self.width = 0
        self.height = 0
        self.capture = dict(CAPTURE)

    def start(self):
        # The session is deliberately not tied to the app. When it is,
        # WebDriverAgent waits for the app to go quiet before every touch,
        # which was measured at 15 to 20 seconds a tap.
        reply = wda("POST", "/session", {"capabilities": {"alwaysMatch": {}}}, timeout=60)
        value = reply.get("value") or {}
        self.session = value.get("sessionId") or reply.get("sessionId")
        if not self.session:
            raise RuntimeError(f"WebDriverAgent gave no session: {reply}")

        size = wda("GET", f"/session/{self.session}/window/size")["value"]
        self.width, self.height = size["width"], size["height"]
        try:
            self.tune(self.capture)
            # Touches should land at once, not after a pause.
            self.post(
                "/appium/settings",
                {"settings": {"waitForIdleTimeout": 0, "animationCoolOffTimeout": 0}},
            )
        except Exception as error:  # The defaults still work.
            log(f"could not tune WebDriverAgent: {error}")

    def tune(self, capture):
        """Sets how WebDriverAgent captures the screen: the frames a second it
        aims for, the size of each picture as a percentage, and its JPEG
        quality."""
        self.post(
            "/appium/settings",
            {
                "settings": {
                    "mjpegServerFramerate": capture["rate"],
                    "mjpegScalingFactor": capture["scale"],
                    "mjpegServerScreenshotQuality": capture["quality"],
                }
            },
        )
        self.capture = dict(capture)

    def video_size(self):
        """The size of the video: half the screen's pixels, rounded to even
        numbers as H.264 needs. It stays the same whatever size the pictures
        from WebDriverAgent are, so the capture can be retuned mid-stream."""
        return int(self.width * 1.5) // 2 * 2, int(self.height * 1.5) // 2 * 2

    def post(self, path, body):
        with self.lock:
            return wda("POST", f"/session/{self.session}{path}", body)

    def touch(self, start, end=None, milliseconds=0):
        """A tap at `start`, or a drag from `start` to `end`."""
        steps = [
            {"type": "pointerMove", "duration": 0, "x": start[0], "y": start[1]},
            {"type": "pointerDown", "button": 0},
        ]
        if end is None:
            steps.append({"type": "pause", "duration": 60})
        else:
            steps.append(
                {"type": "pointerMove", "duration": milliseconds, "x": end[0], "y": end[1]}
            )
        steps.append({"type": "pointerUp", "button": 0})
        self.post(
            "/actions",
            {
                "actions": [
                    {
                        "type": "pointer",
                        "id": "finger",
                        "parameters": {"pointerType": "touch"},
                        "actions": steps,
                    }
                ]
            },
        )

    def type(self, text):
        self.post("/wda/keys", {"value": list(text)})

    def home(self):
        self.post("/wda/pressButton", {"name": "home"})


# Pictures waiting to be encoded. Kept short so the video never lags behind.
TO_ENCODE = queue.Queue(maxsize=3)
# How many pictures arrive from WebDriverAgent each second, and how many
# video frames leave the encoder. Comparing them shows where a limit lies.
PICTURES = Rate()
ENCODED = Rate()
FRAMES = Frames()
VIDEO = Video()
DEVICE = Device()
last_seen = time.time()


def read_mjpeg():
    """Reads WebDriverAgent's video stream until it ends."""
    with urllib.request.urlopen(MJPEG, timeout=6) as stream:
        while True:
            length = None
            while True:
                line = stream.readline()
                if not line:
                    return
                line = line.strip()
                if line.lower().startswith(b"content-length:"):
                    length = int(line.split(b":", 1)[1])
                elif not line and length is not None:
                    break
            data = stream.read(length)
            if len(data) < length:
                return
            FRAMES.put(data)


def snapshot():
    """One picture of the screen: a small JPEG if macOS can convert it, or
    else the full-size PNG that WebDriverAgent hands back."""
    picture = base64.b64decode(wda("GET", "/screenshot")["value"])
    try:
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "screen.png")
            target = os.path.join(folder, "screen.jpg")
            with open(source, "wb") as file:
                file.write(picture)
            subprocess.run(
                ["sips", "-s", "format", "jpeg", "-s", "formatOptions", "50",
                 "-Z", "1311", source, "--out", target],
                check=True,
                capture_output=True,
                timeout=10,
            )
            with open(target, "rb") as file:
                return file.read(), "image/jpeg"
    except Exception:
        return picture, "image/png"


def watch_screen():
    while True:
        try:
            read_mjpeg()
        except Exception as error:
            log(f"video stream stopped: {error}")
        # Without the stream, show screenshots as fast as they come, so the
        # viewer stays usable, and try the stream again after a while.
        retry_stream_at = time.time() + 30
        while time.time() < retry_stream_at:
            try:
                FRAMES.put(*snapshot())
            except Exception as error:
                log(f"screenshot failed: {error}")
                time.sleep(1)


def split_frames(stream):
    """Cuts a piece of H.264 stream into whole frames.

    Returns the complete frames and what is left over. A frame is known to be
    complete only once the start of the next one has arrived.
    """
    starts = []
    at = stream.find(FRAME_START)
    while at != -1:
        # A start may be written with one more zero in front of it.
        starts.append(at - 1 if at > 0 and stream[at - 1] == 0 else at)
        at = stream.find(FRAME_START, at + len(FRAME_START))
    if not starts:
        return [], stream
    frames = [stream[a:b] for a, b in zip(starts, starts[1:])]
    return frames, stream[starts[-1]:]


def feed_encoder(encoder):
    """Hands waiting pictures to ffmpeg until it goes away."""
    while encoder.poll() is None:
        try:
            picture = TO_ENCODE.get(timeout=1)
        except queue.Empty:
            continue
        try:
            encoder.stdin.write(picture)
            encoder.stdin.flush()
        except OSError:
            return


def encode_video():
    """Turns the pictures into H.264 with ffmpeg, restarting it if it stops."""
    announced = False
    while shutil.which("ffmpeg") is None:
        if not announced:
            log("waiting for ffmpeg; single pictures are served meanwhile")
            announced = True
        time.sleep(3)
    log("ffmpeg found, starting the video")

    width, height = DEVICE.video_size()
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        # Start at once instead of studying the input first.
        "-probesize", "32", "-analyzeduration", "0", "-fflags", "nobuffer",
        "-f", "image2pipe", "-c:v", "mjpeg", "-framerate", str(FRAME_RATE), "-i", "pipe:0",
        "-an",
        # A fixed size, whatever comes in; one picture in gives one frame out.
        "-vf", f"scale={width}:{height}:flags=fast_bilinear", "-pix_fmt", "yuv420p",
        "-fps_mode", "passthrough",
        # Tuned for delay, not file size: no frames held back to look ahead.
        "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
        "-g", str(KEY_FRAME_EVERY), "-bf", "0",
        "-crf", "27", "-maxrate", "2500k", "-bufsize", "1250k",
        # Mark where every frame starts, and repeat the settings on key frames.
        "-x264-params", "aud=1:repeat-headers=1",
        "-flush_packets", "1", "-f", "h264", "pipe:1",
    ]
    while True:
        encoder = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0
        )
        threading.Thread(target=feed_encoder, args=(encoder,), daemon=True).start()
        stream = b""
        while True:
            piece = encoder.stdout.read(65536)
            if not piece:
                break
            frames, stream = split_frames(stream + piece)
            for frame in frames:
                VIDEO.publish(frame)
        log(f"ffmpeg stopped with code {encoder.wait()}, starting it again")
        time.sleep(2)


def watch_idle():
    while True:
        time.sleep(5)
        if time.time() - last_seen > IDLE_SECONDS:
            log("nobody connected, ending the session")
            end_session()
            return


def end_session():
    with open(STOP_FILE, "w") as file:
        file.write("stop\n")


def coordinate(value):
    number = float(value)
    if not 0 <= number <= MAX_COORDINATE:
        raise ValueError("coordinate out of range")
    return number


def websocket_frame(kind, payload):
    """One WebSocket message from the server: 1 text, 2 binary, 9 ping."""
    head = bytes([0x80 | kind])
    size = len(payload)
    if size < 126:
        head += bytes([size])
    elif size < 65536:
        head += bytes([126]) + struct.pack(">H", size)
    else:
        head += bytes([127]) + struct.pack(">Q", size)
    return head + payload


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "SwiftBridge"
    sys_version = ""

    def log_message(self, *_):
        pass

    def reply(self, status, body=b"", kind="application/json", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in (extra or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        """Checks the secret token. Everything else waits behind this."""
        global last_seen
        given = self.headers.get("Authorization", "").encode()
        if TOKEN and hmac.compare_digest(given, f"Bearer {TOKEN}".encode()):
            last_seen = time.time()
            return True
        self.reply(401, {"error": "unauthorized"})
        return False

    def do_GET(self):
        if not self.allowed():
            return
        url = urlparse(self.path)
        if url.path == "/info":
            self.reply(
                200,
                {
                    "width": DEVICE.width,
                    "height": DEVICE.height,
                    "device": os.environ.get("SIM_NAME", ""),
                    "runtime": os.environ.get("SIM_RUNTIME", ""),
                    "seconds_left": max(0, int(SESSION_ENDS - time.time())),
                    "video": VIDEO.codec is not None,
                    "pictures_per_second": PICTURES.per_second(),
                    "video_frames_per_second": ENCODED.per_second(),
                    "capture": DEVICE.capture,
                },
            )
        elif url.path == "/frame":
            try:
                after = int(parse_qs(url.query).get("after", ["0"])[0])
            except ValueError:
                return self.reply(400, {"error": "bad frame number"})
            frame = FRAMES.after(after, 2.0)
            if frame is None:
                return self.reply(204)
            number, kind, data = frame
            self.reply(200, data, kind, {"X-Frame": str(number)})
        elif url.path == "/video":
            self.stream_video()
        else:
            self.reply(404, {"error": "not found"})

    def stream_video(self):
        """Upgrades to a WebSocket and pushes video frames down it.

        The first message is text and names the codec. Every message after it
        is one frame: a byte that is 1 for a key frame, eight bytes of time in
        microseconds, then the H.264 data.
        """
        global last_seen
        key = self.headers.get("Sec-WebSocket-Key", "")
        if self.headers.get("Upgrade", "").lower() != "websocket" or not key:
            return self.reply(400, {"error": "expected a websocket"})
        if VIDEO.codec is None:
            return self.reply(503, {"error": "video is not ready yet"})

        accept = base64.b64encode(hashlib.sha1((key + WEBSOCKET_GUID).encode()).digest())
        self.send_response(101, "Switching Protocols")
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept.decode())
        self.end_headers()
        self.close_connection = True

        viewer = VIDEO.join()
        named = None
        try:
            while not viewer.dropped and not os.path.exists(STOP_FILE):
                if VIDEO.codec != named:
                    named = VIDEO.codec
                    announcement = json.dumps({"codec": named}).encode()
                    self.wfile.write(websocket_frame(1, announcement))
                try:
                    message = viewer.waiting.get(timeout=5)
                except queue.Empty:
                    self.wfile.write(websocket_frame(9, b""))
                    continue
                self.wfile.write(websocket_frame(2, message))
                last_seen = time.time()
        except OSError:
            pass  # The viewer went away.
        finally:
            VIDEO.leave(viewer)

    def do_POST(self):
        if not self.allowed():
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self.reply(400, {"error": "bad length"})
        if length > MAX_BODY:
            return self.reply(413, {"error": "too large"})
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("expected an object")
            self.act(urlparse(self.path).path, body)
        except (KeyError, TypeError, ValueError) as error:
            self.reply(400, {"error": str(error)})
        except Exception as error:
            log(f"{self.path} failed: {error}")
            self.reply(502, {"error": "the simulator did not accept that"})

    def act(self, path, body):
        if path == "/tap":
            DEVICE.touch((coordinate(body["x"]), coordinate(body["y"])))
        elif path == "/swipe":
            milliseconds = int(min(max(float(body.get("seconds", 0.3)), 0.05), 3.0) * 1000)
            DEVICE.touch(
                (coordinate(body["x1"]), coordinate(body["y1"])),
                (coordinate(body["x2"]), coordinate(body["y2"])),
                milliseconds,
            )
        elif path == "/type":
            text = str(body["text"])
            if not 0 < len(text) <= MAX_TEXT:
                raise ValueError("text must be 1 to 200 characters")
            DEVICE.type(text)
        elif path == "/home":
            DEVICE.home()
        elif path == "/tune":
            capture = {
                "rate": int(body.get("rate", DEVICE.capture["rate"])),
                "scale": int(body.get("scale", DEVICE.capture["scale"])),
                "quality": int(body.get("quality", DEVICE.capture["quality"])),
            }
            if not (1 <= capture["rate"] <= 60 and 25 <= capture["scale"] <= 100
                    and 5 <= capture["quality"] <= 90):
                raise ValueError("rate 1-60, scale 25-100, quality 5-90")
            DEVICE.tune(capture)
        elif path == "/stop":
            end_session()
        else:
            return self.reply(404, {"error": "not found"})
        self.reply(200, {"ok": True})


def main():
    # Fail closed: without a proper token, serve nothing at all.
    if len(TOKEN) < 32:
        log("no session token, refusing to start")
        sys.exit(1)

    for attempt in range(30):
        try:
            DEVICE.start()
            break
        except Exception as error:
            log(f"waiting for WebDriverAgent ({error})")
            time.sleep(2)
    else:
        log("WebDriverAgent never answered")
        sys.exit(1)
    log(f"simulator screen is {DEVICE.width}x{DEVICE.height} points")

    threading.Thread(target=watch_screen, daemon=True).start()
    threading.Thread(target=encode_video, daemon=True).start()
    threading.Thread(target=watch_idle, daemon=True).start()

    # Listen on this machine only; the tunnel is the one way in.
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    server.daemon_threads = True
    log(f"agent listening on port {PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
