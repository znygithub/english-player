from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class Sentence:
    idx: int
    start: float
    end: float
    text_en: str
    text_zh: str = ""


_TIME_RE = re.compile(
    r"^Dialogue:\s*\d+,(\d+:\d+:\d+\.\d+),(\d+:\d+:\d+\.\d+),.*?,,(.*)$"
)
_EN_RE = re.compile(r"\{\\fs14\}(.+?)(?:\\N|$|\{)")


def parse_ass_time(value: str) -> float:
    hours, minutes, rest = value.split(":")
    seconds = float(rest)
    return int(hours) * 3600 + int(minutes) * 60 + seconds


def extract_english(text: str) -> str:
    match = _EN_RE.search(text)
    if match:
        return match.group(1).strip()
    cleaned = re.sub(r"\{[^}]*\}", "", text)
    cleaned = cleaned.replace("\\N", " ").strip()
    return cleaned


def extract_chinese(text: str) -> str:
    head = text.split("\\N")[0]
    return re.sub(r"\{[^}]*\}", "", head).strip()


def read_text_auto(path: Path) -> str:
    raw = path.read_bytes()
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig")
    return raw.decode("utf-8", errors="replace")


def parse_ass(path: Path) -> list[Sentence]:
    sentences: list[Sentence] = []
    for line in read_text_auto(path).splitlines():
        match = _TIME_RE.match(line)
        if not match:
            continue
        start = parse_ass_time(match.group(1))
        end = parse_ass_time(match.group(2))
        raw_text = match.group(3)
        text_en = extract_english(raw_text)
        if not text_en:
            continue
        sentences.append(
            Sentence(
                idx=len(sentences),
                start=start,
                end=end,
                text_en=text_en,
                text_zh=extract_chinese(raw_text),
            )
        )
    return sentences


def segments_cache_path(ass_path: Path) -> Path:
    return ass_path.with_suffix(ass_path.suffix + ".segments.json")


def load_or_parse_sentences(ass_path: Path) -> list[Sentence]:
    cache = segments_cache_path(ass_path)
    if cache.exists():
        payload = json.loads(cache.read_text(encoding="utf-8"))
        return [Sentence(**item) for item in payload["sentences"]]

    sentences = parse_ass(ass_path)
    cache.write_text(
        json.dumps(
            {
                "ass_path": str(ass_path),
                "sentence_count": len(sentences),
                "sentences": [asdict(s) for s in sentences],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return sentences


def sentence_at_time(sentences: list[Sentence], time_pos: float) -> int | None:
    for sentence in sentences:
        if sentence.start <= time_pos <= sentence.end + 0.05:
            return sentence.idx
    best_idx: int | None = None
    best_gap = float("inf")
    for sentence in sentences:
        if sentence.start <= time_pos:
            gap = time_pos - sentence.end
            if gap < best_gap:
                best_gap = gap
                best_idx = sentence.idx
    return best_idx
