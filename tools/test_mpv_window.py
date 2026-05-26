#!/usr/bin/env python3
"""Tests for mpv window state restore."""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from mpv_window import (
    DEFAULT_WINDOW_OPTS,
    is_valid_pixel_geometry,
    load_window_state,
    mpv_window_launch_opts,
)


class MpvWindowTests(unittest.TestCase):
    def test_reject_invalid_geometries(self) -> None:
        self.assertFalse(is_valid_pixel_geometry("0x0+50%+50%"))
        self.assertFalse(is_valid_pixel_geometry("90%x90%"))
        self.assertFalse(is_valid_pixel_geometry(""))
        self.assertTrue(is_valid_pixel_geometry("1280x720+1920+100"))

    def test_launch_opts_default_without_state(self) -> None:
        with patch("mpv_window.MPV_WINDOW_STATE_PATH") as path:
            path.exists.return_value = False
            self.assertEqual(mpv_window_launch_opts(), DEFAULT_WINDOW_OPTS)

    def test_launch_opts_restore_pixel_geometry(self) -> None:
        with patch("mpv_window.MPV_WINDOW_STATE_PATH") as path:
            path.exists.return_value = True
            path.read_text.return_value = json.dumps(
                {"geometry": "1280x720+1920+100", "fullscreen": False}
            )
            self.assertEqual(
                mpv_window_launch_opts(),
                [
                    "--force-window-position=yes",
                    "--geometry=1280x720+1920+100",
                ],
            )

    def test_load_ignores_bad_saved_state(self) -> None:
        with patch("mpv_window.MPV_WINDOW_STATE_PATH") as path:
            path.exists.return_value = True
            path.read_text.return_value = json.dumps(
                {"geometry": "0x0+50%+50%", "fullscreen": False}
            )
            self.assertIsNone(load_window_state())


if __name__ == "__main__":
    unittest.main()
