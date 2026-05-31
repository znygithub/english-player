#!/usr/bin/env python3
"""Tests for today_progress state machine and dashboard primary CTA."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

_TMP_HOME = tempfile.TemporaryDirectory()
import os

os.environ["HOME"] = _TMP_HOME.name

_ASS_HEADER = """[Script Info]
ScriptType: v4.00+

[V4+ Styles]
Format: Name, Fontname, Fontsize
Style: Default,Arial,20

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _ass_time(seconds: float) -> str:
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _write_ass(path: Path, lines: list[tuple[float, float, str]]) -> None:
    body = [_ASS_HEADER]
    for start, end, text in lines:
        body.append(
            f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},Default,,0,0,0,,"
            f"{{\\fs14}}{text}"
        )
    path.write_text("\n".join(body) + "\n", encoding="utf-8")


def _iso(dt: datetime) -> str:
    return dt.isoformat()


class TodayProgressTestBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = tempfile.TemporaryDirectory()
        cls._db_path = Path(cls._tmpdir.name) / "db.sqlite"
        cls._ass_dir = Path(cls._tmpdir.name) / "ass"
        cls._ass_dir.mkdir()
        cls._patch = patch("paths.DB_PATH", cls._db_path)
        cls._patch.start()
        import db as _db

        _db.DB_PATH = cls._db_path

    @classmethod
    def tearDownClass(cls) -> None:
        cls._patch.stop()
        cls._tmpdir.cleanup()

    def setUp(self) -> None:
        if self._db_path.exists():
            self._db_path.unlink()
        from db import init_db

        init_db()
        self.now = datetime.now(timezone.utc)
        lines = [
            (0.0, 2.0, "Line zero."),
            (5.0, 7.0, "Line one."),
            (30.0, 32.0, "Line two."),
            (100.0, 102.0, "Line three."),
            (130.0, 132.0, "Line four."),
            (200.0, 202.0, "Line five."),
        ]
        self.ass_path = self._ass_dir / "ep1.ass"
        _write_ass(self.ass_path, lines)
        from db import connect, set_daily_goal, upsert_episode, upsert_memory_v2

        with connect() as conn:
            upsert_episode(
                conn,
                episode_id="ep1",
                pool_id="pool-test",
                episode_num=1,
                title="Test",
                video_path="/dev/null",
                ass_path=str(self.ass_path),
                duration_sec=300.0,
                sentence_count=len(lines),
            )
            set_daily_goal(conn, "pool-test", 6)
            for idx in range(6):
                upsert_memory_v2(
                    conn,
                    episode_id="ep1",
                    sentence_idx=idx,
                    mark_count=1,
                    status="reviewing",
                    stability_days=0.5,
                    first_seen_at=_iso(self.now - timedelta(hours=24)),
                    last_watch_at=_iso(self.now - timedelta(hours=24)),
                    importance=5.0,
                )
            conn.commit()

    def _build_feed(self):
        from daily_feed import build_today_feed

        return build_today_feed("pool-test")


class PoolStatsTests(TodayProgressTestBase):
    def test_mastered_count_uses_clean_pass_threshold(self) -> None:
        from db import connect, upsert_memory_v2
        from today_progress import compute_pool_stats

        with connect() as conn:
            upsert_memory_v2(
                conn,
                episode_id="ep1",
                sentence_idx=0,
                mark_count=1,
                clean_pass_count=2,
                status="reviewing",
                stability_days=14.0,
            )
            conn.commit()
        stats = compute_pool_stats("pool-test")
        self.assertEqual(stats.mastered_total, 1)
        # 5 seeded reviewing + 1 now mastered logically -> 5 active remaining
        self.assertEqual(stats.reviewing_total, 5)


