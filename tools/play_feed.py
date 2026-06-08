#!/usr/bin/env python3
"""Play the rolling recommendation feed sequentially."""

from __future__ import annotations

import argparse
import fcntl
import os
import platform
import signal
import subprocess
import sys
import time
import traceback
import uuid
from pathlib import Path

from db import connect, create_session, init_db
from feed import (
    Clip,
    Feed,
    active_memory_indices_in_range,
    feed_played_clip_count,
    feed_unplayed_items,
)
from daily_feed import (
    abandon_clip,
    ensure_today_feed,
    load_current_feed,
    record_clip_played,
)
from library import load_pool, resolve_episode
from paths import DATA_DIR, LOGS_DIR, SESSIONS_DIR, ensure_data_dirs
from play import (
    FEED_MPV_IPC,
    clear_feed_preload,
    close_feed_mpv,
    mpv_ipc_show_text,
    preload_feed_clip,
    show_feed_progress_osd,
    start_feed_mpv,
    start_modifier_mark_helper,
    switch_feed_clip,
    wait_feed_clip,
    wait_feed_mpv_ipc,
)
from learning_progress import count_new_graduations, snapshot_graduation_state
from subtitle_parser import load_or_parse_sentences
from subtitle_display import display_subtitle_path, load_subtitle_mode, normalize_subtitle_mode
from session_ingest import ingest_session_events
from marks_export_watcher import MarksExportWatcher

PLAY_FEED_LOCK = DATA_DIR / "play_feed.lock"
PLAY_FEED_LOG = LOGS_DIR / "play_feed.log"

# How long to keep the "复习完成" OSD on screen before mpv exits.
COMPLETION_OSD_MS = 2500


def install_signal_handlers() -> None:
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, signal.SIG_IGN)


def feed_progress_text(
    session_pos: int,
    session_total: int,
    *,
    today_pos: int,
    today_total: int,
) -> str:
    """Build the per-clip OSD progress string shown on each clip transition.

    ``today_pos`` counts clips already played today plus the current session item.
    ``session_pos`` is 1-based within this launch's unplayed playlist only.
    """
    session_remaining = max(0, session_total - session_pos)
    return (
        f"今日 {today_pos}/{today_total} · "
        f"本条 {session_pos}/{session_total} · 还剩 {session_remaining} 条"
    )


def feed_completion_text(total: int) -> str:
    """OSD shown for ~2 seconds after the final clip before mpv exits."""
    return f"复习完成 · 共 {total} 条"


def should_commit_feed_clip(action: str, code: int) -> bool:
    """Only a natural clip end counts as a completed review pass."""
    return code == 0 and action == "end"


