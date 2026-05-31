#!/usr/bin/env python3
"""Tests for feed helpers (slim version after the recommendation rewrite)."""

from __future__ import annotations

import sqlite3
import unittest

from feed import active_memory_indices_in_range, feed_unplayed_items, save_feed
from subtitle_parser import Sentence
from feed import Clip, Feed


def _sent(idx: int, start: float, end: float) -> Sentence:
    return Sentence(idx=idx, start=start, end=end, text_en="line", text_zh="")


class FeedActiveIndicesTests(unittest.TestCase):
    def test_returns_only_reviewing_sentences_in_range(self) -> None:
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            CREATE TABLE sentence_memory_v2 (
                episode_id TEXT,
                sentence_idx INTEGER,
                status TEXT
            )
            """
        )
        conn.executemany(
            "INSERT INTO sentence_memory_v2 VALUES (?, ?, ?)",
            [
                ("ep1", 1, "reviewing"),
                ("ep1", 2, "reviewing"),
                ("ep1", 3, "abandoned"),
                ("ep1", 4, "mastered"),
                ("ep2", 1, "reviewing"),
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


class SaveFeedPreservesPlayedTests(unittest.TestCase):
    def test_save_feed_keeps_played_at_by_anchor(self) -> None:
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        from feed import ensure_feed_schema

        ensure_feed_schema(conn)
        conn.execute(
            """
            INSERT INTO feeds (id, pool_id, slot, feed_date, daily_goal, generated_at)
            VALUES ('f1', 'p1', 'daily', '2026-05-26', 5, '2026-05-26T00:00:00+00:00')
            """
        )
        conn.execute(
            """
            INSERT INTO feed_clips (
                feed_id, clip_index, episode_id, start_sec, end_sec,
                score, preview_text, source, anchor_sentence_idx, review_indices, played_at
            ) VALUES ('f1', 0, 'ep1', 0, 10, 1, '', 'reviewing', 1, '[1]', '2026-05-26T10:00:00+00:00')
            """
        )
        feed = Feed(
            feed_id="f1",
            pool_id="p1",
            feed_date="2026-05-26",
            daily_goal=5,
            generated_at="2026-05-26T00:00:00+00:00",
            clips=[
                Clip(
                    episode_id="ep1",
                    episode_num=1,
                    episode_title="T",
                    video_path="/dev/null",
                    ass_path="/dev/null",
                    start_sec=0,
                    end_sec=10,
                    duration_sec=10,
                    preview_text="",
                    anchor_sentence_idx=1,
                    review_indices=[1],
                )
            ],
        )
        save_feed(conn, feed)
        row = conn.execute(
            "SELECT played_at FROM feed_clips WHERE feed_id='f1' AND clip_index=0"
        ).fetchone()
        conn.close()
        self.assertIsNotNone(row["played_at"])


class FeedUnplayedItemsTests(unittest.TestCase):
    def test_unplayed_skips_played_clip_indices(self) -> None:
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        from feed import ensure_feed_schema

        ensure_feed_schema(conn)
        clips = [
            Clip(
                episode_id="ep1",
                episode_num=1,
                episode_title="T",
                video_path="/dev/null",
                ass_path="/dev/null",
                start_sec=float(i),
                end_sec=float(i + 10),
                duration_sec=10,
                preview_text="",
                anchor_sentence_idx=i,
                review_indices=[i],
            )
            for i in range(5)
        ]
        feed = Feed(
            feed_id="f1",
            pool_id="p1",
            feed_date="2026-05-26",
            daily_goal=5,
            generated_at="2026-05-26T00:00:00+00:00",
            clips=clips,
        )
        save_feed(conn, feed)
        conn.execute(
            "UPDATE feed_clips SET played_at='2026-05-26T10:00:00+00:00' WHERE feed_id='f1' AND clip_index IN (0, 1)"
        )
        unplayed = feed_unplayed_items(conn, feed)
        conn.close()
        self.assertEqual(len(unplayed), 3)
        self.assertEqual(unplayed[0][0], 2)


if __name__ == "__main__":
    unittest.main()
