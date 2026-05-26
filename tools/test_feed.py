#!/usr/bin/env python3
"""Tests for feed clip removal helpers."""

from __future__ import annotations

import sqlite3
import unittest

from feed import active_memory_indices_in_range
from subtitle_parser import Sentence


def _sent(idx: int, start: float, end: float) -> Sentence:
    return Sentence(idx=idx, start=start, end=end, text_en="line", text_zh="")


class FeedRemovalTests(unittest.TestCase):
    def test_active_memory_indices_in_range_only_returns_pool_points(self) -> None:
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            CREATE TABLE sentence_memory_v2 (
                episode_id TEXT,
                sentence_idx INTEGER,
                retired INTEGER,
                importance REAL
            )
            """
        )
        conn.executemany(
            """
            INSERT INTO sentence_memory_v2
                (episode_id, sentence_idx, retired, importance)
            VALUES (?, ?, ?, ?)
            """,
            [
                ("ep1", 1, 0, 1.0),
                ("ep1", 2, 0, 2.0),
                ("ep1", 3, 1, 3.0),
                ("ep1", 4, 0, 0.0),
                ("ep2", 1, 0, 1.0),
            ],
        )

        sentences = [
            _sent(0, 0, 5),
            _sent(1, 10, 15),
            _sent(2, 20, 25),
            _sent(3, 30, 35),
            _sent(4, 40, 45),
        ]

        indices = active_memory_indices_in_range(
            conn,
            episode_id="ep1",
            sentences=sentences,
            start_sec=9,
            end_sec=46,
        )
        conn.close()

        self.assertEqual(indices, [1, 2])


if __name__ == "__main__":
    unittest.main()
