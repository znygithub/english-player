from __future__ import annotations

import json
from pathlib import Path

FEED_ACTIONS = {"next_clip", "remove_clip", "quit_all"}
# Highest priority first; remove_clip implies advance in play_feed (not stop).
FEED_ACTION_PRIORITY = ("quit_all", "remove_clip", "next_clip")


def read_feed_action(events_path: Path) -> str:
    if not events_path.exists() or events_path.stat().st_size == 0:
        return "end"

    seen: set[str] = set()
    for line in events_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        payload = json.loads(line)
        seen.add(payload["type"])

    for action in FEED_ACTION_PRIORITY:
        if action in seen:
            return action
    return "end"
