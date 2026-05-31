"""SQLite schema, migrations, and core helpers for the recommendation system.

New product model (see docs/product-specs/recommendation-feed.md):
- `sentence_memory_v2` carries `status` ('reviewing' | 'abandoned'). The legacy
  'mastered' value is no longer written; logical「已掌握」=
  `status='reviewing' AND clean_pass_count >= 2` with high stability.
- Behavior counts are split into `mark_count` / `replay_only_count` /
  `prev_sentence_count` so the 5/2/1 weights from the spec are direct lookups.
- `clean_pass_count` tracks consecutive clean passes; reaching 2 pulls stability
  to ~14 days instead of changing status.
- `user_settings` stores the per-pool `daily_goal` (default 30).
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from paths import DB_PATH, SESSIONS_DIR, ensure_data_dirs


REVIEW_STATUS_REVIEWING = "reviewing"
REVIEW_STATUS_MASTERED = "mastered"  # legacy value; no longer written (Q12)
REVIEW_STATUS_ABANDONED = "abandoned"
DEFAULT_DAILY_GOAL = 30
MASTERED_CLEAN_PASS_THRESHOLD = 2


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def connect() -> sqlite3.Connection:
    ensure_data_dirs()
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    with connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS episodes (
                id TEXT PRIMARY KEY,
                pool_id TEXT NOT NULL,
                episode_num INTEGER NOT NULL,
                title TEXT NOT NULL,
                video_path TEXT NOT NULL,
                ass_path TEXT NOT NULL,
                duration_sec REAL,
                sentence_count INTEGER DEFAULT 0,
                last_position_sec REAL DEFAULT 0,
                UNIQUE(pool_id, episode_num)
            );

            CREATE TABLE IF NOT EXISTS watch_sessions (
                id TEXT PRIMARY KEY,
                episode_id TEXT NOT NULL REFERENCES episodes(id),
                started_at TEXT NOT NULL,
                ended_at TEXT,
                last_position_sec REAL DEFAULT 0,
                replay_count INTEGER DEFAULT 0,
                unique_sentence_count INTEGER DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS watch_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL REFERENCES watch_sessions(id),
                episode_id TEXT NOT NULL REFERENCES episodes(id),
                event_type TEXT NOT NULL,
                time_pos REAL,
                sentence_idx INTEGER,
                important INTEGER NOT NULL DEFAULT 0,
                sentence_en TEXT,
                sentence_zh TEXT,
                ai_note TEXT,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_watch_events_episode
                ON watch_events(episode_id, event_type);

            CREATE TABLE IF NOT EXISTS user_settings (
                pool_id TEXT PRIMARY KEY,
                daily_goal INTEGER NOT NULL DEFAULT 30,
                updated_at TEXT
            );
            """
        )
        _migrate_watch_events(conn)
        ensure_memory_schema(conn)
        ensure_feed_clip_columns(conn)
        conn.commit()


