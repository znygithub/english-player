#!/usr/bin/env python3
"""Integration tests for the recommendation pipeline.

Covers the product spec's must-haves:
  - cluster: same episode + gap ≤ 60s → single clip; > 60s → split
  - region: extend backward by 1 context line; don't cross ≥ 15s silence
  - split: clips > 5min get split
  - clean pass: 2 consecutive passes → high stability, stays reviewing
  - abandon: connected playback Delete → all reviewing sentences -> 'abandoned'
  - cross-day: each day re-ranks fresh (no migration)
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

# Force a temp data dir before importing modules that use paths.
_TMP_HOME = tempfile.TemporaryDirectory()
import os
os.environ["HOME"] = _TMP_HOME.name


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


# Build a tiny ASS file for two episodes.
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


class RecommenderTestBase(unittest.TestCase):
    """Spin up a temp DB + a temp ASS file for one episode."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = tempfile.TemporaryDirectory()
        cls._db_path = Path(cls._tmpdir.name) / "db.sqlite"
        cls._ass_dir = Path(cls._tmpdir.name) / "ass"
        cls._ass_dir.mkdir()

        # Patch paths.DB_PATH before importing db modules.
        from paths import DATA_DIR
        cls._patch = patch("paths.DB_PATH", cls._db_path)
        cls._patch.start()
        # paths module is already imported with its values; we monkey-patch the
        # already-imported reference used by db.
        import db as _db
        _db.DB_PATH = cls._db_path

    @classmethod
    def tearDownClass(cls) -> None:
        cls._patch.stop()
        cls._tmpdir.cleanup()

    def setUp(self) -> None:
        # Fresh DB for every test.
        if self._db_path.exists():
            self._db_path.unlink()
        from db import init_db
        init_db()
        # Build a typical episode with many subtitles.
        # Sentences laid out so we can test cluster behavior:
        #   idx 0: 0–2s
        #   idx 1: 5–7s  (gap 3s)
        #   idx 2: 30–32s (gap 23s — < 60s, same cluster)
        #   idx 3: 100–102s (gap 68s — new cluster)
        #   idx 4: 130–132s (28s)
        #   idx 5: 200–202s (68s — new cluster)
        #   idx 6: 220–222s (18s)
        lines = [
            (0.0, 2.0, "Line zero."),
            (5.0, 7.0, "Line one."),
            (30.0, 32.0, "Line two."),
            (100.0, 102.0, "Line three."),
            (130.0, 132.0, "Line four."),
            (200.0, 202.0, "Line five."),
            (220.0, 222.0, "Line six."),
        ]
        self.ass_path = self._ass_dir / "ep1.ass"
        _write_ass(self.ass_path, lines)
        # remove parser cache if present
        cache = self.ass_path.with_suffix(self.ass_path.suffix + ".segments.json")
        if cache.exists():
            cache.unlink()

        from db import connect, upsert_episode
        with connect() as conn:
            upsert_episode(
                conn,
                episode_id="ep1",
                pool_id="pool-test",
                episode_num=1,
                title="Test Episode",
                video_path="/dev/null",
                ass_path=str(self.ass_path),
                duration_sec=300.0,
                sentence_count=len(lines),
            )
            conn.commit()
        self.now = _utc_now()

    # ------------------------------------------------------------------
    # helpers

    def _seed_review(
        self,
        sentence_idx: int,
        *,
        mark_count: int = 1,
        replay_only_count: int = 0,
        prev_sentence_count: int = 0,
        clean_pass_count: int = 0,
        status: str = "reviewing",
        last_watch_at: datetime | None = None,
        last_feed_at: datetime | None = None,
    ) -> None:
        from db import connect, upsert_memory_v2
        with connect() as conn:
            upsert_memory_v2(
                conn,
                episode_id="ep1",
                sentence_idx=sentence_idx,
                mark_count=mark_count,
                replay_only_count=replay_only_count,
                prev_sentence_count=prev_sentence_count,
                watch_replay_count=replay_only_count + prev_sentence_count,
                clean_pass_count=clean_pass_count,
                status=status,
                stability_days=0.5,
                first_seen_at=_iso(last_watch_at or self.now - timedelta(hours=24)),
                last_watch_at=_iso(last_watch_at or self.now - timedelta(hours=24)),
                last_feed_at=_iso(last_feed_at) if last_feed_at else None,
                importance=5.0 * mark_count,
            )
            conn.commit()


