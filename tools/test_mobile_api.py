"""Tests for mobile_api endpoints and offline bundle manifest generation."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import db
import mobile_api


class MobileApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db_path = self.root / "db.sqlite"
        self.db_patch = mock.patch.object(db, "DB_PATH", self.db_path)
        self.db_patch.start()
        db.init_db()
        self.conn = db.connect()

        self.video_path = self.root / "E01_Test.mp4"
        self.video_path.write_bytes(b"fake-mp4-bytes")
        self.ass_path = self.root / "E01_Test.ass"
        self.ass_path.write_text(
            "[Events]\n"
            "Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0000,0000,0000,,你好\\N{\\fs14}Hello there.\n",
            encoding="utf-8",
        )
        self.pool = {
            "id": "demo",
            "title": "Demo Show",
            "title_zh": "示例剧集",
            "video_dir": str(self.root),
            "ass_dir": str(self.root),
            "episodes": [
                {"num": 1, "title": "Pilot", "video": "E01_Test.mp4", "ass": "E01_Test.ass"}
            ],
        }
        self.conn.execute(
            """
            INSERT INTO episodes (id, pool_id, episode_num, title, video_path, ass_path, duration_sec, sentence_count, last_position_sec)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            ("demo-e01", "demo", 1, "Pilot", str(self.video_path), str(self.ass_path), 60.0, 1, 12.5),
        )
        self.conn.commit()

    def tearDown(self) -> None:
        self.conn.close()
        self.db_patch.stop()
        self.tmp.cleanup()

    def test_pools_and_manifest_payload(self) -> None:
        with mock.patch.object(mobile_api, "list_pools", return_value=[self.pool]), \
             mock.patch.object(mobile_api, "load_pool", return_value=self.pool):
            pools_payload = mobile_api.build_mobile_pools_payload(self.conn)
            self.assertEqual(len(pools_payload["pools"]), 1)
            self.assertEqual(pools_payload["pools"][0]["id"], "demo")
            self.assertEqual(pools_payload["pools"][0]["total_bytes"], len(b"fake-mp4-bytes"))

            manifest = mobile_api.build_mobile_pool_manifest(self.conn, "demo")
            assert manifest is not None
            self.assertEqual(len(manifest["episodes"]), 1)
            ep = manifest["episodes"][0]
            self.assertEqual(ep["sentence_count"], 1)
            self.assertEqual(ep["sentences"][0]["text_en"], "Hello there.")
            self.assertEqual(ep["sentences"][0]["text_zh"], "你好")

    def test_video_path_rejects_traversal(self) -> None:
        with mock.patch.object(mobile_api, "load_pool", return_value=self.pool):
            self.assertIsNone(mobile_api.resolve_mobile_video_path("demo", "../secret.mp4"))
            self.assertEqual(
                mobile_api.resolve_mobile_video_path("demo", "E01_Test.mp4"),
                self.video_path.resolve(),
            )

    def test_apply_mobile_sync_updates_position(self) -> None:
        result = mobile_api.apply_mobile_sync(
            self.conn,
            {"progress": [{"episode_id": "demo-e01", "last_position_sec": 42.25}]},
        )
        self.conn.commit()
        self.assertTrue(result["ok"])
        self.assertEqual(result["updated_episodes"], 1)
        row = self.conn.execute(
            "SELECT last_position_sec FROM episodes WHERE id = 'demo-e01'"
        ).fetchone()
        self.assertAlmostEqual(float(row["last_position_sec"]), 42.25)

    def test_export_ios_bundle_manifest(self) -> None:
        with mock.patch.object(mobile_api, "load_pool", return_value=self.pool):
            out = mobile_api.export_ios_bundle_manifest(self.conn, "demo", self.root / "out")
            parsed = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(parsed["id"], "demo")
            self.assertEqual(parsed["episodes"][0]["sentences"][0]["text_en"], "Hello there.")


if __name__ == "__main__":
    unittest.main()
