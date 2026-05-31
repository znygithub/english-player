from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import re
import sys

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from library import load_pool, resolve_episode
from subtitle_parser import read_text_auto


@dataclass(frozen=True)
class PhraseLoop:
    slug: str
    episode_num: int
    scene_title: str
    phrase: str
    zh: str
    loop_start: float
    loop_end: float
    focus_start: float
    focus_end: float
    context_lines: tuple[str, ...]


S05E01_DAILY_PHRASES: tuple[PhraseLoop, ...] = (
    PhraseLoop(
        slug="im-good",
        episode_num=1,
        scene_title="餐厅里礼貌拒绝",
        phrase="I'm good.",
        zh="不用了，我这样就行。",
        loop_start=162.51,
        loop_end=168.80,
        focus_start=166.55,
        focus_end=167.56,
        context_lines=(
            "I can get you something else.",
            "We're serving lunch now.",
            "I'm good.",
            "Really.",
        ),
    ),
    PhraseLoop(
        slug="can-i-at-least",
        episode_num=1,
        scene_title="服务员继续关心客人",
        phrase="Can I at least freshen that for you?",
        zh="至少让我帮你添点咖啡吧？",
        loop_start=166.55,
        loop_end=181.40,
        focus_start=170.87,
        focus_end=172.77,
        context_lines=(
            "I'm good.",
            "Really.",
            "Can I at least freshen that for you?",
            "Yeah. Um...",
            "Thanks.",
        ),
    ),
    PhraseLoop(
        slug="im-sorry-about-that",
        episode_num=1,
        scene_title="电话里解释刚才的事",
        phrase="I'm sorry about that.",
        zh="那件事我很抱歉。",
        loop_start=185.41,
        loop_end=193.40,
        focus_start=189.88,
        focus_end=191.06,
        context_lines=(
            "Hi, Molly. It's, uh, me -- Gene.",
            "This your cell number?",
            "I'm sorry about that.",
            "Yeah, I -- I'm fine.",
        ),
    ),
    PhraseLoop(
        slug="false-alarm",
        episode_num=1,
        scene_title="电话里报平安",
        phrase="It was a false alarm.",
        zh="虚惊一场。",
        loop_start=192.23,
        loop_end=200.30,
        focus_start=193.31,
        focus_end=195.14,
        context_lines=(
            "Yeah, I -- I'm fine.",
            "It was a false alarm.",
            "Turns out I was just dehydrated, so...",
            "Can you believe it?",
        ),
    ),
    PhraseLoop(
        slug="can-you-open",
        episode_num=1,
        scene_title="拜托同事帮忙开店",
        phrase="Can you and Frederica open?",
        zh="你和 Frederica 能开店吗？",
        loop_start=204.19,
        loop_end=216.80,
        focus_start=211.53,
        focus_end=213.92,
        context_lines=(
            "I won't be back till Thursday.",
            "Can you and Frederica open?",
            "Oh. Good.",
        ),
    ),
    PhraseLoop(
        slug="get-back-to-work",
        episode_num=1,
        scene_title="被搭话后想赶紧离开",
        phrase="I'm gonna -- I got to get back to work.",
        zh="我得回去工作了。",
        loop_start=460.60,
        loop_end=474.20,
        focus_start=468.51,
        focus_end=471.02,
        context_lines=(
            "You got me mixed up with someone.",
            "Uh, my name is Takavic.",
            "Gene Takavic.",
            "Sorry.",
            "I'm gonna -- I got to get back to work.",
            "Come on, man. That's not cool.",
        ),
    ),
    PhraseLoop(
        slug="anytime-you-need-me",
        episode_num=1,
        scene_title="留联系方式",
        phrase="Anytime you need me,",
        zh="你需要我的话，随时。",
        loop_start=575.90,
        loop_end=583.00,
        focus_start=576.23,
        focus_end=577.55,
        context_lines=(
            "Anytime you need me,",
            "you just call up Omaha United Cabs.",
            "You ask for me.",
        ),
    ),
    PhraseLoop(
        slug="how-expensive",
        episode_num=1,
        scene_title="电话里确认价格",
        phrase="How expensive?",
        zh="贵多少？",
        loop_start=676.00,
        loop_end=698.50,
        focus_start=686.00,
        focus_end=687.40,
        context_lines=(
            "It's gonna be more expensive than the original.",
            "How expensive?",
            "Double the price.",
            "Will that be a problem?",
            "No. No. It's fine.",
        ),
    ),
    PhraseLoop(
        slug="listen",
        episode_num=1,
        scene_title="想让对方先听你说",
        phrase="Listen.",
        zh="听我说。",
        loop_start=844.00,
        loop_end=852.30,
        focus_start=845.00,
        focus_end=847.20,
        context_lines=(
            "Jimmy, what...",
            "Listen.",
            "I know this seems fast.",
            "It is fast, but I can see it.",
        ),
    ),
    PhraseLoop(
        slug="we-can-talk",
        episode_num=1,
        scene_title="先做完，之后再聊",
        phrase="Then we can talk about it, okay?",
        zh="然后我们再好好聊，好吗？",
        loop_start=894.00,
        loop_end=910.80,
        focus_start=897.00,
        focus_end=899.20,
        context_lines=(
            "So, let me just...",
            "I'll get this done,",
            "and then we can talk about it, okay?",
            "Unless there's some angle that I'm not seeing here?",
        ),
    ),
)

