from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from paths import DB_PATH, ensure_data_dirs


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
            """
        )
        _migrate_watch_events(conn)
        ensure_memory_schema(conn)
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
    conn.execute(
        """
        UPDATE episodes
        SET last_position_sec = MAX(last_position_sec, ?)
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
    return float(row["last_position_sec"] or 0.0)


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


def ensure_memory_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS sentence_memory (
            episode_id TEXT NOT NULL,
            sentence_idx INTEGER NOT NULL,
            stability_days REAL NOT NULL DEFAULT 1.0,
            review_count INTEGER NOT NULL DEFAULT 0,
            last_watch_at TEXT,
            last_feed_at TEXT,
            primary_event TEXT,
            PRIMARY KEY (episode_id, sentence_idx)
        );

        CREATE INDEX IF NOT EXISTS idx_sentence_memory_episode
            ON sentence_memory(episode_id);
        """
    )
    ensure_memory_v2_schema(conn)


def ensure_memory_v2_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS sentence_memory_v2 (
            episode_id      TEXT NOT NULL,
            sentence_idx    INTEGER NOT NULL,

            -- Core scheduling parameters
            stability_days  REAL NOT NULL DEFAULT 0.5,
            difficulty      REAL NOT NULL DEFAULT 0.5,

            -- Exposure counts
            watch_exposure_count  INTEGER DEFAULT 0,
            feed_exposure_count   INTEGER DEFAULT 0,
            total_replay_count    INTEGER DEFAULT 0,

            -- Timestamps
            first_seen_at   TEXT,
            last_watch_at   TEXT,
            last_feed_at    TEXT,

            -- Signal-derived state
            importance          REAL DEFAULT 0.0,
            marked              INTEGER DEFAULT 0,
            mark_count          INTEGER DEFAULT 0,
            watch_replay_count  INTEGER DEFAULT 0,
            retired             INTEGER DEFAULT 0,

            -- Feed review behavior signals
            feed_replay_count          INTEGER DEFAULT 0,
            consecutive_clean_passes   INTEGER DEFAULT 0,

            PRIMARY KEY (episode_id, sentence_idx)
        );

        CREATE INDEX IF NOT EXISTS idx_sentence_memory_v2_episode
            ON sentence_memory_v2(episode_id);
        """
    )
    _migrate_feed_clips_v2(conn)
    _migrate_v1_to_v2(conn)
    _migrate_signal_counts(conn)
    _migrate_heard_columns(conn)


def _migrate_heard_columns(conn: sqlite3.Connection) -> None:
    cols = {row[1] for row in conn.execute("PRAGMA table_info(sentence_memory_v2)")}
    added_heard = False
    if "heard" not in cols:
        conn.execute(
            "ALTER TABLE sentence_memory_v2 ADD COLUMN heard INTEGER NOT NULL DEFAULT 0"
        )
        added_heard = True
    if "heard_at" not in cols:
        conn.execute("ALTER TABLE sentence_memory_v2 ADD COLUMN heard_at TEXT")

    if added_heard:
        from coverage import backfill_heard_for_episode
        from pathlib import Path

        ep_rows = conn.execute("SELECT id, ass_path FROM episodes").fetchall()
        for ep in ep_rows:
            backfill_heard_for_episode(conn, ep["id"], Path(ep["ass_path"]))


