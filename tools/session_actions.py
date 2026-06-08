from __future__ import annotations

import json
from pathlib import Path

FEED_ACTIONS = {"next_clip", "prev_clip", "remove_clip", "quit_all", "end", "closed"}
# Highest priority first; remove_clip implies advance in play_feed (not stop).
FEED_ACTION_PRIORITY = ("quit_all", "remove_clip", "next_clip", "prev_clip", "end")


def _feed_events_seen(events_path: Path) -> set[str]:
    if not events_path.exists() or events_path.stat().st_size == 0:
        return set()
    seen: set[str] = set()
    for line in events_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        event_type = payload.get("type")
        if isinstance(event_type, str):
            seen.add(event_type)
    return seen


def peek_feed_action(events_path: Path) -> str | None:
    """Return a terminal feed action if present, else None (clip still playing)."""
    seen = _feed_events_seen(events_path)
    for action in FEED_ACTION_PRIORITY:
        if action in seen:
            return action
    return None


def read_feed_action(events_path: Path) -> str:
    if not events_path.exists() or events_path.stat().st_size == 0:
        return "closed"

    seen = _feed_events_seen(events_path)
    for action in FEED_ACTION_PRIORITY:
        if action in seen:
            return action
    return "closed"
