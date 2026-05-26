"""Playback coverage: which subtitle sentences were actually heard."""

from __future__ import annotations

import json
from pathlib import Path

from subtitle_parser import Sentence, sentence_at_time

HEARD_END_MARGIN_SEC = 0.5
MARK_CLUSTER_GAP_SEC = 60.0
MARK_VIDEO_MAX_SEC = 300.0

HEARD_EVENT_TYPES = frozenset(
    {"progress", "replay", "prev_sentence", "next_sentence", "shutdown"}
)


def sentence_end_heard(time_pos: float, sentence: Sentence, *, margin: float = HEARD_END_MARGIN_SEC) -> bool:
    return time_pos >= sentence.end - margin


def heard_sentence_indices_from_samples(
    sentences: list[Sentence],
    time_samples: list[float],
    replayed_indices: set[int],
) -> set[int]:
    """Return sentence indices the user has actually heard."""
    heard: set[int] = set(replayed_indices)
    if not time_samples:
        return heard

    for time_pos in time_samples:
        for sentence in sentences:
            if sentence_end_heard(time_pos, sentence):
                heard.add(sentence.idx)
    return heard


def collect_session_signals(
    events_path: Path,
    sentences: list[Sentence],
    *,
    clip_start: float | None = None,
    clip_end: float | None = None,
) -> tuple[list[float], set[int]]:
    """Parse JSONL events into time samples and explicit replay indices."""
    time_samples: list[float] = []
    replayed: set[int] = set()

    if not events_path.exists():
        return time_samples, replayed

    for line in events_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        payload = json.loads(line)
        event_type = payload.get("type")
        time_pos = payload.get("time_pos")
        if time_pos is None:
            continue
        t = float(time_pos)
        if clip_start is not None and t < clip_start - 1.0:
            continue
        if clip_end is not None and t > clip_end + 1.0:
            continue

        sentence_idx = payload.get("sentence_idx")
        if sentence_idx is None and event_type in HEARD_EVENT_TYPES | {"manual_mark"}:
            sentence_idx = sentence_at_time(sentences, t)

        if event_type in {"replay", "prev_sentence"} and sentence_idx is not None:
            replayed.add(int(sentence_idx))

        if event_type in HEARD_EVENT_TYPES or event_type == "manual_mark":
            time_samples.append(t)

    return time_samples, replayed


def heard_indices_from_events(
    events_path: Path,
    sentences: list[Sentence],
    *,
    clip_start: float | None = None,
    clip_end: float | None = None,
) -> set[int]:
    samples, replayed = collect_session_signals(
        events_path, sentences, clip_start=clip_start, clip_end=clip_end
    )
    return heard_sentence_indices_from_samples(sentences, samples, replayed)


def _unheard_marked_indices(
    conn,
    episode_id: str,
    sentences: list[Sentence],
) -> list[int]:
    rows = conn.execute(
        """
        SELECT sentence_idx, heard
        FROM sentence_memory_v2
        WHERE episode_id = ? AND mark_count > 0
        """,
        (episode_id,),
    ).fetchall()

    indices: list[int] = []
    for row in rows:
        idx = int(row["sentence_idx"])
        if int(row["heard"] or 0):
            continue
        if 0 <= idx < len(sentences):
            indices.append(idx)
    return sorted(set(indices), key=lambda i: sentences[i].start)


def _cluster_indices_by_gap(
    sentences: list[Sentence],
    indices: list[int],
    gap_sec: float,
) -> list[list[int]]:
    if not indices:
        return []

    clusters: list[list[int]] = [[indices[0]]]
    for idx in indices[1:]:
        prev_idx = clusters[-1][-1]
        if sentences[idx].start - sentences[prev_idx].start <= gap_sec:
            clusters[-1].append(idx)
        else:
            clusters.append([idx])
    return clusters


def marked_unsatisfied_cluster(
    conn,
    episode_id: str,
    anchor_idx: int,
    sentences: list[Sentence],
) -> list[int]:
    """Unheard marks chained within MARK_CLUSTER_GAP_SEC of each other, containing anchor."""
    if not (0 <= anchor_idx < len(sentences)):
        return []

    unheard = _unheard_marked_indices(conn, episode_id, sentences)
    for cluster in _cluster_indices_by_gap(sentences, unheard, MARK_CLUSTER_GAP_SEC):
        if anchor_idx in cluster:
            return cluster

    row = conn.execute(
        """
        SELECT mark_count, heard FROM sentence_memory_v2
        WHERE episode_id = ? AND sentence_idx = ?
        """,
        (episode_id, anchor_idx),
    ).fetchone()
    if row and int(row["mark_count"] or 0) > 0 and not int(row["heard"] or 0):
        return [anchor_idx]
    return []