# ============================================================================
# Tests
# ============================================================================


class ClusterAndClipBuildingTests(RecommenderTestBase):
    def test_close_sentences_form_one_clip(self) -> None:
        self._seed_review(0, last_watch_at=self.now - timedelta(hours=24))
        self._seed_review(1, last_watch_at=self.now - timedelta(hours=24))
        self._seed_review(2, last_watch_at=self.now - timedelta(hours=24))

        from db import connect, set_daily_goal
        from recommender import pack_top_n_into_clips
        with connect() as conn:
            set_daily_goal(conn, "pool-test", 30)
            conn.commit()
            clips, _ = pack_top_n_into_clips(conn, "pool-test", 30)

        self.assertEqual(len(clips), 1)
        clip = clips[0]
        self.assertEqual(sorted(clip.review_indices), [0, 1, 2])
        # Region should start at 0 (no earlier context) and end around 32.
        self.assertLessEqual(clip.start_sec, 0.5)
        self.assertGreaterEqual(clip.end_sec, 32.0)

    def test_far_sentences_split_into_separate_clips(self) -> None:
        # idx 0 (0-2s) and idx 3 (100-102s) — gap >> 60s.
        self._seed_review(0)
        self._seed_review(3)

        from db import connect
        from recommender import pack_top_n_into_clips
        with connect() as conn:
            clips, _ = pack_top_n_into_clips(conn, "pool-test", 30)
        review_sets = [tuple(sorted(c.review_indices)) for c in clips]
        self.assertIn((0,), review_sets)
        self.assertIn((3,), review_sets)
        self.assertEqual(len(clips), 2)

    def test_silence_threshold_does_not_extend_context_over_15s(self) -> None:
        # idx 3 (100-102s). Previous subtitle ends at 32s (gap 68s ≥ 15s).
        # → no leading context; clip starts at 100s.
        self._seed_review(3)
        from db import connect
        from recommender import pack_top_n_into_clips
        with connect() as conn:
            clips, _ = pack_top_n_into_clips(conn, "pool-test", 30)
        self.assertEqual(len(clips), 1)
        # start should not have been extended backward past the 15s silence.
        self.assertGreaterEqual(clips[0].start_sec, 100.0 - 0.1)


class OversizeClipSplitTests(RecommenderTestBase):
    """Single cluster that spans > 5 minutes -> must be split."""

    def setUp(self) -> None:
        super().setUp()
        # Rewrite ASS with many close sentences spanning > 5 minutes.
        # 7 sentences, each ~ 60s apart starting at 0, ending at 360s.
        lines = [(i * 60.0, i * 60.0 + 2.0, f"Line {i}.") for i in range(7)]
        _write_ass(self.ass_path, lines)
        cache = self.ass_path.with_suffix(self.ass_path.suffix + ".segments.json")
        if cache.exists():
            cache.unlink()

    def test_long_cluster_gets_split(self) -> None:
        # Seed every sentence as reviewing; gaps are ~58s < 60s so they all
        # form one giant cluster spanning ~362s > 300s.
        for i in range(7):
            self._seed_review(i)
        from db import connect
        from recommender import pack_top_n_into_clips
        with connect() as conn:
            clips, _ = pack_top_n_into_clips(conn, "pool-test", 30)

        # Must produce more than one clip due to split.
        self.assertGreater(len(clips), 1)
        # No single resulting clip can exceed 5 minutes by much.
        for c in clips:
            self.assertLessEqual(c.duration_sec, 320.0)


