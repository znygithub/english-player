"""Learning stats for dashboard progress tab and graduation helpers for notify/play_feed."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from subtitle_parser import load_or_parse_sentences

GRADUATION_MIN_CLEAN_PASSES = 2
GRADUATION_MIN_STABILITY_DAYS = 5.0

# Shared SQL fragment: rows that have graduated (出师).
GRADUATION_WHERE_SQL = """
    AND m.heard = 1
    AND (
      COALESCE(m.mark_count, 0) >= 1
      OR (COALESCE(m.watch_replay_count, 0) + COALESCE(m.feed_replay_count, 0)) >= 2
    )
    AND (
      COALESCE(m.consecutive_clean_passes, 0) >= ?
      OR COALESCE(m.stability_days, 0) >= ?
    )
"""

_REPLAY_EVENT_TYPES = ("replay", "prev_sentence")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_iso(iso: str | None) -> datetime | None:
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def _looks_like_subtitle_text(text: str) -> bool:
    t = text.strip()
    if len(t) < 2:
        return False
    # ASS vector drawing cached as dialogue (e.g. "m 200 -1 l 200 13 ...").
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


def is_graduated_row(row: sqlite3.Row | dict[str, Any]) -> bool:
    """Return True when a memory row meets 出师 criteria."""

    def val(key: str, default: int | float = 0) -> int | float:
        try:
            v = row[key]
        except (KeyError, IndexError, TypeError):
            v = row.get(key, default) if isinstance(row, dict) else default
        return default if v is None else v

    heard = int(val("heard", 0))
    if heard != 1:
        return False
    mark_count = int(val("mark_count", 0))
    watch_replay = int(val("watch_replay_count", 0))
    feed_replay = int(val("feed_replay_count", 0))
    clean = int(val("consecutive_clean_passes", 0))
    stability = float(val("stability_days", 0))
    struggled = mark_count >= 1 or (watch_replay + feed_replay) >= 2
    mastered = clean >= GRADUATION_MIN_CLEAN_PASSES or stability >= GRADUATION_MIN_STABILITY_DAYS
    return struggled and mastered


def _week_since_iso() -> str:
    return (_utc_now() - timedelta(days=7)).isoformat()


def _range_since_week() -> str:
    return _week_since_iso()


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
                we.episode_id,
                we.sentence_idx,
                we.created_at,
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
    """三指标看板的极简数据。"""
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


def _graduation_rows(
    conn: sqlite3.Connection,
    pool_id: str,
    *,
    since: str,
    limit: int | None = None,
) -> list[sqlite3.Row]:
    sql = f"""
        SELECT
            m.episode_id,
            m.sentence_idx,
            m.heard_at,
            e.episode_num,
            e.title,
            e.ass_path
        FROM sentence_memory_v2 m
        JOIN episodes e ON e.id = m.episode_id
        WHERE e.pool_id = ?
          AND m.retired = 0
          AND m.importance > 0
          {GRADUATION_WHERE_SQL}
          AND m.heard_at >= ?
        ORDER BY m.heard_at DESC
    """
    params: list[Any] = [
        pool_id,
        GRADUATION_MIN_CLEAN_PASSES,
        GRADUATION_MIN_STABILITY_DAYS,
        since,
    ]
    if limit is not None:
        sql += " LIMIT ?"
        params.append(limit)
    return conn.execute(sql, params).fetchall()


def _graduation_item(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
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
        "learned_at": (row["heard_at"] or "")[:10],
    }


def graduations_since(
    conn: sqlite3.Connection,
    pool_id: str,
    since: str,
    *,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    rows = _graduation_rows(conn, pool_id, since=since, limit=limit)
    return [_graduation_item(conn, row) for row in rows]


def graduations_today(conn: sqlite3.Connection, pool_id: str) -> list[dict[str, Any]]:
    today = _utc_now().date().isoformat()
    since = f"{today}T00:00:00+00:00"
    return graduations_since(conn, pool_id, since)


def latest_graduation_today(conn: sqlite3.Connection, pool_id: str) -> dict[str, Any] | None:
    """Most recent graduation today, or None."""
    items = graduations_today(conn, pool_id)
    return items[0] if items else None


def graduations_this_week(conn: sqlite3.Connection, pool_id: str) -> list[dict[str, Any]]:
    return graduations_since(conn, pool_id, _range_since_week())


def snapshot_graduation_state(
    conn: sqlite3.Connection,
    episode_id: str,
    sentence_indices: list[int],
) -> dict[int, bool]:
    if not sentence_indices:
        return {}
    placeholders = ",".join("?" * len(sentence_indices))
    rows = conn.execute(
        f"""
        SELECT
            sentence_idx,
            heard,
            mark_count,
            watch_replay_count,
            feed_replay_count,
            consecutive_clean_passes,
            stability_days
        FROM sentence_memory_v2
        WHERE episode_id = ?
          AND sentence_idx IN ({placeholders})
        """,
        [episode_id, *sentence_indices],
    ).fetchall()
    state: dict[int, bool] = {idx: False for idx in sentence_indices}
    for row in rows:
        state[int(row["sentence_idx"])] = is_graduated_row(row)
    return state


def count_new_graduations(before: dict[int, bool], after: dict[int, bool]) -> int:
    count = 0
    for idx, was in before.items():
        if not was and after.get(idx):
            count += 1
    return count
