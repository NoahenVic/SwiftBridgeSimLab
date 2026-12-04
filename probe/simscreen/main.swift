// simscreen: sees and touches the Simulator's window with public macOS APIs.
//
//   simscreen info                          permissions, display modes, windows
//   simscreen window                        "id x y width height" of the device window
//   simscreen capture ID WIDTH HEIGHT FPS   raw NV12 frames on standard output
//   simscreen count ID WIDTH HEIGHT FPS     the same, but only counts the frames
//   simscreen display WIDTH HEIGHT          switch the Mac's display to that size
//   simscreen place X Y [WIDTH HEIGHT]      move, and optionally resize, the device window
//   simscreen front                         bring the Simulator to the front
//   simscreen do "click 100 200" ...        one or more input commands
//   simscreen serve                         input commands, one per line, on standard input

import AppKit
import ApplicationServices
import CoreGraphics
import CoreMedia
import CoreVideo
import Foundation
import ScreenCaptureKit

func note(_ message: String) {
    FileHandle.standardError.write((message + "\n").data(using: .utf8)!)
}

func fail(_ message: String) -> Never {
    note("error: " + message)
    exit(1)
}

// MARK: - Windows

let owner = ProcessInfo.processInfo.environment["WINDOW_OWNER"] ?? "Simulator"

func simulatorWindows() -> [[String: Any]] {
    let options: CGWindowListOption = [.optionOnScreenOnly, .excludeDesktopElements]
    let all = CGWindowListCopyWindowInfo(options, kCGNullWindowID) as? [[String: Any]] ?? []
    var found: [[String: Any]] = []
    for window in all {
        guard (window[kCGWindowOwnerName as String] as? String) == owner else { continue }
        var bounds = CGRect.zero
        if let raw = window[kCGWindowBounds as String] {
            bounds = CGRect(dictionaryRepresentation: raw as! CFDictionary) ?? .zero
        }
        found.append([
            "id": window[kCGWindowNumber as String] as? Int ?? 0,
            "layer": window[kCGWindowLayer as String] as? Int ?? 0,
            "name": window[kCGWindowName as String] as? String ?? "",
            "x": Int(bounds.origin.x),
            "y": Int(bounds.origin.y),
            "width": Int(bounds.width),
            "height": Int(bounds.height),
        ])
    }
    return found
}

/// The window that shows the device: the largest ordinary Simulator window.
func deviceWindow() -> [String: Any]? {
    let ordinary = simulatorWindows().filter { ($0["layer"] as? Int) == 0 }
    return ordinary.max { a, b in
        (a["width"] as! Int) * (a["height"] as! Int) < (b["width"] as! Int) * (b["height"] as! Int)
    }
}

func info() {
    let display = CGMainDisplayID()
    var modes: [String] = []
    let options = [kCGDisplayShowDuplicateLowResolutionModes as String: true] as CFDictionary
    if let all = CGDisplayCopyAllDisplayModes(display, options) as? [CGDisplayMode] {
        for mode in all {
            modes.append("\(mode.width)x\(mode.height) points, \(mode.pixelWidth)x\(mode.pixelHeight) pixels, \(mode.refreshRate) Hz")
        }
    }
    let report: [String: Any] = [
        "screen_capture": CGPreflightScreenCaptureAccess(),
        "accessibility": AXIsProcessTrusted(),
        "post_events": CGPreflightPostEventAccess(),
        "display": ["width": CGDisplayPixelsWide(display), "height": CGDisplayPixelsHigh(display)],
        "modes": modes,
        "windows": simulatorWindows(),
    ]
    let data = try! JSONSerialization.data(withJSONObject: report, options: [.prettyPrinted, .sortedKeys])
    print(String(data: data, encoding: .utf8)!)
}

func simulatorProcess() -> pid_t? {
    let all = CGWindowListCopyWindowInfo([.optionOnScreenOnly], kCGNullWindowID) as? [[String: Any]] ?? []
    for window in all where (window[kCGWindowOwnerName as String] as? String) == owner {
        if let pid = window[kCGWindowOwnerPID as String] as? Int { return pid_t(pid) }
    }
    return nil
}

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

