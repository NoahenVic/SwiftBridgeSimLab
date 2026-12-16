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
//   sim_screen stream ID RATE EDGE   sends H.264 frames of that window
//   sim_screen serve                 takes input commands, one per line
//   sim_screen elements              prints what is in the device window, as
//                                    macOS accessibility describes it, in JSON
//
// Input commands give positions in points on the Mac's screen:
//   down X Y | move X Y | up X Y     the mouse button, for taps and drags
//   key CODE [cmd+shift+alt+ctrl]    one key, by its macOS key code
//   text BASE64                      text to type, as UTF-8 in base64

import AppKit
import ApplicationServices
import CoreGraphics
import Foundation
import ImageIO
import ScreenCaptureKit
import VideoToolbox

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

// Device Hub has its own management window and can show several devices.
// Prefer the requested phone over a bigger window belonging to another one.
let deviceHub = ProcessInfo.processInfo.environment["SCREEN_HOST"] == "hub"
let deviceName = ProcessInfo.processInfo.environment["SIM_NAME"] ?? ""

func belongsToHost(_ pid: pid_t, _ owner: String) -> Bool {
    if !deviceHub { return owner == "Simulator" }
    if let bundle = NSRunningApplication(processIdentifier: pid)?.bundleIdentifier {
        return bundle == "com.apple.dt.Devices"
    }
    return ["Device Hub", "DeviceHub", "Devices"].contains(owner)
}

func deviceWindow() -> DeviceWindow? {
    let options: CGWindowListOption = [.optionOnScreenOnly, .excludeDesktopElements]
    let all = CGWindowListCopyWindowInfo(options, kCGNullWindowID) as? [[String: Any]] ?? []
    var possible: [DeviceWindow] = []
    for window in all {
        guard (window[kCGWindowLayer as String] as? Int) == 0,
              let id = window[kCGWindowNumber as String] as? Int,
              let process = window[kCGWindowOwnerPID as String] as? Int,
              belongsToHost(pid_t(process), window[kCGWindowOwnerName as String] as? String ?? ""),
              let raw = window[kCGWindowBounds as String],
              let frame = CGRect(dictionaryRepresentation: raw as! CFDictionary),
              frame.width >= 150, frame.height >= 150
        else { continue }
        let candidate = DeviceWindow(id: id, process: pid_t(process), frame: frame)
        if deviceHub {
            let title = window[kCGWindowName as String] as? String ?? ""
            if !deviceName.isEmpty && (title == deviceName || title.contains(deviceName + " – ")
                || title.contains(deviceName + " — ") || title.contains(deviceName + " (")) {
                return candidate
            }
            if ["Manage Devices", "Devices and Simulators", "Settings"].contains(title) { continue }
            if !deviceName.isEmpty && (title.contains("iPhone") || title.contains("iPad"))
                && !title.contains(deviceName) { continue }
        }
        possible.append(candidate)
    }
    // The URL opens a single compact window on a fresh runner. Do not send
    // input to a guessed window when there is more than one candidate.
    if deviceHub { return possible.count == 1 ? possible.first : nil }
    return possible.max { $0.frame.width * $0.frame.height < $1.frame.width * $1.frame.height }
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

// MARK: - Window video

// VideoToolbox writes length-prefixed NAL units. The viewer expects Annex B,
// with the parameter sets repeated on each independently decodable frame.
func annexB(_ sample: CMSampleBuffer) -> Data {
    guard let block = sample.dataBuffer, let format = sample.formatDescription else {
        fail("missing H.264 data")
    }
    let start: [UInt8] = [0, 0, 0, 1]
    var data = Data()
    let attachments = CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: false)
        as? [[CFString: Any]]
    if attachments?.first?[kCMSampleAttachmentKey_NotSync] as? Bool != true {
        var count = 0
        var length: Int32 = 0
        guard CMVideoFormatDescriptionGetH264ParameterSetAtIndex(
            format, parameterSetIndex: 0, parameterSetPointerOut: nil, parameterSetSizeOut: nil,
            parameterSetCountOut: &count, nalUnitHeaderLengthOut: &length
        ) == noErr, length == 4 else { fail("unexpected H.264 format") }
        for index in 0..<count {
            var bytes: UnsafePointer<UInt8>?
            var size = 0
            guard CMVideoFormatDescriptionGetH264ParameterSetAtIndex(
                format, parameterSetIndex: index, parameterSetPointerOut: &bytes,
                parameterSetSizeOut: &size, parameterSetCountOut: nil, nalUnitHeaderLengthOut: nil
            ) == noErr, let bytes else { fail("missing H.264 parameter set") }
            data.append(contentsOf: start)
            data.append(bytes, count: size)
        }
    }
    let offset = data.count
    let size = CMBlockBufferGetDataLength(block)
    data.count += size
    data.withUnsafeMutableBytes { (bytes: UnsafeMutableRawBufferPointer) in
        guard let base = bytes.baseAddress,
              CMBlockBufferCopyDataBytes(block, atOffset: 0, dataLength: size,
                                         destination: base.advanced(by: offset)) == noErr
        else { fail("could not read H.264 frame") }
        var at = offset
        while at < bytes.count {
            guard at + 4 <= bytes.count else { fail("short H.264 header") }
            let length = Int(UInt32(bigEndian: bytes.loadUnaligned(fromByteOffset: at, as: UInt32.self)))
            guard length > 0, at + 4 + length <= bytes.count else { fail("short H.264 unit") }
            bytes[at] = 0
            bytes[at + 1] = 0
            bytes[at + 2] = 0
            bytes[at + 3] = 1
            at += 4 + length
        }
    }
    return data
}

