// SwiftBridge screen helper.
//
// Runs on the macOS runner beside the iOS Simulator and drives the
// Simulator's own window the way a person at that Mac would: it moves the
// mouse and presses keys. Everything here is public macOS API (Quartz events
// and display configuration), so it does not depend on the insides of Xcode
// or the Simulator.
//
//   sim_screen check                 says whether macOS allows all of this
//   sim_screen display WIDTH HEIGHT  switches the Mac's display to that size
//   sim_screen window                prints "id x y width height" of the device
//                                    window, then the display's width and height
//   sim_screen serve                 takes input commands, one per line
//
// Input commands give positions in points on the Mac's screen:
//   down X Y | move X Y | up X Y     the mouse button, for taps and drags
//   key CODE [cmd+shift+alt+ctrl]    one key, by its macOS key code
//   text BASE64                      text to type, as UTF-8 in base64

import AppKit
import ApplicationServices
import CoreGraphics
import Foundation

func note(_ message: String) {
    FileHandle.standardError.write((message + "\n").data(using: .utf8)!)
}

func fail(_ message: String) -> Never {
    note("error: " + message)
    exit(1)
}

// MARK: - The Simulator's window

struct DeviceWindow {
    let id: Int
    let process: pid_t
    let frame: CGRect
}

/// The window that shows the device: the largest ordinary window the
/// Simulator has on screen.
func deviceWindow() -> DeviceWindow? {
    let options: CGWindowListOption = [.optionOnScreenOnly, .excludeDesktopElements]
    let all = CGWindowListCopyWindowInfo(options, kCGNullWindowID) as? [[String: Any]] ?? []
    var best: DeviceWindow?
    for window in all {
        guard (window[kCGWindowOwnerName as String] as? String) == "Simulator",
              (window[kCGWindowLayer as String] as? Int) == 0,
              let id = window[kCGWindowNumber as String] as? Int,
              let process = window[kCGWindowOwnerPID as String] as? Int,
              let raw = window[kCGWindowBounds as String],
              let frame = CGRect(dictionaryRepresentation: raw as! CFDictionary)
        else { continue }
        if let current = best, current.frame.width * current.frame.height >= frame.width * frame.height {
            continue
        }
        best = DeviceWindow(id: id, process: pid_t(process), frame: frame)
    }
    return best
}

/// Switches the display to another size for the rest of the login session.
/// The runner's display starts out too small to show a phone at full size.
func setDisplay(width: Int, height: Int) -> Bool {
    let display = CGMainDisplayID()
    guard let modes = CGDisplayCopyAllDisplayModes(display, nil) as? [CGDisplayMode],
          let mode = modes.first(where: { $0.width == width && $0.height == height })
    else { return false }
    var change: CGDisplayConfigRef?
    guard CGBeginDisplayConfiguration(&change) == .success else { return false }
    CGConfigureDisplayWithDisplayMode(change, display, mode, nil)
    return CGCompleteDisplayConfiguration(change, .forSession) == .success
}

// MARK: - Input

let source = CGEventSource(stateID: .hidSystemState)

/// The Simulator's process, looked up again when the last answer is stale.
var known: (process: pid_t, at: Date)?

/// Makes the Simulator the app in front, which it must be for the mouse and
/// keyboard to reach it.
func bringForward() {
    if known == nil || Date().timeIntervalSince(known!.at) > 2 {
        guard let window = deviceWindow() else { return }
        known = (window.process, Date())
    }
    guard let process = known?.process,
          NSWorkspace.shared.frontmostApplication?.processIdentifier != process
    else { return }
    NSRunningApplication(processIdentifier: process)?.activate(options: [.activateAllWindows])
    usleep(150_000)
}

func mouse(_ type: CGEventType, _ at: CGPoint) {
    guard let event = CGEvent(
        mouseEventSource: source, mouseType: type, mouseCursorPosition: at, mouseButton: .left
    ) else { return }
    if type == .leftMouseDown || type == .leftMouseUp {
        event.setIntegerValueField(.mouseEventClickState, value: 1)
    }
    event.post(tap: .cghidEventTap)
}

func key(_ code: CGKeyCode, _ flags: CGEventFlags) {
    for down in [true, false] {
        guard let event = CGEvent(keyboardEventSource: source, virtualKey: code, keyDown: down) else { continue }
        event.flags = flags
        event.post(tap: .cghidEventTap)
        usleep(8_000)
    }
}

