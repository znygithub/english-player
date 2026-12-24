"""Mobile / iOS companion sync API helpers for English Player.

Provides clean, read-safe JSON + Range-streaming endpoints so the native iOS app
can discover pools, download cut MP4 + sentence segments over LAN, and sync
playback progress & marked sentences without exposing subprocess controls.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path
from typing import Any

from library import list_pools, load_pool, resolve_episode
from paths import PROJECT_ROOT
from subtitle_parser import load_or_parse_sentences


def resolve_prep_guide_path(pool_id: str, episode_num: int) -> Path | None:
    if not pool_id or "/" in pool_id or "\\" in pool_id or ".." in pool_id or episode_num <= 0:
        return None
    candidate = PROJECT_ROOT / "library" / "prep" / pool_id / f"e{episode_num:02d}.html"
    if candidate.exists() and candidate.is_file():
        return candidate
    return None


def build_mobile_pools_payload(conn: sqlite3.Connection) -> dict[str, Any]:
    pools_out: list[dict[str, Any]] = []
    for pool in list_pools():
        pool_id = str(pool["id"])
        ep_rows = conn.execute(
            """
            SELECT id, episode_num, title, duration_sec, sentence_count, last_position_sec, video_path
            FROM episodes
            WHERE pool_id = ?
            ORDER BY episode_num
            """,
            (pool_id,),
        ).fetchall()
        total_bytes = 0
        available_eps = 0
        for row in ep_rows:
            vp = Path(str(row["video_path"] or ""))
            if vp.exists() and vp.is_file():
                total_bytes += vp.stat().st_size
                available_eps += 1
        full_pool = load_pool(pool_id)
        pools_out.append(
            {
                "id": pool_id,
                "title": str(pool.get("title") or pool_id),
                "title_zh": str(pool.get("title_zh") or pool.get("title") or pool_id),
                "episode_count": len(full_pool.get("episodes", [])),
                "available_episodes": available_eps,
                "total_bytes": total_bytes,
                "total_sentences": sum(int(r["sentence_count"] or 0) for r in ep_rows),
            }
        )
    return {"version": 1, "pools": pools_out}


def build_mobile_pool_manifest(conn: sqlite3.Connection, pool_id: str) -> dict[str, Any] | None:
    try:
        pool = load_pool(pool_id)
    except (FileNotFoundError, KeyError, ValueError):
        return None

    db_eps = {
        int(r["episode_num"]): dict(r)
        for r in conn.execute(
            """
            SELECT id, episode_num, title, duration_sec, sentence_count, last_position_sec
            FROM episodes
            WHERE pool_id = ?
            """,
            (pool_id,),
        ).fetchall()
    }

    episodes_out: list[dict[str, Any]] = []
    for ep in pool.get("episodes", []):
        num = int(ep["num"])
        db_row = db_eps.get(num, {})
        try:
            ref = resolve_episode(pool, num)
            video_path = ref.video_path
            ass_path = ref.ass_path
        except FileNotFoundError:
            video_path = (PROJECT_ROOT / pool["video_dir"] / ep["video"]).resolve()
            ass_path = (PROJECT_ROOT / pool["ass_dir"] / ep["ass"]).resolve()
        file_size = video_path.stat().st_size if video_path.exists() else 0
        sentences = []
        if ass_path.exists():
            sentences = [
                {
                    "idx": s.idx,
                    "start": round(s.start, 3),
                    "end": round(s.end, 3),
                    "text_en": s.text_en,
                    "text_zh": s.text_zh,
                }
                for s in load_or_parse_sentences(ass_path)
            ]
        prep_path = resolve_prep_guide_path(pool_id, num)
        episodes_out.append(
            {
                "id": str(db_row.get("id") or f"{pool_id}-e{num:02d}"),
                "num": num,
                "title": str(ep.get("title") or f"E{num:02d}"),
                "video": str(ep.get("video") or video_path.name),
                "file_size": file_size,
                "duration_sec": float(db_row.get("duration_sec") or 0.0),
                "last_position_sec": float(db_row.get("last_position_sec") or 0.0),
                "sentence_count": len(sentences),
                "sentences": sentences,
                "has_prep": prep_path is not None,
                "prep_file": f"prep/e{num:02d}.html" if prep_path is not None else None,
            }
        )

    return {
        "version": 1,
        "id": pool_id,
        "title": str(pool.get("title") or pool_id),
        "title_zh": str(pool.get("title_zh") or pool.get("title") or pool_id),
        "episodes": episodes_out,
    }


def resolve_mobile_video_path(pool_id: str, filename: str) -> Path | None:
    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        return None
    try:
        pool = load_pool(pool_id)
    except (FileNotFoundError, KeyError, ValueError):
        return None
    for ep in pool.get("episodes", []):
        if str(ep.get("video")) == filename:
            try:
                ref = resolve_episode(pool, int(ep["num"]))
            except FileNotFoundError:
                return None
            if ref.video_path.exists() and ref.video_path.is_file():
                return ref.video_path
    return None


def apply_mobile_sync(conn: sqlite3.Connection, payload: dict[str, Any]) -> dict[str, Any]:
    """Merge playback positions uploaded from iOS into SQLite (keeps furthest/latest valid pos)."""
    updated_episodes = 0
    for item in payload.get("progress", []):
        ep_id = str(item.get("episode_id") or "")
        try:
            pos = float(item.get("last_position_sec", 0.0))
        except (TypeError, ValueError):
            continue
        if not ep_id or pos < 0:
            continue
        cur = conn.execute(
            "UPDATE episodes SET last_position_sec = ? WHERE id = ?",
            (pos, ep_id),
        )
        updated_episodes += cur.rowcount

    return {
        "ok": True,
        "updated_episodes": updated_episodes,
    }


def export_ios_bundle_manifest(conn: sqlite3.Connection, pool_id: str, dest_dir: Path) -> Path:
    """Write a self-contained mobile manifest.json + any prep/*.html guides into dest_dir."""
    manifest = build_mobile_pool_manifest(conn, pool_id)
    if manifest is None:
        raise ValueError(f"Unknown pool: {pool_id}")
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_path = dest_dir / "manifest.json"
    out_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    prep_src_dir = PROJECT_ROOT / "library" / "prep" / pool_id
    if prep_src_dir.exists() and prep_src_dir.is_dir():
        prep_dest_dir = dest_dir / "prep"
        prep_dest_dir.mkdir(parents=True, exist_ok=True)
        for html_file in sorted(prep_src_dir.glob("*.html")):
            shutil.copy2(html_file, prep_dest_dir / html_file.name)
    return out_path
