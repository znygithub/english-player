#!/usr/bin/env python3
"""Tests for the connected (single-window) feed playback loop.

The key invariant: when the dashboard's 「复习」 button kicks off play_feed,
the resulting mpv process must receive ALL currently-unplayed clips, in
order, in a single window — not just the first clip — and each clip
transition must surface an OSD progress indicator.
"""

from __future__ import annotations

import tempfile
import unittest
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import play_feed
import play
import session_actions
from play_feed import (
    feed_completion_text,
    feed_progress_text,
    get_unplayed_for_play,
    should_commit_feed_clip,
)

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


_TMP_HOME = tempfile.TemporaryDirectory()
import os

os.environ["HOME"] = _TMP_HOME.name


@dataclass
class _StubClip:
    episode_num: int = 1
    start_sec: float = 0.0
    end_sec: float = 10.0


@dataclass
class _StubFeed:
    feed_id: str = "stub-feed"
    clips: list = None  # populated in __post_init__

    def __post_init__(self) -> None:
        if self.clips is None:
            self.clips = []


class _LiveProc:
    """Stub for a still-running mpv subprocess (poll() -> None)."""

    def poll(self):
        return None


class FeedUnplayedResumeTests(unittest.TestCase):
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
            set_daily_goal(conn, "pool-test", 5)
            for idx in range(5):
                upsert_memory_v2(
                    conn,
                    episode_id="ep1",
                    sentence_idx=idx,
                    mark_count=1,
                    status="reviewing",
                    stability_days=0.5,
                    first_seen_at=_iso(self.now),
                    last_watch_at=_iso(self.now),
                    importance=5.0,
                )
            conn.commit()

    def test_get_unplayed_for_play_resumes_after_partial_progress(self) -> None:
        from daily_feed import build_today_feed
        from db import connect

        feed = build_today_feed("pool-test")
        self.assertGreaterEqual(len(feed.clips), 2)
        played_through = min(2, len(feed.clips) - 1)
        with connect() as conn:
            for idx in range(played_through):
                conn.execute(
                    """
                    UPDATE feed_clips SET played_at = ?
                    WHERE feed_id = ? AND clip_index = ?
                    """,
                    (_iso(self.now), feed.feed_id, idx),
                )
            conn.commit()

        loaded = get_unplayed_for_play("pool-test")
        self.assertIsNotNone(loaded)
        feed2, playlist, played_count, total = loaded
        self.assertEqual(played_count, played_through)
        self.assertEqual(total, len(feed2.clips))
        self.assertEqual(len(playlist), total - played_through)
        self.assertEqual(playlist[0][0], played_through)
        indices = [i for i, _ in playlist]
        self.assertEqual(indices, list(range(played_through, total)))


@contextmanager
def _patched_run_feed(
    playlist,
    *,
    actions: list[str] | None = None,
    ipc_exists: bool = False,
    today_played: int = 0,
    today_total: int | None = None,
):
    """Patch out all of run_feed's side effects so we can probe its loop."""
    feed = _StubFeed(clips=[c for _, c in playlist])
    today_total = today_total if today_total is not None else len(playlist) + today_played
    captured = {"calls": [], "show_text": None}

    def fake_get_unplayed(pool_id: str):
        return feed, playlist, today_played, today_total

    action_queue = list(actions or [])

    def fake_play_feed_clip(
        pool_id, feed_arg, clip, clip_index, proc, ipc_path, mark_helper, **kw
    ):
        captured["calls"].append(
            {
                "clip_index": clip_index,
                "clip": clip,
                "progress_text": kw.get("progress_text"),
                "can_go_prev": kw.get("can_go_prev"),
            }
        )
        action = action_queue.pop(0) if action_queue else "end"
        return 0, action, proc or _LiveProc(), mark_helper

    real_exists_target = play_feed.FEED_MPV_IPC

    def fake_exists(self):  # noqa: ANN001 - patched method
        if self == real_exists_target:
            return ipc_exists
        return False

    with (
        patch.object(play_feed, "ensure_today_feed", return_value=feed),
        patch.object(play_feed, "get_unplayed_for_play", side_effect=fake_get_unplayed),
        patch.object(play_feed, "play_feed_clip", side_effect=fake_play_feed_clip),
        patch.object(play_feed, "close_feed_mpv"),
        patch.object(play_feed, "mpv_ipc_show_text") as show_text,
        patch("play_feed.connect"),
        patch("play_feed.time.sleep"),
        patch("pathlib.PosixPath.exists", fake_exists),
    ):
        captured["show_text"] = show_text
        yield captured


