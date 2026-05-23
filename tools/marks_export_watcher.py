"""Background watcher: re-export marks when new manual_mark events appear."""

from __future__ import annotations

import threading
import time
from pathlib import Path

from marks_export import PendingSession, export_marks_document, pool_id_from_episode_id


class MarksExportWatcher:
    def __init__(
        self,
        *,
        pool_id: str,
        session_id: str,
        episode_id: str,
        episode_num: int,
        episode_title: str,
        ass_path: Path,
        events_path: Path,
        poll_sec: float = 1.0,
    ) -> None:
        self._pool_id = pool_id
        self._pending = PendingSession(
            session_id=session_id,
            episode_id=episode_id,
            episode_num=episode_num,
            episode_title=episode_title,
            ass_path=ass_path,
            events_path=events_path,
        )
        self._poll_sec = poll_sec
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_mark_count = 0

    def _pending_mark_count(self) -> int:
        if not self._pending.events_path.exists():
            return 0
        count = 0
        for line in self._pending.events_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            if '"manual_mark"' in line or '"important":true' in line:
                count += 1
        return count

    def _run(self) -> None:
        while not self._stop.is_set():
            mark_count = self._pending_mark_count()
            if mark_count > self._last_mark_count:
                self._last_mark_count = mark_count
                try:
                    export_marks_document(self._pool_id, pending=self._pending)
                except Exception as exc:
                    print(f"marks export failed: {exc}", flush=True)
            self._stop.wait(self._poll_sec)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, name="marks-export", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2.0)


def start_marks_export_watcher(
    *,
    pool_id: str,
    session_id: str,
    episode_id: str,
    episode_num: int,
    episode_title: str,
    ass_path: Path,
    events_path: Path,
) -> MarksExportWatcher:
    watcher = MarksExportWatcher(
        pool_id=pool_id,
        session_id=session_id,
        episode_id=episode_id,
        episode_num=episode_num,
        episode_title=episode_title,
        ass_path=ass_path,
        events_path=events_path,
    )
    watcher.start()
    return watcher


def export_after_ingest(episode_id: str) -> None:
    pool_id = pool_id_from_episode_id(episode_id)
    export_marks_document(pool_id)
