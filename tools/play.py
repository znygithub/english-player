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
from mpv_opts import build_mpv_base_opts
from mpv_window import MPV_WINDOW_STATE_PATH, mpv_ipc_request
from paths import DATA_DIR, SESSIONS_DIR, ensure_data_dirs
from feed import mark_clip_played, remove_clip_from_feed
from session_actions import peek_feed_action, read_feed_action
from session_ingest import ingest_session_events
from marks_export_watcher import MarksExportWatcher

FEED_MPV_IPC = DATA_DIR / "feed_mpv.ipc.sock"


def build_feed_clip_payload(
    *,
    video_path: Path,
    ass_path: Path,
    start: float,
    end: float | None,
    events_path: Path | None = None,
    feed_id: str | None = None,
    clip_index: int | None = None,
    episode_num: int | None = None,
    episode_title: str | None = None,
    can_go_prev: bool = False,
    use_preload: bool = False,
) -> dict:
    payload: dict = {
        "video": str(video_path),
        "ass": str(ass_path),
        "start": start,
    }
    if end is not None:
        payload["clip_end"] = end
    if events_path is not None:
        payload["events_file"] = str(events_path)
    if feed_id:
        payload["feed_id"] = feed_id
    if clip_index is not None:
        payload["clip_index"] = str(clip_index)
    if episode_num is not None:
        label = f"E{episode_num:02d}"
        if episode_title:
            label = f"{label} · {episode_title}"
        payload["episode_label"] = label
    payload["can_go_prev"] = "yes" if can_go_prev else "no"
    if use_preload:
        payload["use_preload"] = "yes"
    return payload


def send_feed_script_message(ipc_path: Path, message: str, payload: dict) -> bool:
    command = ["script-message", message, json.dumps(payload, ensure_ascii=False)]
    for attempt in range(5):
        if not wait_feed_mpv_ipc(ipc_path, timeout=1.0):
            time.sleep(0.1)
            continue
        result = mpv_ipc_request(ipc_path, command, timeout=1.0)
        if result is not None and result.get("error") == "success":
            return True
        if result is not None and "error" not in result:
            return True
        time.sleep(0.1 * (attempt + 1))
    return False


def wait_feed_mpv_ipc(ipc_path: Path, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if ipc_path.exists():
            return True
        time.sleep(0.05)
    return False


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


def build_mpv_command(
    *,
    video_path: Path,
    ass_path: Path,
    start: float,
    end: float | None = None,
    session_id: str | None = None,
    events_path: Path | None = None,
    feed_mode: bool = False,
    feed_chain: bool = False,
    feed_id: str | None = None,
    clip_index: int | None = None,
    can_go_prev: bool = False,
    keep_open: str = "no",
    use_length: bool = True,
) -> list[str]:
    script_path = Path(__file__).resolve().parent / "player.lua"
    base_opts = [o for o in build_mpv_base_opts() if not o.startswith("--keep-open")]
    base_opts.append(f"--keep-open={keep_open}")
    cmd = [
        "mpv",
        f"--start={start}",
        str(video_path),
        f"--sub-file={ass_path}",
        "--sub-visibility=no",
        f"--script={script_path}",
        *base_opts,
    ]
    if use_length and end is not None and end > start:
        cmd.insert(1, f"--length={end - start:.3f}")

    script_opts: list[str] = []
    if session_id:
        script_opts.append(f"player-session_id={session_id}")
    if events_path:
        script_opts.append(f"player-events_file={events_path}")
    ensure_data_dirs()
    script_opts.append(f"player-window_state_file={MPV_WINDOW_STATE_PATH}")
    if feed_mode:
        script_opts.append("player-mode=feed")
        if feed_chain:
            script_opts.append("player-feed_chain=yes")
        if feed_id:
            script_opts.append(f"player-feed_id={feed_id}")
        if clip_index is not None:
            script_opts.append(f"player-clip_index={clip_index}")
        if end is not None and end > start:
            script_opts.append(f"player-clip_end={end:.3f}")
        if can_go_prev:
            script_opts.append("player-can_go_prev=yes")
    if script_opts:
        cmd.append("--script-opts=" + ",".join(script_opts))
    return cmd


def _print_mpv_help(
    *,
    feed_mode: bool,
    feed_chain: bool = False,
    video_path: Path,
    ass_path: Path,
    start: float,
    end: float | None,
    session_id: str | None,
) -> None:
    print("English Player")
    print("  Enter        -> replay current sentence")
    print("  Double Enter -> previous sentence")
    print("  Left / Right -> previous / next sentence")
    print("  M            -> mark current sentence (recommended)")
    print("  B            -> toggle subtitle cover block")
    print("  E            -> edit cover area (right sliders, drag to adjust)")
    print("  Right Shift  -> mark (needs Accessibility permission)")
    if feed_mode:
        if feed_chain:
            print("  Down Arrow   -> next video")
            print("  Up Arrow     -> previous video")
            print("  Delete       -> remove from recommendations")
            print("  ESC          -> close feed mode")
        else:
            print("  ESC          -> exit (wait ~0.45s; ESC x2 to remove)")
            print("  Cmd+ESC      -> exit feed mode")
    print(f"  Video        -> {video_path}")
    print(f"  ASS (hidden) -> {ass_path}")
    print(f"  Start        -> {start:.1f}s")
    if end is not None:
        print(f"  End          -> {end:.1f}s")
    if session_id:
        print(f"  Session      -> {session_id}")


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
    feed_chain: bool = False,
    feed_id: str | None = None,
    clip_index: int | None = None,
) -> int:
    cmd = build_mpv_command(
        video_path=video_path,
        ass_path=ass_path,
        start=start,
        end=end,
        session_id=session_id,
        events_path=events_path,
        feed_mode=feed_mode,
        feed_chain=feed_chain,
        feed_id=feed_id,
        clip_index=clip_index,
    )

    ipc_path: Path | None = None
    mark_helper: subprocess.Popen | None = None
    if events_path and platform.system() == "Darwin":
        ipc_path = events_path.with_suffix(".ipc.sock")
        ipc_path.unlink(missing_ok=True)
        cmd.append(f"--input-ipc-server={ipc_path}")

    _print_mpv_help(
        feed_mode=feed_mode,
        feed_chain=feed_chain,
        video_path=video_path,
        ass_path=ass_path,
        start=start,
        end=end,
        session_id=session_id,
    )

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


