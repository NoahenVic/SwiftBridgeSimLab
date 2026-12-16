#!/usr/bin/env python3
"""SwiftBridge simulator agent.

Runs on the macOS runner next to the iOS Simulator. It gives the SwiftBridge
CLI a small HTTP API for seeing the simulator's screen and sending it touches,
and refuses every request that does not carry the session's secret token.

There are two ways of reaching the simulator, and the workflow picks one:

- "window": the Mac's screen is recorded where the Simulator's own window
  is, and the window is driven with the mouse and keyboard, as a person at
  that Mac would. This is the fast way: video at up to 60 frames a second,
  and touches that land at once.
- "webdriver": WebDriverAgent supplies the pictures and the touches. It is
  slower, and is used when macOS does not allow the first way.

Either way the screen is offered as H.264 video pushed over a WebSocket, with
single pictures for a viewer that cannot play it. Only public tools are used,
so none of this depends on the insides of Xcode.

Apart from ffmpeg and the screen helper, only the Python standard library is
needed.
"""

import base64
import glob
import hashlib
import hmac
import json
import os
import plistlib
import queue
import re
import select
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

import sim_runtime

PORT = 8787
WDA = "http://127.0.0.1:8100"
MJPEG = "http://127.0.0.1:9100"

TOKEN = os.environ.get("SESSION_TOKEN", "")
# Creating this file tells the workflow to end the session.
STOP_FILE = os.environ.get("STOP_FILE", "/tmp/swiftbridge-stop")
# When the session ends, in seconds since 1970. The workflow writes it into
# this file at the moment it opens the session, which is after this agent
# has started: the time it takes to get ready is not the session's time.
SESSION_ENDS_FILE = os.environ.get("SESSION_ENDS_FILE", "")
# Whether the session is to open only once the simulator answers quickly.
# Whoever reads the screen's list asks for that: an agent. A person watching
# the video never asks for the list, and is better off seeing it sooner.
SETTLE = os.environ.get("SETTLE", "") == "true"
# The device starts describing its screen when it is first asked to. On a
# Mac with three cores, still busy with what a simulator does after it has
# booted, that start took 16 to 148 seconds, and for up to a minute after it
# a picture of the screen took 6 to 26 seconds or did not come; after that
# a list came within 3 seconds and a picture within 2. So the device is
# asked before the session opens, until a list and a picture both come this
# quickly, this many times in a row, or until this long has passed.
SETTLE_LIST = 4.0
SETTLE_PICTURE = 3.0
SETTLE_ROUNDS = 3
SETTLE_LIMIT = 240
# How long the device is left alone between two looks while it does not
# answer quickly. Looking is work for a Mac that has none to spare then.
SETTLE_PAUSE = 4

# How the simulator is reached, and the helper that the "window" way uses.
ROUTE = os.environ.get("SCREEN_ROUTE", "webdriver")
HELPER = os.environ.get("SCREEN_HELPER", "")

# Where the project was checked out, and what the workflow built from it.
WORKSPACE = os.environ.get("GITHUB_WORKSPACE") or os.getcwd()
BRANCH = os.environ.get("GITHUB_REF_NAME", "")
SCHEME = os.environ.get("SCHEME", "")
SIM_UDID = os.environ.get("SIM_UDID", "")
# The app, and the two files that keep what it prints from every start of it.
APP_BUNDLE = os.environ.get("APP_BUNDLE_ID", "")
APP_FILES = os.environ.get("RUNNER_TEMP") or tempfile.gettempdir()
APP_OUT, APP_ERR = os.path.join(APP_FILES, "app.out"), os.path.join(APP_FILES, "app.err")
# Where macOS writes down why a program stopped.
CRASH_REPORTS = os.path.expanduser("~/Library/Logs/DiagnosticReports")
# The most of what the app printed that is handed out at once, in characters.
APP_TAIL = 60000
# What a line that says why the app gave up has in it: Swift's fatal errors
# and failed checks, and an exception nobody caught.
LAST_WORDS = re.compile(r"Fatal error|Precondition failed|Assertion failed|uncaught exception")
# How a log message begins among the app's errors: the time and the process.
LOG_START = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+\S* \S+\[\d+:\d+\] ")
# What Apple's testing framework logs from inside the app each time
# WebDriverAgent asks it about its screen: several screens of it for every
# list of elements, none of it the app's own.
CHATTER = re.compile(
    r"XCTPerformOnMainRunLoop|Received attributes request for element|Fetching AX attributes"
    r"|Got attributes, transferring to dictionary|Replying with attribute values"
    r"|for privileged AX value slot attributes"
)
# The further lines of such a message: the parts of a list it prints.
CHATTER_GOES_ON = re.compile(r'^\s*([{}()]\s*;?|"?[\w.]+"? = .*[;{(]|"[^"]*",?)\s*$')
# How much of the app's errors is read to find its own lines among that.
CHATTER_TAIL = 600000
# An app started from here writes what it prints as it prints it, as under
# Xcode. Otherwise `print` waits in a buffer until that is full, and what
# was printed before a crash is lost. Its log messages are written to its
# errors too. simctl hands the app what is named SIMCTL_CHILD_ here.
os.environ.setdefault("SIMCTL_CHILD_NSUnbufferedIO", "YES")
os.environ.setdefault("SIMCTL_CHILD_OS_ACTIVITY_DT_MODE", "YES")

# With nobody connected for this long, the session ends to save runner time.
IDLE_SECONDS = 180
MAX_BODY = 4096
MAX_TEXT = 200
MAX_COORDINATE = 10000

# The most frames a second the window is recorded at.
WINDOW_RATE = 60
# The video's frame rate when the pictures come from WebDriverAgent.
FRAME_RATE = 30
# How WebDriverAgent captures the screen to begin with: the frames a second
# it aims for, each picture's size as a percentage, and its JPEG quality.
# Half-size pictures are light enough to send one at a time.
CAPTURE = {"rate": 30, "scale": 50, "quality": 45}
# How it captures once the video is running. Asking WebDriverAgent for
# full-size pictures skips its own resizing, which was measured to be the
# slow part: it held the stream to 11-22 frames a second and stalled it
# every 20 seconds or so. Full size gave a steady 20-27, and the encoder
# shrinks the pictures instead.
VIDEO_CAPTURE = {"rate": 30, "scale": 100, "quality": 45}
# Video frames a viewer may fall behind before it is cut off to reconnect.
VIEWER_BACKLOG = 240
# FFmpeg sends a key frame at least once every two seconds.
MAX_GROUP = WINDOW_RATE * 2
# The shortest a press may last. A press and release in the same instant,
# as a script or a very quick click makes, goes unnoticed by iOS.
SHORTEST_PRESS = 0.05
# With the encoder silent for this long, what it has sent is a whole frame.
QUIET = 0.02

# The most elements of the screen that one answer lists, and the longest a
# name or a value in it may be.
MAX_ELEMENTS = 250
MAX_NAME = 200
# The longest an answer about the screen's elements waits for a device that
# has not described its screen yet. The CLI gives up on a call after 25
# seconds, and one reading can take 7.
ELEMENTS_WAIT = 14
# How long after it was first asked a device is waited for to start describing
# its screen. Measured: 9 seconds to a couple of minutes. After this long an
# answer is given all the same. It says for how long the device has described
# nothing, since that may be a screen without names or a device that has not
# started.
ELEMENTS_START = 90
# The Simulator's own view of the device runs a little behind the device.
# Asked right after a touch, it still describes the screen from before.
ELEMENTS_SETTLE = 2.0
# A tab bar takes touches a little beyond its tabs: by this part of a tab's
# height. In a session the bar began 4 points above tabs that were 54 high.
TAB_BAR_MARGIN = 0.15
# How much of an element has to show above a tab bar for a touch there to be
# safe, as a part of a tab's height.
TAB_BAR_SHOWING = 0.4
# Kinds of element that are worth listing even without a name, because they
# can be touched.
TOUCHED = {
    "button", "link", "text field", "secure text field", "search field", "text area",
    "switch", "toggle", "check box", "slider", "stepper", "picker", "picker wheel",
    "pop up button", "menu button", "segmented control", "radio button", "tab", "cell",
}
# Kinds that only hold other elements. Their names say little, and a tap in
# their middle lands on whatever happens to be there.
HOLDERS = {
    "application", "window", "group", "scroll area", "scroll view", "table",
    "collection view", "list", "outline", "layout area", "split group", "tab group",
    "tab bar", "navigation bar", "toolbar", "unknown",
}
# What macOS calls an element more exactly than by its role.
SUBROLES = {"AXSecureTextField", "AXSearchField", "AXSwitch", "AXToggle", "AXTabButton"}
# Kinds that are one thing to touch, whatever they are drawn with: the picture
# and the words inside a button are the button.
WHOLE = {"button", "link", "tab"}
SWITCHES = {"switch", "toggle"}
# What macOS calls the part of the Simulator's window that is the device's
# screen. Everything the app shows lies inside it.
DEVICE_SCREEN = "iOSContentGroup"
# Kinds that go by a plainer name. The last two are what an element is
# called that the app describes itself, such as a drawing with a label.
KINDS = {"static text": "text", "generic element": "element", "other": "element", "tab button": "tab"}