/// The key that types each character on a US keyboard, which is the layout
/// the simulator's hardware keyboard uses. The Simulator passes on which key
/// was pressed, not which character it stood for, so text has to be typed
/// key by key.
let plainKeys: [Character: CGKeyCode] = [
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
    "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17,
    "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26,
    "-": 27, "8": 28, "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35,
    "l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44,
    "n": 45, "m": 46, ".": 47, " ": 49, "`": 50,
]
let shiftedKeys: [Character: CGKeyCode] = [
    "!": 18, "@": 19, "#": 20, "$": 21, "^": 22, "%": 23, "+": 24, "(": 25, "&": 26,
    "_": 27, "*": 28, ")": 29, "}": 30, "{": 33, "\"": 39, ":": 41, "|": 42, "<": 43,
    "?": 44, ">": 47, "~": 50,
]

/// Presses or releases the Shift key itself. Marking a key press as shifted
/// is not enough: the Simulator goes by which keys are held down.
func holdShift(_ down: Bool) {
    let shift: CGKeyCode = 56
    guard let event = CGEvent(keyboardEventSource: source, virtualKey: shift, keyDown: down) else { return }
    event.flags = down ? .maskShift : []
    event.post(tap: .cghidEventTap)
    usleep(8_000)
}

/// Types what it can and returns how many characters had no key.
func typeText(_ text: String) -> Int {
    var skipped = 0
    var shifted = false
    for character in text {
        var code = plainKeys[character]
        var needsShift = false
        if code == nil {
            needsShift = true
            code = shiftedKeys[character]
            if code == nil, character.isUppercase, let lower = character.lowercased().first {
                code = plainKeys[lower]
            }
        }
        guard let found = code else {
            skipped += 1
            continue
        }
        if needsShift != shifted {
            holdShift(needsShift)
            shifted = needsShift
        }
        key(found, shifted ? .maskShift : [])
    }
    if shifted { holdShift(false) }
    return skipped
}

func perform(_ line: String) -> Bool {
    let parts = line.split(separator: " ").map(String.init)
    guard let verb = parts.first else { return false }
    func number(_ index: Int) -> Double? {
        index < parts.count ? Double(parts[index]) : nil
    }
    switch verb {
    case "down", "move", "up":
        guard let x = number(1), let y = number(2) else { return false }
        let at = CGPoint(x: x, y: y)
        if verb == "down" {
            bringForward()
            mouse(.mouseMoved, at)
            usleep(20_000)
            mouse(.leftMouseDown, at)
        } else if verb == "move" {
            mouse(.leftMouseDragged, at)
        } else {
            mouse(.leftMouseUp, at)
        }
    case "key":
        guard let code = number(1), code >= 0, code < 128 else { return false }
        var flags = CGEventFlags()
        if parts.count > 2 {
            for name in parts[2].split(separator: "+") {
                switch name {
                case "cmd": flags.insert(.maskCommand)
                case "shift": flags.insert(.maskShift)
                case "alt": flags.insert(.maskAlternate)
                case "ctrl": flags.insert(.maskControl)
                default: return false
                }
            }
        }
        bringForward()
        key(CGKeyCode(code), flags)
    case "text":
        guard parts.count > 1, let data = Data(base64Encoded: parts[1]),
              let text = String(data: data, encoding: .utf8)
        else { return false }
        bringForward()
        let skipped = typeText(text)
        if skipped > 0 { note("\(skipped) character(s) have no key on a US keyboard") }
    default:
        return false
    }
    return true
}

// MARK: - Commands

let arguments = CommandLine.arguments
let command = arguments.count > 1 ? arguments[1] : ""
let numbers = arguments.dropFirst(2).compactMap { Double($0) }

switch command {
case "check":
    // Each of these is a permission macOS must have granted beforehand.
    let allowed = [
        ("screen capture", CGPreflightScreenCaptureAccess()),
        ("accessibility", AXIsProcessTrusted()),
        ("sending input", CGPreflightPostEventAccess()),
    ]
    for (name, granted) in allowed {
        print("\(name): \(granted ? "allowed" : "not allowed")")
    }
    exit(allowed.allSatisfy { $0.1 } ? 0 : 1)
case "display":
    guard numbers.count == 2 else { fail("usage: sim_screen display WIDTH HEIGHT") }
    if !setDisplay(width: Int(numbers[0]), height: Int(numbers[1])) {
        fail("the display has no \(Int(numbers[0]))x\(Int(numbers[1])) mode")
    }
case "window":
    guard let window = deviceWindow() else { fail("the Simulator has no window on screen") }
    let frame = window.frame
    let display = CGMainDisplayID()
    print(
        "\(window.id) \(Int(frame.minX)) \(Int(frame.minY)) \(Int(frame.width)) \(Int(frame.height))",
        "\(CGDisplayPixelsWide(display)) \(CGDisplayPixelsHigh(display))"
    )
case "serve":
    while let line = readLine() {
        print(perform(line) ? "ok" : "bad")
        fflush(stdout)
    }
default:
    fail("usage: sim_screen check | display | window | serve")
}
