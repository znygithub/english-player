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
from daily_feed import abandon_clip, record_clip_played
from session_actions import peek_feed_action, read_feed_action
from session_ingest import ingest_session_events
from marks_export_watcher import MarksExportWatcher
from subtitle_parser import load_or_parse_sentences, segments_cache_path
from subtitle_display import display_subtitle_path, load_subtitle_mode, normalize_subtitle_mode

FEED_MPV_IPC = DATA_DIR / "feed_mpv.ipc.sock"
FEED_SWITCH_VERIFY_SEC = 2.0
FEED_SWITCH_START_TOLERANCE_SEC = 2.5


def _parse_time_value(value: str) -> float:
    hours, minutes, rest = value.split(":")
    return int(hours) * 3600 + int(minutes) * 60 + float(rest)


def _clean_ass_text(value: str) -> str:
    import re

    value = re.sub(r"\{[^}]*\}", "", value)
    value = value.replace("\\N", " ")
    return re.sub(r"\s+", " ", value).strip()


def _extract_phrase_english(raw_text: str) -> str:
    import re

    chunks = [_clean_ass_text(chunk) for chunk in raw_text.split("\\N")]
    chunks = [chunk for chunk in chunks if chunk]
    if len(chunks) >= 2:
        return chunks[-1]
    if chunks and re.search(r"[A-Za-z]", chunks[0]):
        return chunks[0]
    return ""


