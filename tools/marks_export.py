"""Auto-export marked sentences to project exports/ for AI analysis."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from db import connect, init_db, list_important_sentences, utc_now
from paths import EXPORTS_DIR, ensure_data_dirs
from subtitle_parser import Sentence, load_or_parse_sentences, sentence_at_time

MARKS_JSON_NAME = "important_sentences.json"
MARKS_MD_NAME = "important_sentences.md"
CONTEXT_BEFORE = 3
CONTEXT_AFTER = 3
MARKS_PART_SIZE = 25
MARKS_PART_THRESHOLD = 25


def episode_part_count(sentence_count: int) -> int:
    if sentence_count <= MARKS_PART_THRESHOLD:
        return 1
    return (sentence_count + MARKS_PART_SIZE - 1) // MARKS_PART_SIZE


def sentences_for_part(sentences: list[dict[str, Any]], part: int) -> list[dict[str, Any]]:
    """Return 1-based part slice of episode sentences."""
    total_parts = episode_part_count(len(sentences))
    part = max(1, min(part, total_parts))
    if total_parts == 1:
        return sentences
    start = (part - 1) * MARKS_PART_SIZE
    end = start + MARKS_PART_SIZE
    return sentences[start:end]


def summarize_episode_block(ep: dict[str, Any]) -> dict[str, Any]:
    sentences = ep.get("sentences") or []
    return {
        "sentence_count": len(sentences),
        "mark_events": sum(int(s.get("mark_events") or 0) for s in sentences),
        "watch_replay_total": sum(int(s.get("watch_replay_count") or 0) for s in sentences),
        "no_replay_count": sum(
            1 for s in sentences if int(s.get("watch_replay_count") or 0) <= 0
        ),
        "part_count": episode_part_count(len(sentences)),
    }


@dataclass(frozen=True)
class PendingSession:
    session_id: str
    episode_id: str
    episode_num: int
    episode_title: str
    ass_path: Path
    events_path: Path


def pool_id_from_episode_id(episode_id: str) -> str:
    if "-e" in episode_id:
        return episode_id.rsplit("-e", 1)[0]
    return episode_id


def format_time_sec(sec: float | None) -> str:
    if sec is None:
        return "--:--"
    total = max(0, int(sec))
    minutes, seconds = divmod(total, 60)
    return f"{minutes:02d}:{seconds:02d}"


def _mark_key(row: dict[str, Any]) -> tuple[str, int | None, float]:
    time_pos = row.get("time_pos")
    rounded = round(float(time_pos), 1) if time_pos is not None else 0.0
    sentence_idx = row.get("sentence_idx")
    return (str(row.get("episode_id") or ""), sentence_idx, rounded)


def episode_ass_paths(
    conn,
    pool_id: str,
    *,
    pending: PendingSession | None = None,
) -> dict[str, Path]:
    rows = conn.execute(
        "SELECT id, ass_path FROM episodes WHERE pool_id = ?",
        (pool_id,),
    ).fetchall()
    paths = {str(row["id"]): Path(row["ass_path"]) for row in rows}
    if pending:
        paths[pending.episode_id] = pending.ass_path
    return paths


def build_context_lines(
    sentences: list[Sentence],
    sentence_idx: int | None,
    *,
    before: int = CONTEXT_BEFORE,
    after: int = CONTEXT_AFTER,
) -> list[dict[str, Any]]:
    if sentence_idx is None or not (0 <= int(sentence_idx) < len(sentences)):
        return []

    idx = int(sentence_idx)
    start = max(0, idx - before)
    end = min(len(sentences), idx + after + 1)
    lines: list[dict[str, Any]] = []
    for i in range(start, end):
        sentence = sentences[i]
        if i < idx:
            role = "before"
        elif i == idx:
            role = "highlight"
        else:
            role = "after"
        lines.append(
            {
                "role": role,
                "sentence_idx": sentence.idx,
                "time_pos": sentence.start,
                "time_label": format_time_sec(sentence.start),
                "sentence_en": sentence.text_en,
                "sentence_zh": sentence.text_zh or None,
            }
        )
    return lines


def enrich_marks_with_context(
    conn,
    pool_id: str,
    marks: list[dict[str, Any]],
    *,
    pending: PendingSession | None = None,
) -> list[dict[str, Any]]:
    ass_paths = episode_ass_paths(conn, pool_id, pending=pending)
    sentence_cache: dict[str, list[Sentence]] = {}
    enriched: list[dict[str, Any]] = []

    for mark in marks:
        row = dict(mark)
        episode_id = str(row.get("episode_id") or "")
        ass_path = ass_paths.get(episode_id)
        sentence_idx = row.get("sentence_idx")

        if ass_path and ass_path.exists():
            cache_key = str(ass_path)
            if cache_key not in sentence_cache:
                sentence_cache[cache_key] = load_or_parse_sentences(ass_path)
            sentences = sentence_cache[cache_key]

            if sentence_idx is None and row.get("time_pos") is not None:
                sentence_idx = sentence_at_time(sentences, float(row["time_pos"]))
                row["sentence_idx"] = sentence_idx

            if sentence_idx is not None and 0 <= int(sentence_idx) < len(sentences):
                hit = sentences[int(sentence_idx)]
                row["sentence_en"] = row.get("sentence_en") or hit.text_en
                row["sentence_zh"] = row.get("sentence_zh") or hit.text_zh or None
                row["time_pos"] = row.get("time_pos") or hit.start

            row["context"] = build_context_lines(sentences, sentence_idx)
        else:
            row["context"] = []

        row["highlight"] = {
            "sentence_idx": row.get("sentence_idx"),
            "time_pos": row.get("time_pos"),
            "time_label": format_time_sec(row.get("time_pos")),
            "sentence_en": row.get("sentence_en"),
            "sentence_zh": row.get("sentence_zh"),
        }
        enriched.append(row)

    return enriched


def pending_marks_from_session(pending: PendingSession) -> list[dict[str, Any]]:
    if not pending.events_path.exists():
        return []

    sentences = load_or_parse_sentences(pending.ass_path)
    marks: list[dict[str, Any]] = []
    for line in pending.events_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        payload = json.loads(line)
        if payload.get("type") != "manual_mark" and not payload.get("important"):
            continue

        time_pos = payload.get("time_pos")
        sentence_idx = payload.get("sentence_idx")
        if sentence_idx is None and time_pos is not None:
            sentence_idx = sentence_at_time(sentences, float(time_pos))

        sentence_en = None
        sentence_zh = None
        if sentence_idx is not None and 0 <= int(sentence_idx) < len(sentences):
            sentence = sentences[int(sentence_idx)]
            sentence_en = sentence.text_en
            sentence_zh = sentence.text_zh or None

        marks.append(
            {
                "id": None,
                "session_id": pending.session_id,
                "episode_id": pending.episode_id,
                "episode_num": pending.episode_num,
                "episode_title": pending.episode_title,
                "sentence_idx": sentence_idx,
                "time_pos": time_pos,
                "sentence_en": sentence_en,
                "sentence_zh": sentence_zh,
                "ai_note": payload.get("ai_note") or "user_marked_important",
                "created_at": utc_now(),
                "pending": True,
            }
        )
    return marks


def count_sentence_watch_signals(
    conn,
    episode_id: str,
    sentence: Sentence,
) -> dict[str, int]:
    """Count mark/replay events tied to a subtitle sentence.

    Uses both sentence_idx and time_pos within the sentence window so replays
    logged at a slightly off time_pos still attribute to the marked line.
    """
    margin = 0.2
    lo = sentence.start
    hi = sentence.end + margin
    rows = conn.execute(
        """
        SELECT event_type, COUNT(*) AS cnt
        FROM watch_events
        WHERE episode_id = ?
          AND event_type IN ('manual_mark', 'replay', 'prev_sentence')
          AND (
            sentence_idx = ?
            OR (
              time_pos IS NOT NULL
              AND time_pos >= ?
              AND time_pos <= ?
            )
          )
        GROUP BY event_type
        """,
        (episode_id, sentence.idx, lo, hi),
    ).fetchall()
    counts = {str(row["event_type"]): int(row["cnt"]) for row in rows}
    return {
        "mark_count": counts.get("manual_mark", 0),
        "watch_replay_count": counts.get("replay", 0) + counts.get("prev_sentence", 0),
    }


def memory_v2_signals(
    conn,
    episode_id: str,
    sentence_idx: int,
) -> dict[str, int]:
    row = conn.execute(
        """
        SELECT mark_count, watch_replay_count, feed_replay_count, total_replay_count
        FROM sentence_memory_v2
        WHERE episode_id = ? AND sentence_idx = ?
        """,
        (episode_id, sentence_idx),
    ).fetchone()
    if not row:
        return {
            "mark_count": 0,
            "watch_replay_count": 0,
            "feed_replay_count": 0,
            "total_replay_count": 0,
        }
    return {
        "mark_count": int(row["mark_count"] or 0),
        "watch_replay_count": int(row["watch_replay_count"] or 0),
        "feed_replay_count": int(row["feed_replay_count"] or 0),
        "total_replay_count": int(row["total_replay_count"] or 0),
    }


def group_marks_for_dashboard(
    marks: list[dict[str, Any]],
    conn,
    pool_id: str,
) -> list[dict[str, Any]]:
    """Group enriched marks by episode; merge multiple marks on the same sentence."""
    ass_paths = episode_ass_paths(conn, pool_id)
    sentence_cache: dict[str, list[Sentence]] = {}
    grouped: dict[tuple[int, str], dict[str, Any]] = {}

    for mark in marks:
        episode_num = int(mark.get("episode_num") or 0)
        episode_title = str(mark.get("episode_title") or "Unknown")
        episode_id = str(mark.get("episode_id") or "")
        sentence_idx = mark.get("sentence_idx")
        key = (episode_num, episode_id, sentence_idx)

        existing = grouped.get(key)
        if existing is None:
            grouped[key] = {
                "episode_num": episode_num,
                "episode_title": episode_title,
                "episode_id": episode_id,
                "sentence_idx": sentence_idx,
                "marks": [mark],
            }
        else:
            existing["marks"].append(mark)

    episodes: dict[int, dict[str, Any]] = {}
    for item in grouped.values():
        marks_for_sentence = sorted(
            item["marks"],
            key=lambda row: row.get("created_at") or "",
            reverse=True,
        )
        latest = marks_for_sentence[0]
        episode_id = item["episode_id"]
        sentence_idx = item["sentence_idx"]

        watch_signals = {"mark_count": len(marks_for_sentence), "watch_replay_count": 0}
        memory_signals = {
            "mark_count": 0,
            "watch_replay_count": 0,
            "feed_replay_count": 0,
            "total_replay_count": 0,
        }
        if (
            sentence_idx is not None
            and episode_id
            and (ass := ass_paths.get(episode_id))
            and ass.exists()
        ):
            cache_key = str(ass)
            if cache_key not in sentence_cache:
                sentence_cache[cache_key] = load_or_parse_sentences(ass)
            sentences = sentence_cache[cache_key]
            if 0 <= int(sentence_idx) < len(sentences):
                watch_signals = count_sentence_watch_signals(
                    conn, episode_id, sentences[int(sentence_idx)]
                )
                memory_signals = memory_v2_signals(conn, episode_id, int(sentence_idx))

        sentence_row = {
            "sentence_idx": sentence_idx,
            "sentence_en": latest.get("sentence_en"),
            "sentence_zh": latest.get("sentence_zh"),
            "time_pos": latest.get("time_pos"),
            "time_label": (latest.get("highlight") or {}).get("time_label")
            or format_time_sec(latest.get("time_pos")),
            "last_marked_at": (latest.get("created_at") or "")[:19].replace("T", " "),
            "mark_events": len(marks_for_sentence),
            "watch_replay_count": watch_signals["watch_replay_count"],
            "memory_watch_replay": memory_signals["watch_replay_count"],
            "feed_replay_count": memory_signals["feed_replay_count"],
            "total_replay_count": memory_signals["total_replay_count"],
            "context": latest.get("context") or [],
        }
        ep_num = item["episode_num"]
        if ep_num not in episodes:
            episodes[ep_num] = {
                "episode_num": ep_num,
                "episode_title": item["episode_title"],
                "episode_id": episode_id,
                "sentences": [],
            }
        episodes[ep_num]["sentences"].append(sentence_row)

    result = []
    for ep_num in sorted(episodes):
        block = episodes[ep_num]
        block["sentences"].sort(
            key=lambda row: (
                row.get("sentence_idx") is None,
                row.get("sentence_idx") if row.get("sentence_idx") is not None else 0,
            )
        )
        block["summary"] = summarize_episode_block(block)
        result.append(block)
    return result


def load_marks_dashboard(conn, pool_id: str) -> dict[str, Any]:
    marks = collect_marks(conn, pool_id)
    marks = enrich_marks_with_context(conn, pool_id, marks)
    episodes = group_marks_for_dashboard(marks, conn, pool_id)
    unique_sentences = sum(len(ep["sentences"]) for ep in episodes)
    return {
        "total_mark_events": len(marks),
        "unique_sentences": unique_sentences,
        "episode_count": len(episodes),
        "episodes": episodes,
    }


def collect_marks(
    conn,
    pool_id: str,
    *,
    pending: PendingSession | None = None,
) -> list[dict[str, Any]]:
    rows = list_important_sentences(conn, pool_id)
    if not pending:
        return rows

    seen = {_mark_key(row) for row in rows}
    merged = list(rows)
    for mark in pending_marks_from_session(pending):
        key = _mark_key(mark)
        if key in seen:
            continue
        seen.add(key)
        merged.insert(0, mark)

    merged.sort(key=lambda row: row.get("created_at") or "", reverse=True)
    return merged


def _format_context_line(line: dict[str, Any]) -> str:
    en = (line.get("sentence_en") or "").strip()
    zh = (line.get("sentence_zh") or "").strip()
    time_label = line.get("time_label") or format_time_sec(line.get("time_pos"))
    zh_part = f" *({zh})*" if zh else ""

    if line.get("role") == "highlight":
        return f"- **→ [{time_label}] {en}**{zh_part} **← 你标记的句子**"
    return f"- [{time_label}] {en}{zh_part}"


def build_markdown(pool_id: str, marks: list[dict[str, Any]]) -> str:
    updated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = [
        f"# Important Sentences · {pool_id}",
        "",
        f"> Auto-exported for AI analysis. Last updated: {updated_at}",
        f"> Total marks: {len(marks)}",
        f"> Context window: {CONTEXT_BEFORE} sentences before / {CONTEXT_AFTER} after the highlight",
        "",
        "Each entry includes surrounding dialogue. The line marked **← 你标记的句子** is what the user highlighted during playback.",
        "",
        "---",
        "",
    ]

    if not marks:
        lines.append("_No marked sentences yet. Press **M** while watching to mark important lines._")
        lines.append("")
        return "\n".join(lines)

    by_episode: dict[tuple[int, str], list[dict[str, Any]]] = {}
    for mark in marks:
        episode_num = int(mark.get("episode_num") or 0)
        episode_title = str(mark.get("episode_title") or "Unknown")
        by_episode.setdefault((episode_num, episode_title), []).append(mark)

    for (episode_num, episode_title), episode_marks in sorted(by_episode.items()):
        lines.append(f"## E{episode_num:02d} · {episode_title}")
        lines.append("")
        for index, mark in enumerate(episode_marks, start=1):
            highlight = mark.get("highlight") or {}
            en = (highlight.get("sentence_en") or mark.get("sentence_en") or "").strip()
            en = en or "(no English text)"
            zh = (highlight.get("sentence_zh") or mark.get("sentence_zh") or "").strip()
            time_label = highlight.get("time_label") or format_time_sec(mark.get("time_pos"))
            created = (mark.get("created_at") or "")[:19].replace("T", " ")
            pending = " _(pending sync)_" if mark.get("pending") else ""

            lines.append(f"### {index}. {en}{pending}")
            lines.append("")
            if zh:
                lines.append(f"**标记句 · 中文**: {zh}")
            lines.append(f"**时间**: {time_label}")
            if created:
                lines.append(f"**标记于**: {created}")
            lines.append("")

            context = mark.get("context") or []
            if context:
                lines.append("**语境 (context):**")
                lines.append("")
                for ctx_line in context:
                    lines.append(_format_context_line(ctx_line))
                lines.append("")
            else:
                lines.append("_No subtitle context available for this mark._")
                lines.append("")

            lines.append("---")
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def export_marks_document(
    pool_id: str,
    *,
    pending: PendingSession | None = None,
) -> tuple[Path, Path]:
    ensure_data_dirs()
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)

    init_db()
    with connect() as conn:
        marks = collect_marks(conn, pool_id, pending=pending)
        marks = enrich_marks_with_context(conn, pool_id, marks, pending=pending)

    json_path = EXPORTS_DIR / MARKS_JSON_NAME
    md_path = EXPORTS_DIR / MARKS_MD_NAME
    payload = {
        "pool_id": pool_id,
        "count": len(marks),
        "exported_at": utc_now(),
        "context_window": {
            "before": CONTEXT_BEFORE,
            "after": CONTEXT_AFTER,
        },
        "marks": marks,
    }

    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    md_path.write_text(build_markdown(pool_id, marks), encoding="utf-8")
    return md_path, json_path
