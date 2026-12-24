"""Build short practice sessions from sentences the user has already heard."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from scheduler import sentence_weight, utc_now
from subtitle_parser import load_or_parse_sentences


_WORD_RE = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)?")
_DISPLAY_TOKEN_RE = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)?|[0-9]+")
_ASS_MARGIN_PREFIX_RE = re.compile(r"^\d{4},\d{4},\d{4},,\s*")
_CJK_RE = re.compile(r"[\u3400-\u9fff]")


def ensure_training_schema(conn) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS training_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pool_id TEXT NOT NULL,
            episode_id TEXT NOT NULL,
            sentence_idx INTEGER NOT NULL,
            question_type TEXT NOT NULL,
            is_correct INTEGER NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_training_attempts_sentence
        ON training_attempts(pool_id, episode_id, sentence_idx, created_at);
        """
    )


def record_training_attempt(
    conn,
    *,
    pool_id: str,
    episode_id: str,
    sentence_idx: int,
    question_type: str,
    is_correct: bool,
) -> None:
    ensure_training_schema(conn)
    conn.execute(
        """
        INSERT INTO training_attempts (
            pool_id, episode_id, sentence_idx, question_type,
            is_correct, created_at
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            pool_id,
            episode_id,
            int(sentence_idx),
            question_type,
            1 if is_correct else 0,
            utc_now().isoformat(),
        ),
    )


def load_training_attempt_stats(conn, pool_id: str) -> dict[tuple[str, int], dict[str, int]]:
    ensure_training_schema(conn)
    rows = conn.execute(
        """
        SELECT
            episode_id,
            sentence_idx,
            SUM(CASE WHEN is_correct = 0 THEN 1 ELSE 0 END) AS incorrect_count,
            SUM(CASE WHEN is_correct = 1 THEN 1 ELSE 0 END) AS correct_count,
            COUNT(*) AS attempt_count
        FROM training_attempts
        WHERE pool_id = ?
        GROUP BY episode_id, sentence_idx
        """,
        (pool_id,),
    ).fetchall()
    return {
        (str(row["episode_id"]), int(row["sentence_idx"])): {
            "incorrect_count": int(row["incorrect_count"] or 0),
            "correct_count": int(row["correct_count"] or 0),
            "attempt_count": int(row["attempt_count"] or 0),
        }
        for row in rows
    }


def _clean_bilingual_text(text_en: str, text_zh: str) -> tuple[str, str]:
    """Normalize legacy ASS parses that include margin fields and both languages."""
    english = _ASS_MARGIN_PREFIX_RE.sub("", " ".join(text_en.split()).strip())
    chinese = _ASS_MARGIN_PREFIX_RE.sub("", " ".join(text_zh.split()).strip())
    cjk_hits = list(_CJK_RE.finditer(english))
    if cjk_hits:
        english = english[cjk_hits[-1].end() :].lstrip(" ，。！？：；-—")
    return english.strip(), chinese.strip()


def _learning_reason(row: Any) -> str:
    marks = int(row["mark_count"] or 0)
    watch_replays = int(row["watch_replay_count"] or 0)
    feed_replays = int(row["feed_replay_count"] or 0)
    if marks:
        return f"你标记过 {marks} 次"
    if watch_replays:
        return f"你回听过 {watch_replays} 次"
    if feed_replays:
        return f"你复习过 {feed_replays} 次"
    return "你听过的台词"


def load_training_items(
    conn,
    pool_id: str,
    *,
    limit: int | None = None,
    seed: str | None = None,
    feed: Any | None = None,
) -> list[dict[str, Any]]:
    """Return today's feed sentences first, preserving its queue order."""
    feed_rank: dict[tuple[str, int], int] = {}
    feed_context: dict[tuple[str, int], tuple[float, float]] = {}
    if feed is not None:
        for clip_rank, clip in enumerate(getattr(feed, "clips", []) or []):
            # A training question maps to one feed video. The anchor is the
            # highest-priority review sentence selected for that clip.
            sentence_idx: int | None = None
            if clip.anchor_sentence_idx is not None:
                sentence_idx = int(clip.anchor_sentence_idx)
            elif clip.review_indices:
                sentence_idx = int(clip.review_indices[0])
            if sentence_idx is not None:
                key = (str(clip.episode_id), sentence_idx)
                feed_rank.setdefault(key, clip_rank)
                clip_start = getattr(clip, "start_sec", None)
                clip_end = getattr(clip, "end_sec", None)
                if clip_start is not None and clip_end is not None:
                    feed_context.setdefault(
                        key,
                        (float(clip_start), float(clip_end)),
                    )

    rows = conn.execute(
        """
        SELECT
            m.*,
            e.episode_num,
            e.title AS episode_title,
            e.ass_path
        FROM sentence_memory_v2 m
        JOIN episodes e ON e.id = m.episode_id
        WHERE e.pool_id = ?
          AND m.status = 'reviewing'
          AND (
            COALESCE(m.mark_count, 0) > 0
            OR COALESCE(m.watch_replay_count, 0) > 0
            OR COALESCE(m.feed_replay_count, 0) > 0
          )
        """,
        (pool_id,),
    ).fetchall()

    sentence_cache: dict[str, list[Any]] = {}
    candidates: list[tuple[float, dict[str, Any]]] = []
    now = utc_now()
    attempt_stats = load_training_attempt_stats(conn, pool_id)
    for row in rows:
        key = (str(row["episode_id"]), int(row["sentence_idx"]))
        has_learning_signal = any(
            int(row[column] or 0) > 0
            for column in ("mark_count", "watch_replay_count", "feed_replay_count")
        )
        if key not in feed_rank and not has_learning_signal:
            continue
        ass_path = Path(str(row["ass_path"] or ""))
        if not ass_path.exists():
            continue
        cache_key = str(ass_path)
        if cache_key not in sentence_cache:
            sentence_cache[cache_key] = load_or_parse_sentences(ass_path)
        sentences = sentence_cache[cache_key]
        sentence_idx = int(row["sentence_idx"])
        if not 0 <= sentence_idx < len(sentences):
            continue
        sentence = sentences[sentence_idx]
        english, _chinese = _clean_bilingual_text(sentence.text_en, sentence.text_zh)
        word_count = len(_WORD_RE.findall(english))
        if not 3 <= word_count <= 16:
            continue
        if len(english) < 10:
            continue
        priority = sentence_weight(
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
        if priority <= 0:
            continue
        display_english = " ".join(_DISPLAY_TOKEN_RE.findall(english))
        attempts = attempt_stats.get(key, {})
        incorrect_count = int(attempts.get("incorrect_count", 0))
        correct_count = int(attempts.get("correct_count", 0))
        attempt_count = int(attempts.get("attempt_count", 0))
        mark_count = int(row["mark_count"] or 0)
        training_score = (
            priority
            + min(mark_count, 6) * 1.25
            + incorrect_count * 2.5
            - min(correct_count, 10) * 0.1
        )
        if key in feed_rank:
            training_score += max(0.0, 12.0 - feed_rank[key] * 0.4)

        context_start = max(0.0, float(sentence.start) - 8.0)
        context_end = float(sentence.end) + 8.0
        if key in feed_context:
            clip_start, clip_end = feed_context[key]
            context_start = max(clip_start, context_start)
            context_end = min(clip_end, context_end)
        if context_end <= context_start:
            context_start = max(0.0, float(sentence.start) - 8.0)
            context_end = float(sentence.end) + 8.0

        candidates.append(
            (
                training_score,
                {
                    "id": f'{row["episode_id"]}:{sentence_idx}',
                    "episode_id": str(row["episode_id"]),
                    "episode": int(row["episode_num"]),
                    "episode_title": str(row["episode_title"] or ""),
                    "sentence_idx": sentence_idx,
                    "english": display_english,
                    "start": max(0.0, float(sentence.start) - 1.2),
                    "end": float(sentence.end) + 1.2,
                    "context_start": context_start,
                    "context_end": context_end,
                    "source": f'E{int(row["episode_num"]):02d} · {row["episode_title"]}',
                    "reason": _learning_reason(row),
                    "priority_score": training_score,
                    "feed_rank": feed_rank.get(key),
                    "mark_count": mark_count,
                    "incorrect_count": incorrect_count,
                    "correct_count": correct_count,
                    "attempt_count": attempt_count,
                },
            )
        )

    if feed_rank:
        candidates.sort(
            key=lambda entry: (
                0 if entry[1]["attempt_count"] == 0 else 1,
                0 if entry[1]["feed_rank"] is not None else 1,
                -entry[0],
                int(entry[1]["feed_rank"] or 0),
                entry[1]["sentence_idx"],
            )
        )
    else:
        candidates.sort(
            key=lambda entry: (
                0 if entry[1]["attempt_count"] == 0 else 1,
                -entry[0],
                entry[1]["sentence_idx"],
            )
        )
    selected_candidates = candidates if limit is None else candidates[:limit]
    selected = [item for _priority, item in selected_candidates]
    for rank, item in enumerate(selected, start=1):
        item["priority_rank"] = rank
    return selected


def load_sentence_chinese(
    conn,
    *,
    pool_id: str,
    episode_id: str,
    sentence_idx: int,
) -> str:
    """Return the cleaned Chinese translation for one sentence on demand."""
    row = conn.execute(
        """
        SELECT ass_path FROM episodes
        WHERE pool_id = ? AND id = ?
        """,
        (pool_id, episode_id),
    ).fetchone()
    if not row:
        return ""
    ass_path = Path(str(row["ass_path"] or ""))
    if not ass_path.exists():
        return ""
    sentences = load_or_parse_sentences(ass_path)
    if not 0 <= int(sentence_idx) < len(sentences):
        return ""
    sentence = sentences[int(sentence_idx)]
    _english, chinese = _clean_bilingual_text(sentence.text_en, sentence.text_zh)
    return chinese