def build_phrase_data_file(
    *,
    ass_path: Path,
    loop_start: float,
    loop_end: float,
    focus_start: float,
    focus_end: float,
    phrase_text: str | None,
) -> Path:
    import re

    lines = []
    for raw_line in ass_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not raw_line.startswith("Dialogue:"):
            continue
        parts = raw_line.split(",", 9)
        if len(parts) < 10:
            continue
        start = _parse_time_value(parts[1])
        end = _parse_time_value(parts[2])
        if end < loop_start or start > loop_end:
            continue
        text = _extract_phrase_english(parts[9])
        if not text:
            continue
        overlap_focus = start < focus_end and end > focus_start
        if overlap_focus and phrase_text:
            text = phrase_text
        lines.append(
            {
                "start": start,
                "end": end,
                "text": text,
                "focus": overlap_focus,
            }
        )

    ensure_data_dirs()
    phrase_dir = DATA_DIR / "phrase-loops"
    phrase_dir.mkdir(parents=True, exist_ok=True)
    path = phrase_dir / f"{uuid.uuid4().hex}.json"
    path.write_text(
        json.dumps(
            {
                "loop_start": loop_start,
                "loop_end": loop_end,
                "focus_start": focus_start,
                "focus_end": focus_end,
                "phrase_text": phrase_text or "",
                "lines": lines,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return path


def ensure_sentence_segments_file(ass_path: Path) -> Path:
    load_or_parse_sentences(ass_path)
    return segments_cache_path(ass_path)


def build_feed_clip_payload(
    *,
    video_path: Path,
    ass_path: Path,
    display_ass_path: Path | None = None,
    start: float,
    end: float | None,
    events_path: Path | None = None,
    feed_id: str | None = None,
    clip_index: int | None = None,
    episode_num: int | None = None,
    episode_title: str | None = None,
    can_go_prev: bool = False,
    use_preload: bool = False,
    progress_text: str | None = None,
    phrase_data_file: Path | None = None,
) -> dict:
    payload: dict = {
        "video": str(video_path),
        "start": start,
        "segments_file": str(ensure_sentence_segments_file(ass_path)),
    }
    if display_ass_path is not None:
        payload["ass"] = str(display_ass_path)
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
    if progress_text:
        payload["progress_text"] = progress_text
    if phrase_data_file is not None:
        payload["phrase_data_file"] = str(phrase_data_file)
    return payload


def show_feed_progress_osd(ipc_path: Path, text: str) -> None:
    """Show feed queue progress after mpv is ready (first clip in a session)."""
    if not text:
        return
    payload = {"text": text}
    for attempt in range(8):
        if send_feed_script_message(ipc_path, "english-player-feed-progress", payload):
            return
        time.sleep(0.12 * (attempt + 1))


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


def _mpv_get_property(ipc_path: Path, name: str):
    result = mpv_ipc_request(ipc_path, ["get_property", name], timeout=0.5)
    if not result or result.get("error") != "success":
        return None
    return result.get("data")


def _wait_for_feed_clip_switch(ipc_path: Path, video_path: Path, start: float) -> bool:
    """Return True once mpv has actually landed near the requested clip start."""
    target_path = str(video_path)
    deadline = time.monotonic() + FEED_SWITCH_VERIFY_SEC
    while time.monotonic() < deadline:
        current_path = _mpv_get_property(ipc_path, "path")
        time_pos = _mpv_get_property(ipc_path, "time-pos")
        if (
            current_path == target_path
            and isinstance(time_pos, (int, float))
            and start - 0.5 <= float(time_pos) <= start + FEED_SWITCH_START_TOLERANCE_SEC
        ):
            return True
        time.sleep(0.1)
    return False


def wait_feed_mpv_ipc(ipc_path: Path, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if ipc_path.exists() and mpv_ipc_request(ipc_path, ["get_property", "pid"], timeout=0.2):
            return True
        time.sleep(0.05)
    return False


def slot_from_feed_id(feed_id: str) -> str | None:
    # Daily-feed only model; old noon/evening kept for back-compat.
    for slot in ("daily", "noon", "evening"):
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


def modifier_mark_helper_command(ipc_path: Path, keycode: str) -> tuple[list[str], str] | None:
    """Return the helper command for right-Shift marking on macOS.

    Prefer the Python helper because existing Accessibility grants are tied to
    the Python executable used by the dashboard. The Swift helper remains as a
    fallback for installs without the Python bridge.
    """
    helper_py = Path(__file__).resolve().parent / "modifier_mark_helper.py"
    if helper_py.exists():
        return (
            [sys.executable, str(helper_py), f"--ipc={ipc_path}", f"--keycode={keycode}"],
            sys.executable,
        )
    binary = ensure_modifier_mark_helper()
    if binary:
        return (
            [str(binary), f"--ipc={ipc_path}", f"--keycode={keycode}"],
            str(binary),
        )
    return None


def start_modifier_mark_helper(ipc_path: Path, keycode: str = "0x3C") -> subprocess.Popen | None:
    if platform.system() != "Darwin":
        return None
    helper = modifier_mark_helper_command(ipc_path, keycode)
    if helper is None:
        return None
    cmd, permission_target = helper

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
            + (f" {err}" if err else f" 请在辅助功能中启用 {Path(permission_target).name}。"),
            file=sys.stderr,
        )
        return None
    return proc


def build_mpv_command(
    *,
    video_path: Path,
    ass_path: Path,
    display_ass_path: Path | None,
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
    phrase_data_file: Path | None = None,
) -> list[str]:
    script_path = Path(__file__).resolve().parent / "player.lua"
    base_opts = [o for o in build_mpv_base_opts() if not o.startswith("--keep-open")]
    base_opts.append(f"--keep-open={keep_open}")
    cmd = [
        "mpv",
        f"--start={start}",
        str(video_path),
        f"--sub-visibility={'yes' if display_ass_path is not None else 'no'}",
        f"--script={script_path}",
        *base_opts,
    ]
    if display_ass_path is not None:
        cmd.insert(3, f"--sub-file={display_ass_path}")
    else:
        cmd.insert(3, "--sid=no")
    if use_length and end is not None and end > start:
        cmd.insert(1, f"--length={end - start:.3f}")

    script_opts: list[str] = []
    if session_id:
        script_opts.append(f"player-session_id={session_id}")
    if events_path:
        script_opts.append(f"player-events_file={events_path}")
    ensure_data_dirs()
    segments_file = ensure_sentence_segments_file(ass_path)
    script_opts.append(f"player-window_state_file={MPV_WINDOW_STATE_PATH}")
    script_opts.append(f"player-segments_file={segments_file}")
    if display_ass_path is not None:
        script_opts.append("player-subtitle_default_visible=yes")
    if phrase_data_file is not None:
        script_opts.append(f"player-phrase_data_file={phrase_data_file}")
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
    display_ass_path: Path | None,
    start: float,
    end: float | None,
    session_id: str | None,
    phrase_loop: bool = False,
) -> None:
    print("English Player")
    if phrase_loop:
        print("  Phrase loop  -> focus phrase repeats in context")
        print("  ESC          -> quit phrase loop")
    print("  Enter        -> replay current sentence")
    print("  D            -> 0.75x slow replay current sentence")
    print("  Left / Up    -> previous sentence")
    print("  Right        -> next sentence")
    print("  F / G        -> unlock & toggle EN (3x+1x slow) -> ZH (1x w/ EN)")
    print("  V            -> subtitle toggle (gated in blind mode)")
    print("  M            -> mark current sentence (recommended)")
    print("  B            -> toggle subtitle cover block")
    print("  E            -> edit cover area (right sliders, drag to adjust)")
    print("  Right Shift  -> mark (needs Accessibility permission)")
    if feed_mode:
        if feed_chain:
            print("  Down Arrow   -> next video")
            print("  Up Arrow     -> previous sentence")
            print("  Delete       -> remove from recommendations")
            print("  ESC          -> close feed mode")
        else:
            print("  ESC          -> exit (wait ~0.45s; ESC x2 to remove)")
            print("  Cmd+ESC      -> exit feed mode")
    print(f"  Video        -> {video_path}")
    print(f"  ASS (index)  -> {ass_path}")
    print(f"  Subtitle     -> {display_ass_path if display_ass_path else 'none'}")
    print(f"  Start        -> {start:.1f}s")
    if end is not None:
        print(f"  End          -> {end:.1f}s")
    if session_id:
        print(f"  Session      -> {session_id}")


def launch_mpv(
    *,
    video_path: Path,
    ass_path: Path,
    subtitle_mode: str | None = None,
    start: float,
    end: float | None = None,
    session_id: str | None = None,
    episode_id: str | None = None,
    events_path: Path | None = None,
    feed_mode: bool = False,
    feed_chain: bool = False,
    feed_id: str | None = None,
    clip_index: int | None = None,
    phrase_data_file: Path | None = None,
) -> int:
    resolved_subtitle_mode = normalize_subtitle_mode(subtitle_mode or load_subtitle_mode())
    display_ass_path = display_subtitle_path(ass_path, resolved_subtitle_mode)
    cmd = build_mpv_command(
        video_path=video_path,
        ass_path=ass_path,
        display_ass_path=display_ass_path,
        start=start,
        end=end,
        session_id=session_id,
        events_path=events_path,
        feed_mode=feed_mode,
        feed_chain=feed_chain,
        feed_id=feed_id,
        clip_index=clip_index,
        phrase_data_file=phrase_data_file,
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
        display_ass_path=display_ass_path,
        start=start,
        end=end,
        session_id=session_id,
        phrase_loop=phrase_data_file is not None,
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
    display_ass_path: Path | None = None,
    start: float,
    end: float | None,
    session_id: str,
    events_path: Path,
    feed_id: str,
    clip_index: int,
    can_go_prev: bool = False,
    phrase_data_file: Path | None = None,
) -> tuple[subprocess.Popen, Path]:
    """Start one mpv window for the whole feed; window stays put across clips."""
    ensure_data_dirs()
    if FEED_MPV_IPC.exists():
        mpv_ipc_request(FEED_MPV_IPC, ["quit"], timeout=0.5)
        time.sleep(0.2)
    FEED_MPV_IPC.unlink(missing_ok=True)
    cmd = build_mpv_command(
        video_path=video_path,
        ass_path=ass_path,
        display_ass_path=display_ass_path,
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
        phrase_data_file=phrase_data_file,
    )
    cmd.append(f"--input-ipc-server={FEED_MPV_IPC}")
    _print_mpv_help(
        feed_mode=True,
        feed_chain=True,
        video_path=video_path,
        ass_path=ass_path,
        display_ass_path=display_ass_path,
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
    display_ass_path: Path | None = None,
    start: float,
    end: float | None,
    events_path: Path,
    feed_id: str,
    clip_index: int,
    can_go_prev: bool = False,
    use_preload: bool = False,
    episode_num: int | None = None,
    episode_title: str | None = None,
    progress_text: str | None = None,
    phrase_data_file: Path | None = None,
) -> bool:
    payload = build_feed_clip_payload(
        video_path=video_path,
        ass_path=ass_path,
        display_ass_path=display_ass_path,
        start=start,
        end=end,
        events_path=events_path,
        feed_id=feed_id,
        clip_index=clip_index,
        episode_num=episode_num,
        episode_title=episode_title,
        can_go_prev=can_go_prev,
        use_preload=use_preload,
        progress_text=progress_text,
        phrase_data_file=phrase_data_file,
    )
    if not send_feed_script_message(ipc_path, "english-player-new-clip", payload):
        return False
    return _wait_for_feed_clip_switch(ipc_path, video_path, start)


def preload_feed_clip(
    ipc_path: Path,
    *,
    video_path: Path,
    ass_path: Path,
    display_ass_path: Path | None = None,
    start: float,
    end: float | None,
    clip_index: int,
    episode_num: int | None = None,
    episode_title: str | None = None,
) -> None:
    payload = build_feed_clip_payload(
        video_path=video_path,
        ass_path=ass_path,
        display_ass_path=display_ass_path,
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
    phrase_loop_start: float | None = None,
    phrase_loop_end: float | None = None,
    phrase_focus_start: float | None = None,
    phrase_focus_end: float | None = None,
    phrase_text: str | None = None,
    subtitle_mode: str | None = None,
) -> tuple[int, str]:
    init_db()
    ensure_data_dirs()
    pool = load_pool(pool_id)
    episode = resolve_episode(pool, episode_num)

    is_phrase_loop = (
        phrase_loop_start is not None
        and phrase_loop_end is not None
        and phrase_focus_start is not None
        and phrase_focus_end is not None
    )
    if is_phrase_loop:
        phrase_data_file = build_phrase_data_file(
            ass_path=episode.ass_path,
            loop_start=phrase_loop_start,
            loop_end=phrase_loop_end,
            focus_start=phrase_focus_start,
            focus_end=phrase_focus_end,
            phrase_text=phrase_text,
        )
        code = launch_mpv(
            video_path=episode.video_path,
            ass_path=episode.ass_path,
            subtitle_mode=subtitle_mode,
            start=start if start is not None else phrase_loop_start,
            end=None,
            phrase_data_file=phrase_data_file,
        )
        return code, "end"

    requested_start = start
    if requested_start is None and phrase_loop_start is not None:
        requested_start = phrase_loop_start
    with connect() as conn:
        resume = requested_start if requested_start is not None else get_last_position(conn, episode.episode_id)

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
            subtitle_mode=subtitle_mode,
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
        record_clip_played(pool_id, feed_id, clip_index, events_path)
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
    parser.add_argument("--phrase-loop", action="store_true", help="Loop a short context and highlight one phrase")
    parser.add_argument("--phrase-loop-start", type=float, help="Phrase loop context start time in seconds")
    parser.add_argument("--phrase-loop-end", type=float, help="Phrase loop context end time in seconds")
    parser.add_argument("--phrase-focus-start", type=float, help="Focused phrase start time in seconds")
    parser.add_argument("--phrase-focus-end", type=float, help="Focused phrase end time in seconds")
    parser.add_argument("--phrase-text", help="Focused phrase text to display")
    parser.add_argument("--subtitle-mode", choices=["english", "none"], default=None)
    args = parser.parse_args()

    phrase_args = {}
    if args.phrase_loop:
        required = [
            args.phrase_loop_start,
            args.phrase_loop_end,
            args.phrase_focus_start,
            args.phrase_focus_end,
        ]
        if any(value is None for value in required):
            parser.error("--phrase-loop requires --phrase-loop-start, --phrase-loop-end, --phrase-focus-start, and --phrase-focus-end")
        phrase_args = {
            "phrase_loop_start": args.phrase_loop_start,
            "phrase_loop_end": args.phrase_loop_end,
            "phrase_focus_start": args.phrase_focus_start,
            "phrase_focus_end": args.phrase_focus_end,
            "phrase_text": args.phrase_text,
        }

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
            subtitle_mode=args.subtitle_mode,
            **phrase_args,
        )
        if (
            args.feed
            and action == "remove_clip"
            and args.feed_id
            and args.clip_index is not None
        ):
            abandon_clip(args.pool, args.feed_id, args.clip_index)
            print("Abandoned clip — sentences moved to 已放弃.")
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

    phrase_data_file = None
    if args.phrase_loop:
        phrase_data_file = build_phrase_data_file(
            ass_path=ass_path,
            loop_start=args.phrase_loop_start,
            loop_end=args.phrase_loop_end,
            focus_start=args.phrase_focus_start,
            focus_end=args.phrase_focus_end,
            phrase_text=args.phrase_text,
        )

    return launch_mpv(
        video_path=video_path,
        ass_path=ass_path,
        subtitle_mode=args.subtitle_mode,
        start=args.start if args.start is not None else (args.phrase_loop_start if args.phrase_loop else 0.0),
        phrase_data_file=phrase_data_file,
    )


if __name__ == "__main__":
    raise SystemExit(main())
