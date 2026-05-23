#!/usr/bin/env python3
"""Launch mpv with English-learning subtitle navigation."""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

from db import connect, create_session, get_last_position, init_db
from library import resolve_episode, load_pool
from mpv_opts import MPV_BASE_OPTS
from paths import SESSIONS_DIR, ensure_data_dirs
from feed import mark_clip_played, remove_clip_from_feed
from session_actions import read_feed_action
from session_ingest import ingest_session_events
from marks_export_watcher import MarksExportWatcher


def slot_from_feed_id(feed_id: str) -> str | None:
    for slot in ("noon", "evening"):
        if feed_id.endswith(f"-{slot}"):
            return slot
    return None


def default_ass_path(video_path: Path) -> Path | None:
    parent = video_path.parent
    stem = video_path.stem
    for name in (f"{stem}.ass", f"{stem}.srt"):
        candidate = parent / name
        if candidate.exists():
            return candidate
    return None


def modifier_mark_paths() -> tuple[Path, Path]:
    tools = Path(__file__).resolve().parent
    return tools / "macos_modifier_mark.swift", tools / "macos_modifier_mark"


def mpv_ipc_show_text(ipc_path: Path, text: str, duration_ms: int = 4000) -> bool:
    payload = json.dumps({"command": ["show-text", text, str(duration_ms), "1"]}) + "\n"
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(0.5)
        sock.connect(str(ipc_path))
        sock.sendall(payload.encode())
        sock.close()
        return True
    except OSError:
        return False


def ensure_modifier_mark_accessibility() -> bool:
    if platform.system() != "Darwin":
        return True
    helper_py = Path(__file__).resolve().parent / "modifier_mark_helper.py"
    if not helper_py.exists():
        return True
    try:
        from modifier_mark_helper import is_accessibility_trusted, open_accessibility_settings
    except ImportError:
        return True

    if is_accessibility_trusted():
        return True

    print(
        "  右 Shift 标记需要「辅助功能」权限。"
        f"\n  请在列表中启用：{sys.executable}",
        file=sys.stderr,
    )
    is_accessibility_trusted(prompt=True)
    if is_accessibility_trusted():
        return True

    open_accessibility_settings()
    print(
        "  已打开 系统设置 → 辅助功能。"
        f"\n  请勾选 {Path(sys.executable).name}，然后重启播放。"
        "\n  现在可用 M 键标记当前句。",
        file=sys.stderr,
    )
    return False