def _migrate_signal_counts(conn: sqlite3.Connection) -> None:
    """Add mark_count / watch_replay_count and backfill from events + legacy marked."""
    cols = {row[1] for row in conn.execute("PRAGMA table_info(sentence_memory_v2)")}
    fresh_migration = False
    if "mark_count" not in cols:
        conn.execute(
            "ALTER TABLE sentence_memory_v2 ADD COLUMN mark_count INTEGER DEFAULT 0"
        )
        fresh_migration = True
    if "watch_replay_count" not in cols:
        conn.execute(
            "ALTER TABLE sentence_memory_v2 ADD COLUMN watch_replay_count INTEGER DEFAULT 0"
        )
        fresh_migration = True

    if not fresh_migration:
        return

    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if "watch_events" in tables:
        mark_rows = conn.execute(
            """
            SELECT episode_id, sentence_idx, COUNT(*) AS cnt
            FROM watch_events
            WHERE event_type = 'manual_mark' AND sentence_idx IS NOT NULL
            GROUP BY episode_id, sentence_idx
            """
        ).fetchall()
        for row in mark_rows:
            conn.execute(
                """
                UPDATE sentence_memory_v2
                SET mark_count = MAX(mark_count, ?),
                    marked = CASE WHEN MAX(mark_count, ?) > 0 THEN 1 ELSE marked END
                WHERE episode_id = ? AND sentence_idx = ?
                """,
                (int(row["cnt"]), int(row["cnt"]), row["episode_id"], int(row["sentence_idx"])),
            )

        replay_rows = conn.execute(
            """
            SELECT episode_id, sentence_idx, COUNT(*) AS cnt
            FROM watch_events
            WHERE event_type IN ('replay', 'prev_sentence') AND sentence_idx IS NOT NULL
            GROUP BY episode_id, sentence_idx
            """
        ).fetchall()
        for row in replay_rows:
            conn.execute(
                """
                UPDATE sentence_memory_v2
                SET watch_replay_count = MAX(watch_replay_count, ?)
                WHERE episode_id = ? AND sentence_idx = ?
                """,
                (int(row["cnt"]), row["episode_id"], int(row["sentence_idx"])),
            )

    conn.execute(
        """
        UPDATE sentence_memory_v2
        SET mark_count = 1
        WHERE marked = 1 AND mark_count = 0
        """
    )
    conn.execute(
        """
        UPDATE sentence_memory_v2
        SET watch_replay_count = MAX(
            watch_replay_count,
            MAX(0, total_replay_count - feed_replay_count)
        )
        WHERE watch_replay_count = 0
          AND total_replay_count > 0
        """
    )

    from scheduler import compute_importance

    rows = conn.execute("SELECT * FROM sentence_memory_v2").fetchall()
    for row in rows:
        mark_count = int(row["mark_count"] or 0)
        watch_replay = int(row["watch_replay_count"] or 0)
        feed_replay = int(row["feed_replay_count"] or 0)
        imp = compute_importance(mark_count, watch_replay, feed_replay)
        conn.execute(
            """
            UPDATE sentence_memory_v2
            SET importance = ?
            WHERE episode_id = ? AND sentence_idx = ?
            """,
            (imp, row["episode_id"], int(row["sentence_idx"])),
        )


def _migrate_feed_clips_v2(conn: sqlite3.Connection) -> None:
    """Add v2 columns to feed_clips if they don't exist."""
    # feed_clips may not exist yet (created by ensure_feed_schema in feed.py)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if "feed_clips" not in tables:
        return
    cols = {row[1] for row in conn.execute("PRAGMA table_info(feed_clips)")}
    new_cols = {
        "grade": "TEXT",
        "replay_count": "INTEGER DEFAULT 0",
        "difficulty_at_play": "REAL",
        "stability_at_play": "REAL",
        "retrievability_at_play": "REAL",
    }
    for col_name, col_type in new_cols.items():
        if col_name not in cols:
            conn.execute(f"ALTER TABLE feed_clips ADD COLUMN {col_name} {col_type}")


