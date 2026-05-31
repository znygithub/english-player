"""Slim feed/clip dataclasses + schema helpers.

The actual recommendation logic lives in `recommender.py`. This file:
- Owns the `feeds` / `feed_clips` schema.
- Defines `Clip` and `Feed` dataclasses used across the codebase.
- Exposes basic load/save helpers.

Historical helpers that have been removed (intentionally, see tech-doc):
  clips_from_scores, cold_start_clips, select_clips, _candidates_to_clips,
  region_from_indices, sentence_urgency_scores, recent_feed_penalty,
  due_sentence_count, mark_clip_played, remove_clip_from_feed, ensure_today_feeds.

`mark_clip_played` and `remove_clip_from_feed` moved to `daily_feed.py` so
they can drive the new status machine in one place.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from db import ensure_feed_clip_columns
from subtitle_parser import Sentence


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------


@dataclass
class Clip:
    episode_id: str
    episode_num: int
    episode_title: str
    video_path: str
    ass_path: str
    start_sec: float
    end_sec: float
    duration_sec: float
    preview_text: str
    # JSON-encoded list of sentence indices that are "reviewing" inside this clip.
    review_indices: list[int] = field(default_factory=list)
    # Optional weight cache for sorting.
    score: float = 0.0
    # 0 = within today's daily goal; 1 = added via「复习更多」extra batch.
    is_extra: int = 0
    # Convenience anchor (highest-weight review index) — kept for back-compat.
    anchor_sentence_idx: int | None = None


@dataclass
class Feed:
    feed_id: str
    pool_id: str
    feed_date: str
    daily_goal: int
    generated_at: str
    clips: list[Clip]


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


def ensure_feed_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS feeds (
            id TEXT PRIMARY KEY,
            pool_id TEXT NOT NULL,
            slot TEXT NOT NULL DEFAULT 'daily',
            feed_date TEXT NOT NULL,
            daily_goal INTEGER NOT NULL DEFAULT 30,
            generated_at TEXT NOT NULL,
            UNIQUE(pool_id, feed_date)
        );

        CREATE TABLE IF NOT EXISTS feed_clips (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            feed_id TEXT NOT NULL REFERENCES feeds(id),
            clip_index INTEGER NOT NULL,
            episode_id TEXT NOT NULL,
            start_sec REAL NOT NULL,
            end_sec REAL NOT NULL,
            score REAL NOT NULL DEFAULT 0,
            preview_text TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL DEFAULT 'reviewing',
            played_at TEXT,
            anchor_sentence_idx INTEGER,
            review_indices TEXT,
            is_extra INTEGER NOT NULL DEFAULT 0
        );
        """
    )
    # Legacy databases may be missing some columns.
    existing = {row[1] for row in conn.execute("PRAGMA table_info(feeds)")}
    for col, ddl in (
        ("daily_goal", "INTEGER NOT NULL DEFAULT 30"),
        ("slot", "TEXT NOT NULL DEFAULT 'daily'"),
    ):
        if col not in existing:
            conn.execute(f"ALTER TABLE feeds ADD COLUMN {col} {ddl}")
    ensure_feed_clip_columns(conn)


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


def _serialize_review_indices(indices: list[int]) -> str:
    return json.dumps(sorted({int(i) for i in indices}))


def _deserialize_review_indices(payload: str | None) -> list[int]:
    if not payload:
        return []
    try:
        return [int(x) for x in json.loads(payload)]
    except (json.JSONDecodeError, TypeError, ValueError):
        return []


def save_feed(conn: sqlite3.Connection, feed: Feed) -> None:
    played_by_anchor: dict[tuple[str, int], str] = {}
    rows = conn.execute(
        """
        SELECT episode_id, anchor_sentence_idx, played_at
        FROM feed_clips
        WHERE feed_id = ? AND played_at IS NOT NULL
        """,
        (feed.feed_id,),
    ).fetchall()
    for row in rows:
        if row["anchor_sentence_idx"] is None:
            continue
        played_by_anchor[(row["episode_id"], int(row["anchor_sentence_idx"]))] = (
            row["played_at"]
        )

    conn.execute("DELETE FROM feed_clips WHERE feed_id = ?", (feed.feed_id,))
    conn.execute("DELETE FROM feeds WHERE id = ?", (feed.feed_id,))
    conn.execute(
        """
        INSERT INTO feeds (id, pool_id, slot, feed_date, daily_goal, generated_at)
        VALUES (?, ?, 'daily', ?, ?, ?)
        """,
        (feed.feed_id, feed.pool_id, feed.feed_date, feed.daily_goal, feed.generated_at),
    )
    for index, clip in enumerate(feed.clips):
        conn.execute(
            """
            INSERT INTO feed_clips (
                feed_id, clip_index, episode_id, start_sec, end_sec,
                score, preview_text, source, anchor_sentence_idx,
                review_indices, is_extra
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'reviewing', ?, ?, ?)
            """,
            (
                feed.feed_id,
                index,
                clip.episode_id,
                clip.start_sec,
                clip.end_sec,
                clip.score,
                clip.preview_text,
                clip.anchor_sentence_idx,
                _serialize_review_indices(clip.review_indices),
                int(clip.is_extra),
            ),
        )

    for index, clip in enumerate(feed.clips):
        key = (clip.episode_id, clip.anchor_sentence_idx if clip.anchor_sentence_idx is not None else -1)
        played_at = played_by_anchor.get(key)
        if played_at:
            conn.execute(
                """
                UPDATE feed_clips SET played_at = ?
                WHERE feed_id = ? AND clip_index = ?
                """,
                (played_at, feed.feed_id, index),
            )


