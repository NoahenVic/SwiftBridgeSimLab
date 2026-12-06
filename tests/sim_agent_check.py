"""Checks the parts of templates/sim_agent.py that need no Mac: what is
listed of a screen and how, and how long a device that has not started
describing its screen is waited for.

    SESSION_TOKEN=x python tests/sim_agent_check.py templates/sim_agent.py

Prints "ok" when everything holds. `cargo test` runs it (tests/agent.rs).
"""
import importlib.util
import json
import sys

# The agent is loaded from the templates folder, which is to stay as it is.
sys.dont_write_bytecode = True

spec = importlib.util.spec_from_file_location("sim_agent", sys.argv[1])
agent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agent)

assert agent.kind_of("AXStaticText") == "text"
assert agent.kind_of("XCUIElementTypeStaticText") == "text"
assert agent.kind_of("AXSecureTextField") == "secure text field"
assert agent.kind_of("Button") == "button"
assert agent.kind_of("AXButton") == "button"
assert agent.kind_of("XCUIElementTypeOther") == "element"
assert agent.kind_of("AXGenericElement") == "element"

screen = (0, 0, 1.0, 1.0)
# A group is never listed, a button always, a nameless image never.
assert agent.listing("group", "Tab Bar", "", (0, 0.9, 1, 0.1), screen) is None
assert agent.listing("image", "", "", (0, 0, 0.5, 0.5), screen) is None
button = agent.listing("button", " Sign\n in ", "", (0.25, 0.5, 0.5, 0.1), screen, disabled=True)
assert button == {"kind": "button", "label": "Sign in", "value": "", "x": 0.25, "y": 0.5,
                  "width": 0.5, "height": 0.1, "disabled": True}, button
# A text's words are its name, wherever they came from.
text = agent.listing("text", "", "Hello", (0, 0, 0.5, 0.1), screen)
assert text["label"] == "Hello" and text["value"] == "", text
# Off the screen, or cut down to a sliver by its edge.
assert agent.listing("button", "Next", "", (1.2, 0.5, 0.2, 0.1), screen) is None
assert agent.listing("button", "Next", "", (0.999, 0.5, 0.2, 0.1), screen) is None
half = agent.listing("button", "Next", "", (-0.1, 0.5, 0.3, 0.1), screen)
assert half["x"] == 0 and abs(half["width"] - 0.2) < 1e-9, half

# WebDriverAgent's description of a screen.
tree = {"value": {
    "type": "Application", "label": "Skyline", "rect": {"x": 0, "y": 0, "width": 402, "height": 874},
    "isVisible": "1", "isEnabled": "1",
    "children": [
        {"type": "Other", "rect": {"x": 0, "y": 0, "width": 402, "height": 874}, "isVisible": "1",
         "children": [
             {"type": "StaticText", "label": "Welcome", "value": None, "name": "Welcome",
              "rect": {"x": 20, "y": 100, "width": 200, "height": 30}, "isVisible": "1", "isEnabled": "1"},
             {"type": "TextField", "label": "", "value": "Robin", "name": None,
              "rect": {"x": 20, "y": 200, "width": 362, "height": 44}, "isVisible": "1", "isEnabled": "1"},
             {"type": "Button", "label": "Sign in", "rect": {"x": 20, "y": 300, "width": 362, "height": 50},
              "isVisible": "1", "isEnabled": "0"},
             {"type": "Button", "label": "Hidden", "rect": {"x": 20, "y": 400, "width": 362, "height": 50},
              "isVisible": "0", "isEnabled": "1"},
         ]},
    ],
}}
agent.wda = lambda method, path, body=None, timeout=20: tree
device = agent.WebDriver()
device.session, device.width, device.height = "abc", 402, 874
found = device.elements()
assert found["more"] is False
kinds = [(e["kind"], e["label"], e["value"], e.get("disabled", False)) for e in found["elements"]]
assert kinds == [
    ("text", "Welcome", "", False),
    ("text field", "", "Robin", False),
    ("button", "Sign in", "", True),
], kinds

# The Simulator's window as the helper described it in a real session: the
# device's side buttons, the screen with what the app shows, the toolbar.
def seen(depth, role, subrole, label, value, box, title="", **flags):
    entry = {"depth": depth, "role": role, "subrole": subrole, "kind": "", "title": title,
             "label": label, "value": value, "help": "", "id": ""}
    if box:
        entry.update(zip(("x", "y", "width", "height"), box))
    entry.update(flags)
    return entry

