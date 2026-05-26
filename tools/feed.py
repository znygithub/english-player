from __future__ import annotations

import json
import random
import sqlite3
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

from db import connect, init_db, record_feed_review, record_feed_review_v2, utc_now
from feed_composer import cold_start_candidates, compose_feed, memory_pool_size
from library import load_pool
from paths import FEEDS_DIR, ensure_data_dirs
from scheduler import CLIPS_PER_SLOT as _V2_CLIPS_PER_SLOT
from scheduler import days_since, retrievability
from coverage import marked_unsatisfied_cluster, regions_for_unsatisfied
from subtitle_parser import Sentence, load_or_parse_sentences


CLIP_TARGET_SEC = 60.0
CLIP_MIN_SEC = 40.0
CLIP_MAX_SEC = 90.0
CLIPS_PER_SLOT = 5


@dataclass
class Clip:
    episode_id: str
    episode_num: int
    episode_title: str
    video_path: str
    ass_path: str
    start_sec: float
    end_sec: float
    duration_sec: float
    score: float
    preview_text: str
    source: str
    importance: float = 0.0
    retrievability: float = 1.0
    anchor_sentence_idx: int | None = None


@dataclass
class Feed:
    feed_id: str
    pool_id: str
    slot: str
    feed_date: str
    generated_at: str
    clips: list[Clip]


@dataclass
class SentenceScore:
    importance: float
    urgency: float
    retrievability: float
    stability_days: float
    days_since_exposure: float
    anchor_idx: int
    due: bool