class CleanPassAndMasteryTests(RecommenderTestBase):
    def _events_path(self, payloads: list[dict]) -> Path:
        path = Path(self._tmpdir.name) / "events.jsonl"
        path.write_text(
            "\n".join(json.dumps(p) for p in payloads) + "\n",
            encoding="utf-8",
        )
        return path

    def test_two_clean_passes_sets_high_stability_stays_reviewing(self) -> None:
        self._seed_review(0, mark_count=2, clean_pass_count=0)
        from db import connect, get_memory_v2
        from scheduler import MASTERED_STABILITY_DAYS
        from signal_processor import process_feed_clip

        events = self._events_path([
            {"type": "progress", "time_pos": 10.0},
        ])

        with connect() as conn:
            process_feed_clip(
                conn,
                episode_id="ep1",
                clip_start_sec=0.0,
                clip_end_sec=10.0,
                review_indices_json=json.dumps([0]),
                events_path=events,
                at=_iso(self.now),
            )
            row = get_memory_v2(conn, "ep1", 0)
            self.assertEqual(int(row["clean_pass_count"]), 1)
            self.assertEqual(row["status"], "reviewing")
            self.assertLess(float(row["stability_days"]), MASTERED_STABILITY_DAYS)

            process_feed_clip(
                conn,
                episode_id="ep1",
                clip_start_sec=0.0,
                clip_end_sec=10.0,
                review_indices_json=json.dumps([0]),
                events_path=events,
                at=_iso(self.now),
            )
            row = get_memory_v2(conn, "ep1", 0)
            self.assertGreaterEqual(int(row["clean_pass_count"]), 2)
            self.assertEqual(row["status"], "reviewing")
            self.assertGreaterEqual(float(row["stability_days"]), MASTERED_STABILITY_DAYS)

    def test_mastered_sentence_still_scored_but_low_weight(self) -> None:
        from db import connect, upsert_memory_v2
        from recommender import score_candidates
        from scheduler import MASTERED_STABILITY_DAYS

        fresh_at = _iso(self.now - timedelta(hours=1))
        with connect() as conn:
            upsert_memory_v2(
                conn,
                episode_id="ep1",
                sentence_idx=0,
                mark_count=1,
                clean_pass_count=2,
                status="reviewing",
                stability_days=MASTERED_STABILITY_DAYS,
                last_watch_at=fresh_at,
                last_feed_at=fresh_at,
                importance=5.0,
            )
            upsert_memory_v2(
                conn,
                episode_id="ep1",
                sentence_idx=3,
                mark_count=1,
                clean_pass_count=0,
                status="reviewing",
                stability_days=0.5,
                last_watch_at=fresh_at,
                importance=5.0,
            )
            conn.commit()
            candidates = score_candidates(conn, "pool-test")
            by_idx = {c.sentence_idx: c for c in candidates}
            self.assertIn(0, by_idx)
            self.assertIn(3, by_idx)
            self.assertGreater(by_idx[3].weight, by_idx[0].weight * 10)

    def test_neighbor_replay_breaks_clean_pass(self) -> None:
        # Seed three review sentences A=0, B=1, C=2 in one cluster.
        self._seed_review(0, clean_pass_count=0)
        self._seed_review(1, clean_pass_count=0)
        self._seed_review(2, clean_pass_count=0)

        # User pressed Enter at B (idx=1) during clip playback.
        events = self._events_path([
            {"type": "progress", "time_pos": 6.5},
            {"type": "replay", "time_pos": 6.0, "sentence_idx": 1},
            {"type": "progress", "time_pos": 33.0},
        ])

        from db import connect, get_memory_v2
        from signal_processor import process_feed_clip

        with connect() as conn:
            process_feed_clip(
                conn,
                episode_id="ep1",
                clip_start_sec=0.0,
                clip_end_sec=35.0,
                review_indices_json=json.dumps([0, 1, 2]),
                events_path=events,
                at=_iso(self.now),
            )
            for idx in (0, 1, 2):
                row = get_memory_v2(conn, "ep1", idx)
                self.assertEqual(
                    int(row["clean_pass_count"]), 0,
                    f"sentence {idx} should be clean_pass_count=0 (邻居 B 出问题)",
                )


