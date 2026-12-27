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
    auto_show: bool = False


_DIALOGUE_RE = re.compile(
    r"^Dialogue:\s*[^,]*,(\d+:\d+:\d+\.\d+),(\d+:\d+:\d+\.\d+),[^,]*,[^,]*,[^,]*,[^,]*,[^,]*,[^,]*,(.*)$"
)
_SRT_TIME_RE = re.compile(
    r"^(\d{1,2}:\d{2}:\d{2}[,\.]\d{1,3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}[,\.]\d{1,3})"
)
_EN_RE = re.compile(r"\{\\fs14\}(.+?)(?:\\N|$|\{)")
_CJK_RE = re.compile(r"[\u3400-\u9fff]")
_LATIN_RE = re.compile(r"[A-Za-z]")


def parse_ass_time(value: str) -> float:
    hours, minutes, rest = value.replace(",", ".").split(":")
    seconds = float(rest)
    return int(hours) * 3600 + int(minutes) * 60 + seconds


def _strip_tags(text: str) -> str:
    cleaned = re.sub(r"\{[^}]*\}", "", text)
    cleaned = re.sub(r"<[^>]+>", "", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _split_bilingual_lines(text: str) -> tuple[str, str]:
    """Return (text_en, text_zh) from raw ASS/SRT text without leaking margin fields."""
    raw_lines = [
        _strip_tags(chunk)
        for chunk in re.split(r"\\N|\\n|\r?\n", text)
        if _strip_tags(chunk)
    ]
    if not raw_lines:
        return "", ""

    en_lines: list[str] = []
    zh_lines: list[str] = []
    for chunk in raw_lines:
        has_cjk = bool(_CJK_RE.search(chunk))
        has_latin = bool(_LATIN_RE.search(chunk))
        if has_latin and not has_cjk:
            en_lines.append(chunk)
        elif has_cjk and not has_latin:
            zh_lines.append(chunk)
        elif has_cjk and has_latin:
            # Mixed line: e.g. Chinese line containing an English proper noun/acronym
            zh_lines.append(chunk)

    if en_lines:
        return " ".join(en_lines).strip(), " ".join(zh_lines).strip()

    # Fallback: legacy {\fs14} marker or single-language text
    match = _EN_RE.search(text)
    if match:
        en = _strip_tags(match.group(1))
        zh = _strip_tags(text.split("\\N")[0]) if "\\N" in text else ""
        if zh == en:
            zh = ""
        return en, zh

    joined = " ".join(raw_lines).strip()
    if _CJK_RE.search(joined) and not _LATIN_RE.search(joined):
        return "", joined
    return joined, ""


def extract_english(text: str) -> str:
    en, _ = _split_bilingual_lines(text)
    return en


def extract_chinese(text: str) -> str:
    _, zh = _split_bilingual_lines(text)
    return zh


def read_text_auto(path: Path) -> str:
    raw = path.read_bytes()
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("gb18030", errors="replace")


def parse_srt(path: Path) -> list[Sentence]:
    sentences: list[Sentence] = []
    blocks = re.split(r"\r?\n\s*\r?\n", read_text_auto(path).strip())
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        time_idx = next((i for i, ln in enumerate(lines) if _SRT_TIME_RE.match(ln)), None)
        if time_idx is None:
            continue
        match = _SRT_TIME_RE.match(lines[time_idx])
        assert match is not None
        start = parse_ass_time(match.group(1))
        end = parse_ass_time(match.group(2))
        raw_text = "\n".join(lines[time_idx + 1 :])
        text_en, text_zh = _split_bilingual_lines(raw_text)
        if not text_en:
            continue
        sentences.append(
            Sentence(
                idx=len(sentences),
                start=start,
                end=end,
                text_en=text_en,
                text_zh=text_zh,
            )
        )
    return sentences


def parse_ass(path: Path) -> list[Sentence]:
    if path.suffix.lower() == ".srt":
        return parse_srt(path)
    sentences: list[Sentence] = []
    for line in read_text_auto(path).splitlines():
        match = _DIALOGUE_RE.match(line)
        if not match:
            continue
        start = parse_ass_time(match.group(1))
        end = parse_ass_time(match.group(2))
        raw_text = match.group(3)
        text_en, text_zh = _split_bilingual_lines(raw_text)
        if not text_en:
            continue
        sentences.append(
            Sentence(
                idx=len(sentences),
                start=start,
                end=end,
                text_en=text_en,
                text_zh=text_zh,
            )
        )
    return sentences


def segments_cache_path(ass_path: Path) -> Path:
    return ass_path.with_suffix(ass_path.suffix + ".segments.json")


def load_or_parse_sentences(ass_path: Path) -> list[Sentence]:
    cache = segments_cache_path(ass_path)
    if cache.exists() and cache.stat().st_mtime >= ass_path.stat().st_mtime:
        payload = json.loads(cache.read_text(encoding="utf-8"))
        return [
            Sentence(
                idx=item["idx"],
                start=item["start"],
                end=item["end"],
                text_en=item["text_en"],
                text_zh=item.get("text_zh", ""),
                auto_show=bool(item.get("auto_show", False)),
            )
            for item in payload["sentences"]
        ]

    sentences = parse_ass(ass_path)
    raw_dicts = [asdict(s) for s in sentences]
    try:
        from tools.non_english_tagger import tag_segments_list

        tag_segments_list(raw_dicts, mkv_path=None, include_chess=False, include_jargon_slang=True)
        for s, d in zip(sentences, raw_dicts):
            s.auto_show = bool(d.get("auto_show", False))
    except Exception:
        try:
            from non_english_tagger import tag_segments_list

            tag_segments_list(raw_dicts, mkv_path=None, include_chess=False, include_jargon_slang=True)
            for s, d in zip(sentences, raw_dicts):
                s.auto_show = bool(d.get("auto_show", False))
        except Exception:
            pass

    cache.write_text(
        json.dumps(
            {
                "ass_path": str(ass_path),
                "sentence_count": len(sentences),
                "sentences": raw_dicts,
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
