import unittest

from watch_event_merge import REPLAY_PREV_MERGE_SEC, collapse_replay_into_prev


class TestWatchEventMerge(unittest.TestCase):
    def test_replay_then_prev_within_window_collapses(self) -> None:
        events = [
            {"type": "replay", "time_pos": 10.0},
            {"type": "prev_sentence", "time_pos": 10.2},
        ]
        merged = collapse_replay_into_prev(events)
        self.assertEqual(merged, [{"type": "prev_sentence", "time_pos": 10.2}])

    def test_replay_then_prev_after_window_keeps_both(self) -> None:
        events = [
            {"type": "replay", "time_pos": 10.0},
            {"type": "prev_sentence", "time_pos": 12.0},
        ]
        merged = collapse_replay_into_prev(events, merge_sec=REPLAY_PREV_MERGE_SEC)
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[0]["type"], "replay")
        self.assertEqual(merged[1]["type"], "prev_sentence")

    def test_replay_then_other_event_keeps_replay(self) -> None:
        events = [
            {"type": "replay", "time_pos": 10.0},
            {"type": "next_sentence", "time_pos": 10.1},
            {"type": "prev_sentence", "time_pos": 10.2},
        ]
        merged = collapse_replay_into_prev(events)
        self.assertEqual(len(merged), 3)

    def test_enter_replay_left_prev_sequence(self) -> None:
        """Simulate Enter replay then Left prev within 1s — only prev remains."""
        events = [
            {"type": "replay", "time_pos": 30.0},
            {"type": "prev_sentence", "time_pos": 30.5},
        ]
        merged = collapse_replay_into_prev(events)
        self.assertEqual([e["type"] for e in merged], ["prev_sentence"])


if __name__ == "__main__":
    unittest.main()
