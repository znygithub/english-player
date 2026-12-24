#!/usr/bin/env python3
"""Tests for ASS/SRT subtitle parsing and cache invalidation."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from subtitle_parser import load_or_parse_sentences, parse_ass, segments_cache_path


class SubtitleParserTests(unittest.TestCase):
    def test_ass_empty_name_does_not_leak_margin_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ass = Path(tmp) / "ep.ass"
            ass.write_text(
                "\n".join(
                    [
                        "[Events]",
                        r"Dialogue: 0,0:00:01.10,0:00:03.20,Default,,0000,0000,0000,,你好\N{\fs14}Hello there.",
                        r"Dialogue: 0,0:00:04.00,0:00:06.50,Default,,0,0,0,,太棒了\N{\fs12\1c&H0033B3FD}That is amazing.",
                        r"Dialogue: 0,0:00:07.00,0:00:08.50,Default,,0,0,0,,纯中文旁白",
                    ]
                ),
                encoding="utf-8",
            )
            sentences = parse_ass(ass)
            self.assertEqual(len(sentences), 2)
            self.assertEqual(sentences[0].text_en, "Hello there.")
            self.assertEqual(sentences[0].text_zh, "你好")
            self.assertEqual(sentences[1].text_en, "That is amazing.")
            self.assertEqual(sentences[1].text_zh, "太棒了")

    def test_parses_srt_bilingual_and_english_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            srt = Path(tmp) / "ep.srt"
            srt.write_text(
                "\n".join(
                    [
                        "1",
                        "00:00:01,500 --> 00:00:03,750",
                        "我们得走了",
                        "We have to go now.",
                        "",
                        "2",
                        "00:00:05,000 --> 00:00:07,200",
                        "<i>Just English line.</i>",
                    ]
                ),
                encoding="utf-8",
            )
            sentences = parse_ass(srt)
            self.assertEqual(len(sentences), 2)
            self.assertAlmostEqual(sentences[0].start, 1.5)
            self.assertEqual(sentences[0].text_en, "We have to go now.")
            self.assertEqual(sentences[0].text_zh, "我们得走了")
            self.assertEqual(sentences[1].text_en, "Just English line.")
            self.assertEqual(sentences[1].text_zh, "")

    def test_cache_refreshes_when_source_subtitle_is_newer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ass = Path(tmp) / "ep.ass"
            ass.write_text(
                r"Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,旧\NOld line",
                encoding="utf-8",
            )
            first = load_or_parse_sentences(ass)
            self.assertEqual(first[0].text_en, "Old line")

            cache = segments_cache_path(ass)
            ass.write_text(
                r"Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,新\NNew line",
                encoding="utf-8",
            )
            newer_mtime = cache.stat().st_mtime + 5.0
            os.utime(ass, (newer_mtime, newer_mtime))

            second = load_or_parse_sentences(ass)
            self.assertEqual(second[0].text_en, "New line")


if __name__ == "__main__":
    unittest.main()
