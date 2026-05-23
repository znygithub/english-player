"""Feed composer: three-queue selection, interleaving, anti-repetition, cold start.

Replaces the simple urgency-sorted selection in feed.py with:
- Three queues: Urgent (R<0.7), Due (0.7≤R<0.85), Near-due (0.85≤R<0.92)
- Episode interleaving for transfer generalization
- Multi-level cooldown (per-clip, per-episode, per-week)
- Cold start backfill for sparse memory pools
"""

from __future__ import annotations

import random
import sqlite3
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from itertools import cycle
from pathlib import Path

from scheduler import (
    CLIPS_PER_SLOT,
    COOLDOWN_SAME_CLIP_DAYS,
    R_DUE,
    R_NEAR_DUE,
    R_URGENT,
    SAME_EPISODE_MAX_PER_FEED,
    WEEKLY_CAP_PER_SENTENCE,
    days_since,
    priority_score,
    retrievability,
)


def compose_feed(
    conn: sqlite3.Connection,
    pool_id: str,
    slot: str,
    count: int = CLIPS_PER_SLOT,
) -> list[dict]:
    """Select and interleave feed candidates from the three-queue system.

    Returns a list of dicts with keys:
        episode_id, sentence_idx, priority, queue, stability_days,
        difficulty, importance, retrievability_value, elapsed_days
    """
    candidates = _load_candidates(conn, pool_id)
    if not candidates:
        return []

    # Apply cooldown filters
    candidates = _apply_cooldowns(conn, pool_id, candidates)

    # Partition into three queues
    urgent = [c for c in candidates if c["queue"] == "urgent"]
    due = [c for c in candidates if c["queue"] == "due"]
    near_due = [c for c in candidates if c["queue"] == "near_due"]

    # Sort each queue by priority descending
    urgent.sort(key=lambda c: c["priority"], reverse=True)
    due.sort(key=lambda c: c["priority"], reverse=True)
    near_due.sort(key=lambda c: c["priority"], reverse=True)

    # Selection rules
    selected: list[dict] = []

    # Slot-specific preferences
    if slot == "evening":
        # Evening: allow urgent queue (sleep consolidation)
        max_urgent = min(3, len(urgent))
    else:
        # Noon: prioritize due queue (spacing effect)
        max_urgent = min(2, len(urgent))

    # 1. Take from Urgent (capped)
    for c in urgent[:max_urgent]:
        if len(selected) >= count:
            break
        if _episode_count(selected, c["episode_id"]) < SAME_EPISODE_MAX_PER_FEED:
            selected.append(c)

    # 2. Fill from Due (prioritize different episodes)
    for c in due:
        if len(selected) >= count:
            break
        if _episode_count(selected, c["episode_id"]) < SAME_EPISODE_MAX_PER_FEED:
            selected.append(c)

    # 3. Fill from Near-due
    for c in near_due:
        if len(selected) >= count:
            break
        if _episode_count(selected, c["episode_id"]) < SAME_EPISODE_MAX_PER_FEED:
            selected.append(c)

    # Interleave by episode
    if len(selected) > 1:
        selected = _interleave_by_episode(selected)

    return selected[:count]


def _load_candidates(conn: sqlite3.Connection, pool_id: str) -> list[dict]:
    """Load all non-retired sentences from memory_v2 that have been seen >= 12h ago."""
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=12)).isoformat()

    rows = conn.execute(
        """
        SELECT m.*
        FROM sentence_memory_v2 m
        JOIN episodes e ON e.id = m.episode_id
        WHERE e.pool_id = ?
          AND m.retired = 0
          AND m.importance > 0
          AND m.first_seen_at IS NOT NULL
          AND m.first_seen_at <= ?
        """,
        (pool_id, cutoff),
    ).fetchall()

    candidates = []
    for row in rows:
        last_exposure = row["last_feed_at"] or row["last_watch_at"] or row["first_seen_at"]
        elapsed = days_since(last_exposure)
        s = float(row["stability_days"])
        d = float(row["difficulty"])
        imp = float(row["importance"])
        r = retrievability(elapsed, s)

        # Classify into queue
        if r < R_URGENT:
            queue = "urgent"
        elif r < R_DUE:
            queue = "due"
        elif r < R_NEAR_DUE:
            queue = "near_due"
        else:
            continue  # Not yet due, skip

        pri = priority_score(
            imp,
            s,
            elapsed,
            d,
            mark_count=int(row["mark_count"] or 0),
            watch_replay_count=int(row["watch_replay_count"] or 0),
            consecutive_clean_passes=int(row["consecutive_clean_passes"] or 0),
        )

        candidates.append({
            "episode_id": row["episode_id"],
            "sentence_idx": int(row["sentence_idx"]),
            "priority": pri,
            "queue": queue,
            "stability_days": s,
            "difficulty": d,
            "importance": imp,
            "mark_count": int(row["mark_count"] or 0),
            "watch_replay_count": int(row["watch_replay_count"] or 0),
            "retrievability_value": r,
            "elapsed_days": elapsed,
        })

    return candidates


