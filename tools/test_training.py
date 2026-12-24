#!/usr/bin/env python3
"""Tests for training sessions generated from real listening history."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

class TrainingItemsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.ass_path = Path(self.tmp.name) / "episode.ass"
        self.ass_path.write_text(
            """[Script Info]
[Events]
Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,我得回去工作了。\\N{\\fs14}I have to get back to work.
Dialogue: 0,0:00:04.00,0:00:06.00,Default,,0,0,0,,我不知道该怎么办。\\N{\\fs14}I don't know what to do.
Dialogue: 0,0:00:07.00,0:00:09.00,Default,,0,0,0,,你想让我来做吗？\\N{\\fs14}Do you want me to do it?
Dialogue: 0,0:00:10.00,0:00:12.00,Default,,0,0,0,,好。\\N{\\fs14}Okay.
""",
            encoding="utf-8",
        )
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(
            """
            CREATE TABLE episodes (
                id TEXT PRIMARY KEY, pool_id TEXT, episode_num INTEGER,
                title TEXT, ass_path TEXT
            );
            CREATE TABLE sentence_memory_v2 (
                episode_id TEXT, sentence_idx INTEGER, status TEXT,
                mark_count INTEGER, watch_replay_count INTEGER,
                feed_replay_count INTEGER, total_replay_count INTEGER,
                importance REAL, replay_only_count INTEGER DEFAULT 0,
                prev_sentence_count INTEGER DEFAULT 0,
                stability_days REAL DEFAULT 0.5, last_watch_at TEXT,
                last_feed_at TEXT, clean_pass_count INTEGER DEFAULT 0,
                heard INTEGER DEFAULT 0
            );
            """
        )
        self.conn.execute(
            "INSERT INTO episodes VALUES (?, ?, ?, ?, ?)",
            ("ep1", "pool", 1, "Pilot", str(self.ass_path)),
        )
        for idx in range(4):
            self.conn.execute(
                """
                INSERT INTO sentence_memory_v2 (
                    episode_id, sentence_idx, status, mark_count,
                    watch_replay_count, feed_replay_count, total_replay_count,
                    importance, replay_only_count, prev_sentence_count,
                    stability_days, clean_pass_count, heard
                ) VALUES (?, ?, 'reviewing', ?, ?, 0, ?, 5, ?, 0, 0.5, 0, 0)
                """,
                ("ep1", idx, 1 if idx == 0 else 0, idx + 1, idx + 1, idx + 1),
            )

    def tearDown(self) -> None:
        self.conn.close()
        self.tmp.cleanup()

    def test_builds_english_only_items_without_punctuation(self) -> None:
        from training import load_training_items

        items = load_training_items(self.conn, "pool", limit=8, seed="fixed")
        self.assertEqual(len(items), 3)
        self.assertTrue(all(item["english"] and "chinese" not in item for item in items))
        self.assertTrue(all("." not in item["english"] and "?" not in item["english"] for item in items))
        self.assertTrue(all(item["source"].startswith("E01") for item in items))
        self.assertEqual([item["priority_rank"] for item in items], [1, 2, 3])

    def test_same_seed_has_stable_order(self) -> None:
        from training import load_training_items

        first = load_training_items(self.conn, "pool", seed="same")
        second = load_training_items(self.conn, "pool", seed="same")
        self.assertEqual([item["id"] for item in first], [item["id"] for item in second])

    def test_today_feed_is_the_primary_training_source(self) -> None:
        from training import load_training_items

        feed = SimpleNamespace(
            clips=[
                SimpleNamespace(
                    episode_id="ep1",
                    anchor_sentence_idx=1,
                    review_indices=[1],
                    start_sec=0.0,
                    end_sec=16.0,
                )
            ]
        )
        items = load_training_items(self.conn, "pool", feed=feed)
        self.assertEqual(items[0]["id"], "ep1:1")
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0]["priority_rank"], 1)
        self.assertGreater(items[0]["context_end"] - items[0]["context_start"], 2.0)

    def test_training_errors_raise_future_priority(self) -> None:
        from training import load_training_items, record_training_attempt

        before = {item["id"]: item for item in load_training_items(self.conn, "pool")}
        for _ in range(3):
            record_training_attempt(
                self.conn,
                pool_id="pool",
                episode_id="ep1",
                sentence_idx=0,
                question_type="listen",
                is_correct=False,
            )
        self.conn.commit()
        after = {item["id"]: item for item in load_training_items(self.conn, "pool")}
        self.assertEqual(after["ep1:0"]["incorrect_count"], 3)
        self.assertAlmostEqual(
            after["ep1:0"]["priority_score"],
            before["ep1:0"]["priority_score"] + 7.5,
        )

    def test_untrained_sentences_rank_before_completed_sentences(self) -> None:
        from training import load_training_items, record_training_attempt

        record_training_attempt(
            self.conn,
            pool_id="pool",
            episode_id="ep1",
            sentence_idx=0,
            question_type="listen",
            is_correct=True,
        )
        self.conn.commit()
        items = load_training_items(self.conn, "pool")
        self.assertNotEqual(items[0]["id"], "ep1:0")
        self.assertEqual(items[-1]["id"], "ep1:0")

    def test_cleans_legacy_ass_margin_prefix_and_merged_languages(self) -> None:
        from training import _clean_bilingual_text

        english, chinese = _clean_bilingual_text(
            "0000,0000,0000,,我得回去工作了 I have to get back to work.",
            "0000,0000,0000,,我得回去工作了",
        )
        self.assertEqual(english, "I have to get back to work.")
        self.assertEqual(chinese, "我得回去工作了")

    def test_loads_chinese_on_demand_without_exposing_in_items(self) -> None:
        from training import load_sentence_chinese

        chinese = load_sentence_chinese(
            self.conn, pool_id="pool", episode_id="ep1", sentence_idx=0
        )
        self.assertEqual(chinese, "我得回去工作了。")


class TrainingRenderTests(unittest.TestCase):
    def test_renders_interactive_lesson_with_real_item_payload(self) -> None:
        from dashboard import render_training_section

        item = {
            "id": "ep1:1", "episode_id": "ep1", "episode": 1, "episode_title": "Pilot",
            "sentence_idx": 1, "english": "I have to go now",
            "start": 2.0, "end": 5.0, "context_start": 0.0, "context_end": 13.0,
            "priority_rank": 1,
            "source": "E01 · Pilot", "reason": "你回听过 2 次",
        }
        rendered = render_training_section("pool", [item, {**item, "id": "ep1:2"}, {**item, "id": "ep1:3"}])
        self.assertIn("开始今天的训练", rendered)
        self.assertIn("I have to go now", rendered)
        self.assertNotIn("我现在得走了", rendered)
        self.assertIn("/training/media", rendered)
        self.assertIn("/training/hint", rendered)
        self.assertIn("training-unlock-en", rendered)
        self.assertIn("training-unlock-zh", rendered)
        self.assertIn("UNLOCK_WINDOW_MS = 60000", rendered)
        self.assertIn("recent >= 4", rendered)
        self.assertIn('aria-label="无字幕原片"', rendered)
        self.assertIn("↻ 重播", rendered)
        self.assertIn("听更多上下文", rendered)
        self.assertIn("const groupSize = 10", rendered)
        self.assertIn('fetch("/training/grade"', rendered)
        self.assertIn("if (isCorrect) window.setTimeout(advanceQuestion, 700)", rendered)
        self.assertIn('$("training-next").hidden = true', rendered)
        self.assertIn("submitted.every((token, i) => token === expected[i])", rendered)
        self.assertIn("session = items.slice(groupOffset, groupOffset + groupSize)", rendered)
        self.assertIn("sessionErrors[b.id]", rendered)
        self.assertIn("const legacyCompleted = Math.ceil", rendered)
        self.assertIn("saved.nextOffset = groupOffset + total", rendered)

    def test_renders_empty_state_when_material_is_insufficient(self) -> None:
        from dashboard import render_training_section

        self.assertIn("再听一点", render_training_section("pool", []))

    def test_explains_when_today_feed_is_empty(self) -> None:
        from dashboard import render_training_section

        rendered = render_training_section("pool", [], feed=SimpleNamespace(clips=[]))
        self.assertIn("今日推荐暂时没有可训练的内容", rendered)


class TrainingMediaTests(unittest.TestCase):
    def test_ffmpeg_clip_excludes_subtitles_and_uses_browser_codecs(self) -> None:
        from training_media import _ffmpeg_command

        command = _ffmpeg_command(Path("source.mkv"), Path("clip.mp4"), 10.0, 15.0)
        self.assertIn("-sn", command)
        self.assertIn("libx264", command)
        self.assertIn("aac", command)
        self.assertEqual(command[-1], "clip.mp4")


if __name__ == "__main__":
    unittest.main()
