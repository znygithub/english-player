"""Top-N selection, clustering, and clip building for the daily feed.

See `docs/product-specs/recommendation-feed.md` §五 for the product rules and
`docs/tech-docs/recommendation-feed.md` §3 for the implementation contract.

Entry points:
    - `score_candidates(conn, pool_id)`
    - `build_clips_for_sentences(conn, candidates)`
    - `pack_top_n_into_clips(conn, pool_id, daily_goal)` — full pipeline
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from feed import Clip
from scheduler import sentence_weight, utc_now
from subtitle_parser import Sentence, load_or_parse_sentences


# Spec §5.3 cluster + clip-cutting constants.
CLUSTER_GAP_SEC = 60.0          # 同集相邻 ≤60s 归簇
CONTEXT_SILENCE_SEC = 15.0      # 视频边界不跨越 ≥15s 沉默
TARGET_CLIP_SEC = 60.0
MIN_CLIP_SEC = 15.0             # 起码 15s（再短就接受）
PREFERRED_MIN_CLIP_SEC = 40.0   # < 40s 时尝试向后扩
MAX_CLIP_SEC = 300.0            # > 5 分钟拆条
SPLIT_GAP_THRESHOLD_SEC = 30.0  # 拆条时优先用 >=30s 的间隔
PREVIEW_LINE_COUNT = 3


@dataclass
class ScoredSentence:
    episode_id: str
    episode_num: int
    episode_title: str
    sentence_idx: int
    start_sec: float
    end_sec: float
    weight: float
    text_en: str


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------


def score_candidates(conn: sqlite3.Connection, pool_id: str) -> list[ScoredSentence]:
    """Return all 'reviewing' sentences scored by current weight, desc."""
    rows = conn.execute(
        """
        SELECT m.*, e.episode_num, e.title, e.ass_path
        FROM sentence_memory_v2 m
        JOIN episodes e ON e.id = m.episode_id
        WHERE e.pool_id = ?
          AND m.status = 'reviewing'
        """,
        (pool_id,),
    ).fetchall()
    if not rows:
        return []

    sentence_cache: dict[str, list[Sentence]] = {}
    candidates: list[ScoredSentence] = []
    now = utc_now()
    for row in rows:
        ass_path = row["ass_path"]
        if ass_path not in sentence_cache:
            sentence_cache[ass_path] = load_or_parse_sentences(Path(ass_path))
        sentences = sentence_cache[ass_path]
        idx = int(row["sentence_idx"])
        if not (0 <= idx < len(sentences)):
            continue
        s = sentences[idx]
        weight = sentence_weight(
            mark_count=int(row["mark_count"] or 0),
            replay_only_count=int(row["replay_only_count"] or 0),
            prev_sentence_count=int(row["prev_sentence_count"] or 0),
            stability_days=float(row["stability_days"] or 0.5),
            last_signal_at=row["last_watch_at"],
            last_feed_at=row["last_feed_at"],
            clean_pass_count=int(row["clean_pass_count"] or 0),
            heard_in_episode=bool(int(row["heard"] or 0)),
            now=now,
        )
        if weight <= 0:
            continue
        candidates.append(
            ScoredSentence(
                episode_id=row["episode_id"],
                episode_num=int(row["episode_num"]),
                episode_title=row["title"],
                sentence_idx=idx,
                start_sec=s.start,
                end_sec=s.end,
                weight=weight,
                text_en=s.text_en,
            )
        )
    candidates.sort(key=lambda c: c.weight, reverse=True)
    return candidates


# ---------------------------------------------------------------------------
# Clustering + clip cutting
# ---------------------------------------------------------------------------


def cluster_sentences(top_n: list[ScoredSentence]) -> list[list[ScoredSentence]]:
    """Group adjacent same-episode sentences whose end→start gap ≤ 60s."""
    if not top_n:
        return []
    sorted_by_ep_time = sorted(top_n, key=lambda c: (c.episode_id, c.start_sec))
    clusters: list[list[ScoredSentence]] = []
    current: list[ScoredSentence] = []
    for sent in sorted_by_ep_time:
        if not current:
            current = [sent]
            continue
        prev = current[-1]
        if prev.episode_id == sent.episode_id and (sent.start_sec - prev.end_sec) <= CLUSTER_GAP_SEC:
            current.append(sent)
        else:
            clusters.append(current)
            current = [sent]
    if current:
        clusters.append(current)
    return clusters


def _preview_text(sentences: list[Sentence], start_idx: int, end_idx: int) -> str:
    last = min(end_idx, start_idx + PREVIEW_LINE_COUNT - 1)
    return " / ".join(sentences[i].text_en for i in range(start_idx, last + 1))


def cluster_to_region(
    cluster: list[ScoredSentence],
    sentences: list[Sentence],
) -> tuple[int, int]:
    """Return (start_idx, end_idx) for the clip covering this cluster.

    Rules from spec §5.3:
      - Try to prepend the previous subtitle as context, but never cross a gap
        of ≥15s of silence on the leading edge.
      - On the trailing edge, extend forward until duration reaches ~40s,
        but never cross ≥15s of silence either.
    """
    review_idxs = sorted(c.sentence_idx for c in cluster)
    first = review_idxs[0]
    last = review_idxs[-1]
    total = len(sentences)

    # Leading context.
    start_idx = first
    if first > 0:
        prev_gap = sentences[first].start - sentences[first - 1].end
        if prev_gap < CONTEXT_SILENCE_SEC:
            start_idx = first - 1

    # Trailing extension to hit the preferred minimum duration.
    end_idx = last
    while end_idx + 1 < total:
        cur_dur = sentences[end_idx].end - sentences[start_idx].start
        if cur_dur >= PREFERRED_MIN_CLIP_SEC:
            break
        next_gap = sentences[end_idx + 1].start - sentences[end_idx].end
        if next_gap >= CONTEXT_SILENCE_SEC:
            break
        end_idx += 1

    return start_idx, end_idx


def _split_oversize(
    cluster: list[ScoredSentence],
    sentences: list[Sentence],
    start_idx: int,
    end_idx: int,
) -> list[tuple[int, int, list[ScoredSentence]]]:
    """Recursively split a clip that exceeds MAX_CLIP_SEC."""
    duration = sentences[end_idx].end - sentences[start_idx].start
    if duration <= MAX_CLIP_SEC or len(cluster) <= 1:
        return [(start_idx, end_idx, cluster)]

    # 1. Find biggest gap between adjacent review sentences in this cluster.
    review_sorted = sorted(cluster, key=lambda c: c.sentence_idx)
    best_split = None
    best_gap = 0.0
    for i in range(len(review_sorted) - 1):
        gap = review_sorted[i + 1].start_sec - review_sorted[i].end_sec
        if gap > best_gap:
            best_gap = gap
            best_split = i

    if best_split is not None and best_gap >= SPLIT_GAP_THRESHOLD_SEC:
        left = review_sorted[: best_split + 1]
        right = review_sorted[best_split + 1 :]
    else:
        # Even split (best-effort): split list in half, picking the boundary
        # between the two review sentences whose midpoint is closest to median.
        mid = len(review_sorted) // 2
        if mid == 0:
            mid = 1
        left = review_sorted[:mid]
        right = review_sorted[mid:]

    left_start, left_end = cluster_to_region(left, sentences)
    right_start, right_end = cluster_to_region(right, sentences)
    # Make sure regions don't overlap from the recursive context extension.
    if right_start <= left_end:
        right_start = min(len(sentences) - 1, left_end + 1)

    result: list[tuple[int, int, list[ScoredSentence]]] = []
    result.extend(_split_oversize(left, sentences, left_start, left_end))
    result.extend(_split_oversize(right, sentences, right_start, right_end))
    return result


def build_clips_for_sentences(
    conn: sqlite3.Connection,
    top_n: list[ScoredSentence],
) -> list[Clip]:
    """Cluster + cut + dedupe `top_n` into Clip records."""
    if not top_n:
        return []

    clusters = cluster_sentences(top_n)
    # Cache ass parses per episode.
    sentence_cache: dict[str, list[Sentence]] = {}
    ep_row_cache: dict[str, sqlite3.Row] = {}

    clips: list[Clip] = []
    for cluster in clusters:
        episode_id = cluster[0].episode_id
        if episode_id not in ep_row_cache:
            ep_row = conn.execute(
                "SELECT * FROM episodes WHERE id = ?", (episode_id,)
            ).fetchone()
            if ep_row is None:
                continue
            ep_row_cache[episode_id] = ep_row
        ep_row = ep_row_cache[episode_id]
        ass_path = ep_row["ass_path"]
        if ass_path not in sentence_cache:
            sentence_cache[ass_path] = load_or_parse_sentences(Path(ass_path))
        sentences = sentence_cache[ass_path]
        if not sentences:
            continue

        start_idx, end_idx = cluster_to_region(cluster, sentences)
        for s_idx, e_idx, sub_cluster in _split_oversize(
            cluster, sentences, start_idx, end_idx
        ):
            review_idxs = sorted(c.sentence_idx for c in sub_cluster)
            score = sum(c.weight for c in sub_cluster)
            anchor = max(sub_cluster, key=lambda c: c.weight).sentence_idx
            clips.append(
                Clip(
                    episode_id=episode_id,
                    episode_num=int(ep_row["episode_num"]),
                    episode_title=ep_row["title"],
                    video_path=ep_row["video_path"],
                    ass_path=ass_path,
                    start_sec=sentences[s_idx].start,
                    end_sec=sentences[e_idx].end,
                    duration_sec=sentences[e_idx].end - sentences[s_idx].start,
                    preview_text=_preview_text(sentences, s_idx, e_idx),
                    review_indices=review_idxs,
                    score=score,
                    anchor_sentence_idx=anchor,
                )
            )

    return _dedupe_overlapping(clips)


def _dedupe_overlapping(clips: list[Clip]) -> list[Clip]:
    """Keep highest-score clip when same-episode clips overlap."""
    by_episode: dict[str, list[Clip]] = defaultdict(list)
    for c in clips:
        by_episode[c.episode_id].append(c)
    kept: list[Clip] = []
    for episode_id, eps in by_episode.items():
        eps.sort(key=lambda c: -c.score)
        used: list[Clip] = []
        for c in eps:
            overlaps = any(
                not (c.end_sec <= u.start_sec or c.start_sec >= u.end_sec)
                for u in used
            )
            if overlaps:
                continue
            used.append(c)
        kept.extend(used)
    return kept


def sort_clips_for_display(clips: list[Clip]) -> list[Clip]:
    """Spec §5.3 第5步 ordering: total weight desc, then episode, then start."""
    return sorted(
        clips,
        key=lambda c: (-c.score, c.episode_num, c.start_sec),
    )


# ---------------------------------------------------------------------------
# High-level builders
# ---------------------------------------------------------------------------


def pack_top_n_into_clips(
    conn: sqlite3.Connection,
    pool_id: str,
    daily_goal: int,
    *,
    exclude_sentences: set[tuple[str, int]] | None = None,
) -> tuple[list[Clip], list[ScoredSentence]]:
    """Score → top N → cluster → cut → sort. Returns (clips, top_n_used)."""
    candidates = score_candidates(conn, pool_id)
    if exclude_sentences:
        candidates = [
            c for c in candidates
            if (c.episode_id, c.sentence_idx) not in exclude_sentences
        ]
    top = candidates[: max(0, daily_goal)]
    if not top:
        return [], []
    clips = build_clips_for_sentences(conn, top)
    return sort_clips_for_display(clips), top
