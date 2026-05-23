from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LIBRARY_DIR = PROJECT_ROOT / "library"
DATA_DIR = Path.home() / ".english-player"
DB_PATH = DATA_DIR / "db.sqlite"
SESSIONS_DIR = DATA_DIR / "sessions"
FEEDS_DIR = DATA_DIR / "feeds"
LOGS_DIR = DATA_DIR / "logs"
EXPORTS_DIR = PROJECT_ROOT / "exports"


def ensure_data_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    FEEDS_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