def _apply_cooldowns(
    conn: sqlite3.Connection,
    pool_id: str,
    candidates: list[dict],
) -> list[dict]:
    """Filter out candidates that violate cooldown constraints."""
    # Same clip cooldown: check last feed_at within COOLDOWN_SAME_CLIP_DAYS
    cutoff_days = COOLDOWN_SAME_CLIP_DAYS
    now = datetime.now(timezone.utc)
    cutoff_ts = (now - timedelta(days=cutoff_days)).isoformat()

    # Get recently fed sentences
    recent_rows = conn.execute(
        """
        SELECT fc.episode_id, fc.anchor_sentence_idx, fc.played_at
        FROM feed_clips fc
        JOIN feeds f ON f.id = fc.feed_id
        WHERE f.pool_id = ?
          AND fc.played_at IS NOT NULL
          AND fc.played_at >= ?
        """,
        (pool_id, cutoff_ts),
    ).fetchall()

    recent_set = {
        (r["episode_id"], int(r["anchor_sentence_idx"]))
        for r in recent_rows
        if r["anchor_sentence_idx"] is not None
    }

    # Weekly cap: count plays in last 7 days
    week_cutoff = (now - timedelta(days=7)).isoformat()
    week_rows = conn.execute(
        """
        SELECT fc.episode_id, fc.anchor_sentence_idx, COUNT(*) as cnt
        FROM feed_clips fc
        JOIN feeds f ON f.id = fc.feed_id
        WHERE f.pool_id = ?
          AND fc.played_at IS NOT NULL
          AND fc.played_at >= ?
          AND fc.anchor_sentence_idx IS NOT NULL
        GROUP BY fc.episode_id, fc.anchor_sentence_idx
        """,
        (pool_id, week_cutoff),
    ).fetchall()

    weekly_counts = {
        (r["episode_id"], int(r["anchor_sentence_idx"])): int(r["cnt"])
        for r in week_rows
    }

    filtered = []
    for c in candidates:
        key = (c["episode_id"], c["sentence_idx"])
        # Skip if played too recently
        if key in recent_set:
            continue
        # Skip if weekly cap reached
        if weekly_counts.get(key, 0) >= WEEKLY_CAP_PER_SENTENCE:
            continue
        filtered.append(c)

    return filtered


def _episode_count(selected: list[dict], episode_id: str) -> int:
    return sum(1 for c in selected if c["episode_id"] == episode_id)


def _interleave_by_episode(clips: list[dict]) -> list[dict]:
    """Round-robin interleave clips from different episodes."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for c in clips:
        groups[c["episode_id"]].append(c)

    # Sort groups by max priority (most important episode first)
    sorted_keys = sorted(groups.keys(), key=lambda k: groups[k][0]["priority"], reverse=True)

    result: list[dict] = []
    iterators = [iter(groups[k]) for k in sorted_keys]
    active = list(range(len(iterators)))

    while active and len(result) < len(clips):
        next_active = []
        for i in active:
            try:
                item = next(iterators[i])
                result.append(item)
            except StopIteration:
                continue
            else:
                next_active.append(i)
        active = next_active

    return result


def cold_start_candidates(
    conn: sqlite3.Connection,
    pool_id: str,
    count: int = CLIPS_PER_SLOT,
) -> list[dict]:
    """Generate exploration candidates when memory pool is sparse.

    Returns dicts compatible with compose_feed output format, with queue='explore'.
    """
    from subtitle_parser import load_or_parse_sentences

    rows = conn.execute(
        "SELECT * FROM episodes WHERE pool_id = ? ORDER BY episode_num",
        (pool_id,),
    ).fetchall()
    if not rows:
        return []

    rng = random.Random(date.today().isoformat() + pool_id)
    picks = list(rows)
    rng.shuffle(picks)

    candidates = []
    for row in picks:
        if len(candidates) >= count * 2:
            break
        sentences = load_or_parse_sentences(Path(row["ass_path"]))
        # Pick sentences past the intro (>120s) that are short enough
        eligible = [s for s in sentences if s.start >= 120 and (s.end - s.start) <= 8]
        if not eligible:
            continue
        anchor = rng.choice(eligible)
        candidates.append({
            "episode_id": row["id"],
            "sentence_idx": anchor.idx,
            "priority": 0.0,
            "queue": "explore",
            "stability_days": 0.5,
            "difficulty": 0.5,
            "importance": 0.0,
            "retrievability_value": 1.0,
            "elapsed_days": 0.0,
        })

    return candidates[:count]


def memory_pool_size(conn: sqlite3.Connection, pool_id: str) -> int:
    """Count active (non-retired, with importance) sentences in memory_v2."""
    row = conn.execute(
        """
        SELECT COUNT(*) FROM sentence_memory_v2 m
        JOIN episodes e ON e.id = m.episode_id
        WHERE e.pool_id = ? AND m.retired = 0 AND m.importance > 0
        """,
        (pool_id,),
    ).fetchone()
    return int(row[0]) if row else 0
