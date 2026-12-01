#!/usr/bin/env python3
"""SwiftBridge simulator agent.

Runs on the macOS runner next to the iOS Simulator. It gives the SwiftBridge
CLI a small HTTP API for seeing the simulator's screen and sending it touches,
and refuses every request that does not carry the session's secret token.

The screen and the touches come from WebDriverAgent, which must already be
running on its default ports. Only the Python standard library is used.
"""

import base64
import hmac
import json
import os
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

    def after(self, number, wait):
        """Returns (number, kind, data) once a frame newer than `number` exists."""
        with self.changed:
            if self.number <= number:
                self.changed.wait(wait)
            if self.number <= number:
                return None
            return self.number, self.kind, self.data


class Device:
    """The simulator, as seen through WebDriverAgent."""

    def __init__(self):
        self.lock = threading.Lock()
        self.session = None
        self.width = 0
        self.height = 0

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
            # A smaller, lighter stream travels better through the tunnel.
            self.post(
                "/appium/settings",
                {
                    "settings": {
                        "mjpegServerFramerate": 15,
                        "mjpegScalingFactor": 50,
                        "mjpegServerScreenshotQuality": 45,
                        # Touches should land at once, not after a pause.
                        "waitForIdleTimeout": 0,
                        "animationCoolOffTimeout": 0,
                    }
                },
            )
        except Exception as error:  # The defaults still work.
            log(f"could not tune the video stream: {error}")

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


FRAMES = Frames()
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
        else:
            self.reply(404, {"error": "not found"})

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
    threading.Thread(target=watch_idle, daemon=True).start()

    # Listen on this machine only; the tunnel is the one way in.
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    server.daemon_threads = True
    log(f"agent listening on port {PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