/// Moves the Simulator's main window, and resizes it when a size is given.
func place(x: Double, y: Double, size: CGSize?) -> Bool {
    guard let pid = simulatorProcess() else { return false }
    let app = AXUIElementCreateApplication(pid)
    var value: CFTypeRef?
    guard AXUIElementCopyAttributeValue(app, kAXWindowsAttribute as CFString, &value) == .success,
          let windows = value as? [AXUIElement], let window = windows.first
    else { return false }
    note("the Simulator has \(windows.count) accessibility window(s)")
    var moved = true
    var point = CGPoint(x: x, y: y)
    if let position = AXValueCreate(.cgPoint, &point) {
        moved = AXUIElementSetAttributeValue(window, kAXPositionAttribute as CFString, position) == .success
    }
    if var wanted = size, let value = AXValueCreate(.cgSize, &wanted) {
        let result = AXUIElementSetAttributeValue(window, kAXSizeAttribute as CFString, value)
        note("resize result: \(result.rawValue)")
    }
    return moved
}

// MARK: - Input

let source = CGEventSource(stateID: .hidSystemState)

func mouse(_ type: CGEventType, _ point: CGPoint) {
    guard let event = CGEvent(
        mouseEventSource: source, mouseType: type, mouseCursorPosition: point, mouseButton: .left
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
        usleep(20_000)
    }
}

func typeText(_ text: String) {
    for character in text {
        let units = Array(String(character).utf16)
        for down in [true, false] {
            guard let event = CGEvent(keyboardEventSource: source, virtualKey: 0, keyDown: down) else { continue }
            units.withUnsafeBufferPointer { buffer in
                event.keyboardSetUnicodeString(stringLength: buffer.count, unicodeString: buffer.baseAddress)
            }
            event.post(tap: .cghidEventTap)
            usleep(6_000)
        }
    }
}

func perform(_ line: String) -> Bool {
    let parts = line.split(separator: " ").map(String.init)
    guard let verb = parts.first else { return false }
    func number(_ index: Int) -> Double? {
        index < parts.count ? Double(parts[index]) : nil
    }
    switch verb {
    case "down", "move", "up", "click":
        guard let x = number(1), let y = number(2) else { return false }
        let point = CGPoint(x: x, y: y)
        if verb == "down" {
            mouse(.mouseMoved, point)
            mouse(.leftMouseDown, point)
        } else if verb == "move" {
            mouse(.leftMouseDragged, point)
        } else if verb == "up" {
            mouse(.leftMouseUp, point)
        } else {
            mouse(.mouseMoved, point)
            usleep(40_000)
            mouse(.leftMouseDown, point)
            usleep(70_000)
            mouse(.leftMouseUp, point)
        }
    case "key":
        guard let code = number(1) else { return false }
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
        key(CGKeyCode(code), flags)
    case "text":
        guard parts.count > 1, let data = Data(base64Encoded: parts[1]),
              let text = String(data: data, encoding: .utf8) else { return false }
        typeText(text)
    default:
        return false
    }
    return true
}

// MARK: - Capture

func writeAll(_ pointer: UnsafeRawPointer, _ count: Int) -> Bool {
    var sent = 0
    while sent < count {
        let written = write(1, pointer + sent, count - sent)
        if written <= 0 { return false }
        sent += written
    }
    return true
}

final class Sink: NSObject, SCStreamOutput, SCStreamDelegate {
    let width: Int
    let height: Int
    let discard: Bool
    let packed: UnsafeMutableRawPointer
    var frames = 0
    var empty = 0
    var wrongSize = 0

    init(width: Int, height: Int, discard: Bool) {
        self.width = width
        self.height = height
        self.discard = discard
        packed = UnsafeMutableRawPointer.allocate(byteCount: width * height * 3 / 2, alignment: 16)
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer buffer: CMSampleBuffer, of kind: SCStreamOutputType) {
        guard kind == .screen, let image = CMSampleBufferGetImageBuffer(buffer) else {
            empty += 1
            return
        }
        CVPixelBufferLockBaseAddress(image, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(image, .readOnly) }
        guard CVPixelBufferGetPlaneCount(image) == 2,
              CVPixelBufferGetWidthOfPlane(image, 0) == width,
              CVPixelBufferGetHeightOfPlane(image, 0) == height
        else {
            if wrongSize == 0 {
                note("unexpected picture: \(CVPixelBufferGetWidth(image))x\(CVPixelBufferGetHeight(image)), planes \(CVPixelBufferGetPlaneCount(image))")
            }
            wrongSize += 1
            return
        }
        if discard {
            frames += 1
            return
        }
        var at = 0
        for plane in 0..<2 {
            guard let base = CVPixelBufferGetBaseAddressOfPlane(image, plane) else { return }
            let stride = CVPixelBufferGetBytesPerRowOfPlane(image, plane)
            let rows = CVPixelBufferGetHeightOfPlane(image, plane)
            for row in 0..<rows {
                memcpy(packed + at, base + row * stride, width)
                at += width
            }
        }
        if !writeAll(packed, at) { exit(0) }
        frames += 1
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        note("capture stopped: \(error.localizedDescription)")
        exit(2)
    }
}

