"""Apply player JSONL signals to sentence_memory_v2 and feed_clips.

Two main entry points:
  - `process_watch_signals`: called by session_ingest after a normal watch
    session. Aggregates per-sentence behavior counts and creates / revives /
    bumps `sentence_memory_v2` rows.
  - `process_feed_clip`: called by daily_feed when a feed clip is marked
    played. Runs the 3-句 window clean-pass judging from spec §5.4.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from db import (
    REVIEW_STATUS_ABANDONED,
    REVIEW_STATUS_REVIEWING,
    apply_heard_indices,
    get_memory_v2,
    upsert_memory_v2,
    utc_now,
)
from scheduler import (
    MASTERY_CLEAN_PASS_COUNT,
    STABILITY_GROWTH_HEARD_IN_EPISODE,
    behavior_intensity,
    grow_stability,
    initial_stability,
    judge_clean_pass,
    stability_after_clean_pass,
)
from subtitle_parser import Sentence, sentence_at_time


# ---------------------------------------------------------------------------
# Watch session signals
# ---------------------------------------------------------------------------


def process_watch_signals(
    conn: sqlite3.Connection,
    *,
    episode_id: str,
    events_path: Path,
    sentences: list[Sentence],
) -> None:
    """Aggregate per-sentence M / replay / prev counts and update memory."""
    from watch_event_merge import load_events_jsonl

    events = load_events_jsonl(events_path)
    if not events:
        return

    marks: dict[int, int] = {}
    replays: dict[int, int] = {}
    prevs: dict[int, int] = {}
    last_at = utc_now()

    for payload in events:
        event_type = payload["type"]
        if event_type not in {"manual_mark", "replay", "prev_sentence"}:
            continue
        sentence_idx = payload.get("sentence_idx")
        time_pos = payload.get("time_pos")
        if sentence_idx is None and time_pos is not None:
            sentence_idx = sentence_at_time(sentences, float(time_pos))
        if sentence_idx is None:
            continue
        idx = int(sentence_idx)
        if event_type == "manual_mark":
            marks[idx] = marks.get(idx, 0) + 1
        elif event_type == "replay":
            replays[idx] = replays.get(idx, 0) + 1
        elif event_type == "prev_sentence":
            prevs[idx] = prevs.get(idx, 0) + 1

    touched_idxs = set(marks) | set(replays) | set(prevs)
    for idx in touched_idxs:
        _apply_watch_signal(
            conn,
            episode_id=episode_id,
            sentence_idx=idx,
            new_marks=marks.get(idx, 0),
            new_replays=replays.get(idx, 0),
            new_prevs=prevs.get(idx, 0),
            at=last_at,
        )


def _apply_watch_signal(
    conn: sqlite3.Connection,
    *,
    episode_id: str,
    sentence_idx: int,
    new_marks: int,
    new_replays: int,
    new_prevs: int,
    at: str,
) -> None:
    row = get_memory_v2(conn, episode_id, sentence_idx)
    if row is None:
        s0 = initial_stability(
            mark_count=new_marks,
            replay_only_count=new_replays,
            prev_sentence_count=new_prevs,
        )
        intensity = behavior_intensity(new_marks, new_replays, new_prevs)
        upsert_memory_v2(
            conn,
            episode_id=episode_id,
            sentence_idx=sentence_idx,
            first_seen_at=at,
            last_watch_at=at,
            mark_count=new_marks,
            replay_only_count=new_replays,
            prev_sentence_count=new_prevs,
            watch_replay_count=new_replays + new_prevs,
            stability_days=s0,
            status=REVIEW_STATUS_REVIEWING,
            status_changed_at=at,
            importance=intensity,
            marked=1 if new_marks > 0 else 0,
            retired=0,
        )
        return

    total_mark = int(row["mark_count"] or 0) + new_marks
    total_replay = int(row["replay_only_count"] or 0) + new_replays
    total_prev = int(row["prev_sentence_count"] or 0) + new_prevs
    intensity = behavior_intensity(total_mark, total_replay, total_prev)

    fields = {
        "last_watch_at": at,
        "mark_count": total_mark,
        "replay_only_count": total_replay,
        "prev_sentence_count": total_prev,
        "watch_replay_count": total_replay + total_prev,
        "importance": intensity,
        "marked": 1 if total_mark > 0 else 0,
    }
    # Resurrect from abandoned (spec §三 复活规则).
    if row["status"] == REVIEW_STATUS_ABANDONED:
        fields["status"] = REVIEW_STATUS_REVIEWING
        fields["status_changed_at"] = at
        fields["retired"] = 0
    # Re-marking a logically mastered sentence → reset progress so it resurfaces.
    if int(row["clean_pass_count"] or 0) >= MASTERY_CLEAN_PASS_COUNT:
        fields["clean_pass_count"] = 0
        fields["stability_days"] = initial_stability(
            mark_count=total_mark,
            replay_only_count=total_replay,
            prev_sentence_count=total_prev,
        )
    upsert_memory_v2(conn, episode_id=episode_id, sentence_idx=sentence_idx, **fields)


# ---------------------------------------------------------------------------
# Feed clip playback signals (clean pass / mastery)
# ---------------------------------------------------------------------------


def process_feed_clip(
    conn: sqlite3.Connection,
    *,
    episode_id: str,
    clip_start_sec: float,
    clip_end_sec: float,
    review_indices_json: str | None,
    events_path: Path | None,
    at: str,
) -> None:
    """Judge each reviewing sentence in the clip against the 3-句 window rule."""
    review_indices = _decode_review_indices(review_indices_json)
    if not review_indices:
        return

    from coverage import heard_indices_from_events
    from subtitle_parser import load_or_parse_sentences

    ep_row = conn.execute(
        "SELECT ass_path FROM episodes WHERE id = ?", (episode_id,)
    ).fetchone()
    if not ep_row:
        return
    sentences = load_or_parse_sentences(Path(ep_row["ass_path"]))
    if not sentences:
        return

    max_played_time_pos, struggle_indices = _collect_clip_signals(
        events_path,
        sentences,
        clip_start=clip_start_sec,
        clip_end=clip_end_sec,
    )

    for idx in review_indices:
        if not (0 <= idx < len(sentences)):
            continue
        sent = sentences[idx]
        outcome = judge_clean_pass(
            sentence_idx=idx,
            total_sentences=len(sentences),
            sentence_end_sec=sent.end,
            max_played_time_pos=max_played_time_pos,
            struggle_indices=struggle_indices,
        )
        _apply_feed_outcome(
            conn,
            episode_id=episode_id,
            sentence_idx=idx,
            outcome=outcome,
            at=at,
        )

    # Natural-context "heard" hook: any sentence whose end was reached in this
    # clip even if not in review_indices may still feed pacing penalty.
    heard = heard_indices_from_events(
        events_path,
        sentences,
        clip_start=clip_start_sec,
        clip_end=clip_end_sec,
    ) if events_path else set()
    if heard:
        apply_heard_indices(conn, episode_id=episode_id, heard_indices=heard, at=at)


def _decode_review_indices(payload: str | None) -> list[int]:
    if not payload:
        return []
    try:
        data = json.loads(payload)
    except (json.JSONDecodeError, TypeError):
        return []
    out: list[int] = []
    for x in data:
        try:
            out.append(int(x))
        except (TypeError, ValueError):
            continue
    return sorted(set(out))


def _collect_clip_signals(
    events_path: Path | None,
    sentences: list[Sentence],
    *,
    clip_start: float,
    clip_end: float,
) -> tuple[float, set[int]]:
    """Return (max time_pos within clip, set of struggle sentence indices)."""
    max_t = clip_start
    struggle: set[int] = set()
    if events_path is None or not events_path.exists():
        # No event file means we assume the clip played end-to-end with no
        # struggle (used by smoke tests / mark_clip_played without events).
        return clip_end + 1.0, struggle

    for line in events_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        time_pos = payload.get("time_pos")
        if time_pos is None:
            continue
        try:
            t = float(time_pos)
        except (TypeError, ValueError):
            continue
        if t < clip_start - 0.5 or t > clip_end + 0.5:
            continue
        max_t = max(max_t, t)

        event_type = payload.get("type")
        if event_type in {"manual_mark", "replay", "prev_sentence"}:
            sentence_idx = payload.get("sentence_idx")
            if sentence_idx is None:
                sentence_idx = sentence_at_time(sentences, t)
            if sentence_idx is not None:
                struggle.add(int(sentence_idx))

    return max_t, struggle


def _apply_feed_outcome(
    conn: sqlite3.Connection,
    *,
    episode_id: str,
    sentence_idx: int,
    outcome: str,
    at: str,
) -> None:
    if outcome == "not_played":
        return
    row = get_memory_v2(conn, episode_id, sentence_idx)
    if row is None:
        return
    fields: dict = {"last_feed_at": at}
    if outcome == "dirty":
        fields["clean_pass_count"] = 0
        upsert_memory_v2(
            conn, episode_id=episode_id, sentence_idx=sentence_idx, **fields
        )
        return
    # clean pass — stay reviewing; high stability handles de-prioritization (Q12).
    new_count = int(row["clean_pass_count"] or 0) + 1
    new_stability = stability_after_clean_pass(
        float(row["stability_days"] or 0.5),
        new_count,
    )
    fields.update(
        {
            "clean_pass_count": new_count,
            "stability_days": new_stability,
        }
    )
    upsert_memory_v2(conn, episode_id=episode_id, sentence_idx=sentence_idx, **fields)


# ---------------------------------------------------------------------------
# Natural-context heard signal (called from session_ingest)
# ---------------------------------------------------------------------------


def apply_heard_from_watch(
    conn: sqlite3.Connection,
    *,
    episode_id: str,
    heard_indices: set[int],
    at: str,
) -> None:
    """When a normal watch reaches sentences end-to-end, mark them heard and
    bump stability by ×1.3 (spec hint: heard-in-episode pacing penalty)."""
    for idx in sorted(heard_indices):
        row = get_memory_v2(conn, episode_id, idx)
        if row is None or int(row["heard"] or 0):
            continue
        new_stability = grow_stability(
            float(row["stability_days"] or 0.5),
            STABILITY_GROWTH_HEARD_IN_EPISODE,
        )
        upsert_memory_v2(
            conn,
            episode_id=episode_id,
            sentence_idx=idx,
            heard=1,
            heard_at=at,
            stability_days=new_stability,
        )
