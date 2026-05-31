#!/usr/bin/env python3
"""Tests for resume position helpers."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

import db


class ResumePositionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(
            """
            CREATE TABLE episodes (
                id TEXT PRIMARY KEY,
                last_position_sec REAL DEFAULT 0
            );
            CREATE TABLE watch_sessions (
                id TEXT PRIMARY KEY,
                episode_id TEXT NOT NULL,
                started_at TEXT NOT NULL,
                ended_at TEXT,
                last_position_sec REAL DEFAULT 0
            );
            """
        )

    def tearDown(self) -> None:
        self.conn.close()

    def test_resume_uses_latest_valid_unfinished_session_position(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            original_sessions_dir = db.SESSIONS_DIR
            db.SESSIONS_DIR = Path(tmp)
            try:
                self.conn.execute(
                    "INSERT INTO episodes (id, last_position_sec) VALUES (?, ?)",
                    ("ep-1", 100.0),
                )
                self.conn.execute(
                    """
                    INSERT INTO watch_sessions (id, episode_id, started_at, ended_at)
                    VALUES (?, ?, ?, NULL), (?, ?, ?, NULL)
                    """,
                    ("new-empty", "ep-1", "2026-01-02", "older-live", "ep-1", "2026-01-01"),
                )
                (Path(tmp) / "new-empty.jsonl").write_text(
                    '{"type":"progress","time_pos":0.0}\n',
                    encoding="utf-8",
                )
                (Path(tmp) / "older-live.jsonl").write_text(
                    '{"type":"progress","time_pos":120.0}\n'
                    '{"type":"progress","time_pos":130.5}\n',
                    encoding="utf-8",
                )

                self.assertEqual(db.get_last_position(self.conn, "ep-1"), 130.5)
            finally:
                db.SESSIONS_DIR = original_sessions_dir

    def test_update_episode_progress_stores_last_position_not_max(self) -> None:
        self.conn.execute(
            "INSERT INTO episodes (id, last_position_sec) VALUES (?, ?)",
            ("ep-1", 500.0),
        )

        db.update_episode_progress(self.conn, "ep-1", 120.0)

        row = self.conn.execute(
            "SELECT last_position_sec FROM episodes WHERE id = ?", ("ep-1",)
        ).fetchone()
        self.assertEqual(row["last_position_sec"], 120.0)


if __name__ == "__main__":
    unittest.main()
