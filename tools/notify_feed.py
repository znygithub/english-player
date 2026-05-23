#!/usr/bin/env python3
"""Send a macOS reminder notification for the rolling feed.

The notification is just a nudge — it does not regenerate the feed (the
launchd tick + the user's own play activity drive regeneration). If no feed
exists yet for today, one is generated lazily so the notification can show
clip count.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys

from rolling_feed import ensure_current_feed
from scheduler import FEED_SIZE

SLOT_LABELS = {"noon": "午间提醒", "evening": "晚间提醒"}


def escape_applescript(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def send_notification(title: str, message: str, *, subtitle: str = "") -> None:
    """Prefer terminal-notifier (stable on macOS 15+); fall back to osascript."""
    tn = shutil.which("terminal-notifier")
    if tn:
        cmd = [
            tn,
            "-title", title,
            "-message", message,
            "-sound", "Glass",
            "-open", "http://127.0.0.1:8765/?tab=feed",
        ]
        if subtitle:
            cmd.extend(["-subtitle", subtitle])
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode == 0:
            return
        # else fall through to osascript

    parts = [
        f'display notification "{escape_applescript(message)}"',
        f'with title "{escape_applescript(title)}"',
        'sound name "Glass"',
    ]
    if subtitle:
        parts.insert(2, f'subtitle "{escape_applescript(subtitle)}"')
    script = " ".join(parts)
    result = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    if result.returncode != 0:
        err = (result.stderr or result.stdout or "osascript failed").strip()
        raise RuntimeError(err)


def build_message(feed) -> str:
    count = len(feed.clips)
    if count == 0:
        return "暂无推荐片段，先看几集产生回看记录吧"
    total_min = sum(c.duration_sec for c in feed.clips) / 60
    preview = feed.clips[0].preview_text
    if len(preview) > 80:
        preview = preview[:77] + "..."
    return f"{count} 段 · 约 {total_min:.0f} 分钟\n{preview}"


def notify(pool_id: str, slot: str) -> int:
    label = SLOT_LABELS.get(slot, "推荐")
    feed = ensure_current_feed(pool_id)
    title = f"English Player · {label}"
    message = build_message(feed)
    subtitle = "打开看板：http://127.0.0.1:8765/?tab=feed"
    try:
        send_notification(title, message, subtitle=subtitle)
    except RuntimeError as exc:
        print(f"Notification failed: {exc}", file=sys.stderr)
        print(
            "  请在 系统设置 → 通知 → 脚本编辑器 中允许通知与横幅。",
            file=sys.stderr,
        )
        return 1
    print(f"Notified: {title} — {len(feed.clips)}/{FEED_SIZE} clips")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Push feed reminder notification")
    parser.add_argument("--pool", default="bcs-s04")
    parser.add_argument("--slot", default="noon", choices=sorted(SLOT_LABELS))
    args = parser.parse_args()
    return notify(args.pool, args.slot)


if __name__ == "__main__":
    raise SystemExit(main())
