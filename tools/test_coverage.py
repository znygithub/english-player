#!/usr/bin/env python3
"""Tests for playback coverage helpers."""

from __future__ import annotations

import unittest

from coverage import (
    MARK_CLUSTER_GAP_SEC,
    MARK_VIDEO_MAX_SEC,
    _cluster_indices_by_gap,
    heard_sentence_indices_from_samples,
    region_for_unsatisfied,
    regions_for_unsatisfied,
)
from subtitle_parser import Sentence


def _sent(idx: int, start: float, end: float, text: str = "line") -> Sentence:
    return Sentence(idx=idx, start=start, end=end, text_en=text, text_zh="")


class CoverageTests(unittest.TestCase):
    def test_heard_requires_end_not_mark_alone(self) -> None:
        sentences = [_sent(0, 180, 185), _sent(1, 210, 215), _sent(2, 240, 245)]
        heard = heard_sentence_indices_from_samples(sentences, [180.0], set())
        self.assertNotIn(0, heard)
        heard2 = heard_sentence_indices_from_samples(sentences, [186.0], set())
        self.assertIn(0, heard2)

    def test_replay_counts_as_heard(self) -> None:
        sentences = [_sent(0, 180, 185)]
        heard = heard_sentence_indices_from_samples(sentences, [], {0})
        self.assertIn(0, heard)

    def test_region_does_not_expand_before_first_unsatisfied(self) -> None:
        sentences = [
            _sent(0, 120, 125),
            _sent(1, 180, 185),
            _sent(2, 210, 215),
            _sent(3, 240, 245),
        ]
        start, end, _ = region_for_unsatisfied(
            sentences, [3], clip_min_sec=40, clip_max_sec=90
        )
        self.assertGreaterEqual(start, sentences[2].start)
        self.assertLessEqual(start, sentences[3].start)

    def test_cluster_merges_marks_within_one_minute(self) -> None:
        sentences = [_sent(0, 0, 5), _sent(1, 50, 55), _sent(2, 130, 135)]
        clusters = _cluster_indices_by_gap(sentences, [0, 1, 2], MARK_CLUSTER_GAP_SEC)
        self.assertEqual(clusters, [[0, 1], [2]])

    def test_cluster_chains_three_marks_one_minute_apart(self) -> None:
        sentences = [_sent(0, 0, 5), _sent(1, 50, 55), _sent(2, 100, 105)]
        clusters = _cluster_indices_by_gap(sentences, [0, 1, 2], MARK_CLUSTER_GAP_SEC)
        self.assertEqual(clusters, [[0, 1, 2]])

    def test_regions_split_when_merged_video_exceeds_five_minutes(self) -> None:
        sentences = [
            _sent(0, 0, 5),
            _sent(1, 120, 125),
            _sent(2, 240, 245),
            _sent(3, 360, 365),
            _sent(4, 480, 485),
            _sent(5, 600, 605),
        ]
        regions = regions_for_unsatisfied(
            sentences,
            [0, 1, 2, 3, 4, 5],
            clip_min_sec=40,
            clip_max_sec=None,
            max_video_sec=MARK_VIDEO_MAX_SEC,
        )
        self.assertGreater(len(regions), 1)
        for start, end, _, chunk in regions:
            self.assertLessEqual(end - start, MARK_VIDEO_MAX_SEC + 5)
            self.assertTrue(chunk)


if __name__ == "__main__":
    unittest.main()