def _migrate_v1_to_v2(conn: sqlite3.Connection) -> None:
    """Migrate data from sentence_memory (v1) to sentence_memory_v2 if not already done."""
    # Check if v1 has data and v2 is empty
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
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
            watch_exposure_count, feed_exposure_count, total_replay_count,
            first_seen_at, last_watch_at, last_feed_at,
            importance, marked, retired
        )
        SELECT
            sm.episode_id,
            sm.sentence_idx,
            sm.stability_days,
            0.5,
            CASE WHEN sm.last_watch_at IS NOT NULL THEN 1 ELSE 0 END,
            sm.review_count,
            0,
            COALESCE(sm.last_watch_at, sm.last_feed_at),
            sm.last_watch_at,
            sm.last_feed_at,
            0.0,
            CASE WHEN sm.primary_event = 'manual_mark' THEN 1 ELSE 0 END,
            0
        FROM sentence_memory sm
        """
    )


def get_sentence_memory(
    conn: sqlite3.Connection, episode_id: str, sentence_idx: int
) -> sqlite3.Row | None:
    return conn.execute(
        """
        SELECT * FROM sentence_memory
        WHERE episode_id = ? AND sentence_idx = ?
        """,
        (episode_id, sentence_idx),
    ).fetchone()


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
    stability_days: float | None = None,
    difficulty: float | None = None,
    watch_exposure_count: int | None = None,
    feed_exposure_count: int | None = None,
    total_replay_count: int | None = None,
    first_seen_at: str | None = None,
    last_watch_at: str | None = None,
    last_feed_at: str | None = None,
    importance: float | None = None,
    marked: int | None = None,
    mark_count: int | None = None,
    watch_replay_count: int | None = None,
    retired: int | None = None,
    feed_replay_count: int | None = None,
    consecutive_clean_passes: int | None = None,
) -> None:
    """Insert or update a sentence_memory_v2 row with only specified fields."""
    row = get_memory_v2(conn, episode_id, sentence_idx)
    if row is None:
        conn.execute(
            """
            INSERT INTO sentence_memory_v2 (
                episode_id, sentence_idx, stability_days, difficulty,
                watch_exposure_count, feed_exposure_count, total_replay_count,
                first_seen_at, last_watch_at, last_feed_at,
                importance, marked, mark_count, watch_replay_count, retired,
                feed_replay_count, consecutive_clean_passes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                episode_id,
                sentence_idx,
                stability_days if stability_days is not None else 0.5,
                difficulty if difficulty is not None else 0.5,
                watch_exposure_count or 0,
                feed_exposure_count or 0,
                total_replay_count or 0,
                first_seen_at,
                last_watch_at,
                last_feed_at,
                importance or 0.0,
                marked or 0,
                mark_count or 0,
                watch_replay_count or 0,
                retired or 0,
                feed_replay_count or 0,
                consecutive_clean_passes or 0,
            ),
        )
    else:
        sets: list[str] = []
        vals: list[Any] = []
        field_map = {
            "stability_days": stability_days,
            "difficulty": difficulty,
            "watch_exposure_count": watch_exposure_count,
            "feed_exposure_count": feed_exposure_count,
            "total_replay_count": total_replay_count,
            "first_seen_at": first_seen_at,
            "last_watch_at": last_watch_at,
            "last_feed_at": last_feed_at,
            "importance": importance,
            "marked": marked,
            "mark_count": mark_count,
            "watch_replay_count": watch_replay_count,
            "retired": retired,
            "feed_replay_count": feed_replay_count,
            "consecutive_clean_passes": consecutive_clean_passes,
        }
        for field, value in field_map.items():
            if value is not None:
                sets.append(f"{field} = ?")
                vals.append(value)
        if sets:
            vals.extend([episode_id, sentence_idx])
            conn.execute(
                f"UPDATE sentence_memory_v2 SET {', '.join(sets)} "
                "WHERE episode_id = ? AND sentence_idx = ?",
                vals,
            )


def upsert_sentence_memory_on_watch(
    conn: sqlite3.Connection,
    *,
    episode_id: str,
    sentence_idx: int,
    event_type: str,
    at: str,
) -> None:
    from forgetting import WATCH_REVIEW_GROWTH, grow_stability, initial_stability

    row = get_sentence_memory(conn, episode_id, sentence_idx)
    if row is None:
        conn.execute(
            """
            INSERT INTO sentence_memory (
                episode_id, sentence_idx, stability_days, review_count,
                last_watch_at, primary_event
            ) VALUES (?, ?, ?, 0, ?, ?)
            """,
            (
                episode_id,
                sentence_idx,
                initial_stability(event_type),
                at,
                event_type,
            ),
        )
        return

    stability = grow_stability(float(row["stability_days"]), WATCH_REVIEW_GROWTH)
    conn.execute(
        """
        UPDATE sentence_memory
        SET stability_days = ?, last_watch_at = ?
        WHERE episode_id = ? AND sentence_idx = ?
        """,
        (stability, at, episode_id, sentence_idx),
    )


