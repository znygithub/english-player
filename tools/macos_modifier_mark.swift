import Foundation
import AppKit
import ApplicationServices
import Darwin

final class MonitorState {
    var keyDown = false
    var volumeUpDown = false
}

let systemDefinedEventRaw = 14
let auxControlButtonSubtype = 8
let nxKeyTypeSoundUp = 0
let nxKeyDownFlag = 0x0A

func sendScriptMessage(ipcPath: String, _ args: [String]) {
    let command = ["script-message"] + args
    guard let payloadData = try? JSONSerialization.data(withJSONObject: ["command": command]) else { return }
    var payload = payloadData
    payload.append(0x0A)

    let fd = socket(AF_UNIX, SOCK_STREAM, 0)
    if fd < 0 { return }
    defer { close(fd) }

    var addr = sockaddr_un()
    addr.sun_family = sa_family_t(AF_UNIX)
    let pathBytes = ipcPath.utf8CString
    guard pathBytes.count <= MemoryLayout.size(ofValue: addr.sun_path) else { return }
    withUnsafeMutablePointer(to: &addr.sun_path) { ptr in
        pathBytes.withUnsafeBufferPointer { src in
            ptr.withMemoryRebound(to: CChar.self, capacity: pathBytes.count) { dst in
                for i in 0..<(pathBytes.count - 1) {
                    dst[i] = src[i]
                }
                dst[pathBytes.count - 1] = 0
            }
        }
    }

    let connected = withUnsafePointer(to: &addr) { ptr in
        ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sa in
            connect(fd, sa, socklen_t(MemoryLayout<sockaddr_un>.size)) == 0
        }
    }
    if !connected { return }
    payload.withUnsafeBytes { buf in
        if let base = buf.baseAddress {
            _ = write(fd, base, buf.count)
        }
    }
}

func sendMark(ipcPath: String) {
    sendScriptMessage(ipcPath: ipcPath, ["mark-important"])
}

func sendSubtitleHold(ipcPath: String, event: String) {
    sendScriptMessage(ipcPath: ipcPath, ["subtitle-hold", event])
}

func accessibilityTrusted(prompt: Bool) -> Bool {
    let options: CFDictionary?
    if prompt {
        options = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary
    } else {
        options = nil
    }
    return AXIsProcessTrustedWithOptions(options)
}

let ipcArg = CommandLine.arguments.first(where: { $0.hasPrefix("--ipc=") })
let keyArg = CommandLine.arguments.first(where: { $0.hasPrefix("--keycode=") })
guard let ipcArg, ipcArg.count > 6, let keyArg, keyArg.count > 10 else {
    fputs("usage: macos_modifier_mark --ipc=/path/to/mpv.sock --keycode=0x3C\n", stderr)
    exit(1)
}
let ipcPath = String(ipcArg.dropFirst(6))
let rawKeyCode = String(keyArg.dropFirst(10))
let normalizedKeyCode = rawKeyCode.lowercased().hasPrefix("0x")
    ? String(rawKeyCode.dropFirst(2))
    : rawKeyCode
let keyCode = Int64(normalizedKeyCode, radix: 16) ?? 0
guard keyCode > 0 else {
    fputs("invalid --keycode\n", stderr)
    exit(1)
}

let state = MonitorState()

if !accessibilityTrusted(prompt: true) {
    fputs("Right Shift 标记需要「辅助功能」权限。请在系统设置中启用 macos_modifier_mark，然后重启播放。\n", stderr)
    exit(1)
}

let callback: CGEventTapCallBack = { _, type, event, userInfo in
    guard let raw = userInfo else { return Unmanaged.passUnretained(event) }
    let monitor = Unmanaged<MonitorState>.fromOpaque(raw).takeUnretainedValue()

    if type.rawValue == systemDefinedEventRaw,
       let nsEvent = NSEvent(cgEvent: event),
       nsEvent.subtype.rawValue == auxControlButtonSubtype {
        let data1 = Int64(nsEvent.data1)
        let mediaKey = Int((data1 >> 16) & 0xFFFF)
        if mediaKey != nxKeyTypeSoundUp {
            return Unmanaged.passUnretained(event)
        }
        let mediaFlags = Int((data1 >> 8) & 0xFF)
        let isDown = mediaFlags == nxKeyDownFlag
        if isDown {
            monitor.volumeUpDown = true
            sendSubtitleHold(ipcPath: ipcPath, event: "down")
        } else if monitor.volumeUpDown {
            monitor.volumeUpDown = false
            sendSubtitleHold(ipcPath: ipcPath, event: "up")
        }
        return nil
    }

    if type == .flagsChanged {
        guard event.getIntegerValueField(.keyboardEventKeycode) == keyCode else {
            return Unmanaged.passUnretained(event)
        }

        let down = event.flags.contains(.maskShift)
        if monitor.keyDown {
            monitor.keyDown = false
        } else if down {
            monitor.keyDown = true
            sendMark(ipcPath: ipcPath)
        }
    }
    return Unmanaged.passUnretained(event)
}

let mask = CGEventMask(1 << CGEventType.flagsChanged.rawValue) | CGEventMask(1 << systemDefinedEventRaw)
guard let tap = CGEvent.tapCreate(
    tap: .cgSessionEventTap,
    place: .headInsertEventTap,
    options: .defaultTap,
    eventsOfInterest: mask,
    callback: callback,
    userInfo: Unmanaged.passUnretained(state).toOpaque()
) else {
    fputs("Modifier mark helper failed: grant Accessibility permission\n", stderr)
    exit(1)
}

let source = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, tap, 0)
CFRunLoopAddSource(CFRunLoopGetCurrent(), source, .commonModes)
CGEvent.tapEnable(tap: tap, enable: true)
RunLoop.current.run()
