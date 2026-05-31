"""One feed per pool per day. Replaces the old rolling_feed.py.

The user model: each day the dashboard shows a single feed driven by today's
`daily_goal`. It carries no state across days (spec Q6: 不迁移). Within a day:
  - `ensure_today_feed` returns the existing feed or builds a new one.
  - `regenerate_today_feed` rebuilds from scratch with current daily_goal,
    preserving the `played_at` of already-played clips.
  - `append_extra` adds another batch of `daily_goal` sentences (spec Q3) as
    `is_extra=1` clips when the user clicks「复习更多」.
  - `record_clip_played` writes `played_at` and lets the signal processor
    update clean_pass / status.
  - `abandon_clip` marks Delete'd clips as abandoned and removes them from the
    feed listing.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from datetime import date
from pathlib import Path

from db import (
    MASTERED_CLEAN_PASS_THRESHOLD,
    REVIEW_STATUS_ABANDONED,
    connect,
    get_daily_goal,
    get_memory_v2,
    init_db,
    set_review_status,
    utc_now,
)
from feed import (
    Clip,
    Feed,
    ensure_feed_schema,
    feed_unplayed_items,
    load_feed,
    save_feed,
)
from paths import FEEDS_DIR, ensure_data_dirs
from recommender import pack_top_n_into_clips


def _today() -> str:
    return date.today().isoformat()


def _feed_id(pool_id: str, feed_date: str | None = None) -> str:
    return f"{pool_id}-{feed_date or _today()}-daily"


def _write_feed_json(feed: Feed) -> None:
    payload = {
        "feed_id": feed.feed_id,
        "feed_date": feed.feed_date,
        "daily_goal": feed.daily_goal,
        "generated_at": feed.generated_at,
        "clips": [asdict(c) for c in feed.clips],
    }
    out = FEEDS_DIR / f"{feed.feed_id}.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# Read
# ---------------------------------------------------------------------------


def load_current_feed(pool_id: str) -> Feed | None:
    init_db()
    with connect() as conn:
        ensure_feed_schema(conn)
        return load_feed(conn, pool_id, _today())


# ---------------------------------------------------------------------------
# Build / regenerate
# ---------------------------------------------------------------------------


def build_today_feed(pool_id: str) -> Feed:
    """Rebuild the feed using the current daily_goal. Persists to DB + JSON."""
    ensure_data_dirs()
    init_db()
    feed_date = _today()
    fid = _feed_id(pool_id, feed_date)

    with connect() as conn:
        ensure_feed_schema(conn)
        daily_goal = get_daily_goal(conn, pool_id)
        clips, _ = pack_top_n_into_clips(conn, pool_id, daily_goal)

        feed = Feed(
            feed_id=fid,
            pool_id=pool_id,
            feed_date=feed_date,
            daily_goal=daily_goal,
            generated_at=utc_now(),
            clips=clips,
        )
        save_feed(conn, feed)
        conn.commit()
    _write_feed_json(feed)
    return feed


def regenerate_today_feed(pool_id: str) -> Feed:
    """Rebuild today's feed; keep `played_at` on already-played clips when
    they happen to be present in the new top N as well."""
    init_db()
    feed_date = _today()
    fid = _feed_id(pool_id, feed_date)

    with connect() as conn:
        ensure_feed_schema(conn)
        existing = load_feed(conn, pool_id, feed_date)
        played_by_anchor: dict[tuple[str, int], str] = {}
        if existing:
            rows = conn.execute(
                """
                SELECT episode_id, anchor_sentence_idx, played_at
                FROM feed_clips
                WHERE feed_id = ? AND played_at IS NOT NULL
                """,
                (existing.feed_id,),
            ).fetchall()
            for row in rows:
                if row["anchor_sentence_idx"] is None:
                    continue
                played_by_anchor[(row["episode_id"], int(row["anchor_sentence_idx"]))] = (
                    row["played_at"]
                )

        daily_goal = get_daily_goal(conn, pool_id)
        clips, _ = pack_top_n_into_clips(conn, pool_id, daily_goal)

        feed = Feed(
            feed_id=fid,
            pool_id=pool_id,
            feed_date=feed_date,
            daily_goal=daily_goal,
            generated_at=utc_now(),
            clips=clips,
        )
        save_feed(conn, feed)
        # Restore played_at where anchor matches across regenerations.
        for index, clip in enumerate(feed.clips):
            key = (clip.episode_id, clip.anchor_sentence_idx or -1)
            played_at = played_by_anchor.get(key)
            if played_at:
                conn.execute(
                    """
                    UPDATE feed_clips SET played_at = ?
                    WHERE feed_id = ? AND clip_index = ?
                    """,
                    (played_at, feed.feed_id, index),
                )
        conn.commit()
        feed = load_feed(conn, pool_id, feed_date) or feed
    _write_feed_json(feed)
    return feed


def ensure_today_feed(pool_id: str) -> Feed:
    existing = load_current_feed(pool_id)
    if existing is not None:
        return existing
    return build_today_feed(pool_id)


# ---------------------------------------------------------------------------
# 「复习更多」extra batch
# ---------------------------------------------------------------------------


def append_extra(pool_id: str, *, count: int | None = None) -> Feed:
    """Append another batch of clips (size = daily_goal or override `count`)
    as `is_extra=1`. Skips sentences already in today's feed."""
    ensure_data_dirs()
    init_db()
    feed_date = _today()
    fid = _feed_id(pool_id, feed_date)

    with connect() as conn:
        ensure_feed_schema(conn)
        existing = load_feed(conn, pool_id, feed_date)
        if existing is None:
            built = build_today_feed(pool_id)
            existing = built

        already = set()
        for clip in existing.clips:
            for idx in clip.review_indices:
                already.add((clip.episode_id, int(idx)))

        batch_size = count if count and count > 0 else get_daily_goal(conn, pool_id)
        new_clips, _ = pack_top_n_into_clips(
            conn,
            pool_id,
            batch_size,
            exclude_sentences=already,
        )

        if not new_clips:
            return existing

        next_index = len(existing.clips)
        from feed import _serialize_review_indices

        for offset, clip in enumerate(new_clips):
            conn.execute(
                """
                INSERT INTO feed_clips (
                    feed_id, clip_index, episode_id, start_sec, end_sec,
                    score, preview_text, source, anchor_sentence_idx,
                    review_indices, is_extra
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'reviewing', ?, ?, 1)
                """,
                (
                    fid,
                    next_index + offset,
                    clip.episode_id,
                    clip.start_sec,
                    clip.end_sec,
                    clip.score,
                    clip.preview_text,
                    clip.anchor_sentence_idx,
                    _serialize_review_indices(clip.review_indices),
                ),
            )
        conn.execute(
            "UPDATE feeds SET generated_at = ? WHERE id = ?",
            (utc_now(), fid),
        )
        conn.commit()
        refreshed = load_feed(conn, pool_id, feed_date) or existing
    _write_feed_json(refreshed)
    return refreshed