var keep: [Any] = []

func capture(window wanted: Int, width: Int, height: Int, rate: Int, discard: Bool) {
    // A command-line program has no connection to the window server until
    // it asks for one, and screen capture needs it.
    _ = NSApplication.shared
    _ = CGMainDisplayID()
    SCShareableContent.getExcludingDesktopWindows(false, onScreenWindowsOnly: false) { content, error in
      DispatchQueue.main.async {
        guard let content = content else {
            fail("screen capture is not available: \(error?.localizedDescription ?? "unknown")")
        }
        guard let window = content.windows.first(where: { Int($0.windowID) == wanted }) else {
            fail("window \(wanted) was not found among \(content.windows.count) windows")
        }
        note("capturing window \(wanted), frame \(window.frame), as \(width)x\(height) at up to \(rate) a second")

        let configuration = SCStreamConfiguration()
        configuration.width = width
        configuration.height = height
        configuration.minimumFrameInterval = CMTime(value: 1, timescale: CMTimeScale(rate))
        configuration.pixelFormat = kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange
        configuration.showsCursor = false
        configuration.scalesToFit = true
        configuration.backgroundColor = CGColor(red: 0.02, green: 0.03, blue: 0.05, alpha: 1)
        configuration.queueDepth = 5

        let sink = Sink(width: width, height: height, discard: discard)
        let stream = SCStream(
            filter: SCContentFilter(desktopIndependentWindow: window),
            configuration: configuration,
            delegate: sink
        )
        do {
            try stream.addStreamOutput(sink, type: .screen, sampleHandlerQueue: DispatchQueue(label: "frames"))
        } catch {
            fail("could not attach to the stream: \(error.localizedDescription)")
        }
        stream.startCapture { error in
            if let error = error {
                fail("capture did not start: \(error.localizedDescription)")
            }
            note("capture started")
        }

        let ticker = DispatchSource.makeTimerSource(queue: DispatchQueue(label: "ticker"))
        ticker.schedule(deadline: .now() + 1, repeating: 1)
        var last = 0
        ticker.setEventHandler {
            let now = sink.frames
            note("frames this second: \(now - last) (empty \(sink.empty), wrong size \(sink.wrongSize))")
            last = now
        }
        ticker.resume()
        keep = [stream, sink, ticker]
      }
    }
}

// MARK: - Commands

let arguments = CommandLine.arguments
let command = arguments.count > 1 ? arguments[1] : ""

switch command {
case "info":
    info()
case "window":
    guard let window = deviceWindow() else { fail("the Simulator has no window on screen") }
    print("\(window["id"]!) \(window["x"]!) \(window["y"]!) \(window["width"]!) \(window["height"]!)")
case "do":
    for line in arguments.dropFirst(2) {
        if !perform(line) { fail("could not do: \(line)") }
        usleep(50_000)
    }
case "serve":
    while let line = readLine() {
        print(perform(line) ? "ok" : "bad")
        fflush(stdout)
    }
case "capture", "count":
    guard arguments.count == 6,
          let id = Int(arguments[2]), let width = Int(arguments[3]),
          let height = Int(arguments[4]), let rate = Int(arguments[5]),
          width > 0, height > 0, width % 2 == 0, height % 2 == 0, rate > 0
    else { fail("usage: simscreen capture ID WIDTH HEIGHT FPS (even sizes)") }
    capture(window: id, width: width, height: height, rate: rate, discard: command == "count")
    RunLoop.main.run()
case "display":
    guard arguments.count == 4, let width = Int(arguments[2]), let height = Int(arguments[3]) else {
        fail("usage: simscreen display WIDTH HEIGHT")
    }
    if !setDisplay(width: width, height: height) { fail("the display has no \(width)x\(height) mode") }
    print("display is now \(CGDisplayPixelsWide(CGMainDisplayID()))x\(CGDisplayPixelsHigh(CGMainDisplayID()))")
case "place":
    let numbers = arguments.dropFirst(2).compactMap(Double.init)
    guard numbers.count == 2 || numbers.count == 4 else { fail("usage: simscreen place X Y [WIDTH HEIGHT]") }
    let size = numbers.count == 4 ? CGSize(width: numbers[2], height: numbers[3]) : nil
    if !place(x: numbers[0], y: numbers[1], size: size) { fail("could not move the Simulator's window") }
case "front":
    guard let pid = simulatorProcess(), let app = NSRunningApplication(processIdentifier: pid) else {
        fail("the Simulator is not running")
    }
    app.activate(options: [.activateAllWindows])
default:
    fail("usage: simscreen info | window | capture | count | display | place | front | do | serve")
}
