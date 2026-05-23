"""Memory scheduling algorithm based on difficulty-aware spaced repetition.

Uses per-sentence signal counts (mark_count, watch_replay_count, feed_replay_count)
to score importance and feed priority.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

TARGET_RETENTION = 0.85
MIN_STABILITY_DAYS = 0.25
MAX_STABILITY_DAYS = 120.0

INITIAL_S_MARK = 0.4       # first mark -> review soon
INITIAL_S_REPLAY = 0.8     # standard replay

DIFFICULTY_LR = 0.1         # slow adaptation to avoid noise

# Importance weights — marks are the strongest user signal
IMPORTANCE_WEIGHT_MARK = 5.0
IMPORTANCE_WEIGHT_WATCH_REPLAY = 2.0
IMPORTANCE_WEIGHT_FEED_REPLAY = 1.5

COOLDOWN_SAME_CLIP_DAYS = 2
SAME_EPISODE_MAX_PER_FEED = 2
WEEKLY_CAP_PER_SENTENCE = 3

CLIPS_PER_SLOT = 5
CLIP_TARGET_SEC = 60.0

# Rolling feed (event-driven regeneration)
FEED_SIZE = 20
COOLDOWN_MINUTES = 30
REGENERATE_POLL_MIN = 5

# Retrievability thresholds for three queues
R_URGENT = 0.70
R_DUE = 0.85
R_NEAR_DUE = 0.92


# ---------------------------------------------------------------------------
# Time helpers
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Core formulas
# ---------------------------------------------------------------------------

def retrievability(elapsed_days: float, stability_days: float) -> float:
    """R(t, S) = exp(ln(0.85) * t / S)"""
    s = max(MIN_STABILITY_DAYS, stability_days)
    if elapsed_days <= 0:
        return 1.0
    return math.exp(math.log(TARGET_RETENTION) * elapsed_days / s)


def growth_factor(difficulty: float, grade: str) -> float:
    """Compute stability multiplier from difficulty and observed grade."""
    if grade == "clean_pass":
        return 1.0 + (2.5 - difficulty) * 1.2
    elif grade == "replay_pass":
        return 1.0 + (1.5 - difficulty) * 0.5
    elif grade == "hard_pass":
        return 0.8
    elif grade == "watch_revisit":
        return 1.0 + (1.0 - difficulty) * 0.3
    return 1.0


def update_stability(current_s: float, difficulty: float, grade: str) -> float:
    """Apply growth factor and clamp to bounds."""
    gf = growth_factor(difficulty, grade)
    new_s = current_s * gf
    return max(MIN_STABILITY_DAYS, min(MAX_STABILITY_DAYS, new_s))


def update_difficulty(
    current_d: float,
    elapsed_days: float,
    stability_days: float,
    grade: str,
) -> float:
    """Adaptive difficulty: compare expected vs actual struggle."""
    r = retrievability(elapsed_days, stability_days)
    expected_struggle = 1.0 - r

    actual_struggle_map = {
        "hard_pass": 1.0,
        "replay_pass": 0.5,
        "clean_pass": 0.0,
    }
    actual_struggle = actual_struggle_map.get(grade, 0.5)

    new_d = current_d + DIFFICULTY_LR * (actual_struggle - expected_struggle)
    return max(0.1, min(0.9, new_d))


def compute_initial_difficulty(
    watch_replay_count: int,
    mark_count: int = 0,
) -> float:
    """Difficulty from first-watch signals: replays + marks."""
    struggle = watch_replay_count + mark_count * 1.5
    d = 0.3 + 0.08 * max(0, struggle - 1)
    return max(0.1, min(0.9, d))


def initial_stability(
    event_type: str,
    mark_count: int = 0,
    watch_replay_count: int = 0,
) -> float:
    """S0 depends on how the sentence first entered the system."""
    if mark_count > 0:
        return max(MIN_STABILITY_DAYS, INITIAL_S_MARK - 0.08 * min(mark_count - 1, 3))
    if watch_replay_count >= 3:
        return max(MIN_STABILITY_DAYS, INITIAL_S_REPLAY * 0.85)
    return INITIAL_S_REPLAY


# ---------------------------------------------------------------------------
# Priority scoring
# ---------------------------------------------------------------------------

def priority_score(
    importance: float,
    stability_days: float,
    elapsed_days: float,
    difficulty: float,
    *,
    mark_count: int = 0,
    watch_replay_count: int = 0,
    consecutive_clean_passes: int = 0,
) -> float:
    """Priority for feed selection.

    Combines forgetting urgency (1-R), signal-derived importance, and
    behavioral boosts from repeated marks / under-reviewed watch replays.
    """
    r = retrievability(elapsed_days, stability_days)
    effective_importance = importance * min(1.0, 30.0 / max(0.1, stability_days))

    struggle_boost = 1.0 + 0.5 * difficulty
    mark_boost = 1.0 + 0.12 * min(max(0, mark_count - 1), 4)

    under_reviewed_boost = 1.0
    if watch_replay_count >= 2 and consecutive_clean_passes == 0:
        under_reviewed_boost = 1.0 + 0.1 * min(watch_replay_count - 1, 3)

    clean_pass_dampen = max(0.7, 1.0 - 0.08 * consecutive_clean_passes)

    return (
        effective_importance
        * (1.0 - r)
        * struggle_boost
        * mark_boost
        * under_reviewed_boost
        * clean_pass_dampen
    )


# ---------------------------------------------------------------------------
# Grade inference from feed playback events
# ---------------------------------------------------------------------------

def infer_grade(replay_count_during_clip: int) -> str:
    """Infer grade from replay count during a feed clip playback."""
    if replay_count_during_clip == 0:
        return "clean_pass"
    elif replay_count_during_clip <= 2:
        return "replay_pass"
    else:
        return "hard_pass"


# ---------------------------------------------------------------------------
# Importance calculation
# ---------------------------------------------------------------------------

def compute_importance(
    mark_count: int,
    watch_replay_count: int,
    feed_replay_count: int = 0,
) -> float:
    """Weighted importance from accumulated user signals."""
    return (
        mark_count * IMPORTANCE_WEIGHT_MARK
        + watch_replay_count * IMPORTANCE_WEIGHT_WATCH_REPLAY
        + feed_replay_count * IMPORTANCE_WEIGHT_FEED_REPLAY
    )
