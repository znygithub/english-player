import tempfile
import unittest
from pathlib import Path

from subtitle_display import (
    display_subtitle_path,
    ensure_english_subtitle,
    normalize_subtitle_mode,
)


class SubtitleDisplayTests(unittest.TestCase):
    def test_generates_english_only_ass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ass = Path(tmp) / "episode.ass"
            ass.write_text(
                "\n".join(
                    [
                        "[Events]",
                        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
                        r"Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,你好\N{\fs13}Hello there.",
                        r"Dialogue: 0,0:00:03.00,0:00:04.00,Default,,0,0,0,,纯中文地点",
                    ]
                ),
                encoding="utf-8",
            )

            out = ensure_english_subtitle(ass)
            text = out.read_text(encoding="utf-8")

            self.assertIn("Hello there.", text)
            self.assertNotIn("你好", text)
            self.assertNotIn("纯中文地点", text)

    def test_display_mode_never_returns_original_subtitle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ass = Path(tmp) / "episode.ass"
            ass.write_text(
                r"Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,中文\NEnglish",
                encoding="utf-8",
            )

            self.assertIsNone(display_subtitle_path(ass, "none"))
            self.assertNotEqual(display_subtitle_path(ass, "english"), ass)
            self.assertEqual(normalize_subtitle_mode("zh"), "english")


if __name__ == "__main__":
    unittest.main()