class NotStartedStateTests(TodayProgressTestBase):
    def test_no_feed_is_not_started(self) -> None:
        from today_progress import compute_today_progress

        progress = compute_today_progress("pool-test", feed=None)
        self.assertEqual(progress.state, "not_started")

    def test_feed_with_zero_plays_is_not_started(self) -> None:
        from today_progress import compute_today_progress

        feed = self._build_feed()
        progress = compute_today_progress("pool-test", feed)
        self.assertEqual(progress.state, "not_started")
        self.assertGreater(len(feed.clips), 0)

    def test_after_one_clip_played_becomes_in_progress(self) -> None:
        from db import connect
        from today_progress import compute_today_progress

        feed = self._build_feed()
        self.assertGreaterEqual(len(feed.clips), 2, "need multiple clips for partial progress")
        with connect() as conn:
            conn.execute(
                """
                UPDATE feed_clips SET played_at = ?
                WHERE feed_id = ? AND clip_index = 0
                """,
                (_iso(self.now), feed.feed_id),
            )
            conn.commit()
        progress = compute_today_progress("pool-test", feed)
        self.assertEqual(progress.state, "in_progress")


class StartOrContinueTests(TodayProgressTestBase):
    @patch("dashboard._launch_unplayed_feed", return_value="started")
    @patch("dashboard.build_today_feed")
    @patch("dashboard.load_current_feed", return_value=None)
    @patch("dashboard.compute_today_progress")
    def test_not_started_builds_feed_then_plays(
        self, mock_progress, mock_load, mock_build, mock_launch
    ) -> None:
        from dashboard import start_or_continue_feed
        from feed import Clip, Feed
        from unittest.mock import MagicMock

        mock_progress.return_value = MagicMock(state="not_started")
        mock_build.return_value = Feed(
            feed_id="pool-test-daily",
            pool_id="pool-test",
            feed_date="2026-01-01",
            daily_goal=30,
            generated_at=_iso(self.now),
            clips=[
                Clip(
                    episode_id="ep1",
                    episode_num=1,
                    episode_title="Test",
                    video_path="/dev/null",
                    ass_path=str(self.ass_path),
                    start_sec=0.0,
                    end_sec=10.0,
                    duration_sec=10.0,
                    preview_text="hi",
                    review_indices=[0],
                )
            ],
        )

        msg = start_or_continue_feed("pool-test")
        mock_build.assert_called_once_with("pool-test")
        mock_launch.assert_called_once()
        self.assertEqual(msg, "started")

    @patch("dashboard.launch_feed_all", return_value="started")
    def test_in_progress_plays_without_build(self, mock_launch) -> None:
        from dashboard import start_or_continue_feed
        from db import connect

        feed = self._build_feed()
        self.assertGreaterEqual(len(feed.clips), 2)
        with connect() as conn:
            conn.execute(
                """
                UPDATE feed_clips SET played_at = ?
                WHERE feed_id = ? AND clip_index = 0
                """,
                (_iso(self.now), feed.feed_id),
            )
            conn.commit()

        with patch("dashboard.build_today_feed") as mock_build:
            msg = start_or_continue_feed("pool-test")
            mock_build.assert_not_called()
        mock_launch.assert_called_once()
        self.assertEqual(msg, "started")

    @patch("dashboard.launch_feed_all", return_value="started")
    def test_goal_done_appends_extra_then_plays(self, mock_launch) -> None:
        from dashboard import start_or_continue_feed
        from db import connect, set_daily_goal

        with connect() as conn:
            set_daily_goal(conn, "pool-test", 3)
            conn.commit()
        feed = self._build_feed()
        with connect() as conn:
            conn.execute(
                """
                UPDATE feed_clips SET played_at = ?
                WHERE feed_id = ?
                """,
                (_iso(self.now), feed.feed_id),
            )
            conn.commit()

        msg = start_or_continue_feed("pool-test")
        mock_launch.assert_called_once()
        self.assertEqual(msg, "started")


class RemovedRouteTests(TodayProgressTestBase):
    def test_regenerate_route_returns_404(self) -> None:
        import socketserver
        import threading
        import urllib.error
        import urllib.request

        from dashboard import make_handler

        class QuietHandler(make_handler("pool-test")):
            def log_message(self, format, *args):
                return

        with socketserver.TCPServer(("127.0.0.1", 0), QuietHandler) as httpd:
            host, port = httpd.server_address
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            try:
                req = urllib.request.Request(
                    f"http://{host}:{port}/feed/regenerate",
                    data=b"",
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req)
                self.assertEqual(ctx.exception.code, 404)
            finally:
                httpd.shutdown()
                thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