def start_feed_mpv(
    *,
    video_path: Path,
    ass_path: Path,
    start: float,
    end: float | None,
    session_id: str,
    events_path: Path,
    feed_id: str,
    clip_index: int,
    can_go_prev: bool = False,
) -> tuple[subprocess.Popen, Path]:
    """Start one mpv window for the whole feed; window stays put across clips."""
    ensure_data_dirs()
    FEED_MPV_IPC.unlink(missing_ok=True)
    cmd = build_mpv_command(
        video_path=video_path,
        ass_path=ass_path,
        start=start,
        end=end,
        session_id=session_id,
        events_path=events_path,
        feed_mode=True,
        feed_chain=True,
        feed_id=feed_id,
        clip_index=clip_index,
        can_go_prev=can_go_prev,
        keep_open="always",
        use_length=False,
    )
    cmd.append(f"--input-ipc-server={FEED_MPV_IPC}")
    _print_mpv_help(
        feed_mode=True,
        feed_chain=True,
        video_path=video_path,
        ass_path=ass_path,
        start=start,
        end=end,
        session_id=session_id,
    )
    return subprocess.Popen(cmd), FEED_MPV_IPC


def switch_feed_clip(
    ipc_path: Path,
    *,
    video_path: Path,
    ass_path: Path,
    start: float,
    end: float | None,
    events_path: Path,
    feed_id: str,
    clip_index: int,
    can_go_prev: bool = False,
    use_preload: bool = False,
    episode_num: int | None = None,
    episode_title: str | None = None,
) -> None:
    payload = build_feed_clip_payload(
        video_path=video_path,
        ass_path=ass_path,
        start=start,
        end=end,
        events_path=events_path,
        feed_id=feed_id,
        clip_index=clip_index,
        episode_num=episode_num,
        episode_title=episode_title,
        can_go_prev=can_go_prev,
        use_preload=use_preload,
    )
    send_feed_script_message(ipc_path, "english-player-new-clip", payload)


def preload_feed_clip(
    ipc_path: Path,
    *,
    video_path: Path,
    ass_path: Path,
    start: float,
    end: float | None,
    clip_index: int,
    episode_num: int | None = None,
    episode_title: str | None = None,
) -> None:
    payload = build_feed_clip_payload(
        video_path=video_path,
        ass_path=ass_path,
        start=start,
        end=end,
        clip_index=clip_index,
        episode_num=episode_num,
        episode_title=episode_title,
    )
    send_feed_script_message(ipc_path, "english-player-preload-clip", payload)


def clear_feed_preload(ipc_path: Path) -> None:
    send_feed_script_message(ipc_path, "english-player-clear-preload", {})


def wait_feed_clip(proc: subprocess.Popen, events_path: Path) -> tuple[int, str]:
    """Block until clip ends (natural end, ESC, or window closed)."""
    while proc.poll() is None:
        action = peek_feed_action(events_path)
        if action is not None:
            return 0, action
        time.sleep(0.15)
    code = proc.returncode if proc.returncode is not None else 0
    return code, read_feed_action(events_path)


def close_feed_mpv(
    proc: subprocess.Popen | None,
    ipc_path: Path,
    mark_helper: subprocess.Popen | None,
) -> None:
    if proc is not None and proc.poll() is None:
        mpv_ipc_request(ipc_path, ["quit"])
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.terminate()
    if mark_helper is not None and mark_helper.poll() is None:
        mark_helper.terminate()
        mark_helper.wait(timeout=1)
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
