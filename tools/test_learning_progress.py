#!/usr/bin/env python3
"""Tests for simple learning stats + status helpers."""

from __future__ import annotations

import sqlite3
import unittest
from datetime import datetime, timedelta, timezone

from learning_progress import (
    _looks_like_subtitle_text,
    is_mastered_row,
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
            status TEXT DEFAULT 'reviewing',
            status_changed_at TEXT,
            clean_pass_count INTEGER DEFAULT 0,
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

    def _insert_memory(self, episode_id, sentence_idx, **kwargs):
        defaults = {
            "mark_count": 0,
            "watch_replay_count": 0,
            "feed_replay_count": 0,
        }
        defaults.update(kwargs)
        self.conn.execute(
            """
            INSERT INTO sentence_memory_v2 (
                episode_id, sentence_idx, mark_count,
                watch_replay_count, feed_replay_count
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                episode_id, sentence_idx,
                defaults["mark_count"],
                defaults["watch_replay_count"],
                defaults["feed_replay_count"],
            ),
        )

    def test_mark_count_boundary(self) -> None:
        self._insert_memory("ep-a", 0, mark_count=1)
        self._insert_memory("ep-a", 1, mark_count=0)
        stats = load_simple_stats(self.conn, "pool-a")
        self.assertEqual(stats["marked"]["total"], 1)

    def test_pool_isolation(self) -> None:
        self._insert_memory("ep-a", 0, mark_count=1)
        self._insert_memory("ep-b", 0, mark_count=1)
        stats = load_simple_stats(self.conn, "pool-a")
        self.assertEqual(stats["marked"]["total"], 1)


class StatusHelperTests(unittest.TestCase):
    def test_rejects_ass_vector_garbage(self) -> None:
        self.assertFalse(_looks_like_subtitle_text("m 200 -1 l 200 13"))
        self.assertTrue(_looks_like_subtitle_text("Listen carefully."))

    def test_is_mastered_row(self) -> None:
        self.assertTrue(
            is_mastered_row({"status": "reviewing", "clean_pass_count": 2})
        )
        self.assertFalse(
            is_mastered_row({"status": "reviewing", "clean_pass_count": 1})
        )
        self.assertFalse(is_mastered_row({"status": "abandoned", "clean_pass_count": 2}))
        self.assertFalse(is_mastered_row({}))


if __name__ == "__main__":
    unittest.main()