chrome = [
    seen(0, "AXWindow", "AXStandardWindow", "", "", (572, 81, 456, 972), title="iPhone 17 Pro"),
    seen(1, "AXButton", "", "", "", (572, 302, 18, 36), title="Action", enabled=True),
    seen(1, "AXGroup", "iOSContentGroup", "", "", (599, 161, 402, 874), enabled=True),
]
app = [
    seen(2, "AXStaticText", "", "swiftbridge", "", (759.17, 255, 81.67, 14.33)),
    seen(2, "AXGenericElement", "", "The SwiftBridge mascot, calm", "", (637, 281.33, 326, 181)),
    seen(2, "AXTextField", "", "", "Email", (687, 651, 260, 22)),
    seen(2, "AXTextField", "AXSecureTextField", "", "Password", (687, 711, 260, 21)),
    seen(2, "AXButton", "", "Sign in", "", (639, 761, 322, 50.33)),
    seen(2, "AXGroup", "", "", "", (599, 900, 402, 100)),
    seen(3, "AXButton", "", "Below the screen", "", (639, 1040, 322, 50), selected=True),
    seen(3, "AXButton", "", "Half below", "", (639, 1015, 322, 50), selected=True),
]
after = [
    seen(1, "AXToolbar", "", "", "", (572, 81, 456, 52)),
    seen(2, "AXButton", "", "Home", "", (895, 81, 45, 52), enabled=True),
]

window = agent.Window()
window.left, window.top, window.width, window.height = 572, 81, 456, 972
# A clock that only moves when the agent waits.
clock = [1000.0]
agent.time.time = lambda: clock[0]
agent.time.sleep = lambda seconds: clock.__setitem__(0, clock[0] + seconds)
empty = {"elements": chrome + after, "cut": False}
count = [0]

def reading(answers):
    """A window that gives these answers in turn, and the last one for ever."""
    def read():
        count[0] += 1
        return answers.pop(0) if len(answers) > 1 else answers[0]
    return read

# A device that has not described its screen yet is given time to start.
window.read_window = reading([empty] * 7 + [{"elements": chrome + app + after, "cut": False}])
assert not window.described
found = window.elements()
assert count[0] == 8 and window.described, count
names = [(e["kind"], e["label"], e["value"]) for e in found["elements"]]
assert names == [
    ("text", "swiftbridge", ""),
    ("element", "The SwiftBridge mascot, calm", ""),
    ("text field", "", "Email"),
    ("secure text field", "", "Password"),
    ("button", "Sign in", ""),
    ("button", "Half below", ""),
], names
button = found["elements"][4]
# In the picture's pixels its middle is where the first session had it.
middle = ((button["x"] + button["width"] / 2) * 456, (button["y"] + button["height"] / 2) * 972)
assert abs(middle[0] - 229) < 1.5 and abs(middle[1] - 706) < 1.5, middle
# What hangs over the screen's edge is listed for the part that is on it.
half = found["elements"][5]
assert half.get("selected") is True
assert abs((half["y"] + half["height"]) * 971 - (161 + 874 - 81)) < 0.5, half

# Once it has, an empty screen is only asked about for a few seconds more.
count[0] = 0
window.read_window = reading([empty])
began = clock[0]
assert window.elements() == {"elements": [], "more": False}
assert count[0] == 5 and clock[0] - began == 6.0, (count, clock[0] - began)

# One that has not started yet says so, within the time the CLI waits.
fresh = agent.Window()
fresh.left, fresh.top, fresh.width, fresh.height = 572, 81, 456, 972
fresh.read_window = reading([empty])
began = clock[0]
try:
    fresh.elements()
    raise SystemExit("expected NotYet")
except agent.NotYet:
    pass