WEBSOCKET_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
# The start of a unit inside an H.264 stream, with the byte that says its kind.
UNIT_START = re.compile(b"\x00\x00\x01(.)", re.S)
# The unit ffmpeg is told to put at the start of every frame.
FRAME_START = b"\x00\x00\x01\x09"

# macOS key codes for the keys that are not text.
KEY_RETURN, KEY_TAB, KEY_DELETE, KEY_H, KEY_A = 36, 48, 51, 4, 0
KEYS_BY_CHARACTER = {"\n": KEY_RETURN, "\r": KEY_RETURN, "\t": KEY_TAB, "\b": KEY_DELETE}
MODIFIERS = {"cmd", "shift", "alt", "ctrl"}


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
        # When a viewer last asked for a picture.
        self.wanted = 0.0

    def put(self, data, kind="image/jpeg", encode=False):
        with self.changed:
            self.data, self.kind = data, kind
            self.number += 1
            self.changed.notify_all()
        PICTURES.tick()
        if encode and kind == "image/jpeg":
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
            self.wanted = time.time()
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
    """Keep the current keyframe group for viewers joining the stream.

    FFmpeg viewers each have a bounded queue. Resizable iPad and Duo
    streams use a cursor to switch encoders on the same connection.
    """

    def __init__(self):
        self.changed = threading.Condition()
        self.viewers = set()
        self.group = []
        self.codec = None
        self.number = 0
        self.generation = 0
        self.began = time.monotonic()

    def restart(self):
        """Reconnect FFmpeg viewers when the recording restarts."""
        with self.changed:
            self.group.clear()
            self.codec = None
            self.generation += 1
            for viewer in self.viewers:
                viewer.dropped = True
                if viewer.waiting.empty():
                    viewer.waiting.put_nowait(None)
            self.viewers.clear()
            self.changed.notify_all()

    def publish(self, frame):
        """Takes one encoded frame and passes it to every viewer."""
        key = False
        codec = None
        for unit in UNIT_START.finditer(frame):
            kind = unit.group(1)[0] & 0x1F
            if kind == 7:
                # The stream's settings: profile, constraints and level. The
                # browser's decoder is configured with exactly these.
                at = unit.end()
                if at + 3 <= len(frame):
                    codec = "avc1.%02x%02x%02x" % tuple(frame[at:at + 3])
            elif kind == 5:
                key = True

        ENCODED.tick()
        microseconds = int((time.monotonic() - self.began) * 1_000_000)
        message = bytes([1 if key else 0]) + struct.pack(">Q", microseconds) + frame
        with self.changed:
            if key:
                if not codec:
                    return
                if not self.codec:
                    log("video is live")
                self.codec = codec
                self.group.clear()
            elif not self.group or len(self.group) >= MAX_GROUP:
                return
            self.group.append(message)
            self.number += 1
            self.changed.notify_all()

            for viewer in list(self.viewers):
                try:
                    viewer.waiting.put_nowait(message)
                except queue.Full:
                    viewer.dropped = True
                    self.viewers.discard(viewer)

    def join(self):
        viewer = Viewer()
        with self.changed:
            viewer.codec = self.codec
            for message in self.group:
                viewer.waiting.put_nowait(message)
            self.viewers.add(viewer)
        return viewer

    def leave(self, viewer):
        with self.changed:
            self.viewers.discard(viewer)

    def after(self, number, wait):
        with self.changed:
            if not self.changed.wait_for(lambda: self.group and self.number > number, wait):
                return None
            first = self.number - len(self.group) + 1
            next_number = max(first, number + 1)
            return next_number, (self.generation, self.codec), self.group[next_number - first]