class FeedProgressTextTests(unittest.TestCase):
    def test_basic_format(self) -> None:
        self.assertEqual(
            feed_progress_text(1, 20, today_pos=9, today_total=28),
            "今日 9/28 · 本条 1/20 · 还剩 19 条",
        )

    def test_last_clip_has_zero_remaining(self) -> None:
        self.assertEqual(
            feed_progress_text(20, 20, today_pos=28, today_total=28),
            "今日 28/28 · 本条 20/20 · 还剩 0 条",
        )

    def test_completion_message(self) -> None:
        self.assertEqual(feed_completion_text(28), "复习完成 · 共 28 条")


class FeedCompletionSemanticsTests(unittest.TestCase):
    def test_natural_end_commits_clip(self) -> None:
        self.assertTrue(should_commit_feed_clip("end", 0))

    def test_manual_next_does_not_commit_clip(self) -> None:
        self.assertFalse(should_commit_feed_clip("next_clip", 0))

    def test_delete_and_prev_do_not_commit_clip(self) -> None:
        self.assertFalse(should_commit_feed_clip("remove_clip", 0))
        self.assertFalse(should_commit_feed_clip("prev_clip", 0))

    def test_window_close_does_not_commit_clip(self) -> None:
        self.assertFalse(should_commit_feed_clip("closed", 0))


class FeedActionParsingTests(unittest.TestCase):
    def test_partial_json_line_does_not_crash_action_polling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            events = Path(tmp) / "events.jsonl"
            events.write_text(
                '{"type":"progress","time_pos":1.0}\n'
                '{"type":"next_clip","time_pos":2.0}\n'
                '{"type":"progress",',
                encoding="utf-8",
            )
            self.assertEqual(session_actions.peek_feed_action(events), "next_clip")

    def test_read_action_without_terminal_event_is_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            events = Path(tmp) / "events.jsonl"
            events.write_text(
                '{"type":"progress","time_pos":1.0}\n'
                '{"type":"shutdown","time_pos":2.0}\n',
                encoding="utf-8",
            )
            self.assertEqual(session_actions.read_feed_action(events), "closed")


class FeedSwitchVerificationTests(unittest.TestCase):
    def test_wait_feed_mpv_ipc_requires_live_socket(self) -> None:
        with (
            patch.object(Path, "exists", return_value=True),
            patch.object(play, "mpv_ipc_request", return_value=None),
            patch.object(play, "time") as fake_time,
        ):
            fake_time.monotonic.side_effect = [0.0, 0.01, 0.02]
            fake_time.sleep.side_effect = None
            self.assertFalse(play.wait_feed_mpv_ipc(Path("/tmp/stale.sock"), timeout=0.015))

    def test_wait_feed_mpv_ipc_accepts_responding_socket(self) -> None:
        with (
            patch.object(Path, "exists", return_value=True),
            patch.object(play, "mpv_ipc_request", return_value={"error": "success", "data": 123}),
        ):
            self.assertTrue(play.wait_feed_mpv_ipc(Path("/tmp/live.sock"), timeout=0.1))

    def test_switch_reports_failure_when_mpv_does_not_land_on_target(self) -> None:
        def fake_property(_ipc_path, name):
            return "/same/video.mkv" if name == "path" else 442.0

        with (
            patch.object(play, "build_feed_clip_payload", return_value={"video": "/target/video.mkv", "start": 1418.6}),
            patch.object(play, "send_feed_script_message", return_value=True),
            patch.object(play, "_mpv_get_property", side_effect=fake_property),
            patch.object(play, "FEED_SWITCH_VERIFY_SEC", 0.01),
            patch.object(play.time, "sleep"),
        ):
            ok = play.switch_feed_clip(
                Path("/tmp/feed.ipc"),
                video_path=Path("/target/video.mkv"),
                ass_path=Path("/tmp/subs.ass"),
                start=1418.6,
                end=1500.8,
                events_path=Path("/tmp/events.jsonl"),
                feed_id="feed",
                clip_index=1,
            )

        self.assertFalse(ok)

    def test_switch_reports_success_when_mpv_lands_near_target_start(self) -> None:
        with (
            patch.object(play, "build_feed_clip_payload", return_value={"video": "/target/video.mkv", "start": 1418.6}),
            patch.object(play, "send_feed_script_message", return_value=True),
            patch.object(play, "_mpv_get_property", side_effect=["/target/video.mkv", 1419.0]),
            patch.object(play.time, "sleep"),
        ):
            ok = play.switch_feed_clip(
                Path("/tmp/feed.ipc"),
                video_path=Path("/target/video.mkv"),
                ass_path=Path("/tmp/subs.ass"),
                start=1418.6,
                end=1500.8,
                events_path=Path("/tmp/events.jsonl"),
                feed_id="feed",
                clip_index=1,
            )

        self.assertTrue(ok)


