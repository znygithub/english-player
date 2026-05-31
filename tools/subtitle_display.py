from __future__ import annotations

import json
import re
from pathlib import Path

from paths import DATA_DIR, ensure_data_dirs
from subtitle_parser import read_text_auto

SUBTITLE_MODE_ENGLISH = "english"
SUBTITLE_MODE_NONE = "none"
SUBTITLE_MODES = {SUBTITLE_MODE_ENGLISH, SUBTITLE_MODE_NONE}
DEFAULT_SUBTITLE_MODE = SUBTITLE_MODE_ENGLISH
SETTINGS_PATH = DATA_DIR / "playback-settings.json"

_DIALOGUE_RE = re.compile(
    r"^Dialogue:\s*([^,]*),([^,]*),([^,]*),([^,]*),([^,]*),([^,]*),([^,]*),([^,]*),([^,]*),(.*)$"
)


def normalize_subtitle_mode(value: str | None) -> str:
    return value if value in SUBTITLE_MODES else DEFAULT_SUBTITLE_MODE


def load_subtitle_mode() -> str:
    try:
        payload = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return DEFAULT_SUBTITLE_MODE
    return normalize_subtitle_mode(payload.get("subtitle_mode"))


def save_subtitle_mode(mode: str) -> str:
    mode = normalize_subtitle_mode(mode)
    ensure_data_dirs()
    SETTINGS_PATH.write_text(
        json.dumps({"subtitle_mode": mode}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return mode


def clean_ass_text(value: str) -> str:
    value = re.sub(r"\{[^}]*\}", "", value)
    value = value.replace("\\N", " ")
    value = value.replace("{", "(").replace("}", ")")
    return re.sub(r"\s+", " ", value).strip()


def extract_english_from_ass_text(raw_text: str) -> str:
    chunks = [clean_ass_text(chunk) for chunk in raw_text.split("\\N")]
    chunks = [chunk for chunk in chunks if chunk]
    latin_chunks = [chunk for chunk in chunks if re.search(r"[A-Za-z]", chunk)]
    if latin_chunks:
        return latin_chunks[-1]
    return ""


def english_subtitle_path(ass_path: Path) -> Path:
    return ass_path.with_suffix(ass_path.suffix + ".en.ass")


def ensure_english_subtitle(ass_path: Path) -> Path:
    ass_path = ass_path.resolve()
    out = english_subtitle_path(ass_path)
    if out.exists() and out.stat().st_mtime >= ass_path.stat().st_mtime:
        return out

    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        "PlayResX: 1280",
        "PlayResY: 720",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        "Style: Default,Arial,44,&H00F4F1EA,&H000000FF,&H00000000,&H96000000,0,0,0,0,100,100,0,0,1,3,0,2,60,60,54,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    for raw_line in read_text_auto(ass_path).splitlines():
        match = _DIALOGUE_RE.match(raw_line)
        if not match:
            continue
        english = extract_english_from_ass_text(match.group(10))
        if not english:
            continue
        layer, start, end = match.group(1), match.group(2), match.group(3)
        lines.append(
            f"Dialogue: {layer},{start},{end},Default,,0000,0000,0000,,{english}"
        )

    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def display_subtitle_path(ass_path: Path, mode: str | None = None) -> Path | None:
    mode = normalize_subtitle_mode(mode)
    if mode == SUBTITLE_MODE_NONE:
        return None
    return ensure_english_subtitle(ass_path)
