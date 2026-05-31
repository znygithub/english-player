"""Pure-function scheduler for the「重点句子驱动」recommendation system.

This module is intentionally numeric / data-class free: it exposes the formulas
that the recommender and signal processor use to rank, score and update review
sentences. Higher-level state machines (status, feed assembly, clip cutting)
live in `recommender.py` / `daily_feed.py` / `signal_processor.py`.

Behavior is driven by the product spec:
    docs/product-specs/recommendation-feed.md  (sections §五, §5.2-5.4)
"""

from __future__ import annotations

import math
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# Constants (only the ones the spec explicitly anchors to)
# ---------------------------------------------------------------------------

TARGET_RETENTION = 0.85
MIN_STABILITY_DAYS = 0.25
MAX_STABILITY_DAYS = 180.0

# Initial stability when a sentence first enters the pool, per primary signal.
INITIAL_S_MARK = 0.4         # M -> review soon
INITIAL_S_REPLAY = 0.6       # Enter / ← (single replay)
INITIAL_S_PREV = 0.8         # Enter / ← x2 (prev sentence)

# Behaviour intensity weights (spec §5.2 因子 A).
BEHAVIOR_WEIGHT_MARK = 5.0
BEHAVIOR_WEIGHT_REPLAY = 2.0
BEHAVIOR_WEIGHT_PREV = 1.0

# Pacing penalty coefficients (spec §5.2 因子 C).
PACING_RECENT_FEED_DAYS = 2.0
PACING_RECENT_FEED_PENALTY = 0.5
PACING_CLEAN_PASS_PENALTY = 0.4         # clean_pass_count >= 1
PACING_HEARD_IN_EPISODE_PENALTY = 0.6   # heard == 1

# Clean-pass threshold for logical「已掌握」(spec Q4 / Q12).
MASTERY_CLEAN_PASS_COUNT = 2

# When clean_pass_count reaches 2, stability is pulled to at least this value.
# Rationale: ~14 days keeps R near 1 for ~2 weeks after last exposure, so weight
# drops sharply (sentence sinks in the queue) but R still decays enough to resurface
# after several weeks — classic spaced-repetition spacing, not permanent retirement.
MASTERED_STABILITY_DAYS = 14.0

# Stability growth multipliers.
STABILITY_GROWTH_CLEAN_PASS = 2.0
STABILITY_GROWTH_HEARD_IN_EPISODE = 1.3


# ---------------------------------------------------------------------------
# Time helpers
# ---------------------------------------------------------------------------


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def parse_utc(iso: str) -> datetime:
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def days_since(iso: str | None, now: datetime | None = None) -> float:
    if not iso:
        return 999.0
    if now is None:
        now = utc_now()
    delta = now - parse_utc(iso).astimezone(timezone.utc)
    return max(0.0, delta.total_seconds() / 86400.0)


# ---------------------------------------------------------------------------
# Forgetting curve
# ---------------------------------------------------------------------------


def retrievability(elapsed_days: float, stability_days: float) -> float:
    """R(t, S) = exp(ln(0.85) * t / S) — Ebbinghaus / FSRS shape."""
    s = max(MIN_STABILITY_DAYS, stability_days)
    if elapsed_days <= 0:
        return 1.0
    return math.exp(math.log(TARGET_RETENTION) * elapsed_days / s)


def forgetting_score(elapsed_days: float, stability_days: float) -> float:
    return max(0.0, 1.0 - retrievability(elapsed_days, stability_days))


def initial_stability(
    *,
    mark_count: int = 0,
    replay_only_count: int = 0,
    prev_sentence_count: int = 0,
) -> float:
    """Stability used the very first time a sentence enters the pool."""
    if mark_count > 0:
        return max(MIN_STABILITY_DAYS, INITIAL_S_MARK - 0.08 * min(mark_count - 1, 3))
    if replay_only_count > 0:
        return INITIAL_S_REPLAY
    if prev_sentence_count > 0:
        return INITIAL_S_PREV
    return INITIAL_S_REPLAY


def grow_stability(current_s: float, factor: float) -> float:
    return max(MIN_STABILITY_DAYS, min(MAX_STABILITY_DAYS, current_s * factor))


