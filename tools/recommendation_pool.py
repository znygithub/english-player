"""Recommendation pool stats and sentence listing for the dashboard."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

from feed_composer import _apply_cooldowns, _load_candidates, memory_pool_size
from scheduler import FEED_SIZE, R_NEAR_DUE
from subtitle_parser import load_or_parse_sentences

POOL_LIST_PART_SIZE = 30

QUEUE_LABELS = {
    "urgent": "紧急",
    "due": "到期",
    "near_due": "临近",
    "explore": "探索",
}


def pool_list_part_count(count: int) -> int:
    if count <= POOL_LIST_PART_SIZE:
        return 1
    return (count + POOL_LIST_PART_SIZE - 1) // POOL_LIST_PART_SIZE


def slice_pool_items(items: list[dict[str, Any]], part: int) -> list[dict[str, Any]]:
    total_parts = pool_list_part_count(len(items))
    part = max(1, min(part, total_parts))
    if total_parts == 1:
        return items
    start = (part - 1) * POOL_LIST_PART_SIZE
    return items[start : start + POOL_LIST_PART_SIZE]


def _enrich_candidates(
    conn,
    candidates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    episode_cache: dict[str, Any] = {}
    sentence_cache: dict[str, list] = {}
    enriched: list[dict[str, Any]] = []

    for cand in candidates:
        episode_id = cand["episode_id"]
        if episode_id not in episode_cache:
            row = conn.execute(
                "SELECT episode_num, title, ass_path FROM episodes WHERE id = ?",
                (episode_id,),
            ).fetchone()
            episode_cache[episode_id] = row
        row = episode_cache[episode_id]
        if not row:
            continue

        ass_path = Path(row["ass_path"])
        cache_key = str(ass_path)
        if cache_key not in sentence_cache:
            sentence_cache[cache_key] = (
                load_or_parse_sentences(ass_path) if ass_path.exists() else []
            )
        sentences = sentence_cache[cache_key]
        idx = int(cand["sentence_idx"])
        preview = ""
        if 0 <= idx < len(sentences):
            preview = sentences[idx].text_en

        enriched.append(
            {
                **cand,
                "episode_num": int(row["episode_num"]),
                "episode_title": row["title"],
                "preview_text": preview,
                "queue_label": QUEUE_LABELS.get(cand["queue"], cand["queue"]),
            }
        )

    enriched.sort(
        key=lambda item: (
            {"urgent": 0, "due": 1, "near_due": 2}.get(item["queue"], 9),
            item["episode_num"],
            item["sentence_idx"],
        )
    )
    return enriched


def load_recommendation_pool(conn, pool_id: str) -> dict[str, Any]:
    """Full recommendation pool snapshot for dashboard."""
    pool_size = memory_pool_size(conn, pool_id)
    raw = _load_candidates(conn, pool_id)
    available = _apply_cooldowns(conn, pool_id, raw)
    waiting = max(0, pool_size - len(raw))

    retired_row = conn.execute(
        """
        SELECT COUNT(*) FROM sentence_memory_v2 m
        JOIN episodes e ON e.id = m.episode_id
        WHERE e.pool_id = ? AND m.retired = 1
        """,
        (pool_id,),
    ).fetchone()
    retired_count = int(retired_row[0]) if retired_row else 0

    queue_counts_raw: dict[str, int] = defaultdict(int)
    for c in raw:
        queue_counts_raw[c["queue"]] += 1
    queue_counts_avail: dict[str, int] = defaultdict(int)
    for c in available:
        queue_counts_avail[c["queue"]] += 1

    by_queue: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in _enrich_candidates(conn, available):
        by_queue[item["queue"]].append(item)

    return {
        "memory_pool_size": pool_size,
        "eligible_sentence_count": len(raw),
        "available_sentence_count": len(available),
        "waiting_sentence_count": waiting,
        "cooldown_filtered_count": len(raw) - len(available),
        "retired_count": retired_count,
        "feed_size": FEED_SIZE,
        "queue_counts": dict(queue_counts_avail),
        "queue_counts_before_cooldown": dict(queue_counts_raw),
        "by_queue": {k: v for k, v in by_queue.items()},
        "r_near_due": R_NEAR_DUE,
    }
