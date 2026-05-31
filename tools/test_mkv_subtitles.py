#!/usr/bin/env python3
import unittest
from pathlib import Path

from mkv_subtitles import embedded_subtitle_path, is_embedded_subtitle, probe_default_subtitle_stream


class TestMkvSubtitles(unittest.TestCase):
    def test_is_embedded_subtitle(self):
        self.assertTrue(is_embedded_subtitle("foo.embedded.ass"))
        self.assertFalse(is_embedded_subtitle("foo.ass"))

    def test_embedded_subtitle_path_prefers_plain_ass(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            subs = Path(tmp) / "subs"
            subs.mkdir()
            (subs / "S01E01.ass").write_text("[Script Info]", encoding="utf-8")
            path = embedded_subtitle_path(Path(tmp) / "S01E01.mkv", subs_dir=subs)
        self.assertTrue(str(path).endswith("S01E01.ass"))

    def test_probe_returns_default_stream(self):
        mkv = Path(
            "/Users/neil_lixiang/English_player/video/"
            "绝命律师S05.Better.Call.Saul.2020.1080p.Blu-ray.x265.10bit.AC3￡cXcY@FRDS/"
            "Better.Call.Saul.S05E01.2020.1080p.Blu-ray.x265.10bit.AC3￡cXcY@FRDS.mkv"
        )
        if not mkv.is_file():
            self.skipTest("sample mkv missing")
        stream = probe_default_subtitle_stream(mkv)
        self.assertIsNotNone(stream)
        self.assertEqual(stream["disposition"]["default"], 1)


if __name__ == "__main__":
    unittest.main()