# ---------------------------------------------------------------------------
# Playback callbacks
# ---------------------------------------------------------------------------


def record_clip_played(
    pool_id: str,
    feed_id: str,
    clip_index: int,
    events_path: Path | None = None,
) -> None:
    """Mark a clip as played + run clean-pass updates for its review sentences."""
    from signal_processor import process_feed_clip

    init_db()
    now = utc_now()
    with connect() as conn:
        ensure_feed_schema(conn)
        row = conn.execute(
            """
            SELECT fc.*, f.pool_id
            FROM feed_clips fc
            JOIN feeds f ON f.id = fc.feed_id
            WHERE fc.feed_id = ? AND fc.clip_index = ? AND f.pool_id = ?
            """,
            (feed_id, clip_index, pool_id),
        ).fetchone()
        if not row or row["played_at"]:
            return

        process_feed_clip(
            conn,
            episode_id=row["episode_id"],
            clip_start_sec=float(row["start_sec"]),
            clip_end_sec=float(row["end_sec"]),
            review_indices_json=row["review_indices"],
            events_path=events_path,
            at=now,
        )

        conn.execute(
            """
            UPDATE feed_clips SET played_at = ?
            WHERE feed_id = ? AND clip_index = ?
            """,
            (now, feed_id, clip_index),
        )
        conn.commit()


def abandon_clip(
    pool_id: str,
    feed_id: str,
    clip_index: int,
) -> Feed | None:
    """Connected playback Delete: abandon all 'reviewing' sentences in this
    clip and remove it from the feed listing (re-index the rest)."""
    init_db()
    with connect() as conn:
        ensure_feed_schema(conn)
        feed = load_feed(conn, pool_id, _today())
        if not feed or clip_index < 0 or clip_index >= len(feed.clips):
            return feed

        clip = feed.clips[clip_index]
        for idx in clip.review_indices:
            row = get_memory_v2(conn, clip.episode_id, int(idx))
            if row is None or row["status"] != "reviewing":
                continue
            if int(row["clean_pass_count"] or 0) >= MASTERED_CLEAN_PASS_THRESHOLD:
                continue  # logically mastered — unaffected by Delete (spec §5.5)
            set_review_status(
                    conn,
                    episode_id=clip.episode_id,
                    sentence_idx=int(idx),
                    status=REVIEW_STATUS_ABANDONED,
                )

        feed.clips.pop(clip_index)
        save_feed(conn, feed)
        conn.commit()
    return feed