class RunFeedConnectedPlaybackTests(unittest.TestCase):
    """The bug we're guarding against: 'play one clip and quit'.

    These tests pin the invariant that run_feed funnels EVERY unplayed clip
    into a single mpv session (via play_feed_clip) before returning.
    """

    def test_all_unplayed_clips_are_played_in_one_session(self) -> None:
        playlist = [(i, _StubClip(episode_num=i + 1)) for i in range(28)]
        with _patched_run_feed(playlist) as captured:
            code = play_feed.run_feed("bcs-s04")
        self.assertEqual(code, 0)
        self.assertEqual(len(captured["calls"]), 28)
        self.assertEqual(
            [c["clip_index"] for c in captured["calls"]],
            [i for i, _ in playlist],
        )

    def test_resume_session_starts_at_first_unplayed_index(self) -> None:
        playlist = [(i, _StubClip(episode_num=i + 1)) for i in range(2, 5)]
        with _patched_run_feed(playlist, today_played=2, today_total=5) as captured:
            play_feed.run_feed("bcs-s04")
        self.assertEqual(len(captured["calls"]), 3)
        self.assertEqual([c["clip_index"] for c in captured["calls"]], [2, 3, 4])
        self.assertEqual(
            captured["calls"][0]["progress_text"],
            "今日 3/5 · 本条 1/3 · 还剩 2 条",
        )

    def test_progress_text_increments_each_clip(self) -> None:
        playlist = [(i, _StubClip()) for i in range(5)]
        with _patched_run_feed(playlist, today_played=3, today_total=8) as captured:
            play_feed.run_feed("bcs-s04")
        progress_texts = [c["progress_text"] for c in captured["calls"]]
        self.assertEqual(
            progress_texts,
            [
                "今日 4/8 · 本条 1/5 · 还剩 4 条",
                "今日 5/8 · 本条 2/5 · 还剩 3 条",
                "今日 6/8 · 本条 3/5 · 还剩 2 条",
                "今日 7/8 · 本条 4/5 · 还剩 1 条",
                "今日 8/8 · 本条 5/5 · 还剩 0 条",
            ],
        )

    def test_manual_next_advances_to_next_clip(self) -> None:
        playlist = [(i, _StubClip(episode_num=i + 1)) for i in range(3)]
        with _patched_run_feed(playlist, actions=["next_clip", "end", "end"]) as captured:
            code = play_feed.run_feed("bcs-s04")
        self.assertEqual(code, 0)
        self.assertEqual([c["clip_index"] for c in captured["calls"]], [0, 1, 2])

    def test_window_close_stops_feed(self) -> None:
        playlist = [(i, _StubClip(episode_num=i + 1)) for i in range(3)]
        with _patched_run_feed(playlist, actions=["closed"]) as captured:
            code = play_feed.run_feed("bcs-s04")
        self.assertEqual(code, 0)
        self.assertEqual([c["clip_index"] for c in captured["calls"]], [0])

    def test_first_clip_disallows_prev(self) -> None:
        playlist = [(i, _StubClip()) for i in range(3)]
        with _patched_run_feed(playlist) as captured:
            play_feed.run_feed("bcs-s04")
        self.assertFalse(captured["calls"][0]["can_go_prev"])
        self.assertTrue(captured["calls"][1]["can_go_prev"])

    def test_completion_osd_is_emitted_before_close(self) -> None:
        playlist = [(i, _StubClip()) for i in range(3)]
        with _patched_run_feed(playlist, ipc_exists=True) as captured:
            play_feed.run_feed("bcs-s04")
        show_text = captured["show_text"]
        completion_calls = [
            call for call in show_text.call_args_list
            if "复习完成" in (call.args[1] if len(call.args) > 1 else "")
        ]
        self.assertEqual(len(completion_calls), 1, show_text.call_args_list)


if __name__ == "__main__":
    unittest.main()
