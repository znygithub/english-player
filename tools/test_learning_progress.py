#!/usr/bin/env python3
"""Tests for simple learning stats and graduation helpers."""

from __future__ import annotations

import sqlite3
import unittest
from datetime import datetime, timedelta, timezone

from learning_progress import (
    GRADUATION_MIN_CLEAN_PASSES,
    GRADUATION_MIN_STABILITY_DAYS,
    _looks_like_subtitle_text,
    is_graduated_row,
    load_simple_stats,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _memory_schema() -> str:
    return """
        CREATE TABLE episodes (
            id TEXT PRIMARY KEY,
            pool_id TEXT,
            episode_num INTEGER,
            title TEXT,
            ass_path TEXT
        );
        CREATE TABLE sentence_memory_v2 (
            episode_id TEXT,
            sentence_idx INTEGER,
            mark_count INTEGER,
            watch_replay_count INTEGER,
            feed_replay_count INTEGER,
            heard INTEGER DEFAULT 0,
            heard_at TEXT,
            first_seen_at TEXT,
            consecutive_clean_passes INTEGER DEFAULT 0,
            stability_days REAL DEFAULT 0,
            retired INTEGER DEFAULT 0,
            importance REAL DEFAULT 1,
            PRIMARY KEY (episode_id, sentence_idx)
        );
        CREATE TABLE watch_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            episode_id TEXT,
            sentence_idx INTEGER,
            event_type TEXT,
            sentence_en TEXT,
            sentence_zh TEXT,
            created_at TEXT
        );
        CREATE TABLE feeds (
            id TEXT PRIMARY KEY,
            pool_id TEXT
        );
        CREATE TABLE feed_clips (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            feed_id TEXT,
            episode_id TEXT,
            anchor_sentence_idx INTEGER,
            played_at TEXT
        );
    """


class LoadSimpleStatsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(_memory_schema())
        self.now = _utc_now()
        self.week_start = (self.now - timedelta(days=7)).isoformat()
        self.recent = (self.now - timedelta(days=1)).isoformat()
        self.old = (self.now - timedelta(days=30)).isoformat()

        self.conn.execute(
            "INSERT INTO episodes VALUES ('ep-a', 'pool-a', 1, 'A', NULL)"
        )
        self.conn.execute(
            "INSERT INTO episodes VALUES ('ep-b', 'pool-b', 1, 'B', NULL)"
        )

    def tearDown(self) -> None:
        self.conn.close()

    def _insert_memory(
        self,
        episode_id: str,
        sentence_idx: int,
        *,
        mark_count: int = 0,
        watch_replay_count: int = 0,
        feed_replay_count: int = 0,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO sentence_memory_v2 (
                episode_id, sentence_idx, mark_count,
                watch_replay_count, feed_replay_count
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (episode_id, sentence_idx, mark_count, watch_replay_count, feed_replay_count),
        )

    def test_mark_count_boundary(self) -> None:
        self._insert_memory("ep-a", 0, mark_count=1)
        self._insert_memory("ep-a", 1, mark_count=0)
        stats = load_simple_stats(self.conn, "pool-a")
        self.assertEqual(stats["marked"]["total"], 1)

    def test_watch_replay_boundary(self) -> None:
        self._insert_memory("ep-a", 0, watch_replay_count=2)
        self._insert_memory("ep-a", 1, watch_replay_count=1)
        stats = load_simple_stats(self.conn, "pool-a")
        self.assertEqual(stats["repeatedly_heard"]["total"], 1)

    def test_feed_replay_boundary(self) -> None:
        self._insert_memory("ep-a", 0, feed_replay_count=1)
        self._insert_memory("ep-a", 1, feed_replay_count=0)
        stats = load_simple_stats(self.conn, "pool-a")
        self.assertEqual(stats["reviewed"]["total"], 1)

    def test_pool_isolation(self) -> None:
        self._insert_memory("ep-a", 0, mark_count=1)
        self._insert_memory("ep-b", 0, mark_count=1)
        stats = load_simple_stats(self.conn, "pool-a")
        self.assertEqual(stats["marked"]["total"], 1)

    def test_this_week_marked(self) -> None:
        self._insert_memory("ep-a", 0, mark_count=1)
        self._insert_memory("ep-a", 1, mark_count=1)
        self.conn.execute(
            """
            INSERT INTO watch_events (episode_id, sentence_idx, event_type, created_at)
            VALUES ('ep-a', 0, 'manual_mark', ?)
            """,
            (self.recent,),
        )
        self.conn.execute(
            """
            INSERT INTO watch_events (episode_id, sentence_idx, event_type, created_at)
            VALUES ('ep-a', 1, 'manual_mark', ?),
                   ('ep-a', 1, 'manual_mark', ?)
            """,
            (self.old, self.recent),
        )
        stats = load_simple_stats(self.conn, "pool-a")
        self.assertEqual(stats["marked"]["this_week"], 1)

    def test_this_week_repeatedly_heard(self) -> None:
        self._insert_memory("ep-a", 0, watch_replay_count=2)
        self.conn.executemany(
            """
            INSERT INTO watch_events (episode_id, sentence_idx, event_type, created_at)
            VALUES (?, ?, 'replay', ?)
            """,
            [
                ("ep-a", 0, self.old),
                ("ep-a", 0, self.recent),
            ],
        )
        stats = load_simple_stats(self.conn, "pool-a")
        self.assertEqual(stats["repeatedly_heard"]["this_week"], 1)

    def test_this_week_reviewed(self) -> None:
        self._insert_memory("ep-a", 0, feed_replay_count=1)
        self.conn.execute("INSERT INTO feeds VALUES ('feed-1', 'pool-a')")
        self.conn.execute(
            """
            INSERT INTO feed_clips (feed_id, episode_id, anchor_sentence_idx, played_at)
            VALUES ('feed-1', 'ep-a', 0, ?)
            """,
            (self.recent,),
        )
        stats = load_simple_stats(self.conn, "pool-a")
        self.assertEqual(stats["reviewed"]["this_week"], 1)


class GraduationHelperTests(unittest.TestCase):
    def test_rejects_ass_vector_garbage(self) -> None:
        self.assertFalse(
            _looks_like_subtitle_text("m 200 -1 l 200 13 l 19 13 b 14 12")
        )
        self.assertTrue(_looks_like_subtitle_text("Listen to me carefully."))

    def test_is_graduated_row(self) -> None:
        row = {
            "heard": 1,
            "mark_count": 1,
            "watch_replay_count": 0,
            "feed_replay_count": 0,
            "consecutive_clean_passes": GRADUATION_MIN_CLEAN_PASSES,
            "stability_days": 0,
        }
        self.assertTrue(is_graduated_row(row))
        row["mark_count"] = 0
        row["watch_replay_count"] = 1
        self.assertFalse(is_graduated_row(row))
        row["watch_replay_count"] = 2
        self.assertTrue(is_graduated_row(row))
        row["consecutive_clean_passes"] = 0
        row["stability_days"] = GRADUATION_MIN_STABILITY_DAYS
        self.assertTrue(is_graduated_row(row))


if __name__ == "__main__":
    unittest.main()