def upsert_memory_v2_on_watch(
    conn: sqlite3.Connection,
    *,
    episode_id: str,
    sentence_idx: int,
    event_type: str,
    replay_count: int,
    mark_count: int = 0,
    at: str,
) -> None:
    """Update sentence_memory_v2 when a sentence is encountered during watch."""
    from scheduler import (
        compute_importance,
        compute_initial_difficulty,
        initial_stability as v2_initial_stability,
        update_stability,
    )

    row = get_memory_v2(conn, episode_id, sentence_idx)
    session_marks = max(0, mark_count)
    session_replays = max(0, replay_count)

    if row is None:
        d = (
            compute_initial_difficulty(session_replays, session_marks)
            if session_replays > 0 or session_marks > 0
            else 0.5
        )
        s = v2_initial_stability(event_type, session_marks, session_replays)
        imp = compute_importance(session_marks, session_replays, 0)
        conn.execute(
            """
            INSERT INTO sentence_memory_v2 (
                episode_id, sentence_idx, stability_days, difficulty,
                watch_exposure_count, feed_exposure_count, total_replay_count,
                first_seen_at, last_watch_at, last_feed_at,
                importance, marked, mark_count, watch_replay_count, retired,
                feed_replay_count, consecutive_clean_passes
            ) VALUES (?, ?, ?, ?, 1, 0, ?, ?, ?, NULL, ?, ?, ?, ?, 0, 0, 0)
            """,
            (
                episode_id,
                sentence_idx,
                s,
                d,
                session_replays,
                at,
                at,
                imp,
                1 if session_marks > 0 else 0,
                session_marks,
                session_replays,
            ),
        )
        return

    new_s = update_stability(
        float(row["stability_days"]), float(row["difficulty"]), "watch_revisit"
    )
    new_mark_count = int(row["mark_count"] or 0) + session_marks
    new_watch_replay = int(row["watch_replay_count"] or 0) + session_replays
    new_total_replay = int(row["total_replay_count"] or 0) + session_replays
    new_watch_count = int(row["watch_exposure_count"] or 0) + 1
    feed_replay = int(row["feed_replay_count"] or 0)
    new_imp = compute_importance(new_mark_count, new_watch_replay, feed_replay)
    new_marked = 1 if new_mark_count > 0 else 0
    conn.execute(
        """
        UPDATE sentence_memory_v2
        SET stability_days = ?,
            watch_exposure_count = ?,
            watch_replay_count = ?,
            total_replay_count = ?,
            last_watch_at = ?,
            importance = ?,
            marked = ?,
            mark_count = ?
        WHERE episode_id = ? AND sentence_idx = ?
        """,
        (
            new_s,
            new_watch_count,
            new_watch_replay,
            new_total_replay,
            at,
            new_imp,
            new_marked,
            new_mark_count,
            episode_id,
            sentence_idx,
        ),
    )


def record_feed_review(
    conn: sqlite3.Connection,
    *,
    episode_id: str,
    sentence_idx: int,
    at: str,
) -> None:
    from forgetting import FEED_REVIEW_GROWTH, grow_stability, initial_stability

    row = get_sentence_memory(conn, episode_id, sentence_idx)
    if row is None:
        conn.execute(
            """
            INSERT INTO sentence_memory (
                episode_id, sentence_idx, stability_days, review_count,
                last_feed_at, primary_event
            ) VALUES (?, ?, ?, 1, ?, 'feed_review')
            """,
            (episode_id, sentence_idx, initial_stability("replay"), at),
        )
        return

    stability = grow_stability(float(row["stability_days"]), FEED_REVIEW_GROWTH)
    conn.execute(
        """
        UPDATE sentence_memory
        SET stability_days = ?,
            review_count = review_count + 1,
            last_feed_at = ?
        WHERE episode_id = ? AND sentence_idx = ?
        """,
        (stability, at, episode_id, sentence_idx),
    )


