#!/usr/bin/env python3
"""Process mpv session event log into SQLite."""

from __future__ import annotations

import json
from pathlib import Path

from db import (
    connect,
    finish_session,
    insert_event,
    update_episode_progress,
    upsert_sentence_memory_on_watch,
    utc_now,
)
from coverage import heard_indices_from_events
from db import apply_heard_indices
from signal_processor import process_watch_signals
from subtitle_parser import load_or_parse_sentences, sentence_at_time
from marks_export_watcher import export_after_ingest


MANUAL_MARK_AI_NOTE = "user_marked_important"


def ingest_session_events(
    *,
    events_path: Path,
    session_id: str,
    episode_id: str,
    ass_path: Path,
) -> None:
    if not events_path.exists():
        return

    sentences = load_or_parse_sentences(ass_path)
    last_position = 0.0
    replay_count = 0
    replay_sentences: set[int] = set()

    with connect() as conn:
        for line in events_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            payload = json.loads(line)
            event_type = payload["type"]
            time_pos = payload.get("time_pos")
            sentence_idx = payload.get("sentence_idx")

            if time_pos is not None:
                last_position = max(last_position, float(time_pos))
                if sentence_idx is None and event_type in {
                    "replay",
                    "prev_sentence",
                    "next_sentence",
                    "manual_mark",
                }:
                    sentence_idx = sentence_at_time(sentences, float(time_pos))

            important = 0
            sentence_en = None
            sentence_zh = None
            ai_note = None
            if event_type == "manual_mark" or payload.get("important"):
                important = 1
                ai_note = payload.get("ai_note") or MANUAL_MARK_AI_NOTE
                if sentence_idx is not None and 0 <= int(sentence_idx) < len(sentences):
                    s = sentences[int(sentence_idx)]
                    sentence_en = s.text_en
                    sentence_zh = s.text_zh or None

            if event_type in {"replay", "prev_sentence"}:
                replay_count += 1
                if sentence_idx is not None:
                    replay_sentences.add(int(sentence_idx))

            insert_event(
                conn,
                session_id=session_id,
                episode_id=episode_id,
                event_type=event_type,
                time_pos=time_pos,
                sentence_idx=sentence_idx,
                important=important,
                sentence_en=sentence_en,
                sentence_zh=sentence_zh,
                ai_note=ai_note,
            )
            # Legacy v1 memory update
            if (
                sentence_idx is not None
                and event_type in {"replay", "prev_sentence", "manual_mark"}
            ):
                upsert_sentence_memory_on_watch(
                    conn,
                    episode_id=episode_id,
                    sentence_idx=int(sentence_idx),
                    event_type=event_type,
                    at=utc_now(),
                )

        # v2 memory update: process aggregated signals for initial difficulty
        process_watch_signals(
            conn,
            episode_id=episode_id,
            events_path=events_path,
            sentences=sentences,
        )

        heard = heard_indices_from_events(events_path, sentences)
        if heard:
            apply_heard_indices(conn, episode_id=episode_id, heard_indices=heard, at=utc_now())

        finish_session(
            conn,
            session_id,
            last_position,
            replay_count,
            len(replay_sentences),
        )
        update_episode_progress(conn, episode_id, last_position)
        conn.commit()

    export_after_ingest(episode_id)
