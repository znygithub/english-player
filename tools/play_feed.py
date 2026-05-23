#!/usr/bin/env python3
"""Play the rolling recommendation feed sequentially."""

from __future__ import annotations

import argparse
import fcntl
import os
import platform
import subprocess
import sys
from pathlib import Path

from feed import remove_clip_from_feed
from paths import DATA_DIR, LOGS_DIR, ensure_data_dirs
from play import play_episode
from rolling_feed import ROLLING_SLOT, ensure_current_feed, load_current_feed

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
    pid = _read_lock_pid()
    if pid is not None and _process_alive(pid):
        return True

    ensure_data_dirs()
    handle = PLAY_FEED_LOCK.open("a+")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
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

    print(f"Playing rolling feed ({len(feed.clips)} clips)")
    index = 0
    while True:
        feed = load_current_feed(pool_id) or feed
        if index >= len(feed.clips):
            break

        clip = feed.clips[index]
        print(
            f"[{index + 1}/{len(feed.clips)}] E{clip.episode_num:02d} "
            f"{clip.start_sec:.0f}-{clip.end_sec:.0f}s"
        )
        code, action = play_episode(
            pool_id,
            clip.episode_num,
            clip.start_sec,
            clip.end_sec,
            feed_mode=True,
            feed_id=feed.feed_id,
            clip_index=index,
        )

        if action == "quit_all":
            print("Exited feed mode.")
            return 0
        if action == "remove_clip":
            remove_clip_from_feed(pool_id, ROLLING_SLOT, index)
            print("Removed clip from feed; playing next...")
            continue
        if code != 0 and action != "next_clip":
            return code
        index += 1

    print("Feed finished.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