def ensure_modifier_mark_helper() -> Path | None:
    if platform.system() != "Darwin":
        return None
    src, binary = modifier_mark_paths()
    if not src.exists():
        return None
    if not binary.exists() or src.stat().st_mtime > binary.stat().st_mtime:
        result = subprocess.run(
            ["swiftc", str(src), "-o", str(binary)],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            print(result.stderr, file=sys.stderr)
            return None
    return binary if binary.exists() else None


def start_modifier_mark_helper(ipc_path: Path, keycode: str = "0x3C") -> subprocess.Popen | None:
    if platform.system() != "Darwin":
        return None
    if not ensure_modifier_mark_accessibility():
        return None
    helper_py = Path(__file__).resolve().parent / "modifier_mark_helper.py"
    if not helper_py.exists():
        binary = ensure_modifier_mark_helper()
        if not binary:
            return None
        cmd = [str(binary), f"--ipc={ipc_path}", f"--keycode={keycode}"]
    else:
        cmd = [sys.executable, str(helper_py), f"--ipc={ipc_path}", f"--keycode={keycode}"]

    for _ in range(50):
        if ipc_path.exists():
            break
        time.sleep(0.1)
    if not ipc_path.exists():
        return None

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    time.sleep(0.25)
    if proc.poll() is not None:
        err = (proc.stderr.read() if proc.stderr else b"").decode(errors="replace").strip()
        print(
            "  ⚠ 右 Shift 标记助手未启动。"
            + (f" {err}" if err else f" 请在辅助功能中启用 {Path(sys.executable).name}。"),
            file=sys.stderr,
        )
        return None
    return proc


def launch_mpv(
    *,
    video_path: Path,
    ass_path: Path,
    start: float,
    end: float | None = None,
    session_id: str | None = None,
    episode_id: str | None = None,
    events_path: Path | None = None,
    feed_mode: bool = False,
    feed_id: str | None = None,
    clip_index: int | None = None,
) -> int:
    script_path = Path(__file__).resolve().parent / "player.lua"
    cmd = [
        "mpv",
        f"--start={start}",
        str(video_path),
        f"--sub-file={ass_path}",
        "--sub-visibility=no",
        f"--script={script_path}",
        *MPV_BASE_OPTS,
    ]
    if end is not None and end > start:
        cmd.insert(1, f"--length={end - start:.3f}")

    script_opts: list[str] = []
    if session_id:
        script_opts.append(f"player-session_id={session_id}")
    if events_path:
        script_opts.append(f"player-events_file={events_path}")
    if feed_mode:
        script_opts.append("player-mode=feed")
        if feed_id:
            script_opts.append(f"player-feed_id={feed_id}")
        if clip_index is not None:
            script_opts.append(f"player-clip_index={clip_index}")
    if script_opts:
        cmd.append("--script-opts=" + ",".join(script_opts))

    ipc_path: Path | None = None
    mark_helper: subprocess.Popen | None = None
    if events_path and platform.system() == "Darwin":
        ipc_path = events_path.with_suffix(".ipc.sock")
        ipc_path.unlink(missing_ok=True)
        cmd.append(f"--input-ipc-server={ipc_path}")

    print("English Player")
    print("  Enter        -> replay current sentence")
    print("  Double Enter -> previous sentence")
    print("  Left / Right -> previous / next sentence")
    print("  M            -> mark current sentence (recommended)")
    print("  B            -> toggle subtitle cover block")
    print("  E            -> edit cover area (right sliders, drag to adjust)")
    print("  Right Shift  -> mark (needs Accessibility permission)")
    if feed_mode:
        print("  ESC          -> next clip (wait ~0.45s; ESC x2 to remove)")
        print("  Cmd+ESC      -> exit feed mode")
    print(f"  Video        -> {video_path}")
    print(f"  ASS (hidden) -> {ass_path}")
    print(f"  Start        -> {start:.1f}s")
    if end is not None:
        print(f"  End          -> {end:.1f}s")
    if session_id:
        print(f"  Session      -> {session_id}")

    proc = subprocess.Popen(cmd)
    try:
        if ipc_path:
            mark_helper = start_modifier_mark_helper(ipc_path)
            if mark_helper is None:
                mpv_ipc_show_text(
                    ipc_path,
                    "右 Shift 不可用 · 请用 M 键标记\\N"
                    f"辅助功能需启用 {Path(sys.executable).name}",
                    5000,
                )
                print(
                    "  右 Shift 暂不可用；请用 M 键标记当前句。",
                    file=sys.stderr,
                )
        return proc.wait()
    finally:
        if mark_helper and mark_helper.poll() is None:
            mark_helper.terminate()
            mark_helper.wait(timeout=1)
        if ipc_path and ipc_path.exists():
            ipc_path.unlink(missing_ok=True)


def play_episode(
    pool_id: str,
    episode_num: int,
    start: float | None,
    end: float | None = None,
    *,
    feed_mode: bool = False,
    feed_id: str | None = None,
    clip_index: int | None = None,
) -> tuple[int, str]:
    init_db()
    ensure_data_dirs()
    pool = load_pool(pool_id)
    episode = resolve_episode(pool, episode_num)

    with connect() as conn:
        resume = start if start is not None else get_last_position(conn, episode.episode_id)

    session_id = uuid.uuid4().hex
    events_path = SESSIONS_DIR / f"{session_id}.jsonl"
    events_path.parent.mkdir(parents=True, exist_ok=True)
    events_path.touch()

    with connect() as conn:
        create_session(conn, session_id, episode.episode_id)
        conn.commit()

    mark_watcher = MarksExportWatcher(
        pool_id=pool_id,
        session_id=session_id,
        episode_id=episode.episode_id,
        episode_num=episode.episode_num,
        episode_title=episode.title,
        ass_path=episode.ass_path,
        events_path=events_path,
    )
    mark_watcher.start()
    try:
        code = launch_mpv(
            video_path=episode.video_path,
            ass_path=episode.ass_path,
            start=resume,
            end=end,
            session_id=session_id,
            episode_id=episode.episode_id,
            events_path=events_path,
            feed_mode=feed_mode,
            feed_id=feed_id,
            clip_index=clip_index,
        )
    finally:
        mark_watcher.stop()

    ingest_session_events(
        events_path=events_path,
        session_id=session_id,
        episode_id=episode.episode_id,
        ass_path=episode.ass_path,
    )
    action = read_feed_action(events_path) if feed_mode else "end"
    if (
        feed_mode
        and feed_id is not None
        and clip_index is not None
        and action != "remove_clip"
    ):
        mark_clip_played(pool_id, feed_id, clip_index, events_path)
    return code, action


def main() -> int:
    parser = argparse.ArgumentParser(description="Play video with sentence navigation")
    parser.add_argument("video", nargs="?", type=Path, help="Video file path")
    parser.add_argument("--pool", default="bcs-s04", help="Pool id for --episode")
    parser.add_argument("--episode", type=int, help="Episode number from pool manifest")
    parser.add_argument("--ass", type=Path, help="ASS/SRT subtitle (loaded but hidden)")
    parser.add_argument("--start", type=float, help="Start time in seconds")
    parser.add_argument("--end", type=float, help="Optional end time in seconds (clip mode)")
    parser.add_argument("--feed", action="store_true", help="Enable feed mode shortcuts")
    parser.add_argument("--feed-id", help="Feed id for feed mode")
    parser.add_argument("--clip-index", type=int, help="Clip index in feed")
    args = parser.parse_args()

    if not shutil.which("mpv"):
        print("mpv not found. Install with: brew install mpv", file=sys.stderr)
        return 1

    if args.episode is not None:
        code, action = play_episode(
            args.pool,
            args.episode,
            args.start,
            args.end,
            feed_mode=args.feed,
            feed_id=args.feed_id,
            clip_index=args.clip_index,
        )
        if (
            args.feed
            and action == "remove_clip"
            and args.feed_id
            and args.clip_index is not None
        ):
            slot = slot_from_feed_id(args.feed_id)
            if slot is not None:
                remove_clip_from_feed(args.pool, slot, args.clip_index)
                print("Removed clip from feed.")
        return code

    if not args.video:
        parser.error("video path or --episode is required")

    video_path = args.video.expanduser().resolve()
    if not video_path.exists():
        print(f"Video not found: {video_path}", file=sys.stderr)
        return 1

    ass_path = args.ass or default_ass_path(video_path)
    if not ass_path:
        print("Subtitle not found. Pass --ass path/to/subtitle.ass", file=sys.stderr)
        return 1
    ass_path = ass_path.expanduser().resolve()
    if not ass_path.exists():
        print(f"Subtitle not found: {ass_path}", file=sys.stderr)
        return 1

    return launch_mpv(
        video_path=video_path,
        ass_path=ass_path,
        start=args.start or 0.0,
    )


if __name__ == "__main__":
    raise SystemExit(main())