def _region_bounds(
    sentences: list[Sentence],
    indices: list[int],
    *,
    clip_min_sec: float,
    clip_max_sec: float | None,
) -> tuple[int, int, float, float]:
    sorted_idx = sorted(set(indices))
    start_idx = max(0, sorted_idx[0] - 1)
    end_idx = min(len(sentences) - 1, sorted_idx[-1] + 1)

    while end_idx + 1 < len(sentences):
        duration = sentences[end_idx].end - sentences[start_idx].start
        if duration >= clip_min_sec:
            break
        end_idx += 1

    if clip_max_sec is not None:
        while end_idx + 1 < len(sentences):
            duration = sentences[end_idx + 1].end - sentences[start_idx].start
            if duration <= clip_max_sec:
                end_idx += 1
            else:
                break

    return start_idx, end_idx, sentences[start_idx].start, sentences[end_idx].end


def _preview_for_region(sentences: list[Sentence], start_idx: int, end_idx: int) -> str:
    preview_parts = [
        sentences[i].text_en for i in range(start_idx, min(end_idx, start_idx + 3) + 1)
    ]
    return " / ".join(preview_parts)


def regions_for_unsatisfied(
    sentences: list[Sentence],
    unsatisfied_indices: list[int],
    *,
    clip_min_sec: float,
    clip_max_sec: float | None = None,
    max_video_sec: float = MARK_VIDEO_MAX_SEC,
) -> list[tuple[float, float, str, list[int]]]:
    """Build one or more clips for unheard marks; split when span exceeds max_video_sec."""
    indices = sorted(set(unsatisfied_indices))
    if not indices:
        raise ValueError("unsatisfied_indices must not be empty")

    chunks: list[list[int]] = []
    current: list[int] = []
    for idx in indices:
        trial = current + [idx]
        _, _, start, end = _region_bounds(
            sentences, trial, clip_min_sec=clip_min_sec, clip_max_sec=clip_max_sec
        )
        if current and end - start > max_video_sec:
            chunks.append(current)
            current = [idx]
        else:
            current = trial
    if current:
        chunks.append(current)

    regions: list[tuple[float, float, str, list[int]]] = []
    for chunk in chunks:
        start_idx, end_idx, start, end = _region_bounds(
            sentences, chunk, clip_min_sec=clip_min_sec, clip_max_sec=clip_max_sec
        )
        preview = _preview_for_region(sentences, start_idx, end_idx)
        regions.append((start, end, preview, chunk))
    return regions


def region_for_unsatisfied(
    sentences: list[Sentence],
    unsatisfied_indices: list[int],
    *,
    clip_min_sec: float,
    clip_max_sec: float,
) -> tuple[float, float, str]:
    """Build a clip anchored on unheard marks; do not expand backward into earlier marks."""
    start, end, preview, _ = regions_for_unsatisfied(
        sentences,
        unsatisfied_indices,
        clip_min_sec=clip_min_sec,
        clip_max_sec=clip_max_sec,
        max_video_sec=MARK_VIDEO_MAX_SEC,
    )[0]
    return start, end, preview


def backfill_heard_for_episode(conn, episode_id: str, ass_path: Path) -> None:
    """One-time style backfill from stored watch_events."""
    from db import apply_heard_indices, utc_now
    from subtitle_parser import load_or_parse_sentences

    if not ass_path.exists():
        return

    sentences = load_or_parse_sentences(ass_path)
    rows = conn.execute(
        """
        SELECT event_type, time_pos, sentence_idx
        FROM watch_events
        WHERE episode_id = ?
        """,
        (episode_id,),
    ).fetchall()

    time_samples: list[float] = []
    replayed: set[int] = set()
    for row in rows:
        event_type = row["event_type"]
        time_pos = row["time_pos"]
        if time_pos is None:
            continue
        t = float(time_pos)
        idx = row["sentence_idx"]
        if idx is None and event_type in HEARD_EVENT_TYPES | {"manual_mark"}:
            idx = sentence_at_time(sentences, t)
        if event_type in {"replay", "prev_sentence"} and idx is not None:
            replayed.add(int(idx))
        if event_type in HEARD_EVENT_TYPES:
            time_samples.append(t)

    heard = heard_sentence_indices_from_samples(sentences, time_samples, replayed)
    if heard:
        apply_heard_indices(conn, episode_id=episode_id, heard_indices=heard, at=utc_now())
