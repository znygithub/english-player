#!/usr/bin/env python3
"""Lightweight MKV embedded subtitle helpers (stream copy only, no video decode)."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

_EMBEDDED_SUFFIX = ".embedded.ass"
_EP_RE = re.compile(r"(?:[._\-\s]|^)[Ss](?:eason[\s._-]*)?(\d{1,2})[Ee](?:p(?:isode)?[\s._-]*)?(\d{1,2})")


def is_mkv(path: str | Path) -> bool:
    return Path(path).suffix.lower() == ".mkv"


def is_embedded_subtitle(path: str | Path) -> bool:
    name = Path(path).name
    return name.endswith(_EMBEDDED_SUFFIX) or ".embedded." in name


def probe_default_subtitle_stream(mkv_path: Path) -> dict | None:
    """Return ffprobe stream dict for the default subtitle track, if any."""
    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "s",
                "-show_entries",
                "stream=index,codec_name:stream_disposition=default:stream_tags=language,title",
                "-of",
                "json",
                str(mkv_path),
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        payload = json.loads(result.stdout or "{}")
    except (FileNotFoundError, subprocess.CalledProcessError, json.JSONDecodeError, OSError):
        return None

    streams = payload.get("streams") or []
    for stream in streams:
        if (stream.get("disposition") or {}).get("default") == 1:
            return stream
    return streams[0] if streams else None


def _mkv_sidecar_subtitle(video_path: Path, subs_dir: Path | None = None) -> Path:
    parent = subs_dir if subs_dir is not None else video_path.parent / "subs"
    preferred = parent / f"{video_path.stem}.ass"
    if preferred.is_file():
        return preferred
    embedded = parent / f"{video_path.stem}{_EMBEDDED_SUFFIX}"
    if embedded.is_file():
        return embedded
    return preferred


def embedded_subtitle_path(mkv_path: Path, *, subs_dir: Path | None = None) -> Path:
    """Stable sidecar path for an MKV's default embedded subtitle."""
    return _mkv_sidecar_subtitle(mkv_path, subs_dir)


def extract_default_subtitle(
    mkv_path: Path,
    out_path: Path | None = None,
    *,
    force: bool = False,
) -> dict:
    """Extract the MKV default subtitle track with ``ffmpeg -map … -c copy``."""
    mkv_path = mkv_path.resolve()
    if not mkv_path.is_file():
        return {"ok": False, "message": f"视频不存在: {mkv_path}"}

    stream = probe_default_subtitle_stream(mkv_path)
    if not stream:
        return {"ok": False, "message": f"未找到内嵌字幕: {mkv_path.name}"}

    out = (out_path or embedded_subtitle_path(mkv_path)).resolve()
    if out.is_file() and not force:
        return {
            "ok": True,
            "skipped": True,
            "sub_path": str(out),
            "stream_index": stream["index"],
            "method": "mkv_default",
            "message": "内嵌字幕已存在，跳过抽取",
        }

    out.parent.mkdir(parents=True, exist_ok=True)
    stream_index = int(stream["index"])
    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-nostdin",
                "-loglevel",
                "error",
                "-i",
                str(mkv_path),
                "-map",
                f"0:{stream_index}",
                "-c",
                "copy",
                str(out),
            ],
            check=True,
            timeout=120,
        )
    except FileNotFoundError:
        return {"ok": False, "message": "未安装 ffmpeg"}
    except (subprocess.CalledProcessError, OSError) as exc:
        return {"ok": False, "message": f"抽取字幕失败: {exc}"}

    title = (stream.get("tags") or {}).get("title") or ""
    return {
        "ok": True,
        "sub_path": str(out),
        "stream_index": stream_index,
        "method": "mkv_default",
        "title": title,
        "message": f"已抽取内嵌字幕（stream {stream_index}）",
    }


def ensure_mkv_default_subtitle(mkv_path: Path, *, subs_dir: Path | None = None) -> Path | None:
    result = extract_default_subtitle(mkv_path, embedded_subtitle_path(mkv_path, subs_dir=subs_dir))
    if result.get("ok"):
        return Path(result["sub_path"])
    return None
