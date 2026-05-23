"""DEPRECATED: Legacy Ebbinghaus-style forgetting curve helpers.

This module is superseded by scheduler.py (v2). It is kept only for backward
compatibility with the v1 sentence_memory table and will be removed once
migration is complete.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone

TARGET_RETENTION = 0.85
MIN_STABILITY_DAYS = 0.25
MAX_STABILITY_DAYS = 180.0

INITIAL_STABILITY = {
    "manual_mark": 0.5,
    "replay": 1.0,
    "prev_sentence": 1.5,
}

EVENT_WEIGHTS = {
    "manual_mark": 5.0,
    "replay": 2.0,
    "prev_sentence": 1.0,
}

WATCH_REVIEW_GROWTH = 1.3
FEED_REVIEW_GROWTH = 2.0

RECENT_FEED_PENALTY_DAYS = 3.0
RECENT_FEED_PENALTY_FACTOR = 0.35


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def parse_utc(iso: str) -> datetime:
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


def days_since(iso: str | None, now: datetime | None = None) -> float:
    if not iso:
        return 999.0
    if now is None:
        now = utc_now()
    then = parse_utc(iso)
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    delta = now - then.astimezone(timezone.utc)
    return max(0.0, delta.total_seconds() / 86400.0)


def retrievability(days: float, stability_days: float) -> float:
    """Recall probability after ``days`` since last exposure."""
    stability = max(MIN_STABILITY_DAYS, stability_days)
    if days <= 0:
        return 1.0
    return math.exp(math.log(TARGET_RETENTION) * days / stability)


def urgency(importance: float, days: float, stability_days: float) -> float:
    """Higher when the sentence mattered to the user and is fading."""
    if importance <= 0:
        return 0.0
    r = retrievability(days, stability_days)
    return importance * (1.0 - r)


def initial_stability(event_type: str) -> float:
    return INITIAL_STABILITY.get(event_type, 1.0)


def grow_stability(current: float, factor: float) -> float:
    return min(MAX_STABILITY_DAYS, max(MIN_STABILITY_DAYS, current * factor))


def is_due(days: float, stability_days: float) -> bool:
    return retrievability(days, stability_days) < TARGET_RETENTION


def retrievability_label(r: float) -> str:
    if r >= 0.85:
        return "巩固中"
    if r >= 0.6:
        return "待复习"
    return "快忘了"
