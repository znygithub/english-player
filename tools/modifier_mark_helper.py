#!/usr/bin/env python3
"""Listen for Right Shift (macOS) and send mark command to mpv IPC.

Runs as a Python subprocess so it inherits Terminal/Cursor Accessibility
permission (unlike a standalone swift binary).
"""

from __future__ import annotations

import argparse
import json
import socket
import sys
import threading
from ctypes import (
    CFUNCTYPE,
    Structure,
    c_bool,
    c_int32,
    c_int64,
    c_uint32,
    c_uint64,
    c_void_p,
    cdll,
)
from ctypes.util import find_library

# CGEvent field / flag constants (macOS)
kCGKeyboardEventKeycode = 9
kCGEventFlagMaskShift = 1 << 17
kCGEventTapOptionDefault = 0
kCGHIDEventTap = 0
kCGHeadInsertEventTap = 0
kCGSessionEventTap = kCGHIDEventTap
kCGEventTapDisabledByTimeout = 0xFFFFFFFE
kCGEventTapDisabledByUserInput = 0xFFFFFFFF


class AXOpts(Structure):
    _fields_ = [("key", c_void_p), ("value", c_void_p)]


def load_coregraphics():
    path = find_library("CoreGraphics")
    if not path:
        raise OSError("CoreGraphics not found")
    cg = cdll.LoadLibrary(path)

    CGEventMask = c_uint64
    CGEventTapCallBack = CFUNCTYPE(c_void_p, c_void_p, c_int32, c_void_p, c_void_p)

    cg.CGEventTapCreate.restype = c_void_p
    cg.CGEventTapCreate.argtypes = [
        c_uint32,
        c_uint32,
        c_uint32,
        CGEventMask,
        CGEventTapCallBack,
        c_void_p,
    ]
    cg.CGEventGetIntegerValueField.restype = c_int64
    cg.CGEventGetIntegerValueField.argtypes = [c_void_p, c_uint32]
    cg.CGEventGetFlags.restype = c_uint64
    cg.CGEventGetFlags.argtypes = [c_void_p]
    cg.CGEventTapEnable.restype = None
    cg.CGEventTapEnable.argtypes = [c_void_p, c_bool]
    cg.CFMachPortCreateRunLoopSource.restype = c_void_p
    cg.CFMachPortCreateRunLoopSource.argtypes = [c_void_p, c_void_p, c_int32]
    cg.CFRunLoopAddSource.restype = None
    cg.CFRunLoopAddSource.argtypes = [c_void_p, c_void_p, c_void_p]
    cg.CFRunLoopGetCurrent.restype = c_void_p
    cg.CFRunLoopRun.restype = None

    return cg, CGEventTapCallBack, CGEventMask


def load_application_services():
    path = find_library("ApplicationServices") or find_library("CoreFoundation")
    if not path:
        return None
    app = cdll.LoadLibrary(path)
    app.AXIsProcessTrustedWithOptions.restype = c_bool
    app.AXIsProcessTrustedWithOptions.argtypes = [c_void_p]
    return app


def load_corefoundation():
    cf = cdll.LoadLibrary(find_library("CoreFoundation"))
    cf.CFStringCreateWithCString.restype = c_void_p
    cf.CFStringCreateWithCString.argtypes = [c_void_p, c_void_p, c_uint32]
    cf.CFDictionaryCreate.restype = c_void_p
    cf.CFDictionaryCreate.argtypes = [
        c_void_p,
        c_void_p,
        c_void_p,
        c_uint64,
        c_void_p,
        c_void_p,
    ]
    cf.CFRelease.restype = None
    cf.CFRelease.argtypes = [c_void_p]
    return cf


def is_accessibility_trusted(*, prompt: bool = False) -> bool:
    """Return whether this process may create a CGEvent tap."""
    app = load_application_services()
    if not app:
        return True
    cf = load_corefoundation()
    if not prompt:
        return bool(app.AXIsProcessTrustedWithOptions(None))

    key = cf.CFStringCreateWithCString(None, b"AXTrustedCheckOptionPrompt", 0)
    val = c_void_p.in_dll(cf, "kCFBooleanTrue")
    keys = (c_void_p * 1)(key)
    vals = (c_void_p * 1)(val)
    opts = cf.CFDictionaryCreate(None, keys, vals, 1, None, None)
    trusted = bool(app.AXIsProcessTrustedWithOptions(opts))
    cf.CFRelease(opts)
    cf.CFRelease(key)
    return trusted