def stability_after_clean_pass(current_s: float, new_clean_pass_count: int) -> float:
    """Bump stability on each clean pass; pull to MASTERED_STABILITY_DAYS at mastery."""
    grown = grow_stability(current_s, STABILITY_GROWTH_CLEAN_PASS)
    if new_clean_pass_count >= MASTERY_CLEAN_PASS_COUNT:
        return max(grown, MASTERED_STABILITY_DAYS)
    return grown


# ---------------------------------------------------------------------------
# Behavior intensity (因子 A)
# ---------------------------------------------------------------------------


def behavior_intensity(
    mark_count: int,
    replay_only_count: int,
    prev_sentence_count: int,
) -> float:
    return (
        BEHAVIOR_WEIGHT_MARK * max(0, mark_count)
        + BEHAVIOR_WEIGHT_REPLAY * max(0, replay_only_count)
        + BEHAVIOR_WEIGHT_PREV * max(0, prev_sentence_count)
    )


# ---------------------------------------------------------------------------
# Pacing penalty (因子 C)
# ---------------------------------------------------------------------------


def pacing_penalty(
    *,
    last_feed_at: str | None,
    clean_pass_count: int,
    heard_in_episode: bool,
    now: datetime | None = None,
) -> float:
    """All pacing terms are multiplicative coefficients in (0, 1]."""
    pen = 1.0
    if last_feed_at:
        if days_since(last_feed_at, now) <= PACING_RECENT_FEED_DAYS:
            pen *= PACING_RECENT_FEED_PENALTY
    if clean_pass_count >= 1:
        pen *= PACING_CLEAN_PASS_PENALTY
    if heard_in_episode:
        pen *= PACING_HEARD_IN_EPISODE_PENALTY
    return pen


# ---------------------------------------------------------------------------
# Final sentence weight
# ---------------------------------------------------------------------------


def sentence_weight(
    *,
    mark_count: int,
    replay_only_count: int,
    prev_sentence_count: int,
    stability_days: float,
    last_signal_at: str | None,
    last_feed_at: str | None,
    clean_pass_count: int,
    heard_in_episode: bool,
    now: datetime | None = None,
) -> float:
    """Final ranking weight: A × B × C (spec §5.2)."""
    intensity = behavior_intensity(mark_count, replay_only_count, prev_sentence_count)
    if intensity <= 0:
        return 0.0
    last_seen = _later(last_signal_at, last_feed_at)
    elapsed = days_since(last_seen, now)
    b = forgetting_score(elapsed, stability_days)
    c = pacing_penalty(
        last_feed_at=last_feed_at,
        clean_pass_count=clean_pass_count,
        heard_in_episode=heard_in_episode,
        now=now,
    )
    return intensity * b * c


def _later(a: str | None, b: str | None) -> str | None:
    if a and b:
        return a if a >= b else b
    return a or b


# ---------------------------------------------------------------------------
# Clean-pass judging (spec §5.4)
# ---------------------------------------------------------------------------


CLEAN_PASS_WINDOW_RADIUS = 1   # 前 1 句 + 当前 + 后 1 句
PLAY_THROUGH_MARGIN_SEC = 0.5  # spec §5.4「结束时间前 0.5 秒视为完整播过」


def clean_pass_window(sentence_idx: int, total: int) -> set[int]:
    lo = max(0, sentence_idx - CLEAN_PASS_WINDOW_RADIUS)
    hi = min(total - 1, sentence_idx + CLEAN_PASS_WINDOW_RADIUS)
    return set(range(lo, hi + 1))


def judge_clean_pass(
    *,
    sentence_idx: int,
    total_sentences: int,
    sentence_end_sec: float,
    max_played_time_pos: float,
    struggle_indices: set[int],
) -> str:
    """Return 'clean' | 'dirty' | 'not_played'.

    - clean: clip played past sentence.end - 0.5s, no replay/mark in 3-句 window.
    - dirty: clip played past sentence.end - 0.5s, but window has struggle.
    - not_played: clip did not reach this sentence's end within margin.
    """
    if max_played_time_pos + 1e-3 < sentence_end_sec - PLAY_THROUGH_MARGIN_SEC:
        return "not_played"
    window = clean_pass_window(sentence_idx, total_sentences)
    if struggle_indices & window:
        return "dirty"
    return "clean"
