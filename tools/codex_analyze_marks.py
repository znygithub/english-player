#!/usr/bin/env python3
"""Analyze exported marked sentences with the local Codex CLI."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from marks_export import MARKS_JSON_NAME
from paths import EXPORTS_DIR, PROJECT_ROOT

DEFAULT_CODEX_CLI = Path("/Applications/Codex.app/Contents/Resources/codex")
DEFAULT_OUTPUT = EXPORTS_DIR / "codex_analysis.json"


def strip_ass_prefix(text: str) -> str:
    return re.sub(r"^\d{4},\d{4},\d{4},,+", "", text or "").strip()


def resolve_codex_cli(value: str) -> str:
    if value:
        return value

    env_path = os.environ.get("CODEX_CLI_PATH", "")
    if env_path:
        return env_path

    path_codex = shutil.which("codex")
    if path_codex:
        return path_codex

    return str(DEFAULT_CODEX_CLI)


def load_marks(path: Path, limit: int) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8") as f:
        payload = json.load(f)

    marks = payload.get("marks", [])
    if not isinstance(marks, list):
        raise ValueError(f"{path} does not contain a marks list")

    selected = marks if limit <= 0 else marks[:limit]
    items: list[dict[str, Any]] = []
    for mark in selected:
        context = []
        for line in mark.get("context", []):
            context.append(
                {
                    "role": line.get("role", ""),
                    "time": line.get("time_label", ""),
                    "text": strip_ass_prefix(line.get("sentence_en", "")),
                    "zh": strip_ass_prefix(line.get("sentence_zh", "")),
                }
            )
        items.append(
            {
                "episode": mark.get("episode_id", ""),
                "time": mark.get("time_pos", 0),
                "line": strip_ass_prefix(mark.get("sentence_en", "")),
                "zh": strip_ass_prefix(mark.get("sentence_zh", "")),
                "context": context,
            }
        )
    return items


def build_prompt(items: list[dict[str, Any]]) -> str:
    payload = json.dumps(items, ensure_ascii=False, indent=2)
    return (
        "你是 English Player 的英语学习分析器。请只基于输入的标记台词和上下文，"
        "为中文母语者整理可复听的英语学习笔记。不要编造剧情外信息。\n\n"
        "返回 JSON，字段必须符合 schema。每条 item 需要保留原 line，给出自然中文含义、"
        "2-4 个关键表达、1 条听力提示、1 条复听建议。\n\n"
        f"输入台词 JSON:\n{payload}"
    )


def schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "line": {"type": "string"},
                        "meaning_zh": {"type": "string"},
                        "key_phrases": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "listening_tip": {"type": "string"},
                        "review_suggestion": {"type": "string"},
                    },
                    "required": [
                        "line",
                        "meaning_zh",
                        "key_phrases",
                        "listening_tip",
                        "review_suggestion",
                    ],
                },
            }
        },
        "required": ["items"],
    }


def run_codex(codex_cli: str, prompt: str, timeout: int) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="english-player-codex-") as tmp:
        tmp_dir = Path(tmp)
        schema_path = tmp_dir / "schema.json"
        result_path = tmp_dir / "last-message.json"
        schema_path.write_text(json.dumps(schema()), encoding="utf-8")

        cmd = [
            codex_cli,
            "exec",
            "--cd",
            str(PROJECT_ROOT),
            "--sandbox",
            "read-only",
            "--json",
            "--output-schema",
            str(schema_path),
            "--output-last-message",
            str(result_path),
            "-",
        ]
        proc = subprocess.run(
            cmd,
            input=prompt,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"codex exec failed with exit code {proc.returncode}\n{proc.stderr or proc.stdout}"
            )
        if not result_path.exists():
            raise RuntimeError("codex exec completed but did not write a final message")

        return json.loads(result_path.read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Analyze exported marks with local Codex")
    parser.add_argument(
        "--input",
        type=Path,
        default=EXPORTS_DIR / MARKS_JSON_NAME,
        help=f"Exported marks JSON path (default: exports/{MARKS_JSON_NAME})",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"Analysis output path (default: {DEFAULT_OUTPUT})",
    )
    parser.add_argument("--limit", type=int, default=5, help="Number of marks to analyze; 0 means all")
    parser.add_argument("--codex-cli", default="", help="Codex CLI path; defaults to PATH or Codex.app")
    parser.add_argument("--timeout", type=int, default=300, help="codex exec timeout in seconds")
    args = parser.parse_args()

    codex_cli = resolve_codex_cli(args.codex_cli)
    if not Path(codex_cli).exists() and shutil.which(codex_cli) is None:
        print(f"Codex CLI not found: {codex_cli}", file=sys.stderr)
        return 2

    items = load_marks(args.input, args.limit)
    if not items:
        print(f"No marks found in {args.input}", file=sys.stderr)
        return 1

    analysis = run_codex(codex_cli, build_prompt(items), args.timeout)
    output = {
        "source": str(args.input),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "codex_cli": codex_cli,
        "count": len(analysis.get("items", [])),
        "analysis": analysis,
    }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Analyzed {output['count']} marks -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
