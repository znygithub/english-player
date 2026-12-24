"""Generate browser-friendly, subtitle-free training clips from local videos."""

from __future__ import annotations

import hashlib
import subprocess
import threading
from pathlib import Path

from paths import TRAINING_CLIPS_DIR


_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def training_clip_path(
    video_path: Path,
    *,
    pool_id: str,
    episode: int,
    start: float,
    end: float,
) -> Path:
    fingerprint = hashlib.sha1(
        f"{video_path}:{start:.2f}:{end:.2f}".encode("utf-8")
    ).hexdigest()[:12]
    return TRAINING_CLIPS_DIR / f"{pool_id}-e{episode:02d}-{fingerprint}.mp4"


def _ffmpeg_command(video_path: Path, output_path: Path, start: float, end: float) -> list[str]:
    duration = max(0.5, end - start)
    return [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-ss",
        f"{start:.3f}",
        "-i",
        str(video_path),
        "-t",
        f"{duration:.3f}",
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        "-sn",
        "-dn",
        "-vf",
        "scale=-2:540",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "25",
        "-pix_fmt",
        "yuv420p",
        "-ac",
        "2",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-movflags",
        "+faststart",
        str(output_path),
    ]


def ensure_training_clip(
    video_path: Path,
    *,
    pool_id: str,
    episode: int,
    start: float,
    end: float,
) -> Path:
    """Return a cached H.264/AAC MP4 clip with subtitle streams excluded."""
    output = training_clip_path(
        video_path,
        pool_id=pool_id,
        episode=episode,
        start=start,
        end=end,
    )
    if output.exists() and output.stat().st_size > 0:
        return output

    TRAINING_CLIPS_DIR.mkdir(parents=True, exist_ok=True)
    with _locks_guard:
        lock = _locks.setdefault(str(output), threading.Lock())
    with lock:
        if output.exists() and output.stat().st_size > 0:
            return output
        temp = output.with_suffix(".building.mp4")
        try:
            subprocess.run(
                _ffmpeg_command(video_path, temp, start, end),
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=90,
            )
            temp.replace(output)
        finally:
            if temp.exists():
                temp.unlink()
    return output