def _migrate_watch_events(conn: sqlite3.Connection) -> None:
    cols = {row[1] for row in conn.execute("PRAGMA table_info(watch_events)")}
    if "important" not in cols:
        conn.execute(
            "ALTER TABLE watch_events ADD COLUMN important INTEGER NOT NULL DEFAULT 0"
        )
    if "sentence_en" not in cols:
        conn.execute("ALTER TABLE watch_events ADD COLUMN sentence_en TEXT")
    if "sentence_zh" not in cols:
        conn.execute("ALTER TABLE watch_events ADD COLUMN sentence_zh TEXT")
    if "ai_note" not in cols:
        conn.execute("ALTER TABLE watch_events ADD COLUMN ai_note TEXT")
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_watch_events_important
            ON watch_events(episode_id, important)
        """
    )
    conn.execute(
        """
        UPDATE watch_events
        SET important = 1,
            ai_note = COALESCE(ai_note, 'user_marked_important')
        WHERE event_type = 'manual_mark' AND important = 0
        """
    )
    _backfill_mark_sentence_text(conn)


def _backfill_mark_sentence_text(conn: sqlite3.Connection) -> None:
    from pathlib import Path

    from subtitle_parser import load_or_parse_sentences

    rows = conn.execute(
        """
        SELECT we.id, we.sentence_idx, e.ass_path
        FROM watch_events we
        JOIN episodes e ON e.id = we.episode_id
        WHERE we.event_type = 'manual_mark'
          AND we.sentence_en IS NULL
          AND we.sentence_idx IS NOT NULL
        """
    ).fetchall()
    for row in rows:
        idx = int(row["sentence_idx"])
        sentences = load_or_parse_sentences(Path(row["ass_path"]))
        if not (0 <= idx < len(sentences)):
            continue
        s = sentences[idx]
        conn.execute(
            """
            UPDATE watch_events
            SET sentence_en = ?, sentence_zh = ?
            WHERE id = ?
            """,
            (s.text_en, s.text_zh or None, row["id"]),
        )


@dataclass
class EpisodeStats:
    episode_id: str
    episode_num: int
    title: str
    video_path: str
    ass_path: str
    duration_sec: float | None
    sentence_count: int
    last_position_sec: float
    progress_pct: float
    status: str
    replay_count: int
    unique_sentence_count: int
    manual_mark_count: int
    last_watched_at: str | None


def upsert_episode(
    conn: sqlite3.Connection,
    *,
    episode_id: str,
    pool_id: str,
    episode_num: int,
    title: str,
    video_path: str,
    ass_path: str,
    duration_sec: float | None,
    sentence_count: int,
) -> None:
    conn.execute(
        """
        INSERT INTO episodes (
            id, pool_id, episode_num, title, video_path, ass_path,
            duration_sec, sentence_count
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            title = excluded.title,
            video_path = excluded.video_path,
            ass_path = excluded.ass_path,
            duration_sec = COALESCE(excluded.duration_sec, episodes.duration_sec),
            sentence_count = excluded.sentence_count
        """,
        (
            episode_id,
            pool_id,
            episode_num,
            title,
            video_path,
            ass_path,
            duration_sec,
            sentence_count,
        ),
    )


def create_session(conn: sqlite3.Connection, session_id: str, episode_id: str) -> None:
    conn.execute(
        """
        INSERT INTO watch_sessions (id, episode_id, started_at)
        VALUES (?, ?, ?)
        """,
        (session_id, episode_id, utc_now()),
    )


def finish_session(
    conn: sqlite3.Connection,
    session_id: str,
    last_position_sec: float,
    replay_count: int,
    unique_sentence_count: int,
) -> None:
    conn.execute(
        """
        UPDATE watch_sessions
        SET ended_at = ?, last_position_sec = ?,
            replay_count = ?, unique_sentence_count = ?
        WHERE id = ?
        """,
        (utc_now(), last_position_sec, replay_count, unique_sentence_count, session_id),
    )


def insert_event(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    episode_id: str,
    event_type: str,
    time_pos: float | None = None,
    sentence_idx: int | None = None,
    important: int = 0,
    sentence_en: str | None = None,
    sentence_zh: str | None = None,
    ai_note: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO watch_events (
            session_id, episode_id, event_type, time_pos, sentence_idx,
            important, sentence_en, sentence_zh, ai_note, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            session_id,
            episode_id,
            event_type,
            time_pos,
            sentence_idx,
            important,
            sentence_en,
            sentence_zh,
            ai_note,
            utc_now(),
        ),
    )


def list_important_sentences(conn: sqlite3.Connection, pool_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT
            we.id,
            we.session_id,
            we.episode_id,
            e.episode_num,
            e.title AS episode_title,
            we.sentence_idx,
            we.time_pos,
            we.sentence_en,
            we.sentence_zh,
            we.ai_note,
            we.created_at
        FROM watch_events we
        JOIN episodes e ON e.id = we.episode_id
        WHERE e.pool_id = ? AND we.important = 1
        ORDER BY we.created_at DESC
        """,
        (pool_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def update_episode_progress(
    conn: sqlite3.Connection, episode_id: str, last_position_sec: float
) -> None:
    if last_position_sec <= 0:
        return
    conn.execute(
        """
        UPDATE episodes
        SET last_position_sec = ?
        WHERE id = ?
        """,
        (last_position_sec, episode_id),
    )


def get_episode(conn: sqlite3.Connection, episode_id: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM episodes WHERE id = ?", (episode_id,)
    ).fetchone()


def get_last_position(conn: sqlite3.Connection, episode_id: str) -> float:
    row = get_episode(conn, episode_id)
    if not row:
        return 0.0
    stored_position = float(row["last_position_sec"] or 0.0)
    live_position = latest_unfinished_session_position(conn, episode_id)
    if live_position is not None and live_position > 0:
        update_episode_progress(conn, episode_id, live_position)
        conn.commit()
        return live_position
    return stored_position


def _latest_event_position(session_id: str) -> float | None:
    events_path = SESSIONS_DIR / f"{session_id}.jsonl"
    if not events_path.exists():
        return None

    latest: float | None = None
    try:
        with events_path.open(encoding="utf-8") as file:
            for line in file:
                line = line.strip()
                if not line:
                    continue
                try:
                    payload = json.loads(line)
                except json.JSONDecodeError:
                    continue
                time_pos = payload.get("time_pos")
                if time_pos is None:
                    continue
                try:
                    latest = float(time_pos)
                except (TypeError, ValueError):
                    continue
    except OSError:
        return None
    return latest


def latest_unfinished_session_position(
    conn: sqlite3.Connection, episode_id: str
) -> float | None:
    rows = conn.execute(
        """
        SELECT id
        FROM watch_sessions
        WHERE episode_id = ?
          AND ended_at IS NULL
        ORDER BY started_at DESC
        """,
        (episode_id,),
    ).fetchall()
    for row in rows:
        position = _latest_event_position(row["id"])
        if position is not None and position > 0:
            return position
    return None


def episode_stats(conn: sqlite3.Connection, pool_id: str) -> list[EpisodeStats]:
    rows = conn.execute(
        """
        SELECT e.*
        FROM episodes e
        WHERE e.pool_id = ?
        ORDER BY e.episode_num
        """,
        (pool_id,),
    ).fetchall()

    stats: list[EpisodeStats] = []
    for row in rows:
        episode_id = row["id"]
        replay_count = conn.execute(
            """
            SELECT COUNT(*) FROM watch_events
            WHERE episode_id = ? AND event_type IN ('replay', 'prev_sentence')
            """,
            (episode_id,),
        ).fetchone()[0]

        unique_sentence_count = conn.execute(
            """
            SELECT COUNT(DISTINCT sentence_idx) FROM watch_events
            WHERE episode_id = ? AND event_type IN ('replay', 'prev_sentence')
              AND sentence_idx IS NOT NULL
            """,
            (episode_id,),
        ).fetchone()[0]

        manual_mark_count = conn.execute(
            """
            SELECT COUNT(*) FROM watch_events
            WHERE episode_id = ? AND event_type = 'manual_mark'
            """,
            (episode_id,),
        ).fetchone()[0]

        last_watched = conn.execute(
            """
            SELECT MAX(COALESCE(ended_at, started_at)) FROM watch_sessions
            WHERE episode_id = ?
            """,
            (episode_id,),
        ).fetchone()[0]

        duration = row["duration_sec"]
        last_pos = float(row["last_position_sec"] or 0.0)
        progress_pct = 0.0
        if duration and duration > 0:
            progress_pct = min(100.0, (last_pos / duration) * 100.0)

        if last_pos <= 0:
            status = "not_started"
        elif progress_pct >= 90:
            status = "finished"
        else:
            status = "in_progress"

        stats.append(
            EpisodeStats(
                episode_id=episode_id,
                episode_num=int(row["episode_num"]),
                title=row["title"],
                video_path=row["video_path"],
                ass_path=row["ass_path"],
                duration_sec=duration,
                sentence_count=int(row["sentence_count"] or 0),
                last_position_sec=last_pos,
                progress_pct=progress_pct,
                status=status,
                replay_count=int(replay_count),
                unique_sentence_count=int(unique_sentence_count),
                manual_mark_count=int(manual_mark_count),
                last_watched_at=last_watched,
            )
        )
    return stats


# ---------------------------------------------------------------------------
# sentence_memory_v2 schema + migrations
# ---------------------------------------------------------------------------


_MEMORY_V2_COLUMNS = {
    "episode_id":              "TEXT NOT NULL",
    "sentence_idx":            "INTEGER NOT NULL",
    # behavior signal counters
    "mark_count":              "INTEGER DEFAULT 0",
    "replay_only_count":       "INTEGER DEFAULT 0",
    "prev_sentence_count":     "INTEGER DEFAULT 0",
    "watch_replay_count":      "INTEGER DEFAULT 0",  # = replay_only + prev_sentence (kept for legacy queries)
    # exposure timestamps
    "first_seen_at":           "TEXT",
    "last_watch_at":           "TEXT",
    "last_feed_at":            "TEXT",
    # state
    "status":                  "TEXT NOT NULL DEFAULT 'reviewing'",
    "status_changed_at":       "TEXT",
    # clean pass counter (logical mastered when >= 2 + high stability)
    "clean_pass_count":        "INTEGER DEFAULT 0",
    # forgetting curve
    "stability_days":          "REAL DEFAULT 0.5",
    "difficulty":              "REAL DEFAULT 0.5",
    # natural-context hearing (pacing penalty x0.6)
    "heard":                   "INTEGER DEFAULT 0",
    "heard_at":                "TEXT",
    # legacy fields kept for back-compat readers
    "retired":                 "INTEGER DEFAULT 0",
    "importance":              "REAL DEFAULT 0.0",
    "marked":                  "INTEGER DEFAULT 0",
    "feed_exposure_count":     "INTEGER DEFAULT 0",
    "watch_exposure_count":    "INTEGER DEFAULT 0",
    "total_replay_count":      "INTEGER DEFAULT 0",
    "feed_replay_count":       "INTEGER DEFAULT 0",
    "consecutive_clean_passes":"INTEGER DEFAULT 0",
}


def ensure_memory_schema(conn: sqlite3.Connection) -> None:
    """Create / migrate sentence_memory_v2 to the current schema."""
    # Step 1: ensure table exists with the minimal core columns. We avoid the
    # full DDL here so old DBs that already have the table aren't forced into
    # weird states; the ADD COLUMN loop below brings them up to spec.
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sentence_memory_v2 (
            episode_id   TEXT NOT NULL,
            sentence_idx INTEGER NOT NULL,
            PRIMARY KEY (episode_id, sentence_idx)
        )
        """
    )

    # Step 2: Idempotent ALTER TABLE for every spec column.
    existing = {row[1] for row in conn.execute("PRAGMA table_info(sentence_memory_v2)")}
    for col_name, col_type in _MEMORY_V2_COLUMNS.items():
        if col_name in ("episode_id", "sentence_idx"):
            continue
        if col_name not in existing:
            conn.execute(
                f"ALTER TABLE sentence_memory_v2 ADD COLUMN {col_name} {col_type}"
            )

    # Step 3: indexes (safe to create after columns exist).
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_sentence_memory_v2_episode "
        "ON sentence_memory_v2(episode_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_sentence_memory_v2_status "
        "ON sentence_memory_v2(status)"
    )

    _migrate_v1_to_v2(conn)
    _migrate_status_from_legacy(conn)
    _migrate_split_replay_counts(conn)
    _migrate_mastered_to_reviewing_high_stability(conn)


def ensure_feed_clip_columns(conn: sqlite3.Connection) -> None:
    """Add review_indices / is_extra columns to feed_clips if missing.

    Created lazily because feed_clips itself is created by ensure_feed_schema in
    feed.py; we just augment when present.
    """
    tables = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    )}
    if "feed_clips" not in tables:
        return
    cols = {row[1] for row in conn.execute("PRAGMA table_info(feed_clips)")}
    if "review_indices" not in cols:
        conn.execute("ALTER TABLE feed_clips ADD COLUMN review_indices TEXT")
    if "is_extra" not in cols:
        conn.execute(
            "ALTER TABLE feed_clips ADD COLUMN is_extra INTEGER NOT NULL DEFAULT 0"
        )


def _migrate_v1_to_v2(conn: sqlite3.Connection) -> None:
    """Migrate from sentence_memory (v1) if v2 is empty and v1 has data."""
    tables = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    )}
    if "sentence_memory" not in tables:
        return
    v1_count = conn.execute("SELECT COUNT(*) FROM sentence_memory").fetchone()[0]
    v2_count = conn.execute("SELECT COUNT(*) FROM sentence_memory_v2").fetchone()[0]
    if v1_count == 0 or v2_count > 0:
        return

    conn.execute(
        """
        INSERT OR IGNORE INTO sentence_memory_v2 (
            episode_id, sentence_idx, stability_days, difficulty,
            first_seen_at, last_watch_at, last_feed_at,
            mark_count, watch_replay_count, status
        )
        SELECT
            sm.episode_id,
            sm.sentence_idx,
            sm.stability_days,
            0.5,
            COALESCE(sm.last_watch_at, sm.last_feed_at),
            sm.last_watch_at,
            sm.last_feed_at,
            CASE WHEN sm.primary_event = 'manual_mark' THEN 1 ELSE 0 END,
            sm.review_count,
            'reviewing'
        FROM sentence_memory sm
        """
    )


def _migrate_status_from_legacy(conn: sqlite3.Connection) -> None:
    """One-time: derive status from legacy retired / clean_pass counters."""
    # retired -> abandoned (only if status is still the default)
    conn.execute(
        """
        UPDATE sentence_memory_v2
        SET status = 'abandoned',
            status_changed_at = COALESCE(status_changed_at, ?)
        WHERE retired = 1 AND status = 'reviewing'
        """,
        (utc_now(),),
    )
    # consecutive_clean_passes >= 2 -> carry count + high stability (stay reviewing)
    conn.execute(
        """
        UPDATE sentence_memory_v2
        SET clean_pass_count = consecutive_clean_passes,
            stability_days = MAX(COALESCE(stability_days, 0.5), 14.0)
        WHERE retired = 0 AND status = 'reviewing'
          AND COALESCE(clean_pass_count, 0) = 0
          AND COALESCE(consecutive_clean_passes, 0) >= 2
        """
    )
    # carry consecutive_clean_passes into clean_pass_count when latter is empty
    conn.execute(
        """
        UPDATE sentence_memory_v2
        SET clean_pass_count = consecutive_clean_passes
        WHERE COALESCE(clean_pass_count, 0) = 0
          AND COALESCE(consecutive_clean_passes, 0) > 0
        """
    )


def _migrate_split_replay_counts(conn: sqlite3.Connection) -> None:
    """Backfill replay_only_count / prev_sentence_count from watch_events.

    Only runs when split columns are still all zero but there is replay data.
    """
    has_split_data = conn.execute(
        """
        SELECT COUNT(*) FROM sentence_memory_v2
        WHERE COALESCE(replay_only_count, 0) + COALESCE(prev_sentence_count, 0) > 0
        """
    ).fetchone()
    if has_split_data and int(has_split_data[0]) > 0:
        return

    rows = conn.execute(
        """
        SELECT episode_id, sentence_idx, event_type, COUNT(*) AS cnt
        FROM watch_events
        WHERE event_type IN ('replay', 'prev_sentence')
          AND sentence_idx IS NOT NULL
        GROUP BY episode_id, sentence_idx, event_type
        """
    ).fetchall()
    if not rows:
        return

    for r in rows:
        col = "replay_only_count" if r["event_type"] == "replay" else "prev_sentence_count"
        conn.execute(
            f"""
            UPDATE sentence_memory_v2
            SET {col} = COALESCE({col}, 0) + ?
            WHERE episode_id = ? AND sentence_idx = ?
            """,
            (int(r["cnt"]), r["episode_id"], int(r["sentence_idx"])),
        )
    # keep aggregate watch_replay_count consistent
    conn.execute(
        """
        UPDATE sentence_memory_v2
        SET watch_replay_count =
            COALESCE(replay_only_count, 0) + COALESCE(prev_sentence_count, 0)
        WHERE watch_replay_count <
              COALESCE(replay_only_count, 0) + COALESCE(prev_sentence_count, 0)
        """
    )


def _migrate_mastered_to_reviewing_high_stability(conn: sqlite3.Connection) -> None:
    """One-time Q12: legacy status='mastered' -> reviewing + stability >= 14 days."""
    conn.execute(
        """
        UPDATE sentence_memory_v2
        SET status = 'reviewing',
            stability_days = MAX(COALESCE(stability_days, 0.5), 14.0)
        WHERE status = 'mastered'
        """
    )
    conn.execute(
        """
        UPDATE sentence_memory_v2
        SET stability_days = MAX(COALESCE(stability_days, 0.5), 14.0)
        WHERE status = 'reviewing'
          AND COALESCE(clean_pass_count, 0) >= 2
          AND COALESCE(stability_days, 0.5) < 14.0
        """
    )


# ---------------------------------------------------------------------------
# Pool stat helpers
# ---------------------------------------------------------------------------


def count_mastered_sentences(conn: sqlite3.Connection, pool_id: str) -> int:
    """Logical「已掌握」: reviewing + clean_pass_count >= 2."""
    row = conn.execute(
        """
        SELECT COUNT(*) FROM sentence_memory_v2 m
        JOIN episodes e ON e.id = m.episode_id
        WHERE e.pool_id = ?
          AND m.status = 'reviewing'
          AND COALESCE(m.clean_pass_count, 0) >= ?
        """,
        (pool_id, MASTERED_CLEAN_PASS_THRESHOLD),
    ).fetchone()
    return int(row[0]) if row else 0


def count_active_reviewing(conn: sqlite3.Connection, pool_id: str) -> int:
    """Sentences still in the active review queue (not logically mastered)."""
    row = conn.execute(
        """
        SELECT COUNT(*) FROM sentence_memory_v2 m
        JOIN episodes e ON e.id = m.episode_id
        WHERE e.pool_id = ?
          AND m.status = 'reviewing'
          AND COALESCE(m.clean_pass_count, 0) < ?
        """,
        (pool_id, MASTERED_CLEAN_PASS_THRESHOLD),
    ).fetchone()
    return int(row[0]) if row else 0


# ---------------------------------------------------------------------------
# memory_v2 read/write
# ---------------------------------------------------------------------------


def get_memory_v2(
    conn: sqlite3.Connection, episode_id: str, sentence_idx: int
) -> sqlite3.Row | None:
    return conn.execute(
        """
        SELECT * FROM sentence_memory_v2
        WHERE episode_id = ? AND sentence_idx = ?
        """,
        (episode_id, sentence_idx),
    ).fetchone()


def upsert_memory_v2(
    conn: sqlite3.Connection,
    *,
    episode_id: str,
    sentence_idx: int,
    **fields: Any,
) -> None:
    row = get_memory_v2(conn, episode_id, sentence_idx)
    if row is None:
        cols = ["episode_id", "sentence_idx"] + list(fields.keys())
        values = [episode_id, sentence_idx] + list(fields.values())
        placeholders = ",".join("?" for _ in cols)
        conn.execute(
            f"INSERT INTO sentence_memory_v2 ({','.join(cols)}) VALUES ({placeholders})",
            values,
        )
        return
    if not fields:
        return
    sets = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(
        f"UPDATE sentence_memory_v2 SET {sets} "
        "WHERE episode_id = ? AND sentence_idx = ?",
        [*fields.values(), episode_id, sentence_idx],
    )


def set_review_status(
    conn: sqlite3.Connection,
    *,
    episode_id: str,
    sentence_idx: int,
    status: str,
    at: str | None = None,
) -> None:
    """Set sentence status to reviewing | abandoned (legacy mastered unused)."""
    upsert_memory_v2(
        conn,
        episode_id=episode_id,
        sentence_idx=sentence_idx,
        status=status,
        status_changed_at=at or utc_now(),
        # Keep legacy `retired` in sync so older readers continue to behave
        retired=1 if status == REVIEW_STATUS_ABANDONED else 0,
    )


def apply_heard_indices(
    conn: sqlite3.Connection,
    *,
    episode_id: str,
    heard_indices: set[int],
    at: str,
) -> None:
    """Mark sentences as heard via natural-context playback."""
    for idx in sorted(heard_indices):
        row = get_memory_v2(conn, episode_id, idx)
        if row is None:
            continue
        if int(row["heard"] or 0):
            continue
        upsert_memory_v2(
            conn,
            episode_id=episode_id,
            sentence_idx=idx,
            heard=1,
            heard_at=at,
            last_watch_at=row["last_watch_at"] or at,
        )


# ---------------------------------------------------------------------------
# user_settings
# ---------------------------------------------------------------------------


def get_daily_goal(conn: sqlite3.Connection, pool_id: str) -> int:
    row = conn.execute(
        "SELECT daily_goal FROM user_settings WHERE pool_id = ?",
        (pool_id,),
    ).fetchone()
    if row is None:
        return DEFAULT_DAILY_GOAL
    return int(row["daily_goal"] or DEFAULT_DAILY_GOAL)


def set_daily_goal(conn: sqlite3.Connection, pool_id: str, goal: int) -> int:
    goal = max(1, min(int(goal), 500))
    conn.execute(
        """
        INSERT INTO user_settings (pool_id, daily_goal, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(pool_id) DO UPDATE SET
            daily_goal = excluded.daily_goal,
            updated_at = excluded.updated_at
        """,
        (pool_id, goal, utc_now()),
    )
    return goal


def summary_stats(stats: list[EpisodeStats]) -> dict[str, Any]:
    started = sum(1 for s in stats if s.status != "not_started")
    total_replays = sum(s.replay_count for s in stats)
    total_sentences = sum(s.unique_sentence_count for s in stats)
    return {
        "episode_count": len(stats),
        "started_count": started,
        "total_replay_count": total_replays,
        "total_unique_sentence_count": total_sentences,
    }
