#!/usr/bin/env python3
"""Export user-marked important sentences for AI analysis."""

from __future__ import annotations

import argparse
import shutil
import sys

from db import init_db
from marks_export import MARKS_JSON_NAME, export_marks_document
from paths import EXPORTS_DIR


def main() -> int:
    parser = argparse.ArgumentParser(description="Export M-marked sentences")
    parser.add_argument("--pool", default="bcs-s04")
    parser.add_argument(
        "-o",
        "--output",
        type=str,
        default="",
        help=f"Optional JSON copy path (default: exports/{MARKS_JSON_NAME})",
    )
    args = parser.parse_args()

    init_db()
    md_path, json_path = export_marks_document(args.pool)

    if args.output:
        shutil.copy2(json_path, args.output)
        print(f"Copied JSON -> {args.output}")

    print(f"Exported -> {md_path}")
    print(f"Exported -> {json_path}")
    print(f"(default dir: {EXPORTS_DIR})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
