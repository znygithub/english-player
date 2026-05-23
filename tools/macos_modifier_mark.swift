import Foundation
import ApplicationServices
import Darwin

final class MonitorState {
    var keyDown = false
}

func sendMark(ipcPath: String) {
    let payload = "{\"command\":[\"script-message\",\"mark-important\"]}\n"
    guard let data = payload.data(using: .utf8) else { return }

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
    data.withUnsafeBytes { buf in
        if let base = buf.baseAddress {
            _ = write(fd, base, buf.count)
        }
    }
}

let ipcArg = CommandLine.arguments.first(where: { $0.hasPrefix("--ipc=") })
let keyArg = CommandLine.arguments.first(where: { $0.hasPrefix("--keycode=") })
guard let ipcArg, ipcArg.count > 6, let keyArg, keyArg.count > 10 else {
    fputs("usage: macos_modifier_mark --ipc=/path/to/mpv.sock --keycode=0x3C\n", stderr)
    exit(1)
}
let ipcPath = String(ipcArg.dropFirst(6))
let keyCode = Int64(keyArg.dropFirst(10), radix: 16) ?? 0
guard keyCode > 0 else {
    fputs("invalid --keycode\n", stderr)
    exit(1)
}

let state = MonitorState()

let callback: CGEventTapCallBack = { _, type, event, userInfo in
    guard type == .flagsChanged else {
        return Unmanaged.passUnretained(event)
    }
    guard let raw = userInfo else { return Unmanaged.passUnretained(event) }
    let monitor = Unmanaged<MonitorState>.fromOpaque(raw).takeUnretainedValue()

    guard event.getIntegerValueField(.keyboardEventKeycode) == keyCode else {
        return Unmanaged.passUnretained(event)
    }

    let down = event.flags.contains(.maskShift)
    if down && !monitor.keyDown {
        monitor.keyDown = true
        sendMark(ipcPath: ipcPath)
    } else if !down {
        monitor.keyDown = false
    }
    return Unmanaged.passUnretained(event)
}

let mask = CGEventMask(1 << CGEventType.flagsChanged.rawValue)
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
