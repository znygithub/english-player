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

from db import connect, init_db
from learning_progress import graduations_this_week, graduations_today
from rolling_feed import ensure_current_feed
from scheduler import FEED_SIZE

SLOT_LABELS = {"noon": "午间提醒", "evening": "晚间提醒"}
NOTIFY_OPEN_URL = "http://127.0.0.1:8765/?tab=progress"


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
            "-open", NOTIFY_OPEN_URL,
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


def build_clip_preview(feed) -> str:
    if not feed or not feed.clips:
        return build_message(feed)
    preview = feed.clips[0].preview_text
    if len(preview) > 80:
        preview = preview[:77] + "..."
    return preview


def build_notify_copy(pool_id: str, feed, slot: str) -> tuple[str, str]:
    label = SLOT_LABELS.get(slot, "推荐")
    init_db()
    with connect() as conn:
        today_items = graduations_today(conn, pool_id)
        week_items = graduations_this_week(conn, pool_id)

    if today_items:
        today_n = len(today_items)
        lead = today_items[0]["sentence_en"]
        if lead == "（暂无台词缓存）":
            lead = today_items[0].get("episode_title") or "新出师台词"
        title = f"English Player · 今天有 {today_n} 句台词出师了"
        message = f"❝ {lead} ❞ 等 {today_n} 句不再卡顿。点开看今日推荐巩固。"
        return title, message

    week_n = len(week_items)
    if week_n >= 3:
        title = f"本周已经出师 {week_n} 句 · 来巩固一下"
        message = build_clip_preview(feed)
        return title, message

    title = f"English Player · {label}"
    message = build_message(feed)
    return title, message


def notify(pool_id: str, slot: str) -> int:
    feed = ensure_current_feed(pool_id)
    title, message = build_notify_copy(pool_id, feed, slot)
    subtitle = f"打开看板：{NOTIFY_OPEN_URL}"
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
