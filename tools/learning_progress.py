"""Simple stats for the dashboard's「学习数据」tab + mastery helpers.

Logical「已掌握」= `status='reviewing' AND clean_pass_count >= 2` (Q12).
This module keeps the old function names so the rest of the codebase
(notify_feed, play_feed banner) keeps working.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from db import MASTERED_CLEAN_PASS_THRESHOLD, REVIEW_STATUS_REVIEWING
from subtitle_parser import load_or_parse_sentences

_REPLAY_EVENT_TYPES = ("replay", "prev_sentence")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _looks_like_subtitle_text(text: str) -> bool:
    t = text.strip()
    if len(t) < 2:
        return False
    if t.startswith("m ") and " l " in t:
        return False
    if "{\\" in t or "\\an" in t:
        return False
    return True


def _sentence_preview(
    conn: sqlite3.Connection,
    episode_id: str,
    sentence_idx: int,
    ass_path: str | None,
) -> tuple[str, str]:
    row = conn.execute(
        """
        SELECT sentence_en, sentence_zh FROM watch_events
        WHERE episode_id = ? AND sentence_idx = ? AND sentence_en IS NOT NULL
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (episode_id, sentence_idx),
    ).fetchone()
    if row and row["sentence_en"]:
        en = str(row["sentence_en"]).strip()
        if _looks_like_subtitle_text(en):
            zh = (row["sentence_zh"] or "").strip()
            return en, zh

    if ass_path:
        sentences = load_or_parse_sentences(Path(ass_path))
        if 0 <= sentence_idx < len(sentences):
            s = sentences[sentence_idx]
            return (s.text_en or "").strip(), (s.text_zh or "").strip()
    return "", ""


def is_mastered_row(row) -> bool:
    """A memory_v2 row counts as logically mastered (Q12)."""
    try:
        status = row["status"]
        clean = int(row["clean_pass_count"] or 0)
    except (KeyError, IndexError, TypeError):
        if isinstance(row, dict):
            status = row.get("status")
            clean = int(row.get("clean_pass_count") or 0)
        else:
            return False
    return status == REVIEW_STATUS_REVIEWING and clean >= MASTERED_CLEAN_PASS_THRESHOLD


# Back-compat alias (a few callers still import the old name).
is_graduated_row = is_mastered_row


def _week_since_iso() -> str:
    return (_utc_now() - timedelta(days=7)).isoformat()


def _count_memory_metric(
    conn: sqlite3.Connection,
    pool_id: str,
    *,
    column: str,
    threshold: int,
) -> int:
    row = conn.execute(
        f"""
        SELECT COUNT(*) AS n
        FROM sentence_memory_v2 m
        JOIN episodes e ON e.id = m.episode_id
        WHERE e.pool_id = ?
          AND COALESCE(m.{column}, 0) >= ?
        """,
        (pool_id, threshold),
    ).fetchone()
    return int(row["n"] or 0)


def _this_week_marked(conn: sqlite3.Connection, pool_id: str, since: str) -> int:
    row = conn.execute(
        """
        SELECT COUNT(*) AS n
        FROM (
            SELECT DISTINCT we.episode_id, we.sentence_idx
            FROM watch_events we
            JOIN episodes e ON e.id = we.episode_id
            JOIN sentence_memory_v2 m
              ON m.episode_id = we.episode_id AND m.sentence_idx = we.sentence_idx
            WHERE e.pool_id = ?
              AND we.event_type = 'manual_mark'
              AND we.created_at >= ?
              AND COALESCE(m.mark_count, 0) >= 1
              AND NOT EXISTS (
                SELECT 1 FROM watch_events we2
                WHERE we2.episode_id = we.episode_id
                  AND we2.sentence_idx = we.sentence_idx
                  AND we2.event_type = 'manual_mark'
                  AND we2.created_at < ?
              )
        )
        """,
        (pool_id, since, since),
    ).fetchone()
    return int(row["n"] or 0)


def _this_week_repeatedly_heard(conn: sqlite3.Connection, pool_id: str, since: str) -> int:
    placeholders = ",".join("?" * len(_REPLAY_EVENT_TYPES))
    row = conn.execute(
        f"""
        WITH replay_events AS (
            SELECT
                we.episode_id, we.sentence_idx, we.created_at,
                ROW_NUMBER() OVER (
                    PARTITION BY we.episode_id, we.sentence_idx
                    ORDER BY we.created_at
                ) AS rn
            FROM watch_events we
            JOIN episodes e ON e.id = we.episode_id
            WHERE e.pool_id = ?
              AND we.event_type IN ({placeholders})
              AND we.sentence_idx IS NOT NULL
        ),
        crossing AS (
            SELECT episode_id, sentence_idx, created_at AS crossed_at
            FROM replay_events
            WHERE rn = 2
        )
        SELECT COUNT(*) AS n
        FROM crossing c
        JOIN sentence_memory_v2 m
          ON m.episode_id = c.episode_id AND m.sentence_idx = c.sentence_idx
        WHERE c.crossed_at >= ?
          AND COALESCE(m.watch_replay_count, 0) >= 2
        """,
        (pool_id, *_REPLAY_EVENT_TYPES, since),
    ).fetchone()
    return int(row["n"] or 0)


