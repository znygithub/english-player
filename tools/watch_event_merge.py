"""Collapse replay + prev_sentence pairs that represent a single prev intent."""

from __future__ import annotations

import json
from pathlib import Path

REPLAY_PREV_MERGE_SEC = 1.0


def collapse_replay_into_prev(
    events: list[dict],
    *,
    merge_sec: float = REPLAY_PREV_MERGE_SEC,
) -> list[dict]:
    """Drop replay when immediately followed by prev_sentence within merge_sec."""
    if not events:
        return events

    out: list[dict] = []
    i = 0
    while i < len(events):
        ev = events[i]
        if (
            ev.get("type") == "replay"
            and i + 1 < len(events)
            and events[i + 1].get("type") == "prev_sentence"
        ):
            t0 = ev.get("time_pos")
            t1 = events[i + 1].get("time_pos")
            if t0 is None or t1 is None or float(t1) - float(t0) <= merge_sec:
                i += 1
                continue
        out.append(ev)
        i += 1
    return out


def load_events_jsonl(events_path: Path) -> list[dict]:
    if not events_path.exists():
        return []
    events: list[dict] = []
    for line in events_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        events.append(json.loads(line))
    return collapse_replay_into_prev(events)