@available(macOS 14.0, *)
final class WindowVideo: NSObject, SCStreamOutput, SCStreamDelegate {
    let queue = DispatchQueue(label: "SwiftBridge.video")
    let rate: Int
    let edge: Int
    // Capture callbacks, geometry changes and compressed output all use queue.
    private var frame = CGRect.zero
    private var width = 0
    private var height = 0
    private var encoder: VTCompressionSession?
    private var pending = 0
    private var latest: CMSampleBuffer?

    init(rate: Int, edge: Int) {
        self.rate = rate
        self.edge = edge
    }

    func configuration(_ rect: CGRect) -> SCStreamConfiguration {
        let config = SCStreamConfiguration()
        let scale = min(1, CGFloat(edge) / max(rect.width, rect.height))
        config.width = Int(rect.width * scale) / 2 * 2
        config.height = Int(rect.height * scale) / 2 * 2
        config.minimumFrameInterval = CMTime(value: 1, timescale: Int32(rate))
        config.pixelFormat = kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange
        config.queueDepth = 3
        config.showsCursor = false
        config.ignoreShadowsSingleWindow = true
        config.scalesToFit = true
        return config
    }

    func configure(_ rect: CGRect, _ config: SCStreamConfiguration) {
        frame = rect
        width = config.width
        height = config.height
        latest = nil
        pending = 0
        if let encoder { VTCompressionSessionInvalidate(encoder) }
        var session: VTCompressionSession?
        let status = VTCompressionSessionCreate(
            allocator: nil, width: Int32(config.width), height: Int32(config.height),
            codecType: kCMVideoCodecType_H264,
            encoderSpecification: [kVTVideoEncoderSpecification_EnableHardwareAcceleratedVideoEncoder: true] as CFDictionary,
            imageBufferAttributes: nil, compressedDataAllocator: nil, outputCallback: nil,
            refcon: nil, compressionSessionOut: &session)
        guard status == noErr, let session else { fail("H.264 encoder unavailable (\(status))") }
        let properties: [CFString: Any] = [
            kVTCompressionPropertyKey_RealTime: true,
            kVTCompressionPropertyKey_AllowFrameReordering: false,
            kVTCompressionPropertyKey_MaxKeyFrameInterval: rate,
            kVTCompressionPropertyKey_MaxKeyFrameIntervalDuration: 1,
            kVTCompressionPropertyKey_ExpectedFrameRate: rate,
            kVTCompressionPropertyKey_AverageBitRate: min(4_000_000, config.width * config.height * 5)
        ]
        guard VTSessionSetProperties(session, propertyDictionary: properties as CFDictionary) == noErr
        else { fail("could not configure live H.264") }
        // Leave CPU time for input and the simulator. The software encoder
        // on some virtual Macs doesn't offer this optional speed setting.
        _ = VTSessionSetProperty(session, key: kVTCompressionPropertyKey_PrioritizeEncodingSpeedOverQuality,
                                 value: kCFBooleanTrue)
        encoder = session
        // The agent times initial capture, including starting ScreenCaptureKit.
        // Only watch subsequent resizes here. A still screen has no heartbeat.
        guard sent > 0 else { return }
        let before = sent
        queue.asyncAfter(deadline: .now() + 10) { [weak self] in
            if let self, self.encoder === session, self.sent == before {
                fail("no frame from the new window encoder")
            }
        }
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        fail("window capture stopped: \(error.localizedDescription)")
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer,
                of type: SCStreamOutputType) {
        guard type == .screen, sample.isValid, let image = sample.imageBuffer,
              let info = (CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: false)
                  as? [[SCStreamFrameInfo: Any]])?.first,
              info[.status] as? Int == SCFrameStatus.complete.rawValue
        else { return }
        // A final old frame can arrive while the stream changes dimensions.
        guard CVPixelBufferGetWidth(image) == width, CVPixelBufferGetHeight(image) == height
        else { return }
        latest = sample
        encodeLatest()
    }

    private var sent = 0

    func writeFrame(_ data: Data) {
        let header = "\(Int(frame.minX)) \(Int(frame.minY)) \(Int(frame.width)) \(Int(frame.height)) \(data.count)\n"
        FileHandle.standardOutput.write(Data(header.utf8))
        if !data.isEmpty {
            FileHandle.standardOutput.write(data)
            sent += 1
        }
    }

    func encodeLatest() {
        guard pending < 2, let sample = latest, let image = sample.imageBuffer,
              let session = encoder else { return }
        latest = nil
        pending += 1
        let result = VTCompressionSessionEncodeFrame(
            session, imageBuffer: image, presentationTimeStamp: sample.presentationTimeStamp,
            duration: .invalid, frameProperties: nil, infoFlagsOut: nil
        ) { [weak self] status, flags, encoded in
            guard let self else { return }
            self.queue.async {
                guard self.encoder === session else { return }
                self.pending -= 1
                guard status == noErr else { fail("H.264 encoding failed (\(status))") }
                if let encoded { self.writeFrame(annexB(encoded)) }
                self.encodeLatest()
            }
        }
        if result != noErr { fail("could not encode the window (\(result))") }
    }

    func record(_ id: Int) async throws {
        let content = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: true)
        guard let window = content.windows.first(where: { $0.windowID == CGWindowID(id) }),
              let selected = deviceWindow(), selected.id == id else { fail("device window changed") }
        var rect = selected.frame
        let config = configuration(rect)
        queue.sync { configure(rect, config) }
        let stream = SCStream(filter: SCContentFilter(desktopIndependentWindow: window),
                              configuration: config, delegate: self)
        try stream.addStreamOutput(self, type: .screen, sampleHandlerQueue: queue)
        try await stream.startCapture()
        // Leave capture running when Device Hub rotates or unfolds. Wait for
        // two equal sizes so an animated resize doesn't create many encoders.
        var previous = rect
        while getppid() != 1 {
            try await Task.sleep(nanoseconds: 150_000_000)
            let info = CGWindowListCopyWindowInfo(.optionIncludingWindow, window.windowID) as? [[String: Any]]
            guard let raw = info?.first?[kCGWindowBounds as String],
                  let next = CGRect(dictionaryRepresentation: raw as! CFDictionary),
                  next.width >= 64, next.height >= 64 else { fail("device window disappeared") }
            defer { previous = next }
            guard next != rect, next.size == previous.size else { continue }
            if next.size != rect.size {
                let updated = configuration(next)
                queue.sync { configure(next, updated) }
                try await stream.updateConfiguration(updated)
            } else {
                // Moving a window need not change its pixels.
                queue.sync {
                    frame = next
                    writeFrame(Data())
                }
            }
            rect = next
        }
    }
}