def split_frames(stream):
    """Cuts a piece of H.264 stream into whole frames.

    Returns the complete frames and what is left over. A frame is known to be
    complete once the start of the next one has arrived.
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


def publish_stream(pipe):
    """Reads the encoder's H.264 stream until it ends, publishing each frame.

    A frame is complete when the next one starts. On a still screen there is
    no next one, so a frame also counts as complete once the encoder has been
    silent for a moment; without that, the last change before the screen went
    still would never be shown.
    """
    descriptor = pipe.fileno()
    stream = b""
    while True:
        ready, _, _ = select.select([descriptor], [], [], QUIET if stream else None)
        if not ready:
            if stream.startswith((FRAME_START, b"\x00" + FRAME_START)):
                VIDEO.publish(stream)
            stream = b""
            continue
        piece = os.read(descriptor, 65536)
        if not piece:
            return
        frames, stream = split_frames(stream + piece)
        for frame in frames:
            VIDEO.publish(frame)


def encoder_command(source, key_every, bitrate=None):
    """The ffmpeg command that turns `source` into an H.264 stream.

    `bitrate` caps the stream, in kilobits a second. It may only be given for
    a source with a steady frame rate. A screen recording stamps each frame
    with the time it was taken, and from those the encoder works out an
    absurd frame rate; with a cap it then allows each frame next to nothing
    and every picture comes out flat grey.
    """
    cap = ["-maxrate", f"{bitrate}k", "-bufsize", f"{bitrate // 2}k"] if bitrate else []
    return [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-fflags", "nobuffer",
        *source,
        "-an", "-pix_fmt", "yuv420p",
        # One picture in gives one frame out.
        "-fps_mode", "passthrough",
        # Tuned for delay, not file size: no frames held back to look ahead.
        "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
        "-g", str(key_every), "-bf", "0",
        "-crf", "25", *cap,
        # Mark where every frame starts, and repeat the settings on key frames.
        "-x264-params", "aud=1:repeat-headers=1",
        "-flush_packets", "1", "-f", "h264", "pipe:1",
    ]


def wait_for_ffmpeg():
    announced = False
    while shutil.which("ffmpeg") is None:
        if not announced:
            log("waiting for ffmpeg; single pictures are served meanwhile")
            announced = True
        time.sleep(2)
    log("ffmpeg found, starting the video")


def fraction(value):
    """A position inside the window, from 0 to 1."""
    number = float(value)
    if not 0 <= number <= 1:
        raise ValueError("position out of range")
    return number


def coordinate(value):
    number = float(value)
    if not 0 <= number <= MAX_COORDINATE:
        raise ValueError("coordinate out of range")
    return number


def kind_of(name):
    """An element's kind in plain words. "AXStaticText", as macOS calls it,
    and "XCUIElementTypeStaticText", as WebDriverAgent does, both become
    "text"."""
    for prefix in ("XCUIElementType", "AX"):
        if name.startswith(prefix):
            name = name[len(prefix):]
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).lower()
    return KINDS.get(words, words)


def flagged(value):
    """Whether a yes-or-no fact about an element is a yes. WebDriverAgent
    writes them as "1" and "0"."""
    return value in (True, 1, "1", "true")


def listing(kind, name, value, box, bounds, touch=None, disabled=False, selected=False, focused=False):
    """One element as it is listed, or nothing when it is not worth listing:
    off the screen, or with neither a name nor a way to be touched.

    `box` is (left, top, width, height) and `bounds` the screen's (left, top,
    right, bottom), both in the unit that touches are sent in. What is listed
    is the part of the element that is on the screen. `touch` is where the
    element says a touch should land, which is passed on when it lies in
    that part.
    """
    name = " ".join(str(name or "").split())[:MAX_NAME]
    value = " ".join(str(value or "").split())[:MAX_NAME]
    if kind in HOLDERS or not (name or value or kind in TOUCHED):
        return None
    if not name and kind == "text":
        name, value = value, ""
    if value == name:
        value = ""
    left, top = max(box[0], bounds[0]), max(box[1], bounds[1])
    right, bottom = min(box[0] + box[2], bounds[2]), min(box[1] + box[3], bounds[3])
    # What is left of it on the screen must be large enough to touch.
    if right - left < (bounds[2] - bounds[0]) / 200 or bottom - top < (bounds[3] - bounds[1]) / 400:
        return None
    entry = {
        "kind": kind, "label": name, "value": value,
        "x": round(left, 4), "y": round(top, 4),
        "width": round(right - left, 4), "height": round(bottom - top, 4),
    }
    if touch and left <= touch[0] <= right and top <= touch[1] <= bottom:
        entry["touch_x"], entry["touch_y"] = round(touch[0], 4), round(touch[1], 4)
    for flag, holds in (("disabled", disabled), ("selected", selected), ("focused", focused)):
        if holds:
            entry[flag] = True
    return entry


def under_the_tab_bar(listed, bounds, known=None):
    """Looks after what lies behind a tab bar at the bottom of the screen. A
    list scrolls on behind the bar, and a touch on the middle of a row there
    lands on the bar: a tab is opened and the row is not.

    An element of which enough shows above the bar is touched there. One of
    which too little shows is marked as covered. `bounds` is the screen's
    (left, top, right, bottom), in the unit the elements are listed in.

    Returns where the bar begins and how tall its tabs are, or nothing when
    the list has no bar. `known` is such an answer from an earlier list, to
    go by when this one has no tabs: a list that was cut short for time
    leaves out what comes last, and the tabs do."""
    tabs = [entry for entry in listed if entry["kind"] == "tab"]
    if len(tabs) >= 2:
        top, bottom = min(tab["y"] for tab in tabs), max(tab["y"] + tab["height"] for tab in tabs)
        if (top + bottom) / 2 < (bounds[1] + bounds[3]) / 2:
            return None  # a bar at the top covers nothing that scrolls behind it
        tall = bottom - top
        edge = top - tall * TAB_BAR_MARGIN
    elif known and not tabs:
        edge, tall = known
    else:
        return None
    # The bar is as wide as the screen, whatever it draws of itself, and
    # nothing below it can be touched either.
    for entry in listed:
        if entry["kind"] == "tab":
            continue
        x = entry.get("touch_x", entry["x"] + entry["width"] / 2)
        y = entry.get("touch_y", entry["y"] + entry["height"] / 2)
        if y < edge:
            continue
        showing = edge - entry["y"]
        if showing >= tall * TAB_BAR_SHOWING:
            entry["touch_x"], entry["touch_y"] = round(x, 4), round(entry["y"] + showing / 2, 4)
        else:
            entry["covered"] = True
    return edge, tall


def alive(pid):
    """Whether a process of this number is there."""
    if os.name != "posix":
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


class App:
    """What the app prints, whether it still runs, and why it stopped."""

    def __init__(self):
        self.lock = threading.Lock()
        self.bundle = APP_BUNDLE
        # The app's process, as the Mac numbers it: an app on the simulator
        # is a process of the Mac.
        self.pid = App.process(os.environ.get("APP_PID", ""))
        # Whether that process was started from here, with what it prints
        # going to the files. One started by a tap on its icon is not.
        self.watched = self.pid is not None
        # Crash reports older than this are about an earlier start.
        self.since = 0.0
        self.listed = None      # whether the device listed the app as running
        self.listed_at = 0.0
        self.listing = False
        self.was = None

    @staticmethod
    def process(text):
        """The process in what `simctl launch` prints: "com.example.app: 12345"."""
        found = re.search(r"(\d+)\s*$", text or "")
        return int(found.group(1)) if found else None

    def launching(self, bundle):
        """The command that starts the app, a running copy of it ended
        first. What an earlier start printed is thrown away: the files are
        added to, not begun again, by each start."""
        for path in (APP_OUT, APP_ERR):
            try:
                open(path, "w").close()
            except OSError:
                pass
        return [
            "xcrun", "simctl", "launch", "--terminate-running-process",
            f"--stdout={APP_OUT}", f"--stderr={APP_ERR}", SIM_UDID, bundle,
        ]

    def launched(self, bundle, printed):
        """Takes note of a start of the app, from what the command printed."""
        with self.lock:
            self.bundle, self.pid = bundle, App.process(printed)
            self.watched = self.pid is not None
            self.since, self.listed, self.listed_at = time.time(), None, 0.0
        log(f"the app was started{'' if self.watched else ', as a process that could not be told'}")

    def running(self, wait=False):
        """Whether the app runs, or None when that cannot be told. Costs
        nothing while the process that was started is there. Once it is not,
        the device is asked whether the app runs as another process, as it
        does after a tap on its icon: every few seconds at most, and without
        waiting for the answer unless `wait` is set."""
        with self.lock:
            pid = self.pid
        if pid and alive(pid):
            return self.tell(True)
        with self.lock:
            due = not self.listing and time.time() - self.listed_at >= 5
            if due:
                self.listing = True
        if due and wait:
            self.ask_the_device()
        elif due:
            threading.Thread(target=self.ask_the_device, daemon=True).start()
        with self.lock:
            now, listed = self.pid, self.listed
        if now and now != pid and alive(now):
            return self.tell(True)
        # The process that was started is gone, whatever the device says later.
        return self.tell(False if pid or listed is False else None)

    def tell(self, runs):
        with self.lock:
            changed, self.was = runs is not None and self.was is not None and runs != self.was, runs
        if changed:
            log("the app runs again" if runs else "the app is no longer running")
        return runs

    def ask_the_device(self):
        """Asks the device for its running jobs and looks the app up in them."""
        listed, pid = None, None
        try:
            done = subprocess.run(
                ["xcrun", "simctl", "spawn", SIM_UDID, "launchctl", "list"],
                capture_output=True, text=True, errors="replace", timeout=15,
            )
            if done.returncode == 0:
                pid = App.listed_as(done.stdout, self.bundle)
                listed = pid is not None
        except (OSError, subprocess.TimeoutExpired):
            pass
        with self.lock:
            self.listed, self.listed_at, self.listing = listed, time.time(), False
            if pid and pid != self.pid:
                self.pid, self.watched = pid, False

    @staticmethod
    def listed_as(jobs, bundle):
        """The app's process in the device's list of jobs, or nothing when
        it has none. A line of the list reads
        "1234  0  UIKitApplication:com.example.App[1a2b][rb-legacy]", with
        a dash for the number when the app has ended."""
        for line in jobs.splitlines():
            parts = line.split()
            if len(parts) >= 3 and parts[-1].startswith(f"UIKitApplication:{bundle}["):
                return int(parts[0]) if parts[0].isdigit() else None
        return None

    @staticmethod
    def own(errors, cut=False):
        """The app's errors without what the testing framework wrote among
        them. `cut` says that the text starts in the middle of the file,
        where the end of such a message may be the first thing in it."""
        kept, dropping = [], cut
        for line in errors.splitlines(keepends=True):
            if LOG_START.match(line):
                dropping = bool(CHATTER.search(line))
            elif dropping and not CHATTER_GOES_ON.match(line):
                dropping = False
            if not dropping:
                kept.append(line)
        return "".join(kept)

    @staticmethod
    def tail(path, most=APP_TAIL):
        """The end of what was written to one of the app's files."""
        # The device has a folder of its own on the Mac, and a path given
        # for a file may be taken to lie in there.
        inside = os.path.join(
            os.path.expanduser("~/Library/Developer/CoreSimulator/Devices"), SIM_UDID, "data",
            path.lstrip("/"),
        )
        for place in (path, inside):
            try:
                with open(place, "rb") as file:
                    file.seek(0, os.SEEK_END)
                    size = file.tell()
                    file.seek(max(0, size - most * 4))
                    return file.read().decode("utf-8", "replace")[-most:]
            except OSError:
                continue
        return ""

    def crash(self, folder=CRASH_REPORTS):
        """macOS's newest report of the app stopping since it was last
        started from here, in short, or nothing when there is none."""
        with self.lock:
            bundle, since = self.bundle, self.since
        found = []
        try:
            names = os.listdir(folder)
        except OSError:
            return None
        for name in names:
            if not name.endswith(".ips"):
                continue
            path = os.path.join(folder, name)
            try:
                changed = os.path.getmtime(path)
            except OSError:
                continue
            if changed >= since - 2:
                found.append((changed, path))
        for _, path in sorted(found, reverse=True)[:20]:
            try:
                with open(path, encoding="utf-8", errors="replace") as file:
                    header = json.loads(file.readline())
                    report = json.loads(file.read())
            except (OSError, ValueError):
                continue
            if not isinstance(header, dict) or not isinstance(report, dict):
                continue
            if bundle and header.get("bundleID") != bundle:
                continue
            return App.in_short(header, report)
        return None

    @staticmethod
    def last_words(errors):
        """The line in which the app said why it gave up, from what it
        wrote as errors. The simulator's crash report leaves it out."""
        for line in reversed(errors.splitlines()):
            if LAST_WORDS.search(line):
                # As a log message it has the time and the process before it.
                return re.sub(r"^\d{4}-\d\d-\d\d \S+ \S+\[\d+:\d+\] ", "", line.strip())[:400]
        return None

    @staticmethod
    def in_short(header, report):
        """What a crash report says that explains the crash: what kind it
        was, what the program said as it stopped, and where it was."""
        exception = report.get("exception") or {}
        kind = " ".join(str(part) for part in (exception.get("type"), exception.get("signal")) if part)
        said = []
        for lines in (report.get("asi") or {}).values():
            said.extend(str(line).strip() for line in lines if str(line).strip())
        indicator = (report.get("termination") or {}).get("indicator")
        if indicator and not said:
            said.append(str(indicator))
        images = report.get("usedImages") or []
        threads = report.get("threads") or []
        thread = next((thread for thread in threads if thread.get("triggered")), None) or {}
        frames = []
        for frame in (thread.get("frames") or [])[:14]:
            at = frame.get("imageIndex")
            image = images[at].get("name", "?") if isinstance(at, int) and 0 <= at < len(images) else "?"
            where = str(frame.get("symbol") or hex(int(frame.get("imageOffset") or 0)))
            if frame.get("sourceFile"):
                where += f" ({frame['sourceFile']}:{frame.get('sourceLine', '?')})"
            frames.append(f"{image}  {where}"[:300])
        return {
            "kind": kind[:200],
            "said": [line[:400] for line in said[:8]],
            "frames": App.readable(frames),
            "at": str(header.get("timestamp") or "")[:40],
        }

    @staticmethod
    def readable(frames):
        """Swift's names for functions as a person would write them, where
        the Mac's own tool can say: "closure #1 in NotesView.add()" and not
        "$s7Skyline9NotesViewV3addyyFyycfU_"."""
        if not frames:
            return frames
        try:
            done = subprocess.run(
                ["xcrun", "swift-demangle", "--simplified"], input="\n".join(frames),
                capture_output=True, text=True, errors="replace", timeout=20,
            )
        except (OSError, subprocess.TimeoutExpired):
            return frames
        lines = done.stdout.splitlines()
        if done.returncode != 0 or len(lines) != len(frames):
            return frames
        return [line[:300] for line in lines]

    def report(self):
        runs = self.running()
        with self.lock:
            watched = self.watched
        if ROUTE == "webdriver":
            errors = App.tail(APP_ERR, CHATTER_TAIL)
            errors = App.own(errors, len(errors) >= CHATTER_TAIL)[-APP_TAIL:]
        else:
            errors = App.tail(APP_ERR)
        crash = self.crash()
        if crash:
            words = App.last_words(errors)
            if words and words not in crash["said"]:
                crash["said"].insert(0, words)
        return {
            "running": runs,
            "watched": watched,
            "output": App.tail(APP_OUT),
            "errors": errors,
            "crash": crash,
        }


