#!/usr/bin/env python3
"""Library manifest loader, indexer, and episode list."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from db import connect, episode_stats, init_db, summary_stats, upsert_episode
from paths import LIBRARY_DIR, PROJECT_ROOT
from subtitle_parser import load_or_parse_sentences


@dataclass
class EpisodeRef:
    pool_id: str
    episode_num: int
    title: str
    episode_id: str
    video_path: Path
    ass_path: Path


def load_pool(pool_id: str) -> dict:
    manifest = LIBRARY_DIR / f"{pool_id}.json"
    if not manifest.exists():
        raise FileNotFoundError(f"Pool manifest not found: {manifest}")
    return json.loads(manifest.read_text(encoding="utf-8"))


def list_pool_ids() -> list[str]:
    if not LIBRARY_DIR.is_dir():
        return []
    return sorted(path.stem for path in LIBRARY_DIR.glob("*.json"))


def list_pools() -> list[dict]:
    pools: list[dict] = []
    for pool_id in list_pool_ids():
        try:
            pool = load_pool(pool_id)
        except (OSError, json.JSONDecodeError, KeyError):
            continue
        pools.append(
            {
                "id": pool_id,
                "title": pool.get("title", pool_id),
                "title_zh": pool.get("title_zh", pool_id),
            }
        )
    return pools


def resolve_episode(pool: dict, episode_num: int) -> EpisodeRef:
    pool_id = pool["id"]
    entry = next((ep for ep in pool["episodes"] if ep["num"] == episode_num), None)
    if not entry:
        raise ValueError(f"Episode {episode_num} not found in pool {pool_id}")

    video_path = (PROJECT_ROOT / pool["video_dir"] / entry["video"]).resolve()
    ass_path = (PROJECT_ROOT / pool["ass_dir"] / entry["ass"]).resolve()
    if not video_path.exists():
        raise FileNotFoundError(f"Video not found: {video_path}")
    if not ass_path.exists():
        raise FileNotFoundError(f"Subtitle not found: {ass_path}")

    return EpisodeRef(
        pool_id=pool_id,
        episode_num=episode_num,
        title=entry["title"],
        episode_id=f"{pool_id}-e{episode_num:02d}",
        video_path=video_path,
        ass_path=ass_path,
    )


def probe_duration(video_path: Path) -> float | None:
    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "csv=p=0",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        return float(result.stdout.strip())
    except (FileNotFoundError, subprocess.CalledProcessError, ValueError):
        return None


def index_pool(pool_id: str) -> None:
    init_db()
    pool = load_pool(pool_id)
    with connect() as conn:
        for entry in pool["episodes"]:
            episode = resolve_episode(pool, entry["num"])
            sentences = load_or_parse_sentences(episode.ass_path)
            duration = probe_duration(episode.video_path)
            upsert_episode(
                conn,
                episode_id=episode.episode_id,
                pool_id=pool_id,
                episode_num=episode.episode_num,
                title=episode.title,
                video_path=str(episode.video_path),
                ass_path=str(episode.ass_path),
                duration_sec=duration,
                sentence_count=len(sentences),
            )
            print(
                f"E{episode.episode_num:02d} {episode.title}: "
                f"{len(sentences)} sentences, "
                f"{int(duration // 60)}m{int(duration % 60):02d}s"
                if duration
                else f"E{episode.episode_num:02d} {episode.title}: {len(sentences)} sentences"
            )
        conn.commit()
    print(f"Indexed pool {pool_id}")


def format_time(seconds: float) -> str:
    total = int(seconds)
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def status_label(status: str) -> str:
    return {
        "not_started": "未看",
        "in_progress": "进行中",
        "finished": "已看完",
    }.get(status, status)


def list_pool(pool_id: str) -> int:
    init_db()
    pool = load_pool(pool_id)
    with connect() as conn:
        stats = episode_stats(conn, pool_id)
    summary = summary_stats(stats)

    print(f"{pool['title_zh']} / {pool['title']}")
    print(
        f"共 {summary['episode_count']} 集 · "
        f"已开看 {summary['started_count']} · "
        f"总回看 {summary['total_replay_count']} · "
        f"涉及 {summary['total_unique_sentence_count']} 句"
    )
    print()
    print(f"{'集':>4}  {'标题':<22} {'状态':<6} {'进度':>6}  {'上次':>8}  {'回看':>4}  {'句数':>4}")
    print("-" * 72)
    for item in stats:
        progress = f"{item.progress_pct:5.1f}%" if item.duration_sec else "  n/a"
        last = format_time(item.last_position_sec) if item.last_position_sec else "--:--"
        print(
            f"E{item.episode_num:02d}  {item.title:<22} "
            f"{status_label(item.status):<6} {progress:>6}  {last:>8}  "
            f"{item.replay_count:>4}  {item.unique_sentence_count:>4}"
        )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="English Player library")
    parser.add_argument("--pool", default=None, help="Pool id (default: bcs-s04)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_index = sub.add_parser("index", help="Index pool manifest and parse subtitles")
    p_index.add_argument("--pool", dest="sub_pool", default=None, help="Pool id (default: bcs-s04)")
    p_list = sub.add_parser("list", help="Show episode list with progress")
    p_list.add_argument("--pool", dest="sub_pool", default=None, help="Pool id (default: bcs-s04)")

    args = parser.parse_args()
    pool_id = args.sub_pool or args.pool or "bcs-s04"
    if args.command == "index":
        index_pool(pool_id)
        return 0
    if args.command == "list":
        return list_pool(pool_id)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