def open_accessibility_settings() -> None:
    import subprocess

    for url in (
        "x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?Privacy_Accessibility",
        "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility",
    ):
        result = subprocess.run(["open", url], check=False, capture_output=True)
        if result.returncode == 0:
            return


def ipc_command(ipc_path: str, command: list) -> bool:
    payload = json.dumps({"command": command}) + "\n"
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(0.5)
        sock.connect(ipc_path)
        sock.sendall(payload.encode())
        sock.close()
        return True
    except OSError:
        return False


def send_mark(ipc_path: str) -> None:
    ipc_command(ipc_path, ["script-message", "mark-important"])
    ipc_command(ipc_path, ["show-text", "已标记 · 重要句", "2000", "1"])


class ModifierKeyState:
    """Track a single modifier key from key-specific flagsChanged events."""

    def __init__(self) -> None:
        self.down = False

    def mark_on_event(self, shift_flag_down: bool) -> bool:
        """Return True on the key-down edge, False on key-up/repeat noise.

        This mirrors the original helper behavior that proved reliable for
        right Shift: mark only on the first key-down event, then wait for the
        shared Shift flag to drop before arming again.
        """
        if shift_flag_down and not self.down:
            self.down = True
            return True
        if not shift_flag_down:
            self.down = False
        return False


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ipc", required=True, help="mpv IPC unix socket path")
    parser.add_argument("--keycode", default="0x3C", help="Right Shift keycode (hex)")
    args = parser.parse_args()

    keycode = int(args.keycode, 16)
    ipc_path = args.ipc

    if not is_accessibility_trusted():
        print(
            "Right Shift 标记需要「辅助功能」权限。\n"
            f"请在 系统设置 → 隐私与安全性 → 辅助功能 中启用：{sys.executable}",
            file=sys.stderr,
        )
        return 1

    cg, CGEventTapCallBack, CGEventMask = load_coregraphics()
    cf = cdll.LoadLibrary(find_library("CoreFoundation"))
    cf.kCFRunLoopCommonModes = c_void_p.in_dll(cf, "kCFRunLoopCommonModes")

    state = ModifierKeyState()
    tap_ref = {"tap": None}

    def callback(proxy, event_type, event, refcon):  # noqa: ARG001
        if event_type in (kCGEventTapDisabledByTimeout, kCGEventTapDisabledByUserInput):
            if tap_ref["tap"]:
                cg.CGEventTapEnable(tap_ref["tap"], True)
            return event
        if event_type != 12:  # kCGEventFlagsChanged
            return event
        code = cg.CGEventGetIntegerValueField(event, kCGKeyboardEventKeycode)
        if code != keycode:
            return event
        shift_flag_down = bool(cg.CGEventGetFlags(event) & kCGEventFlagMaskShift)
        if state.mark_on_event(shift_flag_down):
            threading.Thread(target=send_mark, args=(ipc_path,), daemon=True).start()
        return event

    cb = CGEventTapCallBack(callback)
    mask = CGEventMask(1 << 12)
    tap = cg.CGEventTapCreate(
        kCGSessionEventTap,
        kCGHeadInsertEventTap,
        kCGEventTapOptionDefault,
        mask,
        cb,
        None,
    )
    if not tap:
        print(
            "无法创建按键监听。"
            f"请在 系统设置 → 隐私与安全性 → 辅助功能 中启用：{sys.executable}",
            file=sys.stderr,
        )
        return 1
    tap_ref["tap"] = tap

    source = cg.CFMachPortCreateRunLoopSource(None, tap, 0)
    cg.CFRunLoopAddSource(cg.CFRunLoopGetCurrent(), source, cf.kCFRunLoopCommonModes)
    cg.CGEventTapEnable(tap, True)

    # Keep callback alive
    callback._keepalive = cb  # type: ignore[attr-defined]

    try:
        cg.CFRunLoopRun()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
