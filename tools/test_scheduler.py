#!/usr/bin/env python3
"""Unit tests for scheduler signal scoring."""

from __future__ import annotations

import unittest

from scheduler import (
    compute_importance,
    compute_initial_difficulty,
    initial_stability,
    priority_score,
)


class SchedulerSignalTests(unittest.TestCase):
    def test_compute_importance_separates_signal_types(self) -> None:
        self.assertEqual(compute_importance(2, 3, 1), 2 * 5.0 + 3 * 2.0 + 1 * 1.5)
        self.assertGreater(
            compute_importance(2, 0, 0),
            compute_importance(1, 0, 0),
        )

    def test_mark_count_increases_initial_difficulty(self) -> None:
        self.assertGreater(
            compute_initial_difficulty(1, mark_count=2),
            compute_initial_difficulty(1, mark_count=0),
        )

    def test_repeated_marks_shorten_initial_stability(self) -> None:
        self.assertLess(
            initial_stability("manual_mark", mark_count=3),
            initial_stability("manual_mark", mark_count=1),
        )

    def test_priority_boosts_under_reviewed_high_replay(self) -> None:
        base = priority_score(
            10.0,
            1.0,
            1.0,
            0.5,
            mark_count=1,
            watch_replay_count=1,
            consecutive_clean_passes=0,
        )
        boosted = priority_score(
            10.0,
            1.0,
            1.0,
            0.5,
            mark_count=3,
            watch_replay_count=4,
            consecutive_clean_passes=0,
        )
        self.assertGreater(boosted, base)

    def test_clean_passes_reduce_priority(self) -> None:
        fresh = priority_score(
            10.0,
            1.0,
            1.0,
            0.5,
            consecutive_clean_passes=0,
        )
        mastered = priority_score(
            10.0,
            1.0,
            1.0,
            0.5,
            consecutive_clean_passes=3,
        )
        self.assertLess(mastered, fresh)


if __name__ == "__main__":
    unittest.main()