assert clock[0] - began == 15.0 and not fresh.described, clock[0] - began
# After a minute and a half of that an answer is given all the same. It says
# for how long nothing was described, and not that the screen is empty.
clock[0] += 80
assert fresh.elements() == {"elements": [], "more": False, "silent": 110}, clock[0] - began
assert fresh.silent and not fresh.described
# From then on it is asked for a few seconds only, as a screen between two
# others would be.
began = clock[0]
assert fresh.elements() == {"elements": [], "more": False, "silent": 116}
assert clock[0] - began == 6.0, clock[0] - began
# When it does start after all, the list is an ordinary one.
fresh.read_window = reading([{"elements": chrome + app + after, "cut": False}])
late = fresh.elements()
assert fresh.described and "silent" not in late and len(late["elements"]) == 6, late
# And an empty screen after that is an empty screen.
fresh.read_window = reading([empty])
assert fresh.elements() == {"elements": [], "more": False}

# Asked right after a touch, it first gives the Simulator time to catch up.
window.read_window = reading([{"elements": chrome + app + after, "cut": False}])
window.touched_at = clock[0] - 0.5
began = clock[0]
window.elements()
assert clock[0] - began == 1.5, clock[0] - began
began = clock[0]
window.elements()
assert clock[0] == began

# A switch names the place to touch it: the switch, not the row's middle.
row = seen(2, "AXCheckBox", "AXSwitch", "Clouds", "1", (619, 900, 362, 28), touch_x=950.0, touch_y=914.0)
far = seen(2, "AXButton", "", "Elsewhere", "", (619, 600, 100, 40), touch_x=0.0, touch_y=0.0)
window.read_window = reading([{"elements": chrome + [row, far] + after, "cut": False}])
found = window.elements()["elements"]
assert found[0]["kind"] == "switch" and found[0]["value"] == "1", found[0]
assert abs(found[0]["touch_x"] * 455 - (950 - 572)) < 0.1 and abs(found[0]["touch_y"] * 971 - (914 - 81)) < 0.1, found[0]
# A place outside the element is not believed.
assert "touch_x" not in found[1], found[1]

# A tab bar, as the helper finds it by position: the open tab says so as a 1.
bar = [
    seen(2, "AXGroup", "", "Tab Bar", "", (599, 952, 402, 83)),
    seen(3, "AXRadioButton", "AXTabButton", "Today", "1", (624, 956, 95, 54)),
    seen(3, "AXRadioButton", "AXTabButton", "Commands", "0", (709, 956, 95, 54)),
    seen(2, "AXGroup", "", "", "", (599, 223, 402, 166)),
    seen(3, "AXHeading", "", "Commands", "", (615, 280, 181, 40)),
    seen(3, "AXTextField", "AXSearchField", "", "build, sim, doctor", (615, 330, 370, 44)),
]
window.read_window = reading([{"elements": chrome + bar + after, "cut": True}])
found = window.elements()
assert found["more"] is True
tabs = [(e["kind"], e["label"], e["value"], e.get("selected", False)) for e in found["elements"]]
assert tabs == [
    ("tab", "Today", "", True),
    ("tab", "Commands", "", False),
    ("heading", "Commands", "", False),
    ("search field", "", "build, sim, doctor", False),
], tabs

# A field says what it asks for apart from what it holds. Empty, it holds
# nothing; filled, it still goes by what it asks for. A button that cannot be
# used says so with a 0.
fields = [
    seen(2, "AXTextField", "", "", "Email", (687, 651, 260, 22), placeholder="Email"),
    seen(2, "AXTextField", "", "", "robin@example.com", (687, 711, 260, 22), placeholder="Email"),
    seen(2, "AXTextField", "", "Name", "Robin", (687, 771, 260, 22), placeholder="First name"),
    seen(2, "AXButton", "", "Add", "", (639, 831, 322, 50), enabled=False),
    seen(2, "AXButton", "", "Cancel", "", (639, 891, 322, 50), enabled=True),
]
window.read_window = reading([{"elements": chrome + fields + after, "cut": False}])
found = window.elements()["elements"]
told = [(e["kind"], e["label"], e["value"], e.get("disabled", False)) for e in found]
assert told == [
    ("text field", "Email", "", False),
    ("text field", "Email", "robin@example.com", False),
    ("text field", "Name", "Robin", False),
    ("button", "Add", "", True),
    ("button", "Cancel", "", False),
], told

# A window without a device is an error, not an empty screen.
window.read_window = lambda: {"elements": after, "cut": False}
try:
    window.elements()
    raise SystemExit("expected an error")
except RuntimeError as error:
    assert "no device" in str(error)
print("ok")