_ASS_TAG_RE = re.compile(r"\{[^}]*\}")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_EN_RE = re.compile(r"[A-Za-z]")
_BAD_DOMAIN_RE = re.compile(
    r"\b("
    r"lawyer|attorney|court|trial|case|judge|client|police|cop|cops|"
    r"arrest|jail|prison|felon|felony|crime|criminal|prosecut|evidence|"
    r"bail|warrant|sentence|murder|kill|dead|gun|weapon|meth|drug|cartel|"
    r"blood|cash|launder|wire|hospital|oxygen|social security|driver'?s license|"
    r"chambers|recess|papers|security consultant|consultant|manager|dumpster|"
    r"parking|classified|bar association|board|pothole|rabbit out of the hat|"
    r"loss|buck|wares|your honor|smarts|official|end game|proud|language|"
    r"sleep with|head is in this|same guy|pulled that off|nice letter|paperwork|"
    r"jimmy|kim|chuck|howard|mike|gus|gustavo|fring|nacho|hector|lalo|werner|"
    r"juan|bolsa|gale|ramirez|eglin|ellen|shirley|rich|kevin|marty|michael|"
    r"babineaux|viola|eladio|duncan|bill|kaylee"
    r")\b",
    re.IGNORECASE,
)

_DAILY_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\bWould you mind\b", "请求许可"),
    (r"\bCould I just have\b|\bCan I have\b|\bCan I get\b|\bCan I sit\b|\bCan I see\b", "请求许可"),
    (r"\bCould you\b|\bCan you\b", "请对方帮忙"),
    (r"\bWhat can I do for you\b|\bHow can I help\b", "询问需求"),
    (r"\b(No|Nope)\.?\s*(I'm good|thanks|thank you)\b", "礼貌拒绝"),
    (r"\bI'm sorry to bother\b|\bSorry to interrupt\b|\bSorry to keep you waiting\b|\bI'm sorry for\b", "表达歉意"),
    (r"\bDon't worry\b|\bNo problem\b", "安抚对方"),
    (r"\bI wanted to say\b|\bI just wanted to say\b", "表达想法"),
    (r"\bI'll call you\b|\bcall me\b|\bcall you\b|\bSee you\b|\bI'll see you\b", "电话沟通"),
    (r"\bwe can talk\b|\btalk about it\b|\btalk to you\b", "之后再聊"),
    (r"\bWhat do you think\b", "征求意见"),
    (r"\bAre you okay\b|\bYou okay\b", "关心状态"),
    (r"\bSounds good\b|\bThat sounds good\b", "表示同意"),
    (r"\bI'm (good|fine|ready|done|sure)\b", "状态回应"),
    (r"\bIt's (okay|fine|good|no problem)\b", "表示没事"),
    (r"\bThank you for\b|\bThanks for\b|\bThank you very much\b|\bThanks again\b", "表达感谢"),
    (r"\bI'm sorry\b|\bI am so sorry\b", "表达歉意"),
    (r"\bI need you to\b|\bI need to (go|know|talk)\b", "说明需求"),
    (r"\bI wanted to say\b|\bI just wanted to say\b", "表达想法"),
    (r"\bListen,\b", "让对方先听"),
    (r"\bLet's just\b|\bLet's go\b|\bLet's get\b", "提出一起做"),
    (r"\bI gotta\b|\bI have to\b|\bI need to\b", "必须去做"),
)

