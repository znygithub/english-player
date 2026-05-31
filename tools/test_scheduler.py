#!/usr/bin/env python3
"""Unit tests for the spec-driven scheduler."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from scheduler import (
    BEHAVIOR_WEIGHT_MARK,
    BEHAVIOR_WEIGHT_PREV,
    BEHAVIOR_WEIGHT_REPLAY,
    MASTERED_STABILITY_DAYS,
    MASTERY_CLEAN_PASS_COUNT,
    behavior_intensity,
    days_since,
    forgetting_score,
    initial_stability,
    judge_clean_pass,
    pacing_penalty,
    sentence_weight,
    stability_after_clean_pass,
)


def _hours_ago(h: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=h)).isoformat()


class BehaviorWeightTests(unittest.TestCase):
    def test_5_2_1_weights(self) -> None:
        self.assertEqual(behavior_intensity(1, 0, 0), BEHAVIOR_WEIGHT_MARK)
        self.assertEqual(behavior_intensity(0, 1, 0), BEHAVIOR_WEIGHT_REPLAY)
        self.assertEqual(behavior_intensity(0, 0, 1), BEHAVIOR_WEIGHT_PREV)
        # repeated marks add up: 2 marks + 3 replays = 5*2 + 2*3 = 16
        self.assertEqual(behavior_intensity(2, 3, 0), 16.0)

    def test_no_signal_means_zero(self) -> None:
        self.assertEqual(behavior_intensity(0, 0, 0), 0.0)


class PacingPenaltyTests(unittest.TestCase):
    def test_new_user_no_penalty(self) -> None:
        self.assertEqual(
            pacing_penalty(
                last_feed_at=None,
                clean_pass_count=0,
                heard_in_episode=False,
            ),
            1.0,
        )

    def test_each_pen_is_multiplicative(self) -> None:
        # recent feed only
        a = pacing_penalty(
            last_feed_at=_hours_ago(12),
            clean_pass_count=0,
            heard_in_episode=False,
        )
        # clean pass only
        b = pacing_penalty(
            last_feed_at=None,
            clean_pass_count=1,
            heard_in_episode=False,
        )
        # heard only
        c = pacing_penalty(
            last_feed_at=None,
            clean_pass_count=0,
            heard_in_episode=True,
        )
        # all three
        d = pacing_penalty(
            last_feed_at=_hours_ago(12),
            clean_pass_count=1,
            heard_in_episode=True,
        )
        self.assertAlmostEqual(d, a * b * c, places=6)
        self.assertGreater(a, 0.0)


class SentenceWeightTests(unittest.TestCase):
    def test_no_signal_yields_zero(self) -> None:
        self.assertEqual(
            sentence_weight(
                mark_count=0,
                replay_only_count=0,
                prev_sentence_count=0,
                stability_days=0.5,
                last_signal_at=_hours_ago(72),
                last_feed_at=None,
                clean_pass_count=0,
                heard_in_episode=False,
            ),
            0.0,
        )

    def test_recently_marked_low_weight(self) -> None:
        # spec §5.2: "刚标完 → 还记得牢 → 该再听了 ≈ 0 → 权重低"
        fresh = sentence_weight(
            mark_count=1,
            replay_only_count=0,
            prev_sentence_count=0,
            stability_days=0.5,
            last_signal_at=_hours_ago(0.1),
            last_feed_at=None,
            clean_pass_count=0,
            heard_in_episode=False,
        )
        aged = sentence_weight(
            mark_count=1,
            replay_only_count=0,
            prev_sentence_count=0,
            stability_days=0.5,
            last_signal_at=_hours_ago(48),
            last_feed_at=None,
            clean_pass_count=0,
            heard_in_episode=False,
        )
        self.assertLess(fresh, aged)


class CleanPassJudgeTests(unittest.TestCase):
    def test_clean(self) -> None:
        outcome = judge_clean_pass(
            sentence_idx=5,
            total_sentences=20,
            sentence_end_sec=120.0,
            max_played_time_pos=121.0,
            struggle_indices=set(),
        )
        self.assertEqual(outcome, "clean")

    def test_dirty_when_self_replayed(self) -> None:
        outcome = judge_clean_pass(
            sentence_idx=5,
            total_sentences=20,
            sentence_end_sec=120.0,
            max_played_time_pos=121.0,
            struggle_indices={5},
        )
        self.assertEqual(outcome, "dirty")

    def test_dirty_when_neighbor_replayed(self) -> None:
        # spec §5.4 邻居牵连: A 的窗口 = {A-1, A, B} (B=A+1)
        # B 出问题 -> A 也清零
        outcome = judge_clean_pass(
            sentence_idx=5,
            total_sentences=20,
            sentence_end_sec=120.0,
            max_played_time_pos=121.0,
            struggle_indices={6},  # next neighbor
        )
        self.assertEqual(outcome, "dirty")
        # previous neighbor too
        outcome2 = judge_clean_pass(
            sentence_idx=5,
            total_sentences=20,
            sentence_end_sec=120.0,
            max_played_time_pos=121.0,
            struggle_indices={4},
        )
        self.assertEqual(outcome2, "dirty")

    def test_not_played_when_clip_stops_short(self) -> None:
        outcome = judge_clean_pass(
            sentence_idx=5,
            total_sentences=20,
            sentence_end_sec=120.0,
            max_played_time_pos=118.0,  # ended before sentence.end - 0.5
            struggle_indices=set(),
        )
        self.assertEqual(outcome, "not_played")

    def test_far_replay_outside_window_does_not_pollute(self) -> None:
        outcome = judge_clean_pass(
            sentence_idx=5,
            total_sentences=20,
            sentence_end_sec=120.0,
            max_played_time_pos=121.0,
            struggle_indices={10},  # well outside ±1 window
        )
        self.assertEqual(outcome, "clean")


class InitialStabilityTests(unittest.TestCase):
    def test_mark_initial_smaller_than_replay(self) -> None:
        # Spec: M 标 0.4 < Enter 重听 0.6 < 跳上一句 0.8
        self.assertLess(
            initial_stability(mark_count=1),
            initial_stability(replay_only_count=1),
        )
        self.assertLess(
            initial_stability(replay_only_count=1),
            initial_stability(prev_sentence_count=1),
        )


class StabilityAfterCleanPassTests(unittest.TestCase):
    def test_second_clean_pass_pulls_to_mastered_stability(self) -> None:
        after_one = stability_after_clean_pass(1.0, 1)
        self.assertLess(after_one, MASTERED_STABILITY_DAYS)
        after_two = stability_after_clean_pass(after_one, MASTERY_CLEAN_PASS_COUNT)
        self.assertGreaterEqual(after_two, MASTERED_STABILITY_DAYS)

    def test_already_high_stability_not_reduced(self) -> None:
        high = 20.0
        result = stability_after_clean_pass(high, MASTERY_CLEAN_PASS_COUNT)
        self.assertGreaterEqual(result, high)


class TimeHelperTests(unittest.TestCase):
    def test_days_since_zero_for_now(self) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        self.assertAlmostEqual(days_since(now_iso), 0.0, places=2)

    def test_days_since_none_is_large(self) -> None:
        self.assertGreater(days_since(None), 100.0)


if __name__ == "__main__":
    unittest.main()
