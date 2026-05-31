#!/usr/bin/env python3
"""Play Phrase Loop cards sequentially in one mpv window."""

from __future__ import annotations

import argparse
import fcntl
import os
import subprocess
import sys
import time
from pathlib import Path

from library import load_pool, resolve_episode
from paths import DATA_DIR, LOGS_DIR, SESSIONS_DIR, ensure_data_dirs
from phrase_loops import PhraseLoop, phrase_loop_by_slug, phrase_loops_for_pool
from play import (
    FEED_MPV_IPC,
    build_phrase_data_file,
    close_feed_mpv,
    start_feed_mpv,
    switch_feed_clip,
    wait_feed_clip,
    wait_feed_mpv_ipc,
)

PHRASE_FEED_LOCK = DATA_DIR / "phrase_feed.lock"
PHRASE_FEED_LOG = LOGS_DIR / "phrase_feed.log"


def _process_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _read_lock_pid() -> int | None:
    if not PHRASE_FEED_LOCK.exists():
        return None
    first_line = PHRASE_FEED_LOCK.read_text(encoding="utf-8").splitlines()
    if not first_line:
        return None
    try:
        return int(first_line[0].strip())
    except ValueError:
        return None


def phrase_feed_running() -> bool:
    ensure_data_dirs()
    handle = PHRASE_FEED_LOCK.open("a+")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        pid = _read_lock_pid()
        if pid is None or not _process_alive(pid):
            PHRASE_FEED_LOCK.unlink(missing_ok=True)
        return False
    except BlockingIOError:
        return True
    finally:
        handle.close()


def acquire_phrase_feed_lock():
    ensure_data_dirs()
    handle = PHRASE_FEED_LOCK.open("w")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        stale_pid = _read_lock_pid()
        if stale_pid is not None and not _process_alive(stale_pid):
            PHRASE_FEED_LOCK.unlink(missing_ok=True)
            return acquire_phrase_feed_lock()
        return None
    handle.truncate()
    handle.write(f"{os.getpid()}\n{Path(__file__).resolve()}\n")
    handle.flush()
    return handle


def progress_text(index: int, total: int, phrase: PhraseLoop) -> str:
    return f"Phrase {index}/{total} · E{phrase.episode_num:02d} · ↓ 下一条 · ↑ 上一条 · ESC 退出"


def phrase_data_for(pool: dict, phrase: PhraseLoop) -> Path:
    episode = resolve_episode(pool, phrase.episode_num)
    return build_phrase_data_file(
        ass_path=episode.ass_path,
        loop_start=phrase.loop_start,
        loop_end=phrase.loop_end,
        focus_start=phrase.focus_start,
        focus_end=phrase.focus_end,
        phrase_text=phrase.phrase,
    )


def play_phrase(
    pool_id: str,
    pool: dict,
    phrases: list[PhraseLoop],
    index: int,
    proc: subprocess.Popen | None,
    ipc_path: Path,
) -> tuple[int, str, subprocess.Popen | None]:
    phrase = phrases[index]
    episode = resolve_episode(pool, phrase.episode_num)
    phrase_data_file = phrase_data_for(pool, phrase)
    events_path = SESSIONS_DIR / f"phrase-{os.getpid()}-{index}.jsonl"
    events_path.parent.mkdir(parents=True, exist_ok=True)
    events_path.write_text("", encoding="utf-8")

    text = progress_text(index + 1, len(phrases), phrase)
    if proc is None or proc.poll() is not None:
        proc, ipc_path = start_feed_mpv(
            video_path=episode.video_path,
            ass_path=episode.ass_path,
            display_ass_path=None,
            start=phrase.loop_start,
            end=None,
            session_id=f"phrase-{os.getpid()}-{index}",
            events_path=events_path,
            feed_id=f"phrase-{pool_id}",
            clip_index=index,
            can_go_prev=index > 0,
            phrase_data_file=phrase_data_file,
        )
        wait_feed_mpv_ipc(ipc_path)
    else:
        switch_feed_clip(
            ipc_path,
            video_path=episode.video_path,
            ass_path=episode.ass_path,
            display_ass_path=None,
            start=phrase.loop_start,
            end=None,
            events_path=events_path,
            feed_id=f"phrase-{pool_id}",
            clip_index=index,
            can_go_prev=index > 0,
            progress_text=text,
            phrase_data_file=phrase_data_file,
        )
    code, action = wait_feed_clip(proc, events_path)
    return code, action, proc


def run_phrase_feed(pool_id: str, start_slug: str | None = None) -> int:
    ensure_data_dirs()
    pool = load_pool(pool_id)
    phrases = list(phrase_loops_for_pool(pool_id))
    if not phrases:
        print(f"No Phrase Loop cards for {pool_id}.", file=sys.stderr)
        return 1
    index = 0
    if start_slug:
        found = next((i for i, item in enumerate(phrases) if item.slug == start_slug), None)
        if found is None:
            print(f"Phrase not found: {start_slug}", file=sys.stderr)
            return 1
        index = found

    print(f"Playing Phrase Loop feed ({len(phrases)} cards) — one mpv window")
    proc: subprocess.Popen | None = None
    ipc_path = FEED_MPV_IPC
    try:
        while 0 <= index < len(phrases):
            code, action, proc = play_phrase(pool_id, pool, phrases, index, proc, ipc_path)
            if action == "quit_all":
                return 0
            if action == "prev_clip":
                index = max(0, index - 1)
                continue
            if action in {"next_clip", "remove_clip"}:
                index += 1
                continue
            if code != 0:
                return code
            index += 1
        return 0
    finally:
        close_feed_mpv(proc, ipc_path, None)


def main() -> int:
    parser = argparse.ArgumentParser(description="Play Phrase Loop cards in mpv")
    parser.add_argument("--pool", default="bcs-s04")
    parser.add_argument("--start-slug")
    args = parser.parse_args()

    lock_handle = acquire_phrase_feed_lock()
    if lock_handle is None:
        print("Another phrase feed is already running.", file=sys.stderr)
        return 1
    try:
        return run_phrase_feed(args.pool, args.start_slug)
    finally:
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
        lock_handle.close()


if __name__ == "__main__":
    raise SystemExit(main())