class NotYet(Exception):
    """The device has not started describing its screen."""


def device_part(everything):
    """Picks the device's screen out of everything in the Simulator's window,
    which also holds the window's own buttons and the device's side buttons.
    Returns the screen and the elements on it.

    `everything` lists the elements in the order they were met, each with how
    deep it lies, so what is on the screen follows the screen itself for as
    long as it lies deeper."""
    for at, element in enumerate(everything):
        if element["subrole"] == DEVICE_SCREEN and "x" in element:
            inside = []
            for inner in everything[at + 1:]:
                if inner["depth"] <= element["depth"]:
                    break
                inside.append(inner)
            return element, inside
    raise RuntimeError("the Simulator's window shows no device")


def window_profile(name, cores):
    """Keep enough CPU for Device Hub to draw the large simulator displays.
    Width and height used for input always stay in the Mac's coordinates."""
    if name.startswith("iPad") or name == "iPhone Duo":
        return (30, 896) if cores <= 3 else (45, 1152)
    return WINDOW_RATE, None


class Window:
    """The simulator as its own window on the Mac's screen.

    Positions are fractions of the window's picture, from 0 to 1, so they mean
    the same whatever size the window or the video is.
    """

    mode = "window"

    def __init__(self):
        self.lock = threading.Lock()
        self.id = 0
        # The part of the screen that is recorded: the window, as far as it
        # is on the display.
        self.left = 0
        self.top = 0
        self.width = 0
        self.height = 0
        rate, self.edge = window_profile(os.environ.get("SIM_NAME", ""), os.cpu_count() or 1)
        self.capture = {"rate": rate}
        self.input = None
        self.pressed_at = 0.0
        # One reading of the screen's elements at a time.
        self.reading = threading.Lock()
        # Whether the device has described its screen yet. It starts doing
        # so only once somebody asks, and the first answers are empty.
        self.described = False
        # Whether it was asked for so long without describing anything that
        # answers are given all the same.
        self.silent = False
        # When it was first asked to, and when the simulator was last touched.
        self.asked_at = None
        self.touched_at = 0.0
        # Where the tab bar began in the last whole list of the screen, and
        # how tall its tabs were, when it had one.
        self.bar = None

    def find(self):
        """The window's number and the part of the display it covers, as
        (number, left, top, width, height). Sizes are rounded down to the
        even numbers that H.264 needs."""
        found = subprocess.run(
            [HELPER, "window"], capture_output=True, text=True, timeout=10
        )
        if found.returncode != 0:
            raise RuntimeError(found.stderr.strip() or "the Simulator has no window")
        number, x, y, width, height, across, down = (int(value) for value in found.stdout.split())
        left, top = max(x, 0), max(y, 0)
        right, bottom = min(x + width, across), min(y + height, down)
        if right - left < 64 or bottom - top < 64:
            raise RuntimeError("the Simulator's window is off the screen")
        return number, left, top, (right - left) // 2 * 2, (bottom - top) // 2 * 2

    def look(self):
        found = self.find()
        self.id, self.left, self.top, self.width, self.height = found
        return found

    def start(self):
        self.look()

    def run(self):
        if self.edge:
            # Loading the helper on a busy Mac can take longer than the
            # rotation itself. Let it wait for input while video starts.
            self.start_input()
        threading.Thread(target=self.record_forever, daemon=True).start()
        threading.Thread(target=self.take_pictures, daemon=True).start()

    # Seeing

    def record_forever(self):
        if self.edge:
            try:
                self.stream()
            except Exception as error:
                log(f"window stream stopped: {error}. Trying ffmpeg.")
                VIDEO.restart()
        wait_for_ffmpeg()
        while True:
            try:
                if self.record():
                    continue  # The geometry changed. Start the new crop now.
            except Exception as error:
                log(f"recording stopped: {error}")
            time.sleep(1)

    def stream(self):
        """Read complete H.264 frames directly from the window helper.

        The first frame at a new size carries the new mouse coordinates.
        There is no need to probe for frame boundaries or restart capture.
        """
        rate = self.capture["rate"]
        log(f"starting window capture at up to {rate} fps and {self.edge} pixels")
        with subprocess.Popen([HELPER, "stream", str(self.id), str(rate), str(self.edge)],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE) as helper:
            # ScreenCaptureKit may need several seconds just to open Device
            # Hub after a cold boot. JPEGs remain available during startup.
            timeout = threading.Timer(45, helper.kill)
            timeout.start()
            try:
                while not self.read_frame(helper.stdout):
                    pass  # A window move can arrive before any video.
                timeout.cancel()
                while True:
                    self.read_frame(helper.stdout)
            finally:
                timeout.cancel()
                helper.kill()

    def read_frame(self, pipe):
        header = pipe.readline(128)
        if not header:
            raise RuntimeError("the screen helper exited")
        left, top, width, height, size = map(int, header.split())
        if not header.endswith(b"\n") or min(width, height) < 64 or not 0 <= size <= 8 * 1024 * 1024:
            raise ValueError("invalid window frame header")
        data = pipe.read(size)
        if len(data) != size:
            raise ValueError("short window frame")
        if (width, height) != (self.width, self.height):
            VIDEO.restart()
            log(f"window resized to {width}x{height}")
        self.left, self.top, self.width, self.height = left, top, width, height
        if data:
            VIDEO.publish(data)
        return bool(data)

    def record(self):
        """Records the window as video until the recording ends or the
        window moves or changes size, as it does when the device is rotated."""
        recording = self.look()
        _, left, top, width, height = recording
        rate = self.capture["rate"]
        crop = f"crop={width}:{height}:{left}:{top}"
        if self.edge and max(width, height) > self.edge:
            scale = self.edge / max(width, height)
            crop += f",scale={int(width * scale) // 2 * 2}:{int(height * scale) // 2 * 2}:flags=fast_bilinear"
        source = [
            "-f", "avfoundation", "-framerate", str(rate), "-capture_cursor", "0",
            "-pixel_format", "nv12", "-i", "Capture screen 0:none",
            # Only the part of the screen where the window is.
            "-vf", crop,
        ]
        if self.edge:
            source[:0] = ["-probesize", "32", "-fpsprobesize", "0"]
        elif (os.environ.get("SCREEN_HOST") == "simulator"
              and os.environ.get("SIM_NAME", "").startswith("iPhone ")
              and os.cpu_count() == 3):
            source[:0] = ["-filter_threads", "1"]
            source.extend(["-threads:v", "1"])
        encoder = subprocess.Popen(
            encoder_command(source, rate if self.edge else WINDOW_RATE * 2),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0,
        )
        VIDEO.restart()
        log(f"recording the window: {width}x{height} at {left},{top}")
        resized = threading.Event()
        threading.Thread(target=self.watch_window, args=(encoder, recording, resized), daemon=True).start()
        threading.Thread(target=self.pass_on_complaints, args=(encoder,), daemon=True).start()
        try:
            publish_stream(encoder.stdout)
        finally:
            try:
                encoder.kill()
            except OSError:
                pass
            log(f"the recording ended with code {encoder.wait()}")
            VIDEO.restart()
        return resized.is_set()

    def pass_on_complaints(self, encoder):
        """Logs what ffmpeg says, leaving out what it repeats about the
        runner's virtual hardware."""
        seen = set()
        for line in encoder.stderr:
            text = line.decode("utf-8", "replace").strip()
            if text and text not in seen and len(seen) < 20:
                seen.add(text)
                log(f"ffmpeg: {text[:200]}")

    def watch_window(self, encoder, recording, resized):
        while encoder.poll() is None:
            time.sleep(1)
            try:
                now = self.find()
            except Exception:
                continue
            if now != recording and encoder.poll() is None:
                log("the window changed, recording it again")
                resized.set()
                try:
                    encoder.kill()
                except OSError:
                    pass
                return

    def take_pictures(self):
        """Single pictures of the window, taken only while a viewer is asking
        for them: before the video starts, or in a browser that cannot play it."""
        with tempfile.TemporaryDirectory() as folder:
            target = os.path.join(folder, "window.jpg")
            while True:
                if time.time() - FRAMES.wanted > 3 or not self.id:
                    time.sleep(0.2)
                    continue
                try:
                    FRAMES.put(self.picture(target))
                except Exception as error:
                    log(f"picture failed: {error}")
                    time.sleep(1)

    def picture(self, target):
        """One picture of the window, written to `target` and handed back."""
        area = f"{self.left},{self.top},{self.width},{self.height}"
        # Match the independent window stream even if another Mac window
        # overlaps it or the device moves during the screenshot.
        source = ["-o", "-l", str(self.id)] if self.edge else ["-R", area]
        subprocess.run(
            ["screencapture", "-x", *source, "-t", "jpg", target],
            check=True, capture_output=True, timeout=15,
        )
        with open(target, "rb") as file:
            return file.read()

    def settle(self):
        """Asks the device for its screen and takes pictures of it until both
        come quickly, and writes to the log how that went. The workflow waits
        for that line before it opens the session."""
        began = time.time()
        quick, rounds, listed, pictured = 0, 0, None, None
        with tempfile.TemporaryDirectory() as folder:
            target = os.path.join(folder, "settle.jpg")
            while quick < SETTLE_ROUNDS and time.time() - began < SETTLE_LIMIT:
                rounds += 1
                # One look, without the looking again that an answer to
                # somebody waits with.
                listed = self.timed(lambda: self.elements(patience=0))
                if not self.described:
                    # Nothing to take a picture of yet either.
                    quick = 0
                    time.sleep(SETTLE_PAUSE)
                    continue
                pictured = self.timed(lambda: self.picture(target))
                if listed is not None and listed <= SETTLE_LIST and pictured is not None and pictured <= SETTLE_PICTURE:
                    quick += 1
                else:
                    quick = 0
                    time.sleep(SETTLE_PAUSE)
        waited = time.time() - began
        took = f"the list took {self.seconds(listed)} and a picture {self.seconds(pictured)}"
        if quick >= SETTLE_ROUNDS:
            log(f"settled after {waited:.0f} s and {rounds} tries: {took}")
        elif not self.described:
            log(f"not settled after {waited:.0f} s and {rounds} tries: "
                "the device has not described its screen; the session opens all the same")
        else:
            log(f"not settled after {waited:.0f} s and {rounds} tries: {took}; the session opens all the same")

    @staticmethod
    def timed(work):
        """How long `work` took, or nothing when it did not come to an end:
        the device has not described its screen yet, or the Mac was too busy."""
        began = time.time()
        try:
            work()
        except Exception:
            return None
        return time.time() - began

    @staticmethod
    def seconds(took):
        return "too long" if took is None else f"{took:.1f} s"

    # Reading

    def read_window(self):
        """Everything macOS accessibility says is in the Simulator's window,
        in the order it is met, each with how deep it lies."""
        with self.reading:
            found = subprocess.run([HELPER, "elements"], capture_output=True, timeout=25)
        if found.returncode != 0:
            raise RuntimeError(found.stderr.decode("utf-8", "replace").strip() or "the helper failed")
        return json.loads(found.stdout)

    def elements(self, patience=None):
        """What is on the device's screen, by name: each element that has a
        name or can be touched, with where it is as fractions of the picture.

        The Simulator passes the device's accessibility on to the Mac, so the
        helper reads it from the Simulator's window like any Mac app's.

        An empty screen is looked at again for as many seconds as `patience`
        says, or for as long as fits the device when it says nothing."""
        # An empty screen is asked about again. Between two screens of the
        # app that is over in a moment. Before the device has ever described
        # its screen it was measured at 9 seconds, and can be more.
        began = time.time()
        if self.asked_at is None:
            self.asked_at = began
        settling = self.touched_at + ELEMENTS_SETTLE - began
        if settling > 0:
            time.sleep(settling)
        # A device that may be starting is given longer than one that has
        # described a screen before, or that has been silent for so long that
        # another few seconds are unlikely to change it.
        starting = not self.described and not self.silent
        until = began + ((ELEMENTS_WAIT if starting else 5) if patience is None else patience)
        while True:
            seen = self.read_window()
            screen, inside = device_part(seen["elements"])
            if inside or time.time() >= until:
                break
            time.sleep(1.5)
        # For how long the device has described nothing, when it never has.
        silent_for = None
        if not self.described:
            waited = time.time() - self.asked_at
            if inside:
                self.described = True
                log(f"the device describes its screen, {waited:.0f} s after it was first asked")
            elif waited < ELEMENTS_START:
                raise NotYet()
            else:
                if not self.silent:
                    log(f"the device described nothing in {waited:.0f} s; from here on that is what is answered")
                self.silent = True
                silent_for = int(waited)

        across, down = max(self.width - 1, 1), max(self.height - 1, 1)

        def placed(element):
            """An element's box as fractions of the picture."""
            return (
                (element["x"] - self.left) / across, (element["y"] - self.top) / down,
                element["width"] / across, element["height"] / down,
            )

        def touched(element):
            """Where a touch on it should land, as fractions of the picture."""
            if "touch_x" not in element:
                return None
            return (element["touch_x"] - self.left) / across, (element["touch_y"] - self.top) / down

        left, top, width, height = placed(screen)
        listed = []
        for element in inside:
            if "x" not in element:
                continue
            kind = kind_of(element["subrole"] if element["subrole"] in SUBROLES else element["role"])
            value, selected = element["value"], element.get("selected") is True
            if kind == "tab":
                # A tab says whether it is the open one as a 1 or a 0.
                value, selected = "", selected or value == "1"
            name = element["label"] or element["title"]
            placeholder = element.get("placeholder") or ""
            if placeholder:
                # An empty field gives what it asks for as what it holds.
                # It holds nothing then, and a field without a name of its
                # own goes by what it asks for, filled or not.
                if value == placeholder:
                    value = ""
                name = name or placeholder
            entry = listing(
                kind, name, value,
                placed(element), (left, top, left + width, top + height),
                touch=touched(element),
                disabled=element.get("enabled") is False,
                selected=selected,
                focused=element.get("focused") is True,
            )
            if entry:
                listed.append(entry)
        # A list that was cut short may have lost its tabs, which come
        # last. The bar of the last whole list is gone by then.
        cut = bool(seen.get("cut"))
        bar = under_the_tab_bar(listed, (left, top, left + width, top + height), self.bar if cut else None)
        if not cut:
            self.bar = bar
        found = {"elements": listed[:MAX_ELEMENTS], "more": cut or len(listed) > MAX_ELEMENTS}
        if silent_for is not None:
            # Nothing is listed, and whether that is the screen or the device
            # cannot be told from here.
            found["silent"] = silent_for
        return found

    # Touching

    def start_input(self):
        self.input = subprocess.Popen(
            [HELPER, "serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            text=True, bufsize=1,
        )

    def send(self, line):
        """Hands one input command to the helper and waits for its answer."""
        self.touched_at = time.time()
        with self.lock:
            if self.input is None or self.input.poll() is not None:
                self.start_input()
            self.input.stdin.write(line + "\n")
            self.input.stdin.flush()
            if self.input.stdout.readline().strip() != "ok":
                raise RuntimeError("the simulator did not accept that")

    def mouse(self, verb, x, y):
        """Sends the mouse to a place given as fractions of the picture."""
        if verb == "down":
            self.pressed_at = time.time()
        elif verb == "up":
            held = time.time() - self.pressed_at
            if held < SHORTEST_PRESS:
                time.sleep(SHORTEST_PRESS - held)
        across = self.left + x * (self.width - 1)
        down = self.top + y * (self.height - 1)
        self.send(f"{verb} {across:.1f} {down:.1f}")

    def tap(self, x, y):
        self.mouse("down", x, y)
        time.sleep(0.06)
        self.mouse("up", x, y)

    def swipe(self, x1, y1, x2, y2, milliseconds):
        steps = max(2, milliseconds // 16)
        self.mouse("down", x1, y1)
        for step in range(1, steps + 1):
            time.sleep(milliseconds / steps / 1000)
            along = step / steps
            self.mouse("move", x1 + (x2 - x1) * along, y1 + (y2 - y1) * along)
        self.mouse("up", x2, y2)

    def type(self, text):
        """Types text, pressing the real keys for Return, Tab and Backspace."""
        written = ""
        for character in text:
            code = KEYS_BY_CHARACTER.get(character)
            if code is None:
                written += character
                continue
            if written:
                self.send("text " + base64.b64encode(written.encode()).decode())
                written = ""
            self.send(f"key {code}")
        if written:
            self.send("text " + base64.b64encode(written.encode()).decode())

    def clear(self):
        """Empties the field that has the keyboard: everything in it is
        selected, as Cmd+A does on a keyboard, and deleted."""
        self.send(f"chord {KEY_A} cmd")
        time.sleep(0.15)
        self.send(f"key {KEY_DELETE}")

    def home(self):
        self.send(f"key {KEY_H} cmd+shift")

    def live(self, message):
        """Acts on one message from the viewer's live input connection."""
        parts = message.split(" ")
        verb = parts[0]
        if verb in ("d", "m", "u"):
            name = {"d": "down", "m": "move", "u": "up"}[verb]
            self.mouse(name, fraction(parts[1]), fraction(parts[2]))
        elif verb == "t":
            text = base64.b64decode(parts[1], validate=True).decode("utf-8")
            if not 0 < len(text) <= MAX_TEXT:
                raise ValueError("text must be 1 to 200 characters")
            self.type(text)
        elif verb == "k":
            code = int(parts[1])
            held = parts[2].split("+") if len(parts) > 2 and parts[2] else []
            if not 0 <= code < 128 or not set(held) <= MODIFIERS:
                raise ValueError("unknown key")
            self.send(f"key {code} {'+'.join(held)}".strip())
        elif verb == "h":
            self.home()
        elif verb != "p":  # "p" only keeps the connection open
            raise ValueError("unknown input")


class WebDriver:
    """The simulator, as seen through WebDriverAgent. Positions are in the
    device's own points."""

    mode = "points"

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

    def run(self):
        threading.Thread(target=watch_screen, daemon=True).start()
        threading.Thread(target=encode_pictures, daemon=True).start()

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

    def tap(self, x, y):
        self.touch((x, y))

    def swipe(self, x1, y1, x2, y2, milliseconds):
        self.touch((x1, y1), (x2, y2), milliseconds)

    def type(self, text):
        self.post("/wda/keys", {"value": list(text)})

    def clear(self):
        """Empties the field that has the keyboard."""
        with self.lock:
            field = wda("GET", f"/session/{self.session}/element/active")["value"]
            name = field.get("ELEMENT") or field.get("element-6066-11e4-a52e-4f735466cecf")
            if not name:
                raise ValueError("no field has the keyboard")
            wda("POST", f"/session/{self.session}/element/{name}/clear", {})

    def home(self):
        self.post("/wda/pressButton", {"name": "home"})

    def elements(self):
        """What is on the device's screen, by name: each element that has a
        name or can be touched, with where it is in the device's points."""
        with self.lock:
            tree = wda("GET", f"/session/{self.session}/source?format=json", timeout=30)["value"]
        listed = []
        screen = (0, 0, self.width, self.height)

        def walk(node, depth, bar=False, switch=None):
            """`bar` says that the node is part of a tab bar, and `switch` is
            the listed switch it is a part of."""
            if not isinstance(node, dict) or depth > 80:
                return
            kind = kind_of(str(node.get("type") or ""))
            box = node.get("rect") or {}
            entry = None
            if flagged(node.get("isVisible", True)) and all(
                    isinstance(box.get(side), (int, float)) for side in ("x", "y", "width", "height")):
                if switch is not None:
                    # A switch in a row is listed as the row, by the row's
                    # name. A touch in the row's middle changes nothing: it
                    # has to land on the part that is the switch itself.
                    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
                    if kind in SWITCHES and 0 <= x <= self.width and 0 <= y <= self.height:
                        switch["touch_x"], switch["touch_y"] = round(x, 4), round(y, 4)
                elif not bar or kind == "button":
                    name, value = node.get("label") or node.get("name"), node.get("value")
                    selected = flagged(node.get("isSelected"))
                    if bar:
                        # A tab is a button here, and "1" when it is open.
                        kind, selected, value = "tab", selected or flagged(value), ""
                    # An empty field: as on the other route.
                    placeholder = node.get("placeholderValue") or ""
                    if placeholder:
                        if value == placeholder:
                            value = ""
                        name = name or placeholder
                    entry = listing(
                        kind, name, value,
                        (box["x"], box["y"], box["width"], box["height"]),
                        screen,
                        disabled=not flagged(node.get("isEnabled", True)),
                        selected=selected,
                        focused=flagged(node.get("isFocused")),
                    )
                    if entry:
                        listed.append(entry)
            if entry and kind in WHOLE:
                return
            if entry and kind in SWITCHES:
                switch = entry
            before = len(listed)
            for child in node.get("children") or []:
                walk(child, depth + 1, bar or kind == "tab bar", switch)
            # Something the app describes, around a single thing of the same
            # name, is that thing twice.
            if entry and kind == "element" and any(
                    (inner["label"], inner["value"]) == (entry["label"], entry["value"])
                    for inner in listed[before:]):
                listed.remove(entry)

        walk(tree, 0)
        # The same thing described twice over, as a scroll bar is.
        listed = [entry for at, entry in enumerate(listed) if entry not in listed[:at]]
        under_the_tab_bar(listed, screen)
        return {"elements": listed[:MAX_ELEMENTS], "more": len(listed) > MAX_ELEMENTS}

    def live(self, message):
        raise ValueError("live input needs the window route")

    def settle(self):
        # Not measured on this route, so nothing is waited for.
        log("settled: this route is not waited for")


class BuildFailed(Exception):
    """A step of a rebuild failed; `lines` say why, in a few lines. `output`
    is all that the failed command wrote. `mac` is set when the reason is
    known to lie with the Mac and not with the code it was to build."""

    def __init__(self, lines, output="", mac=False):
        super().__init__(lines[0] if lines else "the build failed")
        self.lines = lines
        self.output = output
        self.mac = mac


def why_it_failed(output):
    """The lines of a failed command's output that explain the failure."""
    lines = []
    for line in output.splitlines():
        line = line.strip().replace(WORKSPACE + "/", "")
        if ("error:" in line or line.startswith("fatal:")) and line not in lines:
            lines.append(line[:300])
    if not lines:
        lines = [line.strip()[:300] for line in output.splitlines() if line.strip()][-5:]
    return lines[:12] or ["no reason was given"]


# How long xcodebuild is given to find the simulator it is to build for. It
# asks the simulator's service for it, and left to itself gives up after a
# minute with "Unable to find a device", also when the device is there and
# running and the service was only slow to answer, as on a busy Mac.
DEVICE_WAIT = 120
# How long after that complaint the build is tried once more.
DEVICE_PAUSE = 5
# The complaint. Xcode 26 says "a device"; older ones said "a destination".
NO_DEVICE = re.compile(
    r"xcodebuild: error: Unable to find a (device|destination) matching the provided destination specifier"
)


def device_not_found(output):
    """What xcodebuild wrote when it did not find the simulator it was to
    build for: the line that says so and the one that says why. Nothing
    when its complaint was another."""
    lines = [line.strip() for line in output.splitlines()]
    for at, line in enumerate(lines):
        if NO_DEVICE.search(line):
            why = [later for later in lines[at + 1:] if later.startswith("The requested device")]
            return [said[:300] for said in [line.rstrip(":")] + why[:1]]
    return []


class Rebuild:
    """Puts a fresh build of the app on the simulator while the session stays
    open, so a change shows up in seconds rather than after a new session.

    The code comes from the repository, exactly as it does when the session
    starts: the agent fetches the branch again and builds that. Nothing to
    build is ever accepted through the tunnel itself.
    """

    def __init__(self):
        self.lock = threading.Lock()
        self.asked = 0        # rebuilds asked for so far
        self.finished = 0     # the newest request that a finished build covers
        self.state = "idle"   # idle, building, ok or failed
        self.stage = ""
        self.seconds = 0.0
        self.errors = []
        # Whether the last failure was the Mac's doing and not the code's.
        self.mac = False
        # The commit the app on the simulator was built from: at first the
        # one the session was started with.
        self.built = self.commit()
        # What the last request came to: "built", "started" when the app
        # had stopped and was only started again, or nothing.
        self.did = ""

    def ask(self):
        """Asks for a rebuild and returns its number. A request that arrives
        during a build is covered by one more build after it."""
        with self.lock:
            self.asked += 1
            number = self.asked
            if self.state == "building":
                return number
            self.state = "building"
            self.stage = "Starting"
        threading.Thread(target=self.work, daemon=True).start()
        return number

    def report(self):
        with self.lock:
            return {
                "asked": self.asked,
                "finished": self.finished,
                "state": self.state,
                "stage": self.stage,
                "seconds": self.seconds,
                "errors": list(self.errors),
                "mac": self.mac,
                "did": self.did,
            }

    def work(self):
        while True:
            with self.lock:
                covering = self.asked
            began = time.time()
            try:
                self.build()
                state, errors, mac = "ok", [], False
            except BuildFailed as failure:
                state, errors, mac = "failed", failure.lines, failure.mac
            except Exception as error:
                state, errors, mac = "failed", [str(error)[:300]], False
            log(f"rebuild {covering}: {state} after {time.time() - began:.1f} s")
            with self.lock:
                self.seconds = round(time.time() - began, 1)
                self.finished = covering
                self.errors = errors
                self.mac = mac
                if self.asked == covering:
                    self.state = state
                    self.stage = ""
                    return
                # More changes arrived during this build: build once more.

    def check_simulator(self):
        try:
            sim_runtime.check_device(SIM_UDID)
        except sim_runtime.SimulatorError as error:
            raise BuildFailed([str(error)], mac=True) from error

    def step(self, stage, command, timeout):
        with self.lock:
            self.stage = stage
        try:
            # At low priority, so the work takes only what drawing, recording
            # and sending the screen leave over. On a Mac with three cores a
            # compile at full priority starves them, and the session stops
            # answering until it is done.
            done = subprocess.run(
                ["nice", "-n", "15", *command], cwd=WORKSPACE, capture_output=True, text=True,
                errors="replace", timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            raise BuildFailed([f"{stage} took longer than {timeout} seconds"], mac=True)
        if done.returncode != 0:
            if command[:2] == ["xcrun", "simctl"]:
                self.check_simulator()
            output = done.stdout + "\n" + done.stderr
            raise BuildFailed(why_it_failed(output), output)
        return done.stdout

    def build(self):
        if not (BRANCH and SCHEME and SIM_UDID):
            raise BuildFailed(["this session was not started in a way that can rebuild"])
        self.step(
            "Fetching your changes",
            ["git", "fetch", "--quiet", "--depth", "1", "origin", f"refs/heads/{BRANCH}"],
            120,
        )
        self.step("Fetching your changes", ["git", "reset", "--quiet", "--hard", "FETCH_HEAD"], 60)
        # A request can arrive twice: when its answer is lost on the way back,
        # it is sent again. The code is then the same as what is running, and
        # building it once more would only restart the app under the user.
        commit = self.commit()
        self.did = ""
        if commit and commit == self.built:
            # Unless the app has stopped: then it is started again as it is.
            if APP.bundle and APP.running() is False:
                log("rebuild: this code is installed and the app has stopped; starting it again")
                APP.launched(APP.bundle, self.step("Launching", APP.launching(APP.bundle), 60))
                self.did = "started"
            else:
                log("rebuild: this code is already running")
            return
        if os.path.exists(os.path.join(WORKSPACE, "project.yml")):
            self.step("Generating the Xcode project", ["xcodegen", "generate", "--quiet"], 120)
        projects = sorted(glob.glob(os.path.join(WORKSPACE, "*.xcodeproj")))
        if not projects:
            raise BuildFailed(["no Xcode project was found in the repository root"])
        try:
            self.compile(projects[0])
        except BuildFailed as failure:
            # A runtime can unmount while Xcode is compiling. Query it on
            # failure only. A second inventory can stall a healthy session.
            if not failure.mac and ".swift:" not in failure.output:
                self.check_simulator()
            raise
        apps = sorted(glob.glob(os.path.join(
            WORKSPACE, "build", "Build", "Products", "Debug-iphonesimulator", "*.app")))
        if not apps:
            raise BuildFailed(["the build produced no .app bundle"])
        with open(os.path.join(apps[0], "Info.plist"), "rb") as file:
            bundle = plistlib.load(file)["CFBundleIdentifier"]
        self.step("Installing", ["xcrun", "simctl", "install", SIM_UDID, apps[0]], 150)
        APP.launched(bundle, self.step("Launching", APP.launching(bundle), 90))
        self.built, self.did = commit, "built"

    def compile(self, project):
        """Builds the app for the session's simulator.

        On a busy Mac xcodebuild does not always find that simulator, though
        the app is running on it: the simulator's service did not answer in
        time. That says nothing about the code. It is given longer to find
        it than it takes by itself, and tried once more when it still does
        not; when that fails the same way, the rebuild is reported as the
        Mac's failure and not as a change that does not build."""
        command = [
            "xcodebuild", "-project", project, "-scheme", SCHEME,
            "-configuration", "Debug", "-destination", f"id={SIM_UDID}",
            "-destination-timeout", str(DEVICE_WAIT),
            "-derivedDataPath", "build", "-quiet", "CODE_SIGNING_ALLOWED=NO", "build",
        ]
        try:
            return self.step("Compiling", command, 900)
        except BuildFailed as failure:
            if not device_not_found(failure.output):
                raise
            # What it lists as available tells a service that did not
            # answer (nothing but placeholders) from a device that is gone.
            log("rebuild: xcodebuild did not find the simulator and is tried once more. It wrote:")
            for line in [line.strip() for line in failure.output.splitlines() if line.strip()][:12]:
                log("  " + line[:200])
        time.sleep(DEVICE_PAUSE)
        try:
            return self.step("Compiling, a second time", command, 900)
        except BuildFailed as failure:
            said = device_not_found(failure.output)
            if not said:
                raise
            said.append("xcodebuild was run two times and did not find the simulator either time.")
            raise BuildFailed(said, failure.output, mac=True)

    def commit(self):
        """The commit that is checked out, or nothing when git cannot say."""
        try:
            done = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=WORKSPACE, capture_output=True, text=True,
                timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired):
            return ""
        return done.stdout.strip() if done.returncode == 0 else ""


# Pictures waiting to be encoded. Kept short so the video never lags behind.
TO_ENCODE = queue.Queue(maxsize=3)
# How many pictures arrive each second, and how many video frames leave the
# encoder. Comparing them shows where a limit lies.
PICTURES = Rate()
ENCODED = Rate()
FRAMES = Frames()
VIDEO = Video()
DEVICE = Window() if ROUTE == "window" else WebDriver()
APP = App()
REBUILD = Rebuild()
last_seen = time.time()


def read_mjpeg():
    """Reads WebDriverAgent's video stream until it ends."""
    with urllib.request.urlopen(MJPEG, timeout=3) as stream:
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
            FRAMES.put(data, encode=True)


def picture_size(png):
    """The width and height written at the start of a PNG."""
    if png[:8] != b"\x89PNG\r\n\x1a\n" or len(png) < 24:
        raise ValueError("not a PNG")
    return struct.unpack(">II", png[16:24])


def snapshot():
    """One picture of the screen, for when the video stream has stopped: a
    JPEG of the size the stream's pictures have, if macOS can convert it, or
    else the full-size PNG that WebDriverAgent hands back.

    The size matters. Positions are counted in the newest picture, and these
    pictures used to be half the size of the stream's: a position read off
    one was a different place in the next."""
    picture = base64.b64decode(wda("GET", "/screenshot")["value"])
    try:
        longest = max(1, max(picture_size(picture)) * DEVICE.capture["scale"] // 100)
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "screen.png")
            target = os.path.join(folder, "screen.jpg")
            with open(source, "wb") as file:
                file.write(picture)
            subprocess.run(
                ["sips", "-s", "format", "jpeg", "-s", "formatOptions", "50",
                 "-Z", str(longest), source, "--out", target],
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
        # viewer stays usable, and try the stream again shortly.
        retry_stream_at = time.time() + 8
        while time.time() < retry_stream_at:
            try:
                data, kind = snapshot()
                FRAMES.put(data, kind, encode=True)
            except Exception as error:
                log(f"screenshot failed: {error}")
                time.sleep(1)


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


def encode_pictures():
    """Turns WebDriverAgent's pictures into H.264, restarting ffmpeg if it stops."""
    wait_for_ffmpeg()
    try:
        DEVICE.tune(VIDEO_CAPTURE)
    except Exception as error:  # The video still works, only slower.
        log(f"could not switch to full-size capture: {error}")

    width, height = DEVICE.video_size()
    source = [
        # Start at once instead of studying the input first.
        "-probesize", "32", "-analyzeduration", "0",
        "-f", "image2pipe", "-c:v", "mjpeg", "-framerate", str(FRAME_RATE), "-i", "pipe:0",
        # A fixed size, whatever comes in.
        "-vf", f"scale={width}:{height}:flags=fast_bilinear",
    ]
    command = encoder_command(source, FRAME_RATE * 2, 2500)
    while True:
        encoder = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0
        )
        threading.Thread(target=feed_encoder, args=(encoder,), daemon=True).start()
        publish_stream(encoder.stdout)
        log(f"ffmpeg stopped with code {encoder.wait()}, starting it again")
        time.sleep(2)


def session_ends():
    """When the session ends, or 0 while the workflow has not opened it."""
    try:
        with open(SESSION_ENDS_FILE) as file:
            return float(file.read().strip())
    except (OSError, ValueError):
        return 0.0


def watch_idle():
    global last_seen
    # Before the session is open nobody can come, so that time is not time
    # in which nobody came.
    while SESSION_ENDS_FILE and not session_ends():
        time.sleep(1)
    last_seen = max(last_seen, time.time())
    while True:
        time.sleep(5)
        if time.time() - last_seen > IDLE_SECONDS:
            log("nobody connected, ending the session")
            end_session()
            return


def end_session():
    with open(STOP_FILE, "w") as file:
        file.write("stop\n")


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


def read_websocket(stream):
    """Yields the text messages a WebSocket client sends, until it closes."""
    while True:
        head = stream.read(2)
        if len(head) < 2:
            return
        kind, size = head[0] & 0x0F, head[1] & 0x7F
        if not head[1] & 0x80:
            return  # A client must mask what it sends.
        if size == 126:
            size = struct.unpack(">H", stream.read(2))[0]
        elif size == 127:
            size = struct.unpack(">Q", stream.read(8))[0]
        if size > MAX_BODY:
            return
        mask = stream.read(4)
        data = stream.read(size)
        if len(mask) < 4 or len(data) < size or kind == 8:
            return
        if kind == 1:
            yield bytes(byte ^ mask[at % 4] for at, byte in enumerate(data)).decode("utf-8", "replace")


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
                    "mode": DEVICE.mode,
                    "width": DEVICE.width,
                    "height": DEVICE.height,
                    "device": os.environ.get("SIM_NAME", ""),
                    "runtime": os.environ.get("SIM_RUNTIME", ""),
                    # GitHub hands out Macs with three cores and with five,
                    # and big animations are only smooth on the larger.
                    "cores": os.cpu_count() or 0,
                    "seconds_left": max(0, int(session_ends() - time.time())),
                    "video": VIDEO.codec is not None,
                    "pictures_per_second": PICTURES.per_second(),
                    "video_frames_per_second": ENCODED.per_second(),
                    "capture": DEVICE.capture,
                    "build": REBUILD.report(),
                    "app_running": APP.running(),
                },
            )
        elif url.path == "/logs":
            try:
                self.reply(200, APP.report())
            except Exception as error:
                log(f"logs failed: {error}")
                self.reply(502, {"error": "what the app printed could not be read"})
        elif url.path == "/frame":
            try:
                after = int(parse_qs(url.query).get("after", ["0"])[0])
            except ValueError:
                return self.reply(400, {"error": "bad frame number"})
            frame = FRAMES.after(after, 2.0)
            if frame is None:
                return self.reply(204)
            number, kind, data = frame
            extra = {"X-Frame": str(number)}
            if APP.running() is False:
                # The picture is of a device whose app has stopped.
                extra["X-App"] = "stopped"
            self.reply(200, data, kind, extra)
        elif url.path == "/elements":
            try:
                found = DEVICE.elements()
            except NotYet:
                return self.reply(503, {"error": "the device is not describing its screen yet"})
            except Exception as error:
                log(f"elements failed: {error}")
                return self.reply(502, {"error": "what is on the screen could not be read"})
            self.reply(200, found)
        elif url.path == "/video":
            self.stream_video()
        elif url.path == "/input":
            self.take_input()
        else:
            self.reply(404, {"error": "not found"})

    def upgrade(self):
        """Answers a WebSocket handshake. Returns whether it was one."""
        key = self.headers.get("Sec-WebSocket-Key", "")
        if self.headers.get("Upgrade", "").lower() != "websocket" or not key:
            self.reply(400, {"error": "expected a websocket"})
            return False
        accept = base64.b64encode(hashlib.sha1((key + WEBSOCKET_GUID).encode()).digest())
        self.send_response(101, "Switching Protocols")
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept.decode())
        self.end_headers()
        self.close_connection = True
        return True

    def stream_video(self):
        """Upgrades to a WebSocket and pushes video frames down it.

        A text message names the codec at startup and after each resize.
        Each binary message is one frame: a byte that is 1 for a key frame,
        eight bytes of time in microseconds, then the H.264 data.
        """
        global last_seen
        if VIDEO.codec is None:
            return self.reply(503, {"error": "video is not ready yet"})
        if not self.upgrade():
            return

        print(f"SB_VIDEO_OPEN {time.monotonic() - VIDEO.began:.4f} {VIDEO.number}", flush=True)
        if not getattr(DEVICE, "edge", None):
            return self.stream_ffmpeg()

        number = 0
        named = None
        try:
            while not os.path.exists(STOP_FILE):
                item = VIDEO.after(number, 2)
                if item is None:
                    if VIDEO.codec is None:
                        break  # Let the viewer show JPEGs if capture failed.
                    self.wfile.write(websocket_frame(9, b""))
                    last_seen = time.time()
                    continue
                number, settings, message = item
                if settings != named:
                    named = settings
                    announcement = json.dumps({"codec": named[1]}).encode()
                    self.wfile.write(websocket_frame(1, announcement))
                self.wfile.write(websocket_frame(2, message))
                last_seen = time.time()
        except OSError:
            pass  # The viewer went away.

    def stream_ffmpeg(self):
        global last_seen
        viewer = VIDEO.join()
        try:
            if not viewer.codec:
                return
            announcement = json.dumps({"codec": viewer.codec}).encode()
            self.wfile.write(websocket_frame(1, announcement))
            while not viewer.dropped and not os.path.exists(STOP_FILE):
                try:
                    message = viewer.waiting.get(timeout=5)
                except queue.Empty:
                    self.wfile.write(websocket_frame(9, b""))
                    last_seen = time.time()
                    continue
                if viewer.dropped:
                    break
                self.wfile.write(websocket_frame(2, message))
                last_seen = time.time()
        except OSError:
            pass  # The viewer went away.
        finally:
            VIDEO.leave(viewer)

    def take_input(self):
        """Upgrades to a WebSocket and acts on the touches and keys that come
        down it, each as it arrives. That is what lets a drag in the viewer
        move the simulator while the mouse is still moving."""
        global last_seen
        if DEVICE.mode != "window":
            return self.reply(404, {"error": "live input is not available"})
        if not self.upgrade():
            return
        for message in read_websocket(self.rfile):
            last_seen = time.time()
            try:
                DEVICE.live(message)
            except (IndexError, ValueError) as error:
                log(f"input refused: {error}")
            except Exception as error:
                log(f"input failed: {error}")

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
        # Positions are fractions of the window, or the device's points,
        # depending on how the simulator is reached.
        place = fraction if DEVICE.mode == "window" else coordinate
        if path == "/tap":
            DEVICE.tap(place(body["x"]), place(body["y"]))
        elif path == "/swipe":
            milliseconds = int(min(max(float(body.get("seconds", 0.3)), 0.05), 3.0) * 1000)
            DEVICE.swipe(
                place(body["x1"]), place(body["y1"]),
                place(body["x2"]), place(body["y2"]),
                milliseconds,
            )
        elif path == "/type":
            text = str(body["text"])
            if not 0 < len(text) <= MAX_TEXT:
                raise ValueError("text must be 1 to 200 characters")
            DEVICE.type(text)
        elif path == "/clear":
            DEVICE.clear()
        elif path == "/home":
            DEVICE.home()
        elif path == "/tune":
            if DEVICE.mode == "window":
                raise ValueError("the window route has nothing to tune")
            capture = {
                "rate": int(body.get("rate", DEVICE.capture["rate"])),
                "scale": int(body.get("scale", DEVICE.capture["scale"])),
                "quality": int(body.get("quality", DEVICE.capture["quality"])),
            }
            if not (1 <= capture["rate"] <= 60 and 25 <= capture["scale"] <= 100
                    and 5 <= capture["quality"] <= 90):
                raise ValueError("rate 1-60, scale 25-100, quality 5-90")
            DEVICE.tune(capture)
        elif path == "/reload":
            return self.reply(200, {"ok": True, "build": REBUILD.ask()})
        elif path == "/stop":
            end_session()
        else:
            return self.reply(404, {"error": "not found"})
        self.reply(200, {"ok": True})


