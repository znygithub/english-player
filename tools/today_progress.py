"""Today's review progress + state machine for the dashboard top section.

Spec §6.1 + §6.3:
  - 复习池 stats card  -> `PoolStats`
  - 今日复习 进度卡    -> `TodayProgress`
  - 状态机:  not_started / in_progress / goal_done / extra_in_progress / all_done / cold_start
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from db import connect, count_active_reviewing, count_mastered_sentences, get_daily_goal
from feed import Feed
from daily_feed import load_current_feed
from recommender import score_candidates


@dataclass
class PoolStats:
    marked_total: int          # mark_count >= 1
    replayed_total: int        # watch_replay_count >= 1
    mastered_total: int
    abandoned_total: int
    reviewing_total: int
    estimated_videos: int      # rough estimate based on today's clip density


@dataclass
class TodayProgress:
    daily_goal: int
    today_total_sentences: int    # reviewing sentences across all of today's clips
    today_played_sentences: int   # reviewing sentences inside played clips
    today_video_count: int
    today_played_videos: int
    extra_video_count: int        # is_extra=1 clips
    extra_played_videos: int
    heard_lines: int              # all subtitles spanned by played clips (rough)
    state: str                    # 'not_started' | 'in_progress' | 'goal_done' | 'extra_in_progress' | 'all_done' | 'cold_start'
    progress_pct: float


# ---------------------------------------------------------------------------


def _count_status(conn: sqlite3.Connection, pool_id: str, status: str) -> int:
    row = conn.execute(
        """
        SELECT COUNT(*) FROM sentence_memory_v2 m
        JOIN episodes e ON e.id = m.episode_id
        WHERE e.pool_id = ? AND m.status = ?
        """,
        (pool_id, status),
    ).fetchone()
    return int(row[0]) if row else 0


def _count_with_threshold(
    conn: sqlite3.Connection, pool_id: str, column: str, threshold: int
) -> int:
    row = conn.execute(
        f"""
        SELECT COUNT(*) FROM sentence_memory_v2 m
        JOIN episodes e ON e.id = m.episode_id
        WHERE e.pool_id = ? AND COALESCE(m.{column}, 0) >= ?
        """,
        (pool_id, threshold),
    ).fetchone()
    return int(row[0]) if row else 0


def _estimate_video_count(reviewing_count: int, daily_goal: int) -> int:
    """Rough heuristic: ~6 sentences per clip on average."""
    if reviewing_count <= 0:
        return 0
    return max(1, (reviewing_count + 5) // 6)


def compute_pool_stats(pool_id: str) -> PoolStats:
    with connect() as conn:
        daily_goal = get_daily_goal(conn, pool_id)
        marked = _count_with_threshold(conn, pool_id, "mark_count", 1)
        replayed = _count_with_threshold(conn, pool_id, "watch_replay_count", 1)
        mastered = count_mastered_sentences(conn, pool_id)
        abandoned = _count_status(conn, pool_id, "abandoned")
        reviewing = count_active_reviewing(conn, pool_id)
    return PoolStats(
        marked_total=marked,
        replayed_total=replayed,
        mastered_total=mastered,
        abandoned_total=abandoned,
        reviewing_total=reviewing,
        estimated_videos=_estimate_video_count(reviewing, daily_goal),
    )


# ---------------------------------------------------------------------------


def compute_today_progress(pool_id: str, feed: Feed | None = None) -> TodayProgress:
    if feed is None:
        feed = load_current_feed(pool_id)

    with connect() as conn:
        daily_goal = get_daily_goal(conn, pool_id)
        # Determine raw stat counts for state machine decisions.
        reviewing = count_active_reviewing(conn, pool_id)
        any_history = _any_signal_history(conn, pool_id)

        if reviewing <= 0:
            state = "all_done" if any_history else "cold_start"
            return TodayProgress(
                daily_goal=daily_goal,
                today_total_sentences=0,
                today_played_sentences=0,
                today_video_count=0,
                today_played_videos=0,
                extra_video_count=0,
                extra_played_videos=0,
                heard_lines=0,
                state=state,
                progress_pct=100.0 if state == "all_done" else 0.0,
            )

        if not feed or not feed.clips:
            return TodayProgress(
                daily_goal=daily_goal,
                today_total_sentences=0,
                today_played_sentences=0,
                today_video_count=0,
                today_played_videos=0,
                extra_video_count=0,
                extra_played_videos=0,
                heard_lines=0,
                state="not_started",
                progress_pct=0.0,
            )

        played_rows = conn.execute(
            """
            SELECT clip_index, played_at, is_extra, review_indices
            FROM feed_clips
            WHERE feed_id = ?
            """,
            (feed.feed_id,),
        ).fetchall()
        played_map = {int(r["clip_index"]): r["played_at"] is not None for r in played_rows}

    review_total = sum(len(c.review_indices) for c in feed.clips if not c.is_extra)
    review_played = sum(
        len(c.review_indices) for i, c in enumerate(feed.clips)
        if not c.is_extra and played_map.get(i)
    )
    extra_total = sum(1 for c in feed.clips if c.is_extra)
    extra_played = sum(
        1 for i, c in enumerate(feed.clips) if c.is_extra and played_map.get(i)
    )
    today_video_count = sum(1 for c in feed.clips if not c.is_extra)
    today_played_videos = sum(
        1 for i, c in enumerate(feed.clips) if not c.is_extra and played_map.get(i)
    )

    heard_lines = sum(
        len(c.review_indices) + 2  # rough: review sentences + 2 context
        for i, c in enumerate(feed.clips) if played_map.get(i)
    )

    state = _state_machine(
        feed=feed,
        played_map=played_map,
        review_total=review_total,
        review_played=review_played,
    )

    if state == "in_progress" and review_played == 0 and extra_played == 0:
        state = "not_started"

    pct = 0.0 if review_total == 0 else (review_played / review_total) * 100.0
    if state == "all_done":
        pct = 100.0

    return TodayProgress(
        daily_goal=feed.daily_goal,
        today_total_sentences=review_total,
        today_played_sentences=review_played,
        today_video_count=today_video_count,
        today_played_videos=today_played_videos,
        extra_video_count=extra_total,
        extra_played_videos=extra_played,
        heard_lines=heard_lines,
        state=state,
        progress_pct=pct,
    )


def _state_machine(
    *,
    feed: Feed,
    played_map: dict[int, bool],
    review_total: int,
    review_played: int,
) -> str:
    """In_progress → goal_done → extra_in_progress → all_done."""
    pool_reviewing = _count_active_reviewing_quick(feed.pool_id)

    if pool_reviewing <= 0 and review_total <= 0:
        return "all_done"

    today_clips_unplayed = any(
        not c.is_extra and not played_map.get(i)
        for i, c in enumerate(feed.clips)
    )

    extra_clips_unplayed = any(
        c.is_extra and not played_map.get(i)
        for i, c in enumerate(feed.clips)
    )
    extra_clips_loaded = any(c.is_extra for c in feed.clips)

    if today_clips_unplayed:
        return "in_progress"

    if extra_clips_unplayed:
        return "extra_in_progress"

    if extra_clips_loaded:
        # All extras played → pool empty? If yes, all_done; else goal_done.
        if pool_reviewing <= 0:
            return "all_done"
        return "goal_done"

    # No unplayed clips and no extras → goal_done (or all_done if pool empty)
    if pool_reviewing <= 0:
        return "all_done"
    return "goal_done"


def _count_active_reviewing_quick(pool_id: str) -> int:
    with connect() as conn:
        return count_active_reviewing(conn, pool_id)


def _any_signal_history(conn: sqlite3.Connection, pool_id: str) -> bool:
    row = conn.execute(
        """
        SELECT 1 FROM sentence_memory_v2 m
        JOIN episodes e ON e.id = m.episode_id
        WHERE e.pool_id = ?
        LIMIT 1
        """,
        (pool_id,),
    ).fetchone()
    return row is not None


# ---------------------------------------------------------------------------
# Estimate how many more clips we could build for "复习更多" UI hint
# ---------------------------------------------------------------------------


def estimate_more_clips(pool_id: str, feed: Feed | None = None) -> int:
    feed = feed or load_current_feed(pool_id)
    already: set[tuple[str, int]] = set()
    if feed:
        for c in feed.clips:
            for idx in c.review_indices:
                already.add((c.episode_id, int(idx)))
    with connect() as conn:
        candidates = score_candidates(conn, pool_id)
    remaining = [c for c in candidates if (c.episode_id, c.sentence_idx) not in already]
    # Heuristic: ~6 sentences per clip
    return max(0, (len(remaining) + 5) // 6)
