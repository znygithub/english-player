#!/usr/bin/env python3
"""Tests for macOS modifier mark helper state handling."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from modifier_mark_helper import ModifierKeyState, kCGHIDEventTap, kCGSessionEventTap


class ModifierKeyStateTests(unittest.TestCase):
    def test_uses_original_hid_event_tap_location(self) -> None:
        self.assertEqual(kCGHIDEventTap, 0)
        self.assertEqual(kCGSessionEventTap, kCGHIDEventTap)

    def test_marks_only_on_key_down_edges(self) -> None:
        state = ModifierKeyState()

        self.assertTrue(state.mark_on_event(shift_flag_down=True))
        self.assertFalse(state.mark_on_event(shift_flag_down=False))
        self.assertTrue(state.mark_on_event(shift_flag_down=True))
        self.assertFalse(state.mark_on_event(shift_flag_down=False))

    def test_ignores_unknown_initial_key_up(self) -> None:
        state = ModifierKeyState()

        self.assertFalse(state.mark_on_event(shift_flag_down=False))
        self.assertTrue(state.mark_on_event(shift_flag_down=True))

    def test_resets_when_other_shift_keeps_shared_flag_on(self) -> None:
        state = ModifierKeyState()

        self.assertTrue(state.mark_on_event(shift_flag_down=True))
        self.assertFalse(state.mark_on_event(shift_flag_down=True))
        self.assertFalse(state.mark_on_event(shift_flag_down=True))
        self.assertFalse(state.mark_on_event(shift_flag_down=False))
        self.assertTrue(state.mark_on_event(shift_flag_down=True))


if __name__ == "__main__":
    unittest.main()
