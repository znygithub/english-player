#!/usr/bin/env python3
"""Play the rolling recommendation feed sequentially."""

from __future__ import annotations

import argparse
import fcntl
import os
import platform
import subprocess
import sys
import uuid
from pathlib import Path

from db import connect, create_session, init_db
from feed import Clip, Feed, active_memory_indices_in_range, feed_unplayed_items, mark_clip_played, remove_clip_from_feed
from library import load_pool, resolve_episode
from paths import DATA_DIR, LOGS_DIR, SESSIONS_DIR, ensure_data_dirs
from play import (
    FEED_MPV_IPC,
    clear_feed_preload,
    close_feed_mpv,
    mpv_ipc_show_text,
    preload_feed_clip,
    start_feed_mpv,
    start_modifier_mark_helper,
    switch_feed_clip,
    wait_feed_clip,
    wait_feed_mpv_ipc,
)
from learning_progress import count_new_graduations, snapshot_graduation_state
from subtitle_parser import load_or_parse_sentences
from rolling_feed import ROLLING_SLOT, ensure_current_feed, load_current_feed
from session_ingest import ingest_session_events
from marks_export_watcher import MarksExportWatcher

PLAY_FEED_LOCK = DATA_DIR / "play_feed.lock"
PLAY_FEED_LOG = LOGS_DIR / "play_feed.log"


def _process_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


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
    handle = PLAY_FEED_LOCK.open("a+")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        pid = _read_lock_pid()
        if pid is None or not _process_alive(pid):
            PLAY_FEED_LOCK.unlink(missing_ok=True)
        return False
    except BlockingIOError:
        return True
    finally:
        handle.close()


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
) -> tuple[int, str, subprocess.Popen | None, subprocess.Popen | None]:
    """Play one feed clip in a shared mpv window (same position across clips)."""
    init_db()
    pool = load_pool(pool_id)
    episode = resolve_episode(pool, clip.episode_num)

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
        if proc is None or proc.poll() is not None:
            proc, ipc_path = start_feed_mpv(
                video_path=episode.video_path,
                ass_path=episode.ass_path,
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
            switch_feed_clip(
                ipc_path,
                video_path=episode.video_path,
                ass_path=episode.ass_path,
                start=clip.start_sec,
                end=clip.end_sec,
                events_path=events_path,
                feed_id=feed.feed_id,
                clip_index=clip_index,
                can_go_prev=can_go_prev,
                use_preload=use_preload,
                episode_num=episode.episode_num,
                episode_title=episode.title,
            )
        if proc is not None and proc.poll() is None and wait_feed_mpv_ipc(ipc_path):
            if preload_next is not None:
                next_index, next_clip = preload_next
                next_episode = resolve_episode(pool, next_clip.episode_num)
                preload_feed_clip(
                    ipc_path,
                    video_path=next_episode.video_path,
                    ass_path=next_episode.ass_path,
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

    ingest_session_events(
        events_path=events_path,
        session_id=session_id,
        episode_id=episode.episode_id,
        ass_path=episode.ass_path,
    )
    if action not in {"remove_clip", "prev_clip"}:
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
    if action not in {"remove_clip", "prev_clip"}:
        mark_clip_played(pool_id, feed.feed_id, clip_index, events_path)
    return code, action, proc, mark_helper


def main() -> int:
    parser = argparse.ArgumentParser(description="Play the rolling recommendation feed")
    parser.add_argument("--pool", default="bcs-s04")
    # `--slot` kept for backward compat with launchd / shortcuts; ignored.
    parser.add_argument("--slot", default=ROLLING_SLOT)
    args = parser.parse_args()

    lock_handle = acquire_play_feed_lock()
    if lock_handle is None:
        print("Another feed playback is already running.", file=sys.stderr)
        return 1

    try:
        return run_feed(args.pool)
    finally:
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
        lock_handle.close()


def run_feed(pool_id: str) -> int:
    feed = ensure_current_feed(pool_id)
    if not feed or not feed.clips:
        print("No clips in feed.", file=sys.stderr)
        return 1

    with connect() as conn:
        playlist = feed_unplayed_items(conn, feed)
    if not playlist:
        print("Today's feed clips are all played. Click 重新生成 on the dashboard for a fresh list.")
        return 0

    print(f"Playing rolling feed ({len(playlist)} clips) — one player window")
    proc: subprocess.Popen | None = None
    mark_helper: subprocess.Popen | None = None
    ipc_path = FEED_MPV_IPC
    index = 0
    preloaded_clip_index: int | None = None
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
                f"{clip.start_sec:.0f}-{clip.end_sec:.0f}s"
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
            )

            if index + 1 < len(playlist):
                preloaded_clip_index = playlist[index + 1][0]
            else:
                preloaded_clip_index = None

            if action == "quit_all":
                print("Exited feed mode.")
                return 0
            if action == "remove_clip":
                remove_clip_from_feed(pool_id, ROLLING_SLOT, clip_index)
                playlist.pop(index)
                feed = load_current_feed(pool_id) or feed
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
    finally:
        close_feed_mpv(proc, ipc_path, mark_helper)

    print("Feed finished.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