def _process_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        stat = subprocess.run(
            ["ps", "-p", str(pid), "-o", "stat="],
            capture_output=True,
            text=True,
            timeout=0.5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return True
    return "Z" not in (stat.stdout or "")


def _read_lock_pid() -> int | None:
    if not PLAY_FEED_LOCK.exists():
        return None
    first_line = PLAY_FEED_LOCK.read_text(encoding="utf-8").splitlines()
    if not first_line:
        return None
    try:
        return int(first_line[0].strip())
    except ValueError:
        return None


def feed_playback_running() -> bool:
    """Return True when a live play_feed process holds the lock."""
    ensure_data_dirs()
    if not PLAY_FEED_LOCK.exists():
        return False
    pid = _read_lock_pid()
    if pid is not None:
        if _process_alive(pid):
            return True
        PLAY_FEED_LOCK.unlink(missing_ok=True)
        return False
    try:
        if time.time() - PLAY_FEED_LOCK.stat().st_mtime < 2.0:
            return True
    except OSError:
        return False
    handle = PLAY_FEED_LOCK.open("a+")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        PLAY_FEED_LOCK.unlink(missing_ok=True)
        return False
    except BlockingIOError:
        return True
    finally:
        handle.close()


def get_unplayed_for_play(pool_id: str) -> tuple[Feed, list[tuple[int, Clip]], int, int] | None:
    """Load today's feed and the unplayed playlist for mpv (clip_index order)."""
    feed = load_current_feed(pool_id)
    if not feed or not feed.clips:
        return None
    with connect() as conn:
        playlist = feed_unplayed_items(conn, feed)
        played_count = feed_played_clip_count(conn, feed)
    return feed, playlist, played_count, len(feed.clips)


def stop_stale_feed_playback() -> bool:
    """Kill play_feed when it holds the lock but no mpv window is available."""
    if not feed_playback_running():
        return False
    if wait_feed_mpv_ipc(FEED_MPV_IPC, timeout=0.3) and focus_mpv_window():
        return False
    pid = _read_lock_pid()
    if pid is not None and _process_alive(pid):
        try:
            os.kill(pid, 15)
            time.sleep(0.2)
        except OSError:
            pass
    PLAY_FEED_LOCK.unlink(missing_ok=True)
    return True


def focus_mpv_window() -> bool:
    """Bring an existing mpv window to the front (macOS)."""
    if platform.system() != "Darwin":
        return False
    script = """
    tell application "System Events"
      repeat with proc in (every process whose background only is false)
        if name of proc contains "mpv" then
          set frontmost of proc to true
          return "ok"
        end if
      end repeat
    end tell
    """
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        return "ok" in (result.stdout or "")
    except (OSError, subprocess.TimeoutExpired):
        return False


def acquire_play_feed_lock():
    ensure_data_dirs()
    handle = PLAY_FEED_LOCK.open("w")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        stale_pid = _read_lock_pid()
        if stale_pid is not None and not _process_alive(stale_pid):
            PLAY_FEED_LOCK.unlink(missing_ok=True)
            handle = PLAY_FEED_LOCK.open("w")
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                handle.close()
                return None
        else:
            return None
    handle.truncate()
    handle.write(f"{os.getpid()}\n{Path(__file__).resolve()}\n")
    handle.flush()
    return handle


def play_feed_clip(
    pool_id: str,
    feed: Feed,
    clip: Clip,
    clip_index: int,
    proc: subprocess.Popen | None,
    ipc_path: Path,
    mark_helper: subprocess.Popen | None,
    *,
    can_go_prev: bool = False,
    use_preload: bool = False,
    preload_next: tuple[int, Clip] | None = None,
    progress_text: str | None = None,
    subtitle_mode: str | None = None,
) -> tuple[int, str, subprocess.Popen | None, subprocess.Popen | None]:
    """Play one feed clip in a shared mpv window (same position across clips)."""
    init_db()
    pool = load_pool(pool_id)
    episode = resolve_episode(pool, clip.episode_num)
    resolved_subtitle_mode = normalize_subtitle_mode(subtitle_mode or load_subtitle_mode())
    display_ass_path = display_subtitle_path(episode.ass_path, resolved_subtitle_mode)

    session_id = uuid.uuid4().hex
    events_path = SESSIONS_DIR / f"{session_id}.jsonl"
    events_path.parent.mkdir(parents=True, exist_ok=True)
    events_path.write_text("", encoding="utf-8")

    with connect() as conn:
        create_session(conn, session_id, episode.episode_id)
        conn.commit()

    sentences = load_or_parse_sentences(episode.ass_path)
    with connect() as conn:
        clip_indices = active_memory_indices_in_range(
            conn,
            episode_id=episode.episode_id,
            sentences=sentences,
            start_sec=clip.start_sec,
            end_sec=clip.end_sec,
        )
        before_graduation = snapshot_graduation_state(
            conn, episode.episode_id, clip_indices
        )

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
        started_new_mpv = proc is None or proc.poll() is not None
        if started_new_mpv:
            proc, ipc_path = start_feed_mpv(
                video_path=episode.video_path,
                ass_path=episode.ass_path,
                display_ass_path=display_ass_path,
                start=clip.start_sec,
                end=clip.end_sec,
                session_id=session_id,
                events_path=events_path,
                feed_id=feed.feed_id,
                clip_index=clip_index,
                can_go_prev=can_go_prev,
            )
            if platform.system() == "Darwin" and mark_helper is None:
                mark_helper = start_modifier_mark_helper(ipc_path)
        else:
            switched = switch_feed_clip(
                ipc_path,
                video_path=episode.video_path,
                ass_path=episode.ass_path,
                display_ass_path=display_ass_path,
                start=clip.start_sec,
                end=clip.end_sec,
                events_path=events_path,
                feed_id=feed.feed_id,
                clip_index=clip_index,
                can_go_prev=can_go_prev,
                use_preload=use_preload,
                episode_num=episode.episode_num,
                episode_title=episode.title,
                progress_text=progress_text,
            )
            if not switched:
                print(
                    "Feed IPC switch did not land on the next clip; restarting mpv.",
                    file=sys.stderr,
                    flush=True,
                )
                if platform.system() == "Darwin":
                    mark_helper = start_modifier_mark_helper(ipc_path)
                close_feed_mpv(proc, ipc_path, mark_helper)
                mark_helper = None
                proc, ipc_path = start_feed_mpv(
                    video_path=episode.video_path,
                    ass_path=episode.ass_path,
                    display_ass_path=display_ass_path,
                    start=clip.start_sec,
                    end=clip.end_sec,
                    session_id=session_id,
                    events_path=events_path,
                    feed_id=feed.feed_id,
                    clip_index=clip_index,
                    can_go_prev=can_go_prev,
                )
        if proc is not None and proc.poll() is None and wait_feed_mpv_ipc(ipc_path):
            if started_new_mpv and progress_text:
                show_feed_progress_osd(ipc_path, progress_text)
            if preload_next is not None:
                next_index, next_clip = preload_next
                next_episode = resolve_episode(pool, next_clip.episode_num)
                next_display_ass_path = display_subtitle_path(
                    next_episode.ass_path,
                    resolved_subtitle_mode,
                )
                preload_feed_clip(
                    ipc_path,
                    video_path=next_episode.video_path,
                    ass_path=next_episode.ass_path,
                    display_ass_path=next_display_ass_path,
                    start=next_clip.start_sec,
                    end=next_clip.end_sec,
                    clip_index=next_index,
                    episode_num=next_episode.episode_num,
                    episode_title=next_episode.title,
                )
            else:
                clear_feed_preload(ipc_path)
        code, action = wait_feed_clip(proc, events_path)
    finally:
        mark_watcher.stop()

    clip_completed = should_commit_feed_clip(action, code)
    if clip_completed:
        record_clip_played(pool_id, feed.feed_id, clip_index, events_path)
    try:
        ingest_session_events(
            events_path=events_path,
            session_id=session_id,
            episode_id=episode.episode_id,
            ass_path=episode.ass_path,
        )
    except Exception:
        pass
    if clip_completed:
        with connect() as conn:
            after_graduation = snapshot_graduation_state(
                conn, episode.episode_id, clip_indices
            )
        new_graduations = count_new_graduations(before_graduation, after_graduation)
        if (
            new_graduations > 0
            and proc is not None
            and proc.poll() is None
            and ipc_path.exists()
        ):
            mpv_ipc_show_text(
                ipc_path,
                f"🎓 本段 {new_graduations} 句出师 · 继续",
                2500,
            )
    return code, action, proc, mark_helper


def main() -> int:
    install_signal_handlers()
    parser = argparse.ArgumentParser(description="Play the rolling recommendation feed")
    parser.add_argument("--pool", default="bcs-s04")
    # `--slot` kept for backward compat with launchd / shortcuts; ignored.
    parser.add_argument("--slot", default="daily")
    parser.add_argument("--subtitle-mode", choices=["english", "none"], default=None)
    args = parser.parse_args()

    lock_handle = acquire_play_feed_lock()
    if lock_handle is None:
        print("Another feed playback is already running.", file=sys.stderr)
        return 1

    try:
        return run_feed(args.pool, subtitle_mode=args.subtitle_mode)
    except Exception:
        traceback.print_exc()
        try:
            close_feed_mpv(None, FEED_MPV_IPC, None)
        except Exception:
            pass
        sys.stdout.flush()
        sys.stderr.flush()
        return 1
    finally:
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
        lock_handle.close()


def run_feed(pool_id: str, *, subtitle_mode: str | None = None) -> int:
    ensure_today_feed(pool_id)
    loaded = get_unplayed_for_play(pool_id)
    if not loaded:
        print("No clips in feed.", file=sys.stderr)
        return 1
    feed, playlist, today_played, today_total = loaded
    if not playlist:
        print("Today's feed clips are all played. Click 重新生成 on the dashboard for a fresh list.")
        return 0

    print(
        f"Playing rolling feed ({len(playlist)} unplayed of {today_total}, "
        f"{today_played} already done) — one player window",
        flush=True,
    )
    proc: subprocess.Popen | None = None
    mark_helper: subprocess.Popen | None = None
    ipc_path = FEED_MPV_IPC
    index = 0
    preloaded_clip_index: int | None = None
    finished_naturally = False
    try:
        while index < len(playlist):
            clip_index, clip = playlist[index]
            use_preload = (
                proc is not None
                and preloaded_clip_index is not None
                and preloaded_clip_index == clip_index
            )
            preload_next = playlist[index + 1] if index + 1 < len(playlist) else None
            print(
                f"[{index + 1}/{len(playlist)}] E{clip.episode_num:02d} "
                f"{clip.start_sec:.0f}-{clip.end_sec:.0f}s",
                flush=True,
            )
            progress_text = feed_progress_text(
                index + 1,
                len(playlist),
                today_pos=today_played + index + 1,
                today_total=today_total,
            )
            code, action, proc, mark_helper = play_feed_clip(
                pool_id,
                feed,
                clip,
                clip_index,
                proc,
                ipc_path,
                mark_helper,
                can_go_prev=index > 0,
                use_preload=use_preload,
                preload_next=preload_next,
                progress_text=progress_text,
                subtitle_mode=subtitle_mode,
            )
            print(f"Feed action: {action} (code={code})", flush=True)

            if index + 1 < len(playlist):
                preloaded_clip_index = playlist[index + 1][0]
            else:
                preloaded_clip_index = None

            if action in {"quit_all", "closed"}:
                print("Exited feed mode.")
                return 0
            if action == "remove_clip":
                abandon_clip(pool_id, feed.feed_id, clip_index)
                reloaded = get_unplayed_for_play(pool_id)
                if not reloaded:
                    return 0
                feed, playlist, today_played, today_total = reloaded
                index = 0
                preloaded_clip_index = None
                print("Removed clip from feed; playing next...")
                continue
            if action == "prev_clip":
                preloaded_clip_index = None
                if index > 0:
                    index -= 1
                    print("Previous video.")
                continue
            if code != 0 and action not in {"next_clip", "end"}:
                return code
            index += 1
        finished_naturally = True
    finally:
        if finished_naturally and proc is not None and proc.poll() is None:
            completion_msg = feed_completion_text(len(playlist))
            if ipc_path.exists():
                mpv_ipc_show_text(ipc_path, completion_msg, COMPLETION_OSD_MS)
                time.sleep(COMPLETION_OSD_MS / 1000.0)
        close_feed_mpv(proc, ipc_path, mark_helper)

    print("Feed finished.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