_CATEGORY_PRIORITY = {
    "礼貌拒绝": 30,
    "电话沟通": 28,
    "请对方帮忙": 26,
    "请求许可": 24,
    "让对方先听": 22,
    "之后再聊": 20,
    "说明需求": 18,
    "征求意见": 16,
    "表达歉意": 14,
    "表达感谢": 12,
    "表示没事": 10,
    "状态回应": 8,
}


@dataclass(frozen=True)
class _SubtitleLine:
    idx: int
    start: float
    end: float
    zh: str
    en: str


def _clean_ass_text(value: str) -> str:
    value = _ASS_TAG_RE.sub("", value)
    value = value.replace("\\N", " ")
    return re.sub(r"\s+", " ", value).strip()


def _ass_time_to_seconds(value: str) -> float:
    hours, minutes, rest = value.split(":")
    return int(hours) * 3600 + int(minutes) * 60 + float(rest)


def _extract_ass_lines(path) -> list[_SubtitleLine]:
    lines: list[_SubtitleLine] = []
    for raw_line in read_text_auto(path).splitlines():
        if not raw_line.startswith("Dialogue:"):
            continue
        parts = raw_line.split(",", 9)
        if len(parts) < 10:
            continue
        start = _ass_time_to_seconds(parts[1])
        end = _ass_time_to_seconds(parts[2])
        chunks = [_clean_ass_text(chunk) for chunk in parts[9].split("\\N")]
        chunks = [chunk for chunk in chunks if chunk]
        if not chunks:
            continue
        zh = ""
        en = ""
        if len(chunks) >= 2:
            zh = chunks[0]
            en = chunks[-1]
        elif _EN_RE.search(chunks[0]):
            en = chunks[0]
        elif _CJK_RE.search(chunks[0]):
            zh = chunks[0]
        if en:
            lines.append(_SubtitleLine(len(lines), start, end, zh, en))
    return lines


def _classify_daily_phrase(text: str) -> str | None:
    if len(text) < 5 or len(text) > 90:
        return None
    if text.strip() and text.strip()[0].islower():
        return None
    if text.startswith("-") or " - " in text or "--" in text or "‭" in text:
        return None
    if re.search(r"\b[A-Za-z]-[A-Za-z]", text):
        return None
    normalized = re.sub(r"[^a-z']+", " ", text.lower()).strip()
    low_value = {
        "thanks",
        "thank you",
        "sorry",
        "i m sorry",
        "listen",
        "i don t know",
        "no problem",
        "sounds good",
        "see you",
    }
    if normalized in low_value:
        return None
    word_count = len(re.findall(r"[A-Za-z']+", text))
    if word_count < 3:
        return None
    if text.startswith("*") or _BAD_DOMAIN_RE.search(text):
        return None
    if normalized.startswith("i don't know"):
        return None
    if normalized.startswith("i need") and not re.search(r"\bi need you to\b|\bi need to (go|know|talk)\b", normalized):
        return None
    if normalized in {"no thank you", "no i m good", "yeah see you then bye", "see you then"}:
        return None
    for pattern, label in _DAILY_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            return label
    return None


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:48] or "phrase"