def feed_played_clip_count(conn: sqlite3.Connection, feed: Feed) -> int:
    row = conn.execute(
        """
        SELECT COUNT(*) AS n
        FROM feed_clips
        WHERE feed_id = ? AND played_at IS NOT NULL
        """,
        (feed.feed_id,),
    ).fetchone()
    return int(row["n"] if row else 0)


def load_feed(
    conn: sqlite3.Connection,
    pool_id: str,
    feed_date: str | None = None,
) -> Feed | None:
    feed_date = feed_date or date.today().isoformat()
    row = conn.execute(
        """
        SELECT * FROM feeds
        WHERE pool_id = ? AND feed_date = ?
        ORDER BY generated_at DESC
        LIMIT 1
        """,
        (pool_id, feed_date),
    ).fetchone()
    if not row:
        return None

    clip_rows = conn.execute(
        """
        SELECT fc.*, e.episode_num, e.title, e.video_path, e.ass_path
        FROM feed_clips fc
        JOIN episodes e ON e.id = fc.episode_id
        WHERE fc.feed_id = ?
        ORDER BY fc.clip_index
        """,
        (row["id"],),
    ).fetchall()

    clips = [
        Clip(
            episode_id=r["episode_id"],
            episode_num=int(r["episode_num"]),
            episode_title=r["title"],
            video_path=r["video_path"],
            ass_path=r["ass_path"],
            start_sec=float(r["start_sec"]),
            end_sec=float(r["end_sec"]),
            duration_sec=float(r["end_sec"]) - float(r["start_sec"]),
            preview_text=r["preview_text"] or "",
            score=float(r["score"] or 0.0),
            anchor_sentence_idx=(
                int(r["anchor_sentence_idx"])
                if r["anchor_sentence_idx"] is not None
                else None
            ),
            review_indices=_deserialize_review_indices(r["review_indices"]),
            is_extra=int(r["is_extra"] or 0),
        )
        for r in clip_rows
    ]
    daily_goal = int(row["daily_goal"] or 30) if "daily_goal" in row.keys() else 30
    return Feed(
        feed_id=row["id"],
        pool_id=row["pool_id"],
        feed_date=row["feed_date"],
        daily_goal=daily_goal,
        generated_at=row["generated_at"],
        clips=clips,
    )


# ---------------------------------------------------------------------------
# Misc helpers (kept because external code imports them)
# ---------------------------------------------------------------------------


def feed_unplayed_items(conn: sqlite3.Connection, feed: Feed) -> list[tuple[int, Clip]]:
    """Return (clip_index, clip) pairs for clips not yet played in this feed."""
    rows = conn.execute(
        """
        SELECT clip_index, played_at
        FROM feed_clips
        WHERE feed_id = ?
        ORDER BY clip_index
        """,
        (feed.feed_id,),
    ).fetchall()
    played = {int(r["clip_index"]) for r in rows if r["played_at"]}
    return [(i, clip) for i, clip in enumerate(feed.clips) if i not in played]


def active_memory_indices_in_range(
    conn: sqlite3.Connection,
    *,
    episode_id: str,
    sentences: list[Sentence],
    start_sec: float,
    end_sec: float,
) -> list[int]:
    """Return sentence indices currently 'reviewing' inside the time range."""
    if end_sec < start_sec:
        start_sec, end_sec = end_sec, start_sec
    overlapping = {
        s.idx for s in sentences if s.end >= start_sec and s.start <= end_sec
    }
    if not overlapping:
        return []
    rows = conn.execute(
        """
        SELECT sentence_idx
        FROM sentence_memory_v2
        WHERE episode_id = ?
          AND status = 'reviewing'
        """,
        (episode_id,),
    ).fetchall()
    return sorted(
        int(r["sentence_idx"]) for r in rows
        if int(r["sentence_idx"]) in overlapping
    )