class AbandonOnDeleteTests(RecommenderTestBase):
    def test_abandon_clip_marks_all_reviewing_sentences(self) -> None:
        self._seed_review(0)
        self._seed_review(1)
        self._seed_review(2, clean_pass_count=2, status="reviewing")  # logically mastered

        from db import connect, get_memory_v2
        from daily_feed import build_today_feed, abandon_clip

        feed = build_today_feed("pool-test")
        self.assertTrue(feed.clips)

        # Find a clip that covers idx 0 / 1.
        target_index = None
        for i, c in enumerate(feed.clips):
            if 0 in c.review_indices or 1 in c.review_indices:
                target_index = i
                break
        self.assertIsNotNone(target_index)

        abandon_clip("pool-test", feed.feed_id, target_index)

        with connect() as conn:
            for idx in (0, 1):
                row = get_memory_v2(conn, "ep1", idx)
                self.assertEqual(
                    row["status"], "abandoned",
                    f"sentence {idx} should be abandoned",
                )
            # logically mastered sentence should stay reviewing / untouched
            row = get_memory_v2(conn, "ep1", 2)
            self.assertEqual(row["status"], "reviewing")
            self.assertGreaterEqual(int(row["clean_pass_count"]), 2)


class MasteredMigrationTests(RecommenderTestBase):
    def test_legacy_mastered_rows_migrated_to_reviewing(self) -> None:
        from db import connect, ensure_memory_schema, get_memory_v2, upsert_memory_v2
        from scheduler import MASTERED_STABILITY_DAYS

        with connect() as conn:
            upsert_memory_v2(
                conn,
                episode_id="ep1",
                sentence_idx=4,
                mark_count=1,
                clean_pass_count=2,
                status="mastered",
                stability_days=3.0,
            )
            conn.commit()
            ensure_memory_schema(conn)
            conn.commit()
            row = get_memory_v2(conn, "ep1", 4)
            self.assertEqual(row["status"], "reviewing")
            self.assertGreaterEqual(float(row["stability_days"]), MASTERED_STABILITY_DAYS)


class CrossDayNoMigrationTests(RecommenderTestBase):
    def test_each_day_rebuilds_from_current_weights(self) -> None:
        self._seed_review(0)
        self._seed_review(3)

        from datetime import date
        from daily_feed import build_today_feed

        today_date = date.today()
        yesterday = (today_date - timedelta(days=1)).isoformat()
        today = today_date.isoformat()

        # Build a feed dated yesterday in DB directly.
        from db import connect
        from feed import ensure_feed_schema, Feed, save_feed, Clip
        with connect() as conn:
            ensure_feed_schema(conn)
            save_feed(
                conn,
                Feed(
                    feed_id="pool-test-y",
                    pool_id="pool-test",
                    feed_date=yesterday,
                    daily_goal=30,
                    generated_at=_iso(self.now - timedelta(days=1)),
                    clips=[
                        Clip(
                            episode_id="ep1", episode_num=1,
                            episode_title="Test", video_path="/dev/null",
                            ass_path=str(self.ass_path),
                            start_sec=0.0, end_sec=10.0, duration_sec=10.0,
                            preview_text="stale", review_indices=[0],
                            anchor_sentence_idx=0,
                        )
                    ],
                ),
            )
            conn.commit()

        # Today's feed is built from scratch — it must NOT inherit the
        # `played_at` or contents of yesterday's feed.
        feed_today = build_today_feed("pool-test")
        self.assertEqual(feed_today.feed_date, today)
        self.assertNotEqual(feed_today.feed_id, "pool-test-y")


if __name__ == "__main__":
    unittest.main()