def _this_week_reviewed(conn: sqlite3.Connection, pool_id: str, since: str) -> int:
    row = conn.execute(
        """
        SELECT COUNT(*) AS n
        FROM (
            SELECT DISTINCT fc.episode_id, fc.anchor_sentence_idx AS sentence_idx
            FROM feed_clips fc
            JOIN feeds f ON f.id = fc.feed_id
            JOIN sentence_memory_v2 m
              ON m.episode_id = fc.episode_id
             AND m.sentence_idx = fc.anchor_sentence_idx
            WHERE f.pool_id = ?
              AND fc.played_at IS NOT NULL
              AND fc.played_at >= ?
              AND fc.anchor_sentence_idx IS NOT NULL
              AND COALESCE(m.feed_replay_count, 0) >= 1
              AND NOT EXISTS (
                SELECT 1
                FROM feed_clips fc2
                JOIN feeds f2 ON f2.id = fc2.feed_id
                WHERE f2.pool_id = ?
                  AND fc2.episode_id = fc.episode_id
                  AND fc2.anchor_sentence_idx = fc.anchor_sentence_idx
                  AND fc2.played_at IS NOT NULL
                  AND fc2.played_at < ?
              )
        )
        """,
        (pool_id, since, pool_id, since),
    ).fetchone()
    return int(row["n"] or 0)


def load_simple_stats(conn: sqlite3.Connection, pool_id: str) -> dict[str, Any]:
    """Three simple counters for the 学习数据 tab."""
    since = _week_since_iso()
    return {
        "marked": {
            "total": _count_memory_metric(conn, pool_id, column="mark_count", threshold=1),
            "this_week": _this_week_marked(conn, pool_id, since),
        },
        "repeatedly_heard": {
            "total": _count_memory_metric(
                conn, pool_id, column="watch_replay_count", threshold=2
            ),
            "this_week": _this_week_repeatedly_heard(conn, pool_id, since),
        },
        "reviewed": {
            "total": _count_memory_metric(
                conn, pool_id, column="feed_replay_count", threshold=1
            ),
            "this_week": _this_week_reviewed(conn, pool_id, since),
        },
        "generated_at": _utc_now().strftime("%m-%d %H:%M"),
    }


# ---------------------------------------------------------------------------
# Mastery banner helpers (used by play_feed / notify_feed)
# ---------------------------------------------------------------------------


def mastered_rows_since(
    conn: sqlite3.Connection,
    pool_id: str,
    since: str,
    *,
    limit: int | None = None,
) -> list[sqlite3.Row]:
    sql = """
        SELECT m.episode_id, m.sentence_idx, m.last_feed_at,
               e.episode_num, e.title, e.ass_path
        FROM sentence_memory_v2 m
        JOIN episodes e ON e.id = m.episode_id
        WHERE e.pool_id = ?
          AND m.status = 'reviewing'
          AND COALESCE(m.clean_pass_count, 0) >= ?
          AND m.last_feed_at IS NOT NULL
          AND m.last_feed_at >= ?
        ORDER BY m.last_feed_at DESC
    """
    params: list[Any] = [pool_id, MASTERED_CLEAN_PASS_THRESHOLD, since]
    if limit is not None:
        sql += " LIMIT ?"
        params.append(limit)
    return conn.execute(sql, params).fetchall()


def _mastered_item(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    en, zh = _sentence_preview(
        conn,
        row["episode_id"],
        int(row["sentence_idx"]),
        row["ass_path"],
    )
    return {
        "episode_num": int(row["episode_num"]),
        "episode_title": row["title"],
        "sentence_en": en or "（暂无台词缓存）",
        "sentence_zh": zh,
        "learned_at": (row["last_feed_at"] or "")[:10],
    }


def graduations_today(conn: sqlite3.Connection, pool_id: str) -> list[dict[str, Any]]:
    today = _utc_now().date().isoformat()
    since = f"{today}T00:00:00+00:00"
    rows = mastered_rows_since(conn, pool_id, since)
    return [_mastered_item(conn, r) for r in rows]


def graduations_this_week(conn: sqlite3.Connection, pool_id: str) -> list[dict[str, Any]]:
    rows = mastered_rows_since(conn, pool_id, _week_since_iso())
    return [_mastered_item(conn, r) for r in rows]


def latest_graduation_today(conn: sqlite3.Connection, pool_id: str) -> dict[str, Any] | None:
    items = graduations_today(conn, pool_id)
    return items[0] if items else None


def snapshot_graduation_state(
    conn: sqlite3.Connection,
    episode_id: str,
    sentence_indices: list[int],
) -> dict[int, bool]:
    """Return {sentence_idx: was_mastered_before_clip}. Used by play_feed banner."""
    if not sentence_indices:
        return {}
    placeholders = ",".join("?" * len(sentence_indices))
    rows = conn.execute(
        f"""
        SELECT sentence_idx, status, clean_pass_count
        FROM sentence_memory_v2
        WHERE episode_id = ?
          AND sentence_idx IN ({placeholders})
        """,
        [episode_id, *sentence_indices],
    ).fetchall()
    state: dict[int, bool] = {idx: False for idx in sentence_indices}
    for row in rows:
        state[int(row["sentence_idx"])] = is_mastered_row(row)
    return state


def count_new_graduations(before: dict[int, bool], after: dict[int, bool]) -> int:
    count = 0
    for idx, was in before.items():
        if not was and after.get(idx):
            count += 1
    return count


# Back-compat name used in older notify_feed flows.
GRADUATION_MIN_CLEAN_PASSES = 2
GRADUATION_MIN_STABILITY_DAYS = 5.0