def main(serve=None):
    # Fail closed: without a proper token, serve nothing at all.
    if len(TOKEN) < 32:
        log("no session token, refusing to start")
        sys.exit(1)

    for attempt in range(30):
        try:
            DEVICE.start()
            break
        except Exception as error:
            log(f"waiting for the simulator ({error})")
            time.sleep(2)
    else:
        log("the simulator never answered")
        sys.exit(1)
    log(f"simulator reached by {ROUTE}: {DEVICE.width}x{DEVICE.height}")

    def start_session():
        # Leave the Mac free for the connection check until a route is ready.
        DEVICE.run()

        def sample_frames():
            while not os.path.exists(STOP_FILE):
                with VIDEO.changed:
                    number, generation = VIDEO.number, VIDEO.generation
                print(f"SB_FRAMES {time.monotonic() - VIDEO.began:.4f} {number} {generation} "
                      f"{ENCODED.per_second()} {DEVICE.width} {DEVICE.height} {int(time.time())}", flush=True)
                time.sleep(1)

        threading.Thread(target=sample_frames, daemon=True).start()
        if SETTLE:
            threading.Thread(target=DEVICE.settle, daemon=True).start()
        threading.Thread(target=watch_idle, daemon=True).start()

    # Listen on this machine only; the tunnel is the one way in.
    if serve is not None:
        return serve(Handler, TOKEN, PORT, start_session)
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    server.daemon_threads = True
    start_session()
    log(f"agent listening on port {PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