def record_feed_review_v2(
    conn: sqlite3.Connection,
    *,
    episode_id: str,
    sentence_idx: int,
    grade: str,
    replay_count: int,
    at: str,
) -> None:
    """Update sentence_memory_v2 after a feed clip is played with observed grade."""
    from scheduler import (
        compute_importance,
        days_since,
        infer_grade,
        retrievability,
        update_difficulty,
        update_stability,
    )

    row = get_memory_v2(conn, episode_id, sentence_idx)
    if row is None:
        # Shouldn't normally happen (sentence should already be in v2 from watch)
        # Create a sensible default
        from scheduler import INITIAL_S_REPLAY
        conn.execute(
            """
            INSERT INTO sentence_memory_v2 (
                episode_id, sentence_idx, stability_days, difficulty,
                watch_exposure_count, feed_exposure_count, total_replay_count,
                first_seen_at, last_watch_at, last_feed_at,
                importance, marked, mark_count, watch_replay_count, retired,
                feed_replay_count, consecutive_clean_passes
            ) VALUES (?, ?, ?, 0.5, 0, 1, ?, ?, NULL, ?, ?, 0, 0, 0, 0, ?, ?)
            """,
            (
                episode_id,
                sentence_idx,
                INITIAL_S_REPLAY,
                replay_count,
                at,
                at,
                compute_importance(0, 0, replay_count),
                replay_count,
                1 if grade == "clean_pass" else 0,
            ),
        )
        return

    old_s = float(row["stability_days"])
    old_d = float(row["difficulty"])
    last_exposure = row["last_feed_at"] or row["last_watch_at"] or row["first_seen_at"]
    elapsed = days_since(last_exposure)

    new_s = update_stability(old_s, old_d, grade)
    new_d = update_difficulty(old_d, elapsed, old_s, grade)
    new_feed_count = int(row["feed_exposure_count"]) + 1
    new_total_replay = int(row["total_replay_count"]) + replay_count
    new_feed_replay = int(row["feed_replay_count"]) + replay_count
    mark_count = int(row["mark_count"] or 0)
    watch_replay = int(row["watch_replay_count"] or 0)

    if grade == "clean_pass":
        new_clean_passes = int(row["consecutive_clean_passes"]) + 1
    else:
        new_clean_passes = 0

    new_imp = compute_importance(mark_count, watch_replay, new_feed_replay)

    conn.execute(
        """
        UPDATE sentence_memory_v2
        SET stability_days = ?,
            difficulty = ?,
            feed_exposure_count = ?,
            total_replay_count = ?,
            last_feed_at = ?,
            importance = ?,
            feed_replay_count = ?,
            consecutive_clean_passes = ?
        WHERE episode_id = ? AND sentence_idx = ?
        """,
        (
            new_s, new_d, new_feed_count, new_total_replay, at,
            new_imp, new_feed_replay, new_clean_passes,
            episode_id, sentence_idx,
        ),
    )


def set_sentence_heard(
    conn: sqlite3.Connection,
    *,
    episode_id: str,
    sentence_idx: int,
    at: str,
) -> None:
    """Mark a sentence as heard (playback reached line end or explicit replay)."""
    from scheduler import update_stability

    row = get_memory_v2(conn, episode_id, sentence_idx)
    if row is None:
        return
    if int(row["heard"] or 0):
        return

    old_s = float(row["stability_days"])
    old_d = float(row["difficulty"])
    new_s = update_stability(old_s, old_d, "clean_pass")

    conn.execute(
        """
        UPDATE sentence_memory_v2
        SET heard = 1,
            heard_at = ?,
            stability_days = ?,
            last_watch_at = COALESCE(last_watch_at, ?)
        WHERE episode_id = ? AND sentence_idx = ?
        """,
        (at, new_s, at, episode_id, sentence_idx),
    )


def apply_heard_indices(
    conn: sqlite3.Connection,
    *,
    episode_id: str,
    heard_indices: set[int],
    at: str,
) -> None:
    for idx in sorted(heard_indices):
        set_sentence_heard(conn, episode_id=episode_id, sentence_idx=idx, at=at)


def retire_sentence(
    conn: sqlite3.Connection,
    episode_id: str,
    sentence_idx: int,
) -> None:
    """Mark a sentence as retired (ESC×2) — never recommend again."""
    conn.execute(
        """
        INSERT INTO sentence_memory_v2 (episode_id, sentence_idx, retired)
        VALUES (?, ?, 1)
        ON CONFLICT(episode_id, sentence_idx)
        DO UPDATE SET retired = 1
        """,
        (episode_id, sentence_idx),
    )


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
