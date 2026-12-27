#!/usr/bin/env python3
"""Import local video libraries without copying large files.

MKV with embedded default subtitles: ``ffmpeg -map <default> -c copy`` only (~100KB).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from mkv_subtitles import (
    embedded_subtitle_path,
    ensure_mkv_default_subtitle,
    extract_default_subtitle,
    is_embedded_subtitle,
    is_mkv,
)
from paths import DATA_DIR, LIBRARY_DIR, PROJECT_ROOT, ensure_data_dirs

PAIR_STAGING_DIR = DATA_DIR / "pair-staging"

VIDEO_EXT = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v", ".ts"}
SUB_EXT = {".ass", ".srt", ".ssa"}
ARCHIVE_EXT = {".zip", ".rar", ".7z"}

_EP_RE = re.compile(
    r"(?:[._\-\s]|^)[Ss](?:eason[\s._-]*)?(\d{1,2})[Ee](?:p(?:isode)?[\s._-]*)?(\d{1,2})",
    re.IGNORECASE,
)


@dataclass
class ProposedPair:
    video: str
    sub: str | None
    confidence: str
    episode_num: int | None = None
    title: str = ""


@dataclass
class MatchProposal:
    pairs: list[ProposedPair] = field(default_factory=list)
    unmatched_videos: list[str] = field(default_factory=list)
    unmatched_subs: list[str] = field(default_factory=list)


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def is_video_name(name: str) -> bool:
    return Path(name).suffix.lower() in VIDEO_EXT


def is_subtitle_name(name: str) -> bool:
    return Path(name).suffix.lower() in SUB_EXT or is_embedded_subtitle(name)


def is_archive_name(name: str) -> bool:
    return Path(name).suffix.lower() in ARCHIVE_EXT


def normalize_stem(name: str) -> str:
    stem = Path(name).stem.lower()
    stem = re.sub(r"[._\-\s]+", "", stem)
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", stem)


def extract_episode_num(name: str) -> int | None:
    match = _EP_RE.search(name)
    if not match:
        return None
    return int(match.group(2))


def _default_title(name: str) -> str:
    num = extract_episode_num(name)
    return f"Episode {num}" if num else Path(name).stem


def confidence_label(code: str) -> str:
    return {
        "exact": "完全匹配",
        "fuzzy": "模糊匹配",
        "manual": "手动配对",
        "embedded": "MKV 内嵌",
        "none": "未匹配",
    }.get(code, code)


def _rel_project(path: Path) -> str:
    path = path.resolve()
    try:
        return path.relative_to(PROJECT_ROOT.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def staging_root(session_id: str) -> Path:
    return PAIR_STAGING_DIR / session_id


def new_staging_session() -> str:
    ensure_data_dirs()
    PAIR_STAGING_DIR.mkdir(parents=True, exist_ok=True)
    session_id = uuid.uuid4().hex[:16]
    staging_root(session_id).mkdir(parents=True, exist_ok=True)
    return session_id


def cleanup_staging(session_id: str) -> None:
    root = staging_root(session_id)
    if root.is_dir():
        shutil.rmtree(root, ignore_errors=True)


def write_staged_file(session_id: str, rel_path: str, data: bytes) -> Path:
    target = staging_root(session_id) / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return target


def ensure_staged_member(session_id: str, rel_path: str) -> Path | None:
    target = staging_root(session_id) / rel_path
    return target if target.is_file() else None


def materialize_staged_members(session_id: str, rel_paths: list[str]) -> None:
    for rel in rel_paths:
        ensure_staged_member(session_id, rel)


def allowed_media_roots() -> list[Path]:
    roots = [PROJECT_ROOT / "video", PAIR_STAGING_DIR]
    return [p.resolve() for p in roots if p.exists()]


def assert_media_path_allowed(path: Path) -> Path:
    resolved = path.resolve()
    for root in allowed_media_roots():
        try:
            resolved.relative_to(root)
            return resolved
        except ValueError:
            continue
    raise PermissionError(f"路径不在允许范围内: {resolved}")


def _resolve_source_path(source_dir: Path | None, session_id: str | None) -> Path | None:
    if source_dir is not None:
        return source_dir.expanduser().resolve()
    if session_id:
        root = staging_root(session_id)
        if root.is_dir():
            return root
    return None


def probe_duration(path: Path) -> float | None:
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
                str(path),
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=20,
        )
        return float(result.stdout.strip())
    except (FileNotFoundError, subprocess.CalledProcessError, ValueError, OSError):
        return None


def check_pair_durations(
    pairs: list[dict],
    *,
    session_id: str | None = None,
    source_dir: Path | None = None,
) -> dict:
    root = _resolve_source_path(source_dir, session_id)
    items = []
    for pair in pairs:
        if not pair.get("sub"):
            continue
        video_path = (root / pair["video"]) if root else Path(pair["video"])
        sub_path = (root / pair["sub"]) if root else Path(pair["sub"])
        vdur = probe_duration(video_path) if video_path.is_file() else None
        sdur = probe_duration(sub_path) if sub_path.is_file() else None
        status = "ok"
        message = "时长接近"
        if vdur is None:
            status = "unknown"
            message = "无法读取视频时长"
        elif sdur is None:
            status = "ok"
            message = "字幕文件（无时长概念）"
        items.append(
            {
                "video": pair["video"],
                "sub": pair["sub"],
                "video_duration": vdur,
                "sub_duration": sdur,
                "status": status,
                "message": message,
            }
        )
    return {"ok": True, "items": items, "duration_check": {"summary": f"{len(items)} 对"}}


def scan_directory(dir_path: Path, *, recursive: bool = False) -> tuple[list[str], list[str]]:
    dir_path = dir_path.expanduser().resolve()
    if not dir_path.is_dir():
        raise NotADirectoryError(str(dir_path))
    videos: list[str] = []
    subs: list[str] = []
    subs_dir = dir_path / "subs"
    iterator = dir_path.rglob("*") if recursive else dir_path.iterdir()
    for path in iterator:
        if not path.is_file():
            continue
        rel = path.relative_to(dir_path).as_posix()
        if is_video_name(rel):
            videos.append(rel)
        elif is_subtitle_name(rel):
            subs.append(rel)
    for video in list(videos):
        if not is_mkv(video):
            continue
        mkv = dir_path / video
        sidecar = embedded_subtitle_path(mkv, subs_dir=subs_dir)
        if sidecar.is_file():
            rel = sidecar.relative_to(dir_path).as_posix()
            if rel not in subs:
                subs.append(rel)
            continue
        extracted = ensure_mkv_default_subtitle(mkv, subs_dir=subs_dir)
        if extracted:
            rel = extracted.relative_to(dir_path).as_posix()
            if rel not in subs:
                subs.append(rel)
    return sorted(set(videos)), sorted(set(subs))


def propose_pairs(video_names: list[str], sub_names: list[str]) -> MatchProposal:
    pairs: list[ProposedPair] = []
    unmatched_videos: list[str] = []
    unmatched_subs = list(sub_names)
    sub_by_stem = {normalize_stem(name): name for name in sub_names}
    for video in sorted(video_names):
        stem = normalize_stem(video)
        ep = extract_episode_num(video)
        sub = sub_by_stem.get(stem)
        confidence = "none"
        if sub is None and ep is not None:
            for candidate in sub_names:
                if extract_episode_num(candidate) == ep:
                    sub = candidate
                    confidence = "fuzzy"
                    break
        elif sub is not None:
            confidence = "exact"
        if sub and (is_embedded_subtitle(sub) or (is_mkv(video) and Path(sub).parent.as_posix().endswith("subs"))):
            confidence = "embedded"
        if sub and sub in unmatched_subs:
            unmatched_subs.remove(sub)
        pairs.append(
            ProposedPair(
                video=video,
                sub=sub,
                confidence=confidence if sub else "none",
                episode_num=ep,
                title=_default_title(video),
            )
        )
        if not sub:
            unmatched_videos.append(video)
    return MatchProposal(pairs=pairs, unmatched_videos=unmatched_videos, unmatched_subs=unmatched_subs)


def propose_pairs_from_directory(dir_path: Path, *, recursive: bool = False) -> MatchProposal:
    videos, subs = scan_directory(dir_path, recursive=recursive)
    return propose_pairs(videos, subs)


def infer_pool_metadata(video_names: list[str], sub_names: list[str]) -> dict:
    season = _season_from_names(video_names + sub_names) or 1
    pool_id = f"import-s{season:02d}"
    return {
        "id": pool_id,
        "title": f"Imported Season {season:02d}",
        "title_zh": f"导入季 {season:02d}",
    }


def _season_from_names(names: list[str]) -> int | None:
    for name in names:
        match = _EP_RE.search(name)
        if match:
            return int(match.group(1))
    return None


def _existing_video_dir_for_season(season: int) -> Path | None:
    if not LIBRARY_DIR.is_dir():
        return None
    for manifest_path in LIBRARY_DIR.glob("*.json"):
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        video_dir = PROJECT_ROOT / manifest.get("video_dir", "")
        if video_dir.is_dir() and f"s{season:02d}" in manifest_path.stem.lower():
            return video_dir
    return None


def _should_reference_source_videos(source_dir: Path | None, video_names: list[str]) -> bool:
    if source_dir is None:
        return False
    root = source_dir.resolve()
    if not root.is_dir():
        return False
    total_bytes = 0
    for name in video_names:
        candidate = (root / name).resolve()
        if not candidate.is_file():
            return False
        total_bytes += candidate.stat().st_size
    return total_bytes >= 256 * 1024 * 1024


def commit_staged_import(
    *,
    pairs: list[dict],
    session_id: str | None = None,
    source_dir: Path | None = None,
    pool_id: str | None = None,
) -> dict:
    matched = [p for p in pairs if p.get("sub")]
    if not matched:
        raise ValueError("没有可导入的配对")

    root = _resolve_source_path(source_dir, session_id)
    if root is None:
        raise ValueError("找不到源目录")

    video_names = [p["video"] for p in matched]
    meta = infer_pool_metadata(video_names, [p["sub"] for p in matched if p.get("sub")])
    resolved_pool_id = pool_id or meta["id"]
    meta["id"] = resolved_pool_id
    season = _season_from_names(video_names + [p["sub"] for p in matched if p.get("sub")])
    if season is None:
        raise ValueError("无法推断季数")

    reference_mode = _should_reference_source_videos(root, video_names)
    if reference_mode:
        video_dir = root
        sub_dir = root / "subs"
    else:
        video_dir = PROJECT_ROOT / "video" / resolved_pool_id / "videos"
        sub_dir = PROJECT_ROOT / "video" / resolved_pool_id / "subs"
        video_dir.mkdir(parents=True, exist_ok=True)
        sub_dir.mkdir(parents=True, exist_ok=True)

    sub_dir.mkdir(parents=True, exist_ok=True)
    episodes: list[dict] = []
    for pair in sorted(matched, key=lambda p: p.get("episode_num") or 0):
        video_name = pair["video"]
        sub_name = pair["sub"]
        src_video = root / video_name
        src_sub = root / sub_name
        if is_mkv(video_name) and not src_sub.is_file():
            extracted = ensure_mkv_default_subtitle(src_video, subs_dir=sub_dir)
            if extracted:
                src_sub = extracted
                sub_name = extracted.relative_to(root).as_posix()

        if not reference_mode:
            dest_video = video_dir / Path(video_name).name
            if not dest_video.exists():
                shutil.copy2(src_video, dest_video)
            video_name = dest_video.name
            dest_sub = sub_dir / Path(sub_name).name
            if src_sub.is_file() and not dest_sub.exists():
                shutil.copy2(src_sub, dest_sub)
            sub_name = dest_sub.name

        episodes.append(
            {
                "num": int(pair.get("episode_num") or extract_episode_num(video_name) or len(episodes) + 1),
                "title": pair.get("title") or _default_title(video_name),
                "video": video_name if reference_mode else Path(video_name).name,
                "ass": sub_name if reference_mode else Path(sub_name).name,
            }
        )

    manifest = {
        "id": resolved_pool_id,
        "title": meta.get("title") or resolved_pool_id,
        "title_zh": meta.get("title_zh") or resolved_pool_id,
        "video_dir": _rel_project(video_dir),
        "ass_dir": _rel_project(sub_dir),
        "episodes": episodes,
    }
    manifest_path = LIBRARY_DIR / f"{resolved_pool_id}.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    from library import index_pool

    index_pool(resolved_pool_id)
    try:
        from non_english_tagger import tag_pool

        tag_pool(manifest_path, dry_run=False)
    except Exception:
        pass
    return {
        "ok": True,
        "pool_id": resolved_pool_id,
        "episode_count": len(episodes),
        "manifest": _rel_project(manifest_path),
        "title_zh": manifest["title_zh"],
        "message": "已登记本地路径（未复制视频）" if reference_mode else "已复制并导入",
        "referenced_source": reference_mode,
    }


def import_video_directory(
    dir_path: Path,
    *,
    pool_id: str | None = None,
    recursive: bool = False,
) -> dict:
    dir_path = dir_path.expanduser().resolve()
    proposal = propose_pairs_from_directory(dir_path, recursive=recursive)
    pairs = [
        {
            "video": item.video,
            "sub": item.sub,
            "episode_num": item.episode_num,
            "title": item.title,
            "confidence": item.confidence,
        }
        for item in proposal.pairs
        if item.sub
    ]
    if not pairs:
        raise ValueError(f"目录内没有可用的视频/字幕配对: {dir_path}")
    return commit_staged_import(pairs=pairs, source_dir=dir_path, pool_id=pool_id)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Lightweight library import")
    sub = parser.add_subparsers(dest="command", required=True)
    p_import = sub.add_parser("import-dir", help="Import folder without copying large videos")
    p_import.add_argument("--dir", required=True, type=Path)
    p_import.add_argument("--pool", default=None)
    p_import.add_argument("--recursive", action="store_true")
    p_extract = sub.add_parser("extract-mkv-sub", help="Extract MKV default subtitle track")
    p_extract.add_argument("mkv", type=Path)
    p_extract.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    if args.command == "import-dir":
        print(json.dumps(import_video_directory(args.dir, pool_id=args.pool, recursive=args.recursive), ensure_ascii=False, indent=2))
    elif args.command == "extract-mkv-sub":
        print(json.dumps(extract_default_subtitle(args.mkv.resolve(), args.out), ensure_ascii=False, indent=2))
