"""Rolling feed: a single event-driven queue per pool.

Replaces the noon/evening batched feed model. There is one "current" feed per
pool per day. It is regenerated reactively:

  - On manual trigger (CLI / dashboard button) → always regenerate.
  - On launchd tick → regenerate iff the user finished watching at least one
    clip and has been idle for `COOLDOWN_MINUTES`.
  - First open of a day with no feed → generate lazily.

Regeneration preserves unplayed clips (carryover) and appends fresh candidates
until the feed reaches `FEED_SIZE` total.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from db import connect, init_db, utc_now
from feed import (
    Clip,
    Feed,
    _candidates_to_clips,
    clips_from_scores,
    cold_start_clips,
    ensure_feed_schema,
    load_feed,
    save_feed,
)
from feed_composer import cold_start_candidates, compose_feed, memory_pool_size
from paths import FEEDS_DIR, ensure_data_dirs
from scheduler import COOLDOWN_MINUTES, FEED_SIZE

ROLLING_SLOT = "rolling"


def _today() -> str:
    return date.today().isoformat()


def _feed_id(pool_id: str, feed_date: str | None = None) -> str:
    return f"{pool_id}-{feed_date or _today()}-{ROLLING_SLOT}"


def load_current_feed(pool_id: str) -> Feed | None:
    """Load today's rolling feed if it exists."""
    init_db()
    with connect() as conn:
        ensure_feed_schema(conn)
        return load_feed(conn, pool_id, ROLLING_SLOT)


def should_regenerate(pool_id: str, *, cooldown_minutes: int = COOLDOWN_MINUTES) -> bool:
    """Decide whether the rolling feed needs an automatic refresh.

    True when:
      - No feed for today, OR
      - The user has played at least one clip since the last regenerate AND
        has been idle longer than `cooldown_minutes`.
    """
    init_db()
    now = datetime.now(timezone.utc)
    with connect() as conn:
        ensure_feed_schema(conn)
        feed_row = conn.execute(
            """
            SELECT id, generated_at FROM feeds
            WHERE pool_id = ? AND slot = ? AND feed_date = ?
            """,
            (pool_id, ROLLING_SLOT, _today()),
        ).fetchone()
        if not feed_row:
            return True

        last_played_row = conn.execute(
            """
            SELECT MAX(played_at) AS last_played
            FROM feed_clips
            WHERE feed_id = ? AND played_at IS NOT NULL
            """,
            (feed_row["id"],),
        ).fetchone()
        last_played = last_played_row["last_played"] if last_played_row else None
        if not last_played:
            return False

        generated_at = feed_row["generated_at"]
        if last_played <= generated_at:
            # No new activity since the last regeneration.
            return False

        last_played_dt = datetime.fromisoformat(last_played.replace("Z", "+00:00"))
        if last_played_dt.tzinfo is None:
            last_played_dt = last_played_dt.replace(tzinfo=timezone.utc)
        idle = now - last_played_dt
        return idle >= timedelta(minutes=cooldown_minutes)


def regenerate_current_feed(pool_id: str, *, feed_size: int = FEED_SIZE) -> Feed:
    """Recompute the rolling feed.

    Strategy:
      1. Load existing feed for today (if any).
      2. Keep all unplayed clips (carryover).
      3. Compose new candidates from the three-queue system + cold start.
      4. Dedupe against carried-over clips and append until size == feed_size.
      5. Persist; this drops played clips (their state already lives in
         sentence_memory_v2).
    """
    ensure_data_dirs()
    init_db()
    feed_date = _today()
    fid = _feed_id(pool_id, feed_date)

    with connect() as conn:
        ensure_feed_schema(conn)

        existing = load_feed(conn, pool_id, ROLLING_SLOT, feed_date)
        carry: list[Clip] = []
        if existing:
            carry = _carryover_clips(conn, existing)

        seen_keys = {
            (c.episode_id, c.anchor_sentence_idx)
            for c in carry
            if c.anchor_sentence_idx is not None
        }

        new_clips = _fresh_candidates(conn, pool_id, feed_size, seen_keys)

        combined = carry + new_clips
        combined = combined[:feed_size]

        feed = Feed(
            feed_id=fid,
            pool_id=pool_id,
            slot=ROLLING_SLOT,
            feed_date=feed_date,
            generated_at=utc_now(),
            clips=combined,
        )
        save_feed(conn, feed)
        conn.commit()

    _write_feed_json(feed)
    return feed


def ensure_current_feed(pool_id: str) -> Feed:
    """Return today's feed, generating one lazily if missing."""
    existing = load_current_feed(pool_id)
    if existing is not None:
        return existing
    return regenerate_current_feed(pool_id)


def maybe_regenerate(pool_id: str) -> Feed | None:
    """Called by the launchd tick. Regenerate only if criteria met."""
    if not should_regenerate(pool_id):
        return None
    return regenerate_current_feed(pool_id)


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------

def _carryover_clips(conn: sqlite3.Connection, existing: Feed) -> list[Clip]:
    """Return clips from the existing feed that have NOT been played."""
    rows = conn.execute(
        """
        SELECT clip_index, played_at
        FROM feed_clips
        WHERE feed_id = ?
        ORDER BY clip_index
        """,
        (existing.feed_id,),
    ).fetchall()
    unplayed_idx = {r["clip_index"] for r in rows if not r["played_at"]}
    return [clip for i, clip in enumerate(existing.clips) if i in unplayed_idx]


def _fresh_candidates(
    conn: sqlite3.Connection,
    pool_id: str,
    feed_size: int,
    seen_keys: set[tuple[str, int | None]],
) -> list[Clip]:
    """Pull candidates from the v2 composer + cold start, deduped against seen_keys."""
    needed = feed_size  # we'll overshoot, then trim after dedupe

    # The composer/cold-start helpers cap by count; ask for FEED_SIZE so we
    # have plenty after deduplication and overlap rejection.
    pool_size = memory_pool_size(conn, pool_id)
    v2_candidates = compose_feed(conn, pool_id, ROLLING_SLOT, count=needed)
    if pool_size < 5 or len(v2_candidates) < needed:
        explore = cold_start_candidates(conn, pool_id, count=needed)
        existing_keys = {(c["episode_id"], c["sentence_idx"]) for c in v2_candidates}
        for c in explore:
            key = (c["episode_id"], c["sentence_idx"])
            if key not in existing_keys:
                v2_candidates.append(c)
                existing_keys.add(key)

    # Filter out anything already carried over.
    v2_filtered = [
        c for c in v2_candidates
        if (c["episode_id"], c["sentence_idx"]) not in seen_keys
    ]

    clips = _candidates_to_clips(conn, pool_id, v2_filtered)

    # Final fallback: legacy urgency path + cold start
    if not clips:
        legacy = clips_from_scores(conn, pool_id)
        if len(legacy) < needed:
            for cs in cold_start_clips(conn, pool_id):
                if all(
                    not (c.episode_id == cs.episode_id
                         and c.anchor_sentence_idx == cs.anchor_sentence_idx)
                    for c in legacy
                ):
                    legacy.append(cs)
                if len(legacy) >= needed:
                    break
        clips = [
            c for c in legacy
            if (c.episode_id, c.anchor_sentence_idx) not in seen_keys
        ]

    return clips[:needed]


def _write_feed_json(feed: Feed) -> None:
    payload = {
        "feed_id": feed.feed_id,
        "slot": feed.slot,
        "feed_date": feed.feed_date,
        "generated_at": feed.generated_at,
        "clips": [asdict(c) for c in feed.clips],
    }
    out = FEEDS_DIR / f"{feed.feed_id}.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