def _context_for_line(lines: list[_SubtitleLine], index: int) -> tuple[list[_SubtitleLine], float, float]:
    selected = [lines[index]]
    cursor = index - 1
    while cursor >= 0 and len(selected) < 3:
        if selected[0].start - lines[cursor].end > 10:
            break
        if lines[cursor].en and not _BAD_DOMAIN_RE.search(lines[cursor].en):
            selected.insert(0, lines[cursor])
        cursor -= 1
    cursor = index + 1
    while cursor < len(lines) and len(selected) < 5:
        if lines[cursor].start - selected[-1].end > 10:
            break
        if lines[cursor].en and not _BAD_DOMAIN_RE.search(lines[cursor].en):
            selected.append(lines[cursor])
        cursor += 1
    loop_start = max(0.0, selected[0].start - 0.2)
    loop_end = selected[-1].end + 0.4
    return selected, loop_start, loop_end


def _score_candidate(line: _SubtitleLine, label: str) -> tuple[int, int, float]:
    words = len(re.findall(r"[A-Za-z']+", line.en))
    word_score = 30 - abs(words - 8) * 2
    punctuation_score = 4 if ("?" in line.en or "," in line.en) else 0
    zh_score = 3 if line.zh else 0
    return (_CATEGORY_PRIORITY.get(label, 0), word_score + punctuation_score + zh_score, -line.start)


@lru_cache(maxsize=1)
def _build_s04_daily_phrases() -> tuple[PhraseLoop, ...]:
    pool = load_pool("bcs-s04")
    phrases: list[PhraseLoop] = []
    for episode in pool["episodes"]:
        ref = resolve_episode(pool, episode["num"])
        lines = _extract_ass_lines(ref.ass_path)
        candidates: list[tuple[tuple[int, int, float], str, _SubtitleLine]] = []
        seen_text: set[str] = set()
        for line in lines:
            label = _classify_daily_phrase(line.en)
            if not label:
                continue
            dedupe_key = re.sub(r"[^a-z0-9']+", " ", line.en.lower()).strip()
            if dedupe_key in seen_text:
                continue
            seen_text.add(dedupe_key)
            candidates.append((_score_candidate(line, label), label, line))
        candidates.sort(reverse=True)

        used_nearby: list[float] = []
        episode_count = 0
        for _, label, line in candidates:
            if episode_count >= 10:
                break
            if any(abs(line.start - used) < 25 for used in used_nearby):
                continue
            context, loop_start, loop_end = _context_for_line(lines, line.idx)
            phrases.append(
                PhraseLoop(
                    slug=f"s04e{episode['num']:02d}-{_slugify(line.en)}",
                    episode_num=int(episode["num"]),
                    scene_title=f"{episode['title']} · {label}",
                    phrase=line.en,
                    zh=line.zh,
                    loop_start=loop_start,
                    loop_end=loop_end,
                    focus_start=line.start,
                    focus_end=line.end,
                    context_lines=tuple(item.en for item in context),
                )
            )
            used_nearby.append(line.start)
            episode_count += 1
    return tuple(phrases)


def phrase_loops_for_pool(pool_id: str) -> tuple[PhraseLoop, ...]:
    if pool_id == "bcs-s04":
        return _build_s04_daily_phrases()
    if pool_id == "bcs-s05":
        return S05E01_DAILY_PHRASES
    return ()


def phrase_loop_by_slug(pool_id: str, slug: str) -> PhraseLoop | None:
    return next((item for item in phrase_loops_for_pool(pool_id) if item.slug == slug), None)