def ensure_feed_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS feeds (
            id TEXT PRIMARY KEY,
            pool_id TEXT NOT NULL,
            slot TEXT NOT NULL,
            feed_date TEXT NOT NULL,
            generated_at TEXT NOT NULL,
            UNIQUE(pool_id, slot, feed_date)
        );

        CREATE TABLE IF NOT EXISTS feed_clips (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            feed_id TEXT NOT NULL REFERENCES feeds(id),
            clip_index INTEGER NOT NULL,
            episode_id TEXT NOT NULL,
            start_sec REAL NOT NULL,
            end_sec REAL NOT NULL,
            score REAL NOT NULL,
            preview_text TEXT NOT NULL,
            source TEXT NOT NULL,
            played_at TEXT,
            anchor_sentence_idx INTEGER
        );
        """
    )
    cols = {row[1] for row in conn.execute("PRAGMA table_info(feed_clips)")}
    if "anchor_sentence_idx" not in cols:
        conn.execute("ALTER TABLE feed_clips ADD COLUMN anchor_sentence_idx INTEGER")
    # Add v2 columns for grade tracking
    v2_cols = {
        "grade": "TEXT",
        "replay_count": "INTEGER DEFAULT 0",
        "difficulty_at_play": "REAL",
        "stability_at_play": "REAL",
        "retrievability_at_play": "REAL",
    }
    for col_name, col_type in v2_cols.items():
        if col_name not in cols:
            conn.execute(f"ALTER TABLE feed_clips ADD COLUMN {col_name} {col_type}")


def _last_exposure_at(
    last_watch_at: str | None, last_feed_at: str | None
) -> str | None:
    candidates = [t for t in (last_watch_at, last_feed_at) if t]
    return max(candidates) if candidates else None


def sentence_urgency_scores(conn: sqlite3.Connection, pool_id: str) -> dict[str, dict[int, SentenceScore]]:
    """Score sentences by forgetting-curve urgency, not raw event counts.

    Uses sentence_memory_v2 as primary source when available, falls back to
    legacy watch_events + sentence_memory for backward compat.
    """
    from scheduler import (
        IMPORTANCE_WEIGHT_MARK,
        IMPORTANCE_WEIGHT_WATCH_REPLAY,
        TARGET_RETENTION,
        initial_stability as v2_initial_stability,
        priority_score,
    )

    EVENT_WEIGHTS = {
        "manual_mark": IMPORTANCE_WEIGHT_MARK,
        "replay": IMPORTANCE_WEIGHT_WATCH_REPLAY,
        "prev_sentence": IMPORTANCE_WEIGHT_WATCH_REPLAY,
    }

    rows = conn.execute(
        """
        SELECT
            we.episode_id,
            we.sentence_idx,
            we.event_type,
            COUNT(*) AS cnt,
            MAX(we.created_at) AS last_watch_at
        FROM watch_events we
        JOIN episodes e ON e.id = we.episode_id
        WHERE e.pool_id = ? AND we.sentence_idx IS NOT NULL
          AND we.event_type IN ('replay', 'prev_sentence', 'manual_mark')
        GROUP BY we.episode_id, we.sentence_idx, we.event_type
        """,
        (pool_id,),
    ).fetchall()

    importance_map: dict[str, dict[int, float]] = {}
    last_watch_map: dict[str, dict[int, str]] = {}
    primary_event_map: dict[str, dict[int, str]] = {}
    event_priority = {"manual_mark": 3, "replay": 2, "prev_sentence": 1}

    for row in rows:
        ep = row["episode_id"]
        idx = int(row["sentence_idx"])
        importance_map.setdefault(ep, {})
        last_watch_map.setdefault(ep, {})
        primary_event_map.setdefault(ep, {})
        importance_map[ep][idx] = importance_map[ep].get(idx, 0.0) + EVENT_WEIGHTS[row["event_type"]] * row["cnt"]
        prev = last_watch_map[ep].get(idx)
        if prev is None or row["last_watch_at"] > prev:
            last_watch_map[ep][idx] = row["last_watch_at"]
        current = primary_event_map[ep].get(idx)
        if current is None or event_priority[row["event_type"]] > event_priority.get(current, 0):
            primary_event_map[ep][idx] = row["event_type"]

    # Try v2 memory first, fall back to v1
    memory_v2_rows = conn.execute(
        """
        SELECT m.*
        FROM sentence_memory_v2 m
        JOIN episodes e ON e.id = m.episode_id
        WHERE e.pool_id = ?
        """,
        (pool_id,),
    ).fetchall()
    memory_v2_map = {(r["episode_id"], int(r["sentence_idx"])): r for r in memory_v2_rows}

    memory_rows = conn.execute(
        """
        SELECT sm.*
        FROM sentence_memory sm
        JOIN episodes e ON e.id = sm.episode_id
        WHERE e.pool_id = ?
        """,
        (pool_id,),
    ).fetchall()
    memory_map = {(r["episode_id"], int(r["sentence_idx"])): r for r in memory_rows}

    scores: dict[str, dict[int, SentenceScore]] = {}
    for ep, idx_importance in importance_map.items():
        scores.setdefault(ep, {})
        for idx, importance in idx_importance.items():
            mem_v2 = memory_v2_map.get((ep, idx))
            mem = memory_map.get((ep, idx))

            if mem_v2:
                # Use v2 data
                if mem_v2["retired"]:
                    continue
                stability = float(mem_v2["stability_days"])
                last_exposure = mem_v2["last_feed_at"] or mem_v2["last_watch_at"] or mem_v2["first_seen_at"]
                importance = float(mem_v2["importance"]) or importance
            elif mem:
                stability = float(mem["stability_days"])
                last_watch = last_watch_map.get(ep, {}).get(idx)
                last_feed = mem["last_feed_at"]
                last_exposure = _last_exposure_at(last_watch, last_feed)
            else:
                event = primary_event_map.get(ep, {}).get(idx, "replay")
                stability = v2_initial_stability(event)
                last_exposure = last_watch_map.get(ep, {}).get(idx)

            elapsed = days_since(last_exposure)
            r = retrievability(elapsed, stability)
            difficulty = float(mem_v2["difficulty"]) if mem_v2 else 0.5
            u = priority_score(
                importance,
                stability,
                elapsed,
                difficulty,
                mark_count=int(mem_v2["mark_count"] or 0) if mem_v2 else 0,
                watch_replay_count=int(mem_v2["watch_replay_count"] or 0) if mem_v2 else 0,
                consecutive_clean_passes=int(mem_v2["consecutive_clean_passes"] or 0)
                if mem_v2
                else 0,
            )
            scores[ep][idx] = SentenceScore(
                importance=importance,
                urgency=u,
                retrievability=r,
                stability_days=stability,
                days_since_exposure=elapsed,
                anchor_idx=idx,
                due=r < TARGET_RETENTION,
            )
    return scores


def recent_feed_penalty(
    conn: sqlite3.Connection, pool_id: str, episode_id: str, start_sec: float
) -> float:
    """Down-rank clips pushed in the last few days (spacing)."""
    from datetime import datetime, timedelta, timezone

    from scheduler import COOLDOWN_SAME_CLIP_DAYS

    cutoff = (datetime.now(timezone.utc) - timedelta(days=COOLDOWN_SAME_CLIP_DAYS)).isoformat()
    rows = conn.execute(
        """
        SELECT fc.start_sec
        FROM feed_clips fc
        JOIN feeds f ON f.id = fc.feed_id
        WHERE f.pool_id = ? AND fc.episode_id = ? AND f.generated_at >= ?
        """,
        (pool_id, episode_id, cutoff),
    ).fetchall()
    for row in rows:
        if abs(float(row["start_sec"]) - start_sec) < 5.0:
            return 0.35
    return 1.0


def region_from_indices(
    sentences: list[Sentence], indices: list[int], *, target: float = CLIP_TARGET_SEC
) -> tuple[float, float, str]:
    indices = sorted(set(indices))
    start_idx = max(0, indices[0] - 1)
    end_idx = min(len(sentences) - 1, indices[-1] + 1)

    while end_idx + 1 < len(sentences):
        duration = sentences[end_idx].end - sentences[start_idx].start
        if duration >= CLIP_MIN_SEC:
            break
        end_idx += 1

    while start_idx > 0:
        duration = sentences[end_idx].end - sentences[start_idx].start
        if duration >= CLIP_MIN_SEC:
            break
        start_idx -= 1

    while end_idx + 1 < len(sentences):
        duration = sentences[end_idx + 1].end - sentences[start_idx].start
        if duration <= CLIP_MAX_SEC:
            end_idx += 1
        else:
            break

    preview_parts = [sentences[i].text_en for i in range(start_idx, min(end_idx, start_idx + 3) + 1)]
    preview = " / ".join(preview_parts)
    return sentences[start_idx].start, sentences[end_idx].end, preview


def clips_from_scores(conn: sqlite3.Connection, pool_id: str) -> list[Clip]:
    scores = sentence_urgency_scores(conn, pool_id)
    clips: list[Clip] = []
    for episode_id, idx_scores in scores.items():
        row = conn.execute("SELECT * FROM episodes WHERE id = ?", (episode_id,)).fetchone()
        if not row:
            continue
        sentences = load_or_parse_sentences(Path(row["ass_path"]))
        if not sentences:
            continue

        hot = sorted(idx_scores.items(), key=lambda item: item[1].urgency, reverse=True)
        used_ranges: list[tuple[float, float]] = []
        for idx, sc in hot:
            if sc.urgency <= 0:
                continue
            start, end, preview = region_from_indices(sentences, [idx])
            if any(not (end <= u0 or start >= u1) for u0, u1 in used_ranges):
                continue
            used_ranges.append((start, end))
            penalty = recent_feed_penalty(conn, pool_id, episode_id, start)
            effective_score = sc.urgency * penalty
            clips.append(
                Clip(
                    episode_id=episode_id,
                    episode_num=int(row["episode_num"]),
                    episode_title=row["title"],
                    video_path=row["video_path"],
                    ass_path=row["ass_path"],
                    start_sec=start,
                    end_sec=end,
                    duration_sec=end - start,
                    score=effective_score,
                    preview_text=preview,
                    source="watch",
                    importance=sc.importance,
                    retrievability=sc.retrievability,
                    anchor_sentence_idx=idx,
                )
            )
    clips.sort(key=lambda c: c.score, reverse=True)
    return clips


def cold_start_clips(conn: sqlite3.Connection, pool_id: str) -> list[Clip]:
    pool = load_pool(pool_id)
    rows = conn.execute(
        "SELECT * FROM episodes WHERE pool_id = ? ORDER BY episode_num",
        (pool_id,),
    ).fetchall()
    if not rows:
        return []

    rng = random.Random(date.today().isoformat() + pool_id)
    picks = rows[:]
    rng.shuffle(picks)
    clips: list[Clip] = []
    for row in picks:
        sentences = load_or_parse_sentences(Path(row["ass_path"]))
        candidates = [s for s in sentences if s.start >= 120 and (s.end - s.start) <= 8]
        if not candidates:
            continue
        anchor = rng.choice(candidates)
        start, end, preview = region_from_indices(sentences, [anchor.idx])
        clips.append(
            Clip(
                episode_id=row["id"],
                episode_num=int(row["episode_num"]),
                episode_title=row["title"],
                video_path=row["video_path"],
                ass_path=row["ass_path"],
                start_sec=start,
                end_sec=end,
                duration_sec=end - start,
                score=0.0,
                preview_text=preview,
                source="fallback",
                anchor_sentence_idx=anchor.idx,
            )
        )
        if len(clips) >= CLIPS_PER_SLOT * 2:
            break
    return clips


def select_clips(candidates: list[Clip], slot: str, count: int = CLIPS_PER_SLOT) -> list[Clip]:
    if not candidates:
        return []
    ordered = candidates[:]
    if slot == "noon":
        # Review: prioritize clips that are due (forgetting curve says re-expose now).
        ordered = sorted(
            ordered,
            key=lambda c: (
                c.source != "watch",
                not (c.source == "watch" and c.retrievability < 0.85),
                -c.score,
            ),
        )
    else:
        # Consolidate: high-importance recent material, still spread episodes.
        ordered = sorted(
            ordered,
            key=lambda c: (-c.importance if c.source == "watch" else 0, -c.score, c.episode_num),
        )

    selected: list[Clip] = []
    used_episodes: set[str] = set()
    for clip in ordered:
        if clip.episode_id in used_episodes and len(selected) < count - 1:
            continue
        selected.append(clip)
        used_episodes.add(clip.episode_id)
        if len(selected) >= count:
            break

    if len(selected) < count:
        for clip in ordered:
            if clip in selected:
                continue
            selected.append(clip)
            if len(selected) >= count:
                break
    return selected[:count]


def save_feed(conn: sqlite3.Connection, feed: Feed) -> None:
    conn.execute("DELETE FROM feed_clips WHERE feed_id = ?", (feed.feed_id,))
    conn.execute("DELETE FROM feeds WHERE id = ?", (feed.feed_id,))
    conn.execute(
        """
        INSERT INTO feeds (id, pool_id, slot, feed_date, generated_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (feed.feed_id, feed.pool_id, feed.slot, feed.feed_date, feed.generated_at),
    )
    for index, clip in enumerate(feed.clips):
        conn.execute(
            """
            INSERT INTO feed_clips (
                feed_id, clip_index, episode_id, start_sec, end_sec,
                score, preview_text, source, anchor_sentence_idx
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                feed.feed_id,
                index,
                clip.episode_id,
                clip.start_sec,
                clip.end_sec,
                clip.score,
                clip.preview_text,
                clip.source,
                clip.anchor_sentence_idx,
            ),
        )


def load_feed(conn: sqlite3.Connection, pool_id: str, slot: str, feed_date: str | None = None) -> Feed | None:
    feed_date = feed_date or date.today().isoformat()
    row = conn.execute(
        """
        SELECT * FROM feeds
        WHERE pool_id = ? AND slot = ? AND feed_date = ?
        """,
        (pool_id, slot, feed_date),
    ).fetchone()
    if not row:
        return None

    clip_rows = conn.execute(
        """
        SELECT fc.*, e.episode_num, e.title, e.video_path, e.ass_path
        FROM feed_clips fc
        JOIN episodes e ON e.id = fc.episode_id
        WHERE fc.feed_id = ?
        ORDER BY fc.clip_index
        """,
        (row["id"],),
    ).fetchall()

    clips = [
        Clip(
            episode_id=r["episode_id"],
            episode_num=int(r["episode_num"]),
            episode_title=r["title"],
            video_path=r["video_path"],
            ass_path=r["ass_path"],
            start_sec=float(r["start_sec"]),
            end_sec=float(r["end_sec"]),
            duration_sec=float(r["end_sec"]) - float(r["start_sec"]),
            score=float(r["score"]),
            preview_text=r["preview_text"],
            source=r["source"],
            anchor_sentence_idx=int(r["anchor_sentence_idx"]) if r["anchor_sentence_idx"] is not None else None,
        )
        for r in clip_rows
    ]
    return Feed(
        feed_id=row["id"],
        pool_id=row["pool_id"],
        slot=row["slot"],
        feed_date=row["feed_date"],
        generated_at=row["generated_at"],
        clips=clips,
    )


def generate_feed(pool_id: str, slot: str, feed_date: str | None = None) -> Feed:
    ensure_data_dirs()
    init_db()
    feed_date = feed_date or date.today().isoformat()
    feed_id = f"{pool_id}-{feed_date}-{slot}"

    with connect() as conn:
        ensure_feed_schema(conn)

        # Use v2 three-queue composer
        pool_size = memory_pool_size(conn, pool_id)
        v2_candidates = compose_feed(conn, pool_id, slot)

        if pool_size < 5:
            # Full cold start: all exploration
            v2_candidates = cold_start_candidates(conn, pool_id, CLIPS_PER_SLOT)
        elif len(v2_candidates) < CLIPS_PER_SLOT:
            # Partial cold start: fill remaining with exploration
            needed = CLIPS_PER_SLOT - len(v2_candidates)
            explore = cold_start_candidates(conn, pool_id, needed)
            seen = {(c["episode_id"], c["sentence_idx"]) for c in v2_candidates}
            for c in explore:
                if (c["episode_id"], c["sentence_idx"]) not in seen:
                    v2_candidates.append(c)
                    if len(v2_candidates) >= CLIPS_PER_SLOT:
                        break

        # Convert v2 candidates to Clip objects with region building
        selected = _candidates_to_clips(conn, pool_id, v2_candidates)

        # Fallback: if v2 produced nothing, use legacy path
        if not selected:
            candidates = clips_from_scores(conn, pool_id)
            if len(candidates) < CLIPS_PER_SLOT:
                seen = {(c.episode_id, round(c.start_sec, 1)) for c in candidates}
                for clip in cold_start_clips(conn, pool_id):
                    key = (clip.episode_id, round(clip.start_sec, 1))
                    if key not in seen:
                        candidates.append(clip)
                        seen.add(key)
            selected = select_clips(candidates, slot)

        feed = Feed(
            feed_id=feed_id,
            pool_id=pool_id,
            slot=slot,
            feed_date=feed_date,
            generated_at=utc_now(),
            clips=selected,
        )
        save_feed(conn, feed)
        conn.commit()

    payload = {
        "feed_id": feed.feed_id,
        "slot": feed.slot,
        "feed_date": feed.feed_date,
        "generated_at": feed.generated_at,
        "clips": [asdict(c) for c in feed.clips],
    }
    out = FEEDS_DIR / f"{feed_id}.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return feed


def _candidates_to_clips(
    conn: sqlite3.Connection,
    pool_id: str,
    candidates: list[dict],
) -> list[Clip]:
    """Convert feed_composer candidate dicts to Clip objects with proper regions."""
    clips: list[Clip] = []
    used_ranges: dict[str, list[tuple[float, float]]] = {}

    for cand in candidates:
        episode_id = cand["episode_id"]
        sentence_idx = cand["sentence_idx"]

        row = conn.execute("SELECT * FROM episodes WHERE id = ?", (episode_id,)).fetchone()
        if not row:
            continue
        sentences = load_or_parse_sentences(Path(row["ass_path"]))
        if not sentences or sentence_idx >= len(sentences):
            continue

        mem = conn.execute(
            """
            SELECT mark_count, heard FROM sentence_memory_v2
            WHERE episode_id = ? AND sentence_idx = ?
            """,
            (episode_id, sentence_idx),
        ).fetchone()
        has_mark = mem and int(mem["mark_count"] or 0) > 0
        if has_mark:
            targets = marked_unsatisfied_cluster(
                conn, episode_id, sentence_idx, sentences
            )
            if not targets:
                continue
            mark_regions = regions_for_unsatisfied(
                sentences,
                targets,
                clip_min_sec=CLIP_MIN_SEC,
                clip_max_sec=None,
            )
        else:
            start, end, preview = region_from_indices(sentences, [sentence_idx])
            mark_regions = [(start, end, preview, [sentence_idx])]

        ep_ranges = used_ranges.setdefault(episode_id, [])
        for start, end, preview, region_targets in mark_regions:
            if any(not (end <= u0 or start >= u1) for u0, u1 in ep_ranges):
                continue
            ep_ranges.append((start, end))
            clips.append(
                Clip(
                    episode_id=episode_id,
                    episode_num=int(row["episode_num"]),
                    episode_title=row["title"],
                    video_path=row["video_path"],
                    ass_path=row["ass_path"],
                    start_sec=start,
                    end_sec=end,
                    duration_sec=end - start,
                    score=cand["priority"],
                    preview_text=preview,
                    source=cand["queue"],
                    importance=cand["importance"],
                    retrievability=cand["retrievability_value"],
                    anchor_sentence_idx=region_targets[-1],
                )
            )
    return clips


def feed_unplayed_items(
    conn: sqlite3.Connection, feed: Feed
) -> list[tuple[int, Clip]]:
    """Return (clip_index, clip) pairs for clips not yet played in this feed."""
    rows = conn.execute(
        """
        SELECT clip_index, played_at
        FROM feed_clips
        WHERE feed_id = ?
        ORDER BY clip_index
        """,
        (feed.feed_id,),
    ).fetchall()
    played = {int(r["clip_index"]) for r in rows if r["played_at"]}
    return [(i, clip) for i, clip in enumerate(feed.clips) if i not in played]


def mark_clip_played(
    pool_id: str,
    feed_id: str,
    clip_index: int,
    events_path: Path | None = None,
) -> None:
    """Record feed playback — infer grade from replay behavior and update memory."""
    from signal_processor import process_feed_clip_signals

    init_db()
    now = utc_now()
    with connect() as conn:
        ensure_feed_schema(conn)
        row = conn.execute(
            """
            SELECT fc.*, f.pool_id
            FROM feed_clips fc
            JOIN feeds f ON f.id = fc.feed_id
            WHERE fc.feed_id = ? AND fc.clip_index = ? AND f.pool_id = ?
            """,
            (feed_id, clip_index, pool_id),
        ).fetchone()
        if not row or row["played_at"]:
            return

        anchor_idx = row["anchor_sentence_idx"]
        if anchor_idx is None:
            ep = conn.execute("SELECT ass_path FROM episodes WHERE id = ?", (row["episode_id"],)).fetchone()
            if ep:
                sentences = load_or_parse_sentences(Path(ep["ass_path"]))
                mid = float(row["start_sec"]) + 1.0
                for s in sentences:
                    if s.start <= mid <= s.end:
                        anchor_idx = s.idx
                        break

        if anchor_idx is not None:
            # Legacy v1 update (keep for backward compat)
            record_feed_review(
                conn,
                episode_id=row["episode_id"],
                sentence_idx=int(anchor_idx),
                at=now,
            )

            # v2: infer grade and update with signal processor
            if events_path and events_path.exists():
                process_feed_clip_signals(
                    conn,
                    episode_id=row["episode_id"],
                    anchor_sentence_idx=int(anchor_idx),
                    events_path=events_path,
                    clip_start_sec=float(row["start_sec"]),
                    clip_end_sec=float(row["end_sec"]),
                    feed_id=feed_id,
                    clip_index=clip_index,
                )
            else:
                # No events file: assume clean pass
                record_feed_review_v2(
                    conn,
                    episode_id=row["episode_id"],
                    sentence_idx=int(anchor_idx),
                    grade="clean_pass",
                    replay_count=0,
                    at=now,
                )

        conn.execute(
            """
            UPDATE feed_clips SET played_at = ?
            WHERE feed_id = ? AND clip_index = ?
            """,
            (now, feed_id, clip_index),
        )
        conn.commit()


def active_memory_indices_in_range(
    conn: sqlite3.Connection,
    *,
    episode_id: str,
    sentences: list[Sentence],
    start_sec: float,
    end_sec: float,
) -> list[int]:
    """Return active recommendation-pool sentence indices covered by a clip."""
    if end_sec < start_sec:
        start_sec, end_sec = end_sec, start_sec

    overlapping = {
        s.idx
        for s in sentences
        if s.end >= start_sec and s.start <= end_sec
    }
    if not overlapping:
        return []

    rows = conn.execute(
        """
        SELECT sentence_idx
        FROM sentence_memory_v2
        WHERE episode_id = ?
          AND retired = 0
          AND importance > 0
        """,
        (episode_id,),
    ).fetchall()
    return sorted(
        int(row["sentence_idx"])
        for row in rows
        if int(row["sentence_idx"]) in overlapping
    )


def due_sentence_count(conn: sqlite3.Connection, pool_id: str) -> int:
    scores = sentence_urgency_scores(conn, pool_id)
    return sum(1 for ep in scores.values() for sc in ep.values() if sc.due)


def remove_clip_from_feed(
    pool_id: str,
    slot: str,
    clip_index: int,
    events_path: Path | None = None,
) -> Feed | None:
    """Remove a clip from feed (ESC×2) and retire the sentence permanently."""
    from signal_processor import process_feed_clip_retired

    init_db()
    with connect() as conn:
        ensure_feed_schema(conn)
        feed = load_feed(conn, pool_id, slot)
        if not feed or clip_index < 0 or clip_index >= len(feed.clips):
            return feed

        clip = feed.clips[clip_index]
        sentences = load_or_parse_sentences(Path(clip.ass_path))
        retire_indices = active_memory_indices_in_range(
            conn,
            episode_id=clip.episode_id,
            sentences=sentences,
            start_sec=clip.start_sec,
            end_sec=clip.end_sec,
        )
        if not retire_indices and clip.anchor_sentence_idx is not None:
            retire_indices = [clip.anchor_sentence_idx]

        for sentence_idx in retire_indices:
            process_feed_clip_retired(
                conn,
                episode_id=clip.episode_id,
                anchor_sentence_idx=sentence_idx,
                feed_id=feed.feed_id,
                clip_index=clip_index,
            )

        feed.clips.pop(clip_index)
        save_feed(conn, feed)
        conn.commit()
        return feed


def ensure_today_feeds(pool_id: str) -> dict[str, Feed]:
    feeds: dict[str, Feed] = {}
    with connect() as conn:
        ensure_feed_schema(conn)
        for slot in ("noon", "evening"):
            feed = load_feed(conn, pool_id, slot)
            if feed is None:
                feed = generate_feed(pool_id, slot)
            feeds[slot] = feed
    return feeds


def edl_time(seconds: float) -> str:
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = seconds % 60
    if hours:
        return f"{hours}:{minutes:02d}:{secs:06.3f}"
    return f"{minutes:02d}:{secs:06.3f}"


def write_edl(feed: Feed) -> Path:
    ensure_data_dirs()
    lines: list[str] = []
    for clip in feed.clips:
        lines.append("!new")
        lines.append(clip.video_path)
        lines.append(f"{edl_time(clip.start_sec)} {edl_time(clip.end_sec)}")
        lines.append("---")
    if lines and lines[-1] == "---":
        lines.pop()
    path = FEEDS_DIR / f"{feed.feed_id}.edl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