// MARK: - Input

let source = CGEventSource(stateID: .hidSystemState)

/// The Simulator's process, looked up again when the last answer is stale.
var known: (process: pid_t, at: Date)?

/// Makes the Simulator the app in front, which it must be for the mouse and
/// keyboard to reach it.
func bringForward() {
    let front = NSWorkspace.shared.frontmostApplication
    // On a busy Mac, enumerating every window can take seconds. Device
    // Hub normally stays in front for the whole session.
    if deviceHub, front?.bundleIdentifier == "com.apple.dt.Devices" { return }
    if known == nil || Date().timeIntervalSince(known!.at) > 2 {
        guard let window = deviceWindow() else { return }
        known = (window.process, Date())
    }
    guard let process = known?.process, front?.processIdentifier != process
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

/// Presses or releases one key, with the keys that are held at that moment.
func hold(_ code: CGKeyCode, _ down: Bool, _ flags: CGEventFlags) {
    guard let event = CGEvent(keyboardEventSource: source, virtualKey: code, keyDown: down) else { return }
    event.flags = flags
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
    case "chord":
        // A key pressed while others are held, as a person presses Cmd+A on
        // the device's keyboard. The Simulator goes by which keys are held
        // down, so the held ones are pressed as keys themselves. (`key` with
        // a modifier only marks the press, which is what a shortcut of the
        // Simulator itself needs.)
        guard let code = number(1), code >= 0, code < 128, parts.count > 2 else { return false }
        var held: [(CGKeyCode, CGEventFlags)] = []
        for name in parts[2].split(separator: "+") {
            switch name {
            case "cmd": held.append((55, .maskCommand))
            case "shift": held.append((56, .maskShift))
            case "alt": held.append((58, .maskAlternate))
            case "ctrl": held.append((59, .maskControl))
            default: return false
            }
        }
        bringForward()
        var flags = CGEventFlags()
        for (modifier, flag) in held {
            flags.insert(flag)
            hold(modifier, true, flags)
        }
        key(CGKeyCode(code), flags)
        for (modifier, flag) in held.reversed() {
            flags.remove(flag)
            hold(modifier, false, flags)
        }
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

// MARK: - What is on the screen

/// What macOS calls the part of the Simulator's window that is the device's
/// screen. Everything the app shows lies inside it.
let deviceScreen = "iOSContentGroup"

/// One attribute of an accessibility element, or nothing when it has none.
func axValue(_ element: AXUIElement, _ name: String) -> AnyObject? {
    var value: CFTypeRef?
    guard AXUIElementCopyAttributeValue(element, name as CFString, &value) == .success else { return nil }
    return value
}

/// Several attributes in one question, which is far quicker than asking for
/// each: every question goes to the Simulator and from there to the device.
func axValues(_ element: AXUIElement, _ names: [String]) -> [AnyObject?] {
    var values: CFArray?
    let asked = AXUIElementCopyMultipleAttributeValues(
        element, names as CFArray, AXCopyMultipleAttributeOptions(rawValue: 0), &values
    )
    if asked == .success, let all = values as? [AnyObject], all.count == names.count {
        return all.map { $0 as AnyObject? }
    }
    return names.map { axValue(element, $0) }
}

func axText(_ value: AnyObject?) -> String {
    var text = ""
    if let string = value as? String {
        text = string
    } else if let attributed = value as? NSAttributedString {
        text = attributed.string
    } else if let number = value as? NSNumber {
        text = number.stringValue
    }
    return String(text.prefix(400))
}

/// A yes or no. The Mac's own elements give a truth value, the device's
/// give the number 1 or 0, and both are taken.
func axFlag(_ value: AnyObject?) -> Bool? {
    guard let value = value else { return nil }
    if CFGetTypeID(value) == CFBooleanGetTypeID() || CFGetTypeID(value) == CFNumberGetTypeID() {
        return (value as? NSNumber)?.boolValue
    }
    return nil
}

func axPoint(_ value: AnyObject?) -> CGPoint? {
    guard let value = value, CFGetTypeID(value) == AXValueGetTypeID() else { return nil }
    var point = CGPoint.zero
    guard AXValueGetValue(value as! AXValue, .cgPoint, &point), point.x.isFinite, point.y.isFinite
    else { return nil }
    return point
}

func axFrame(_ position: AnyObject?, _ size: AnyObject?) -> CGRect? {
    guard let position = position, let size = size,
          CFGetTypeID(position) == AXValueGetTypeID(), CFGetTypeID(size) == AXValueGetTypeID()
    else { return nil }
    var origin = CGPoint.zero
    var extent = CGSize.zero
    guard AXValueGetValue(position as! AXValue, .cgPoint, &origin),
          AXValueGetValue(size as! AXValue, .cgSize, &extent),
          origin.x.isFinite, origin.y.isFinite, extent.width.isFinite, extent.height.isFinite
    else { return nil }
    return CGRect(origin: origin, size: extent)
}

func accessibleWindow() -> (AXUIElement, AXUIElement)? {
    guard let window = deviceWindow() else { return nil }
    let app = AXUIElementCreateApplication(window.process)
    AXUIElementSetMessagingTimeout(app, 3)

    // The device's window is the one that lies where the picture is taken.
    var top: AXUIElement?
    var nearest = CGFloat.greatestFiniteMagnitude
    let windows: [AXUIElement] = (axValue(app, "AXWindows") as? [AXUIElement]) ?? []
    for candidate in windows {
        let placed = axValues(candidate, ["AXPosition", "AXSize"])
        guard let frame = axFrame(placed[0], placed[1]) else { continue }
        let off = abs(frame.minX - window.frame.minX) + abs(frame.minY - window.frame.minY)
            + abs(frame.width - window.frame.width) + abs(frame.height - window.frame.height)
        if off < nearest {
            nearest = off
            top = candidate
        }
    }
    guard let root = top else { return nil }
    return (app, root)
}

// Only touch a host control beside the other pose buttons. Never search
// inside the app, where an unrelated button can also be called "Open".
func selectPose(_ label: String) {
    guard deviceHub, deviceName == "iPhone Duo", AXIsProcessTrusted(),
          ["Closed", "Open"].contains(label) else { fail("Duo requires Device Hub and Accessibility") }
    let deadline = Date().addingTimeInterval(12)
    func find(_ node: AXUIElement, depth: Int) -> AXUIElement? {
        guard depth < 12, Date() < deadline,
              axText(axValue(node, "AXSubrole")) != deviceScreen,
              let children = axValue(node, "AXChildren") as? [AXUIElement] else { return nil }
        var buttons: [String: AXUIElement] = [:]
        for child in children where axText(axValue(child, "AXRole")) == "AXButton" {
            buttons[axText(axValue(child, "AXDescription"))] = child
        }
        if buttons["Closed"] != nil, buttons["Open"] != nil { return buttons[label] }
        for child in children {
            if let button = find(child, depth: depth + 1) { return button }
        }
        return nil
    }
    repeat {
        if let (_, root) = accessibleWindow(), let button = find(root, depth: 0) {
            // An already-selected pose can be disabled. The caller still
            // checks the actual panel before accepting a screenshot.
            if axFlag(axValue(button, "AXEnabled")) == false { return }
            guard AXUIElementPerformAction(button, kAXPressAction as CFString) == .success
            else { fail("Device Hub did not accept the Duo pose") }
            return
        }
        usleep(250_000)
    } while Date() < deadline
    fail("could not find the Duo pose controls in Device Hub")
}

func isLit(_ path: String) -> Bool {
    let url = URL(fileURLWithPath: path) as CFURL
    let options: [CFString: Any] = [
        kCGImageSourceCreateThumbnailFromImageAlways: true,
        kCGImageSourceThumbnailMaxPixelSize: 96
    ]
    guard let source = CGImageSourceCreateWithURL(url, nil),
          let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary),
          let bitmap = CGContext(data: nil, width: 64, height: 64, bitsPerComponent: 8,
                                 bytesPerRow: 64, space: CGColorSpaceCreateDeviceGray(),
                                 bitmapInfo: CGImageAlphaInfo.none.rawValue)
    else { return false }
    bitmap.draw(image, in: CGRect(x: 0, y: 0, width: 64, height: 64))
    guard let data = bitmap.data else { return false }
    return withExtendedLifetime(bitmap) {
        UnsafeRawBufferPointer(start: data, count: 64 * 64).contains { $0 > 4 }
    }
}

/// Everything macOS accessibility says is in the device window: the window's
/// own buttons and, among them, what the app on the device shows. The
/// Simulator passes the device's accessibility on to the Mac, so nothing has
/// to be installed on the device for this.
///
/// Elements come in the order they are met, each with how deep it lies, and
/// with positions in points on the Mac's screen, as the mouse uses them.
func screenElements() -> [String: Any]? {
    guard let (app, root) = accessibleWindow() else { return nil }

    let names = [
        "AXRole", "AXSubrole", "AXRoleDescription", "AXTitle", "AXDescription", "AXValue",
        "AXHelp", "AXIdentifier", "AXPosition", "AXSize", "AXEnabled", "AXFocused",
        "AXSelected", "AXChildren", "AXActivationPoint", "AXPlaceholderValue",
    ]
    // A screen has a few dozen elements. The limits are for one that never
    // ends, such as a list that makes its rows as they are asked for.
    let deadline = Date().addingTimeInterval(10)
    var found: [[String: Any]] = []
    var cut = false
    // What is listed so far, by what it is and where, so that an element
    // that is met a second time is listed once.
    var listed = Set<String>()
    // The device's screen, once it has been met.
    var screen = CGRect.null

    func mark(_ values: [AnyObject?], _ frame: CGRect?) -> String {
        var place = "-"
        if let frame = frame {
            place = String(Int(frame.minX)) + "," + String(Int(frame.minY)) + ","
                + String(Int(frame.width)) + "," + String(Int(frame.height))
        }
        return [axText(values[0]), axText(values[1]), axText(values[3]), axText(values[4]),
                axText(values[5]), place].joined(separator: "|")
    }

    /// What lies in `area` and is not listed yet, found by asking at one
    /// place after another what is there. A place inside something that was
    /// already found is skipped.
    func search(_ area: CGRect) -> [AXUIElement] {
        let asking = [
            "AXRole", "AXSubrole", "AXRoleDescription", "AXTitle", "AXDescription", "AXValue",
            "AXPosition", "AXSize",
        ]
        let across: CGFloat = 22
        let down: CGFloat = 16
        var met: [AXUIElement] = []
        var seen = Set<String>()
        var covered: [CGRect] = []
        var asked = 0
        var y = area.minY + down / 2
        while y < area.maxY {
            var x = area.minX + across / 2
            while x < area.maxX {
                let place = CGPoint(x: x, y: y)
                x += across
                if covered.contains(where: { $0.contains(place) }) { continue }
                if asked >= 240 || Date() > deadline {
                    cut = true
                    return met
                }
                asked += 1
                var hit: AXUIElement?
                guard AXUIElementCopyElementAtPosition(app, Float(place.x), Float(place.y), &hit) == .success,
                      let first = hit
                else { continue }
                let values = axValues(first, asking)
                let frame = axFrame(values[6], values[7])
                let known = mark(values, frame)
                // Smaller than the area, it need not be asked about again.
                // The group itself, or one around it, lies at every place.
                var within = false
                if let frame = frame, frame.width * frame.height < area.width * area.height {
                    within = true
                    covered.append(frame)
                }
                if !within || listed.contains(known) || seen.contains(known) { continue }
                seen.insert(known)
                met.append(first)

                // The group it lies in does name its children when it is
                // reached from one of them, so the others come with it.
                guard let parent = axValue(first, "AXParent"), CFGetTypeID(parent) == AXUIElementGetTypeID()
                else { continue }
                let around = axValues(parent as! AXUIElement, ["AXSubrole", "AXChildren"])
                if axText(around[0]) == deviceScreen { continue }
                let family: [AXUIElement] = (around[1] as? [AXUIElement]) ?? []
                for member in family {
                    let values = axValues(member, asking)
                    let frame = axFrame(values[6], values[7])
                    let known = mark(values, frame)
                    if listed.contains(known) || seen.contains(known) { continue }
                    seen.insert(known)
                    if let frame = frame { covered.append(frame) }
                    met.append(member)
                }
            }
            y += down
        }
        return met
    }

    /// Lists an element and what lies in it.
    func walk(_ element: AXUIElement, _ depth: Int, _ onDevice: Bool) {
        if found.count >= 800 || depth > 60 || Date() > deadline {
            cut = true
            return
        }
        let values = axValues(element, names)
        let frame = axFrame(values[8], values[9])
        let known = mark(values, frame)
        if listed.contains(known) { return }
        listed.insert(known)

        let role = axText(values[0])
        let isScreen = axText(values[1]) == deviceScreen
        if isScreen, let frame = frame { screen = frame }
        var entry: [String: Any] = [
            "depth": depth,
            "role": role,
            "subrole": axText(values[1]),
            "kind": axText(values[2]),
            "title": axText(values[3]),
            "label": axText(values[4]),
            "value": axText(values[5]),
            "help": axText(values[6]),
            "id": axText(values[7]),
        ]
        if let frame = frame {
            entry["x"] = Double(frame.minX)
            entry["y"] = Double(frame.minY)
            entry["width"] = Double(frame.width)
            entry["height"] = Double(frame.height)
        }
        // What an empty field shows in place of text. The device gives it
        // as the field's value too, so it is told apart here.
        let placeholder = axText(values[15])
        if !placeholder.isEmpty { entry["placeholder"] = placeholder }
        if let enabled = axFlag(values[10]) { entry["enabled"] = enabled }
        if let focused = axFlag(values[11]) { entry["focused"] = focused }
        if let selected = axFlag(values[12]) { entry["selected"] = selected }
        // Where the element says a touch should land to use it. For a
        // switch with its name beside it, that is the switch, not the middle.
        if let touch = axPoint(values[14]) {
            entry["touch_x"] = Double(touch.x)
            entry["touch_y"] = Double(touch.y)
        }
        found.append(entry)

        var children: [AXUIElement] = (values[13] as? [AXUIElement]) ?? []
        // On the device, a group inside a group names no children when it
        // is asked for them: a tab bar comes without its tabs, a navigation
        // bar without its title and buttons. They are there, and are found
        // by asking what lies at each place in the group.
        if onDevice, role == "AXGroup", children.isEmpty, let frame = frame {
            let area = frame.intersection(screen)
            if !area.isNull, area.width >= 20, area.height >= 20 {
                children = search(area)
            }
        }
        for child in children {
            walk(child, depth + 1, onDevice || isScreen)
        }
    }

    walk(root, 0, false)
    return ["elements": found, "cut": cut]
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
case "stream":
    guard #available(macOS 14.0, *), numbers.count == 3 else { fail("window capture unavailable") }
    Task {
        do {
            try await WindowVideo(rate: Int(numbers[1]), edge: Int(numbers[2])).record(Int(numbers[0]))
            exit(0)
        } catch { fail(error.localizedDescription) }
    }
    dispatchMain()
case "serve":
    if deviceHub { bringForward() }
    while let line = readLine() {
        print(perform(line) ? "ok" : "bad")
        fflush(stdout)
    }
case "pose":
    guard arguments.count == 3 else { fail("usage: sim_screen pose Closed|Open") }
    selectPose(arguments[2])
case "lit":
    guard arguments.count == 3, isLit(arguments[2]) else { fail("display is black or unreadable") }
case "elements":
    guard let seen = screenElements() else { fail("the Simulator has no window on screen") }
    guard JSONSerialization.isValidJSONObject(seen),
          let data = try? JSONSerialization.data(withJSONObject: seen)
    else { fail("what is on the screen could not be written down") }
    FileHandle.standardOutput.write(data)
default:
    fail("usage: sim_screen check | display | window | serve | pose | lit | elements")
}
