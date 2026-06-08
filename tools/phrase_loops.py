from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[1]
CURATED_LOOPS_PATH = ROOT_DIR / "library" / "phrase-loops" / "curated.json"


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
    level: str = "medium"
    level_label: str = "进阶表达"
    level_reason: str = ""


def _phrase_loop_from_data(data: dict) -> PhraseLoop:
    return PhraseLoop(
        slug=str(data["slug"]),
        episode_num=int(data["episode_num"]),
        scene_title=str(data["scene_title"]),
        phrase=str(data["phrase"]),
        zh=str(data["zh"]),
        loop_start=float(data["loop_start"]),
        loop_end=float(data["loop_end"]),
        focus_start=float(data["focus_start"]),
        focus_end=float(data["focus_end"]),
        context_lines=tuple(str(line) for line in data["context_lines"]),
        level=str(data.get("level", "medium")),
        level_label=str(data.get("level_label", "进阶表达")),
        level_reason=str(data.get("level_reason", "")),
    )


@lru_cache(maxsize=1)
def _curated_phrase_loops() -> dict[str, tuple[PhraseLoop, ...]]:
    data = json.loads(CURATED_LOOPS_PATH.read_text(encoding="utf-8"))
    return {
        pool_id: tuple(_phrase_loop_from_data(item) for item in items)
        for pool_id, items in data.items()
    }


def phrase_loops_for_pool(pool_id: str) -> tuple[PhraseLoop, ...]:
    return _curated_phrase_loops().get(pool_id, ())


def phrase_loop_by_slug(pool_id: str, slug: str) -> PhraseLoop | None:
    return next((item for item in phrase_loops_for_pool(pool_id) if item.slug == slug), None)
