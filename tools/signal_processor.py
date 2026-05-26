"""Signal processor: extract grades from feed JSONL, compute initial difficulty,
update sentence_memory_v2 and feed_clips annotations.

This module handles:
1. Processing watch session events to establish initial difficulty
2. Processing feed playback events to infer grades and update memory
3. Annotating feed_clips with grade/replay/snapshot data
"""

from __future__ import annotations

import json
from pathlib import Path

from db import (
    apply_heard_indices,
    connect,
    get_memory_v2,
    record_feed_review_v2,
    retire_sentence,
    upsert_memory_v2_on_watch,
    utc_now,
)
from scheduler import (
    days_since,
    infer_grade,
    retrievability,
)


def process_watch_signals(
    conn,
    *,
    episode_id: str,
    events_path: Path,
    sentences,
) -> None:
    """Process a watch session's events and update sentence_memory_v2.

    Aggregates replay counts per sentence, then writes initial difficulty
    or updates existing memory entries.
    """
    from subtitle_parser import sentence_at_time

    if not events_path.exists():
        return

    # Aggregate replay counts and marks per sentence
    sentence_replays: dict[int, int] = {}
    sentence_marks: dict[int, int] = {}

    for line in events_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        payload = json.loads(line)
        event_type = payload["type"]
        time_pos = payload.get("time_pos")
        sentence_idx = payload.get("sentence_idx")

        if sentence_idx is None and time_pos is not None and event_type in {
            "replay", "prev_sentence", "manual_mark"
        }:
            sentence_idx = sentence_at_time(sentences, float(time_pos))

        if sentence_idx is None:
            continue
        sentence_idx = int(sentence_idx)

        if event_type in ("replay", "prev_sentence"):
            sentence_replays[sentence_idx] = sentence_replays.get(sentence_idx, 0) + 1
        elif event_type == "manual_mark":
            sentence_marks[sentence_idx] = sentence_marks.get(sentence_idx, 0) + 1

    now = utc_now()

    # Update v2 for each replayed sentence (skip those also marked this session)
    for idx, replay_count in sentence_replays.items():
        if idx in sentence_marks:
            continue
        upsert_memory_v2_on_watch(
            conn,
            episode_id=episode_id,
            sentence_idx=idx,
            event_type="replay",
            replay_count=replay_count,
            mark_count=0,
            at=now,
        )

    # Marked sentences include their session replay count
    for idx, mark_count in sentence_marks.items():
        replay_count = sentence_replays.get(idx, 0)
        upsert_memory_v2_on_watch(
            conn,
            episode_id=episode_id,
            sentence_idx=idx,
            event_type="manual_mark",
            replay_count=replay_count,
            mark_count=mark_count,
            at=now,
        )


def process_feed_clip_signals(
    conn,
    *,
    episode_id: str,
    anchor_sentence_idx: int,
    events_path: Path,
    clip_start_sec: float,
    clip_end_sec: float,
    feed_id: str,
    clip_index: int,
) -> str:
    """Process a feed clip's playback events, infer grade, update memory.

    Returns the inferred grade string.
    """
    from pathlib import Path

    from coverage import heard_indices_from_events
    from subtitle_parser import load_or_parse_sentences

    replay_count = _count_replays_in_clip(events_path, clip_start_sec, clip_end_sec)
    grade = infer_grade(replay_count)
    now = utc_now()

    ep = conn.execute(
        "SELECT ass_path FROM episodes WHERE id = ?", (episode_id,)
    ).fetchone()
    heard_in_clip: set[int] = set()
    if ep:
        sentences = load_or_parse_sentences(Path(ep["ass_path"]))
        if sentences:
            heard_in_clip = heard_indices_from_events(
                events_path,
                sentences,
                clip_start=clip_start_sec,
                clip_end=clip_end_sec,
            )
            if heard_in_clip:
                apply_heard_indices(
                    conn,
                    episode_id=episode_id,
                    heard_indices=heard_in_clip,
                    at=now,
                )

    record_feed_review_v2(
        conn,
        episode_id=episode_id,
        sentence_idx=anchor_sentence_idx,
        grade=grade,
        replay_count=replay_count,
        at=now,
    )

    # Annotate feed_clips with snapshot data
    row = get_memory_v2(conn, episode_id, anchor_sentence_idx)
    d_at_play = float(row["difficulty"]) if row else 0.5
    s_at_play = float(row["stability_days"]) if row else 0.5
    last_exposure = None
    if row:
        last_exposure = row["last_feed_at"] or row["last_watch_at"] or row["first_seen_at"]
    elapsed = days_since(last_exposure)
    r_at_play = retrievability(elapsed, s_at_play)

    conn.execute(
        """
        UPDATE feed_clips
        SET grade = ?,
            replay_count = ?,
            difficulty_at_play = ?,
            stability_at_play = ?,
            retrievability_at_play = ?
        WHERE feed_id = ? AND clip_index = ?
        """,
        (grade, replay_count, d_at_play, s_at_play, r_at_play, feed_id, clip_index),
    )

    return grade


def process_feed_clip_retired(
    conn,
    *,
    episode_id: str,
    anchor_sentence_idx: int,
    feed_id: str,
    clip_index: int,
) -> None:
    """Handle ESC×2 (remove_clip): mark sentence as retired."""
    retire_sentence(conn, episode_id, anchor_sentence_idx)
    conn.execute(
        """
        UPDATE feed_clips
        SET grade = 'retired'
        WHERE feed_id = ? AND clip_index = ?
        """,
        (feed_id, clip_index),
    )


def _count_replays_in_clip(
    events_path: Path,
    clip_start_sec: float,
    clip_end_sec: float,
) -> int:
    """Count replay events (Enter/←) that occurred during a clip's time range."""
    if not events_path.exists():
        return 0

    count = 0
    for line in events_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        payload = json.loads(line)
        if payload["type"] not in ("replay", "prev_sentence"):
            continue
        time_pos = payload.get("time_pos")
        if time_pos is not None:
            t = float(time_pos)
            if clip_start_sec <= t <= clip_end_sec:
                count += 1
        else:
            # If no time_pos, count all replays (feed mode only has one clip)
            count += 1
    return count
