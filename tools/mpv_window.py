"""Optional mpv window geometry restore between separate launches (not feed连播)."""

from __future__ import annotations

import json
import re
import socket
from pathlib import Path
from typing import Any

from paths import DATA_DIR, ensure_data_dirs

MPV_WINDOW_STATE_PATH = DATA_DIR / "mpv_window.json"

DEFAULT_WINDOW_OPTS = [
    "--autofit=90%x90%",
    "--geometry=50%:50%",
]

_PIXEL_GEOMETRY_RE = re.compile(r"^(\d+)x(\d+)\+(-?\d+)\+(-?\d+)$")


def is_valid_pixel_geometry(geometry: str | None) -> bool:
    if not geometry or not isinstance(geometry, str):
        return False
    text = geometry.strip()
    if "0x0" in text.split("+", 1)[0]:
        return False
    match = _PIXEL_GEOMETRY_RE.match(text)
    if not match:
        return False
    width, height = int(match.group(1)), int(match.group(2))
    return width >= 200 and height >= 150


def load_window_state() -> dict[str, Any] | None:
    ensure_data_dirs()
    if not MPV_WINDOW_STATE_PATH.exists():
        return None
    try:
        data = json.loads(MPV_WINDOW_STATE_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    if not isinstance(data, dict):
        return None
    geometry = data.get("geometry")
    if isinstance(geometry, str) and not is_valid_pixel_geometry(geometry):
        return None
    return data


def mpv_ipc_request(ipc_path: Path, command: list[Any], timeout: float = 0.4) -> dict[str, Any] | None:
    payload = json.dumps({"command": command}) + "\n"
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        sock.connect(str(ipc_path))
        sock.sendall(payload.encode())
        buf = b""
        while b"\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                break
            buf += chunk
        sock.close()
        line = buf.split(b"\n", 1)[0].decode()
        if not line:
            return None
        data = json.loads(line)
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def mpv_window_launch_opts() -> list[str]:
    state = load_window_state()
    if not state:
        return list(DEFAULT_WINDOW_OPTS)

    opts: list[str] = []
    if state.get("fullscreen"):
        opts.append("--fullscreen=yes")

    geometry = state.get("geometry")
    if isinstance(geometry, str) and is_valid_pixel_geometry(geometry):
        opts.extend(
            [
                "--force-window-position=yes",
                f"--geometry={geometry.strip()}",
            ]
        )
        return opts

    return list(DEFAULT_WINDOW_OPTS)
