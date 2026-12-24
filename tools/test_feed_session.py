#!/usr/bin/env python3
"""Tests for feed session action polling."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from session_actions import peek_feed_action, read_feed_action


class FeedSessionActionTests(unittest.TestCase):
    def test_peek_empty_returns_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.jsonl"
            path.write_text("", encoding="utf-8")
            self.assertIsNone(peek_feed_action(path))

    def test_peek_prev_clip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.jsonl"
            path.write_text('{"type":"prev_clip","time_pos":1.0}\n', encoding="utf-8")
            self.assertEqual(peek_feed_action(path), "prev_clip")

    def test_peek_next_clip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.jsonl"
            path.write_text('{"type":"next_clip","time_pos":1.0}\n', encoding="utf-8")
            self.assertEqual(peek_feed_action(path), "next_clip")

    def test_read_empty_is_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.jsonl"
            path.write_text("", encoding="utf-8")
            self.assertEqual(read_feed_action(path), "closed")


if __name__ == "__main__":
    unittest.main()
