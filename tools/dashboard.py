#!/usr/bin/env python3
"""Local HTML dashboard for episode progress."""

from __future__ import annotations

import argparse
import html
import json
import subprocess
import sys
import threading
import time
import webbrowser
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from db import connect, episode_stats, init_db, set_daily_goal, summary_stats
from feed import Clip, Feed, feed_unplayed_items
from library import format_time, list_pools, load_pool, status_label
from paths import LOGS_DIR, PROJECT_ROOT
from play import FEED_MPV_IPC, wait_feed_mpv_ipc
from play_feed import PLAY_FEED_LOG, feed_playback_running, focus_mpv_window
from daily_feed import append_extra, build_today_feed
from daily_feed import ensure_today_feed as ensure_current_feed
from daily_feed import load_current_feed, regenerate_today_feed as regenerate_current_feed
from marks_export import (
    episode_part_count,
    load_marks_dashboard,
    sentences_for_part,
)
from learning_progress import load_simple_stats
from phrase_loops import phrase_loop_by_slug, phrase_loops_for_pool
from subtitle_display import load_subtitle_mode, normalize_subtitle_mode, save_subtitle_mode
from today_progress import compute_pool_stats, compute_today_progress

FEED_SIZE = 30

QUEUE_LABELS = {
    "urgent": "快忘了",
    "due": "待复习",
    "near_due": "巩固中",
}

FREQUENCY_CASES = (
    {
        "pattern": "need to / have to / got to",
        "level": "easy",
        "level_label": "基础高频骨架",
        "s04_count": 95,
        "s04_eps": "E01-E10",
        "s05_count": 136,
        "s05_eps": "E01-E10",
        "why": "表达必须、需要和即时压力，两季每一集都会反复出现。",
        "examples": (
            {
                "source": "S04E01",
                "prev": "If you would please let him know.",
                "target": "I really need to talk to him.",
                "next": "It's Chuck.",
                "zh": "我有事一定要和他说。",
            },
            {
                "source": "S05E01",
                "prev": "Sorry.",
                "target": "I'm -- I'm gonna -- I got to get back to work.",
                "next": "Come on, man.",
                "zh": "我得回去工作了。",
            },
        ),
    },
    {
        "pattern": "I don't think / know / want...",
        "level": "easy",
        "level_label": "基础高频骨架",
        "s04_count": 33,
        "s04_eps": "E01-E09",
        "s05_count": 47,
        "s05_eps": "E01-E10",
        "why": "温和否定、拒绝、不确定都靠它，真实口语里比直接说 no 更常见。",
        "examples": (
            {
                "source": "S04E02",
                "prev": "It'll help you heal quicker.",
                "target": "I don't think it works like that.",
                "next": "Eh, it might. You don't know.",
                "zh": "我觉得不是这样的。",
            },
            {
                "source": "S05E09",
                "prev": "You want to keep Varga for the long run,",
                "target": "I don't think fear is a great motivator.",
                "next": "A dog who bites every owner he's had...",
                "zh": "恐惧可不是最佳的激励。",
            },
        ),
    },
    {
        "pattern": "let me...",
        "level": "easy",
        "level_label": "基础高频骨架",
        "s04_count": 15,
        "s04_eps": "E01/E02/E03/E05/E06/E07/E08/E09/E10",
        "s05_count": 21,
        "s05_eps": "E01/E02/E04/E05/E06/E07/E09/E10",
        "why": "用来插入动作、接管话轮或礼貌推进事情，短但迁移性很强。",
        "examples": (
            {
                "source": "S04E02",
                "prev": "his share of the estate.",
                "target": "Let me guess. $4,000?",
                "next": "$5,000.",
                "zh": "我猜猜，四千块？",
            },
            {
                "source": "S05E01",
                "prev": "This is right.",
                "target": "So, let me just... I'll get this done,",
                "next": "and then we can talk about it, okay?",
                "zh": "让我先把这件事解决了。",
            },
        ),
    },
    {
        "pattern": "talk about / talk to",
        "level": "easy",
        "level_label": "基础高频骨架",
        "s04_count": 55,
        "s04_eps": "E01-E05/E07-E10",
        "s05_count": 50,
        "s05_eps": "E01-E10",
        "why": "启动对话、转入议题、约定稍后再谈，覆盖两季几乎所有集。",
        "examples": (
            {
                "source": "S04E01",
                "prev": "If you would please let him know.",
                "target": "I really need to talk to him.",
                "next": "It's Chuck.",
                "zh": "我有事一定要和他说。",
            },
            {
                "source": "S05E01",
                "prev": "I'm already calling myself Saul Goodman.",
                "target": "We've talked about this.",
                "next": "The skells who've been buying my phones...",
                "zh": "这事我们谈过了。",
            },
        ),
    },
    {
        "pattern": "want me to / what you want me to",
        "level": "medium",
        "level_label": "进阶协商表达",
        "s04_count": 13,
        "s04_eps": "E01/E02/E03/E05/E06/E07/E08/E09",
        "s05_count": 12,
        "s05_eps": "E01/E02/E04/E05/E07/E08/E09",
        "why": "协商任务边界时很有用，表达“你到底要我怎么做”。",
        "examples": (
            {
                "source": "S04E01",
                "prev": "It's just the chain.",
                "target": "You want me to do it,",
                "next": "or you want to try it yourself?",
                "zh": "你想让我来，还是你自己试试？",
            },
            {
                "source": "S05E02",
                "prev": "I get it.",
                "target": "Just tell me what you want me to do.",
                "next": "Lalo Salamanca.",
                "zh": "就告诉我你想让我怎么做吧。",
            },
        ),
    },
    {
        "pattern": "I just want(ed) to...",
        "level": "medium",
        "level_label": "进阶协商表达",
        "s04_count": 7,
        "s04_eps": "E02/E03/E06/E08/E09",
        "s05_count": 7,
        "s05_eps": "E01/E04/E06/E07/E09/E10",
        "why": "降低语气，适合澄清、解释目的、提出敏感问题。",
        "examples": (
            {
                "source": "S04E03",
                "prev": "Nice to meet you.",
                "target": "Listen, Kim, I just wanted to say",
                "next": "how sorry I am about Charles McGill.",
                "zh": "我只是想说我对 Chuck 的事很抱歉。",
            },
            {
                "source": "S05E04",
                "prev": "Thank you for coming in today, Mr. Harkness.",
                "target": "I just want to clarify a few things from your testimony,",
                "next": "if that's okay.",
                "zh": "我只想确认你证词里的几个细节。",
            },
        ),
    },
    {
        "pattern": "if you want / if that's okay",
        "level": "medium",
        "level_label": "进阶协商表达",
        "s04_count": 7,
        "s04_eps": "E01/E03/E04/E05/E08/E10",
        "s05_count": 7,
        "s05_eps": "E01/E04/E06/E08/E10",
        "why": "给建议、拒绝或安排时留余地，语气不压人。",
        "examples": (
            {
                "source": "S04E01",
                "prev": "Oh, yeah.",
                "target": "I can pick her up the rest of the week if you want.",
                "next": "Are you sure? What about your new job?",
                "zh": "如果你愿意，这周剩下几天我都能去接她。",
            },
            {
                "source": "S05E06",
                "prev": "A warm towel.",
                "target": "I appreciate the offer, but I'm gonna -- I'm gonna politely decline, if that's okay.",
                "next": "Rain check.",
                "zh": "谢谢你们的提议，但我恐怕要婉拒。",
            },
        ),
    },
    {
        "pattern": "supposed to...",
        "level": "hard",
        "level_label": "高阶逻辑表达",
        "s04_count": 14,
        "s04_eps": "E01/E02/E05/E07/E08/E09",
        "s05_count": 8,
        "s05_eps": "E04/E05/E06/E09/E10",
        "why": "表达预期、规则、本该如此，常带质疑或讽刺语气。",
        "examples": (
            {
                "source": "S04E01",
                "prev": "I got a cousin who moved to Tacoma.",
                "target": "It's supposed to be beautiful up there.",
                "next": "Yeah. It's, um...",
                "zh": "那里应该很美。",
            },
            {
                "source": "S05E05",
                "prev": 'A better question might be, "Where are we?"',
                "target": "What's that supposed to mean?",
                "next": "Well, you know what?",
                "zh": "这是什么意思？",
            },
        ),
    },
    {
        "pattern": "that's why / that's what...",
        "level": "hard",
        "level_label": "高阶逻辑表达",
        "s04_count": 13,
        "s04_eps": "E01/E02/E03/E04/E05/E06/E07/E09/E10",
        "s05_count": 11,
        "s05_eps": "E01/E03/E04/E06/E09/E10",
        "why": "用来总结、解释原因、确认理解，是承接上下文的核心句型。",
        "examples": (
            {
                "source": "S04E01",
                "prev": "it's Ali in three minutes or less.",
                "target": "See? That's what I'm saying.",
                "next": "That's what I'm s--",
                "zh": "看吧？我就是这个意思。",
            },
            {
                "source": "S05E01",
                "prev": "Didn't do a single day.",
                "target": "That's why he calls me the \"Magic man.\"",
                "next": "I asked him not to call me that, but he insists.",
                "zh": "所以他才叫我“魔法师”。",
            },
        ),
    },
)


def retrievability_label(value) -> str:
    if value is None:
        return "待复习"
    try:
        value = float(value)
    except (TypeError, ValueError):
        return "待复习"
    if value < 0.35:
        return "快忘了"
    if value < 0.7:
        return "待复习"
    return "巩固中"


def due_sentence_count(conn, pool_id: str) -> int:
    row = conn.execute(
        """
        SELECT COUNT(*) AS c
        FROM sentence_memory_v2 m
        JOIN episodes e ON e.id = m.episode_id
        WHERE e.pool_id = ?
          AND m.status = 'reviewing'
          AND COALESCE(m.clean_pass_count, 0) < 2
        """,
        (pool_id,),
    ).fetchone()
    return int(row["c"] or 0) if row else 0


def load_recommendation_pool(conn, pool_id: str) -> dict:
    row = conn.execute(
        """
        SELECT COUNT(*) AS c
        FROM sentence_memory_v2 m
        JOIN episodes e ON e.id = m.episode_id
        WHERE e.pool_id = ?
          AND m.status = 'reviewing'
          AND COALESCE(m.clean_pass_count, 0) < 2
        """,
        (pool_id,),
    ).fetchone()
    active_count = int(row["c"] or 0) if row else 0
    return {
        "memory_pool_size": active_count,
        "available_sentence_count": active_count,
        "waiting_sentence_count": 0,
        "cooldown_filtered_count": 0,
        "feed_size": FEED_SIZE,
        "queue_counts": {"urgent": 0, "due": 0, "near_due": 0},
        "by_queue": {"urgent": [], "due": [], "near_due": []},
    }


def pool_list_part_count(count: int, part_size: int = 25) -> int:
    return max(1, (count + part_size - 1) // part_size)


def slice_pool_items(items: list, part: int, part_size: int = 25) -> list:
    start = max(0, part - 1) * part_size
    return items[start : start + part_size]

DEFAULT_PORT = 8765
PLAY_SCRIPT = PROJECT_ROOT / "tools" / "play.py"
PLAY_FEED_SCRIPT = PROJECT_ROOT / "tools" / "play_feed.py"
PLAY_PHRASE_FEED_SCRIPT = PROJECT_ROOT / "tools" / "play_phrase_feed.py"
PLAY_PHRASE_FEED_LOG = LOGS_DIR / "phrase_feed.log"
DASHBOARD_POOL_COOKIE = "english_player_pool"
_BACKGROUND_PROCS: list[subprocess.Popen] = []


def reap_background_processes() -> None:
    alive: list[subprocess.Popen] = []
    for proc in _BACKGROUND_PROCS:
        if proc.poll() is None:
            alive.append(proc)
    _BACKGROUND_PROCS[:] = alive


def track_background_process(proc: subprocess.Popen, *, label: str, log_path: Path) -> None:
    _BACKGROUND_PROCS.append(proc)

    def wait_and_log() -> None:
        code = proc.wait()
        try:
            with log_path.open("a", encoding="utf-8") as log:
                log.write(f"\n--- {label} exited code={code} ---\n")
        except OSError:
            pass
        reap_background_processes()

    threading.Thread(target=wait_and_log, name=f"{label}-watcher", daemon=True).start()


def valid_pool_id(pool_id: str | None, fallback: str = "bcs-s04") -> str:
    pool_ids = {pool["id"] for pool in list_pools()}
    if pool_id in pool_ids:
        return str(pool_id)
    if fallback in pool_ids:
        return fallback
    return sorted(pool_ids)[0] if pool_ids else fallback


def _feed_tab_href(
    view: str = "clips",
    *,
    queue: str | None = None,
    part: int | None = None,
) -> str:
    href = "/?tab=feed"
    if view == "pool":
        href += "&view=pool"
        if queue:
            href += f"&queue={queue}"
            if part is not None and part > 1:
                href += f"&part={part}"
    return href


def render_feed_pool_section(
    pool_data: dict,
    *,
    active_queue: str | None = None,
    active_part: int = 1,
) -> str:
    queues = ["urgent", "due", "near_due"]
    queue_counts = pool_data.get("queue_counts") or {}

    if active_queue is None or active_queue not in queues:
        # Overview: per-queue summary cards
        cards = []
        for q in queues:
            count = queue_counts.get(q, 0)
            label = QUEUE_LABELS.get(q, q)
            cards.append(
                f"""
            <a class="pool-queue-card" href="{_feed_tab_href("pool", queue=q)}">
              <strong>{label}</strong>
              <span>{count} 个点位</span>
            </a>
                """
            )
        return f"""
      <section class="pool-summary">
        <div><strong>{pool_data["memory_pool_size"]}</strong><span>记忆池（有信号、未退役）</span></div>
        <div><strong>{pool_data["available_sentence_count"]}</strong><span>可推荐点位</span></div>
        <div><strong>{pool_data["waiting_sentence_count"]}</strong><span>暂未到点（R 仍高）</span></div>
        <div><strong>{pool_data.get("cooldown_filtered_count", 0)}</strong><span>冷却中筛掉</span></div>
      </section>
      <p class="panel-desc">
        复习点位 = 一句一个字幕锚点。相近未听标记会合并成一条视频。
        下方按队列浏览点位；「今日推荐」里是已拼好的视频，上限 {pool_data["feed_size"]} 条。
      </p>
      <section class="pool-queue-grid">{''.join(cards)}</section>
        """

    items = (pool_data.get("by_queue") or {}).get(active_queue) or []
    part_count = pool_list_part_count(len(items))
    part = max(1, min(active_part, part_count))
    chunk = slice_pool_items(items, part)

    sub_tabs = [
        f'<a class="sub-tab" href="{_feed_tab_href("pool")}">推荐池总览</a>',
    ]
    for q in queues:
        cnt = queue_counts.get(q, 0)
        cls = "active" if q == active_queue else ""
        sub_tabs.append(
            f'<a class="sub-tab {cls}" href="{_feed_tab_href("pool", queue=q)}">'
            f'{QUEUE_LABELS.get(q, q)} · {cnt}句</a>'
        )

    part_nav = ""
    if part_count > 1:
        part_links = []
        for p in range(1, part_count + 1):
            cls = "active" if p == part else ""
            part_links.append(
                f'<a class="part-tab {cls}" href="{_feed_tab_href("pool", queue=active_queue, part=p)}">'
                f"第{p}/{part_count}页</a>"
            )
        part_nav = f'<nav class="part-tabs">{"".join(part_links)}</nav>'

    rows = []
    for item in chunk:
        preview = html.escape((item.get("preview_text") or "").strip() or "(无预览)")
        r = item.get("retrievability_value")
        r_txt = f"{r:.2f}" if r is not None else "?"
        rows.append(
            f"""
        <article class="pool-row">
          <div class="pool-row-head">
            <strong>E{item["episode_num"]:02d} · #{item["sentence_idx"]}</strong>
            <span>R={r_txt} · 优先={item.get("priority", 0):.2f}</span>
          </div>
          <p>{preview}</p>
          <div class="pool-row-meta">
            <span>标记×{item.get("mark_count", 0)}</span>
            <span>精听重听×{item.get("watch_replay_count", 0)}</span>
            <span>稳定度 {item.get("stability_days", 0):.1f}天</span>
          </div>
        </article>
            """
        )

    label = QUEUE_LABELS.get(active_queue, active_queue)
    return f"""
      <nav class="sub-tabs">{"".join(sub_tabs)}</nav>
      <section class="pool-summary compact">
        <div><strong>{pool_data["memory_pool_size"]}</strong><span>记忆池</span></div>
        <div><strong>{pool_data["available_sentence_count"]}</strong><span>可推荐点位</span></div>
        <div><strong>{len(items)}</strong><span>{label}队列</span></div>
      </section>
      {part_nav}
      <div class="pool-list">{''.join(rows) if rows else '<p class="empty">该队列为空</p>'}</div>
    """


def render_feed_clips_section(
    feed: Feed | None,
    pool_data: dict,
    due_count: int = 0,
    *,
    feed_msg: str | None = None,
    feed_playing: bool = False,
) -> str:
    due_hint = f" · 待复习 {due_count} 个点位" if due_count else ""
    pool_points = pool_data.get("available_sentence_count", 0)
    status_banner = ""
    if feed_playing:
        status_banner = """
      <p class="feed-status playing">连播进行中 · 播放器可能在后台，再点「播放全部」会尝试切到前台 · ↓ 下一视频 · Delete 删除 · ESC 关闭连播</p>
        """
    if feed_msg == "already_running" and feed_playing:
        status_banner = """
      <p class="feed-status warn">连播已在进行中，已尝试切换到播放器窗口</p>
        """
    elif feed_msg == "started" and feed_playing:
        status_banner = """
      <p class="feed-status ok">已开始连播，请查看播放器窗口</p>
        """
    elif feed_msg == "empty":
        status_banner = """
      <p class="feed-status warn">当前没有可播放的推荐视频</p>
        """
    elif feed_msg == "failed":
        status_banner = """
      <p class="feed-status warn">连播启动失败，请查看 ~/.english-player/logs/play_feed.log</p>
        """
    if not feed or not feed.clips:
        return f"""
      <div class="section-head">
        <div>
          <p class="panel-desc">由 {pool_points} 个复习点位择优拼成视频（相近标记会合并）· 空闲 30 分钟后会自动刷新 · ↑=上一视频 · ↓=下一视频 · Delete=删除 · ESC=关闭连播{due_hint}</p>
        </div>
      </div>
      {status_banner}
      <p class="empty">暂无推荐视频，请先观看并产生回看记录，或点「重新生成」</p>
    """

    with connect() as conn:
        unplayed = feed_unplayed_items(conn, feed)
    total_sec = sum(c.duration_sec for _, c in unplayed)
    clip_items = []
    for index, clip in unplayed:
        clip_source = getattr(clip, "source", None) or "reviewing"
        clip_retrievability = getattr(clip, "retrievability", None)
        if clip_source == "watch":
            label = retrievability_label(clip_retrievability)
            source = f"基于回看 · {label}"
        elif clip_source in ("urgent", "due", "near_due", "reviewing"):
            label = retrievability_label(clip_retrievability)
            source = f"复习队列 · {label}"
        else:
            source = "探索片段"
        clip_items.append(
            f"""
            <article class="feed-clip">
              <div class="feed-clip-head">
                <strong>E{clip.episode_num:02d} · {html.escape(clip.episode_title)}</strong>
                <span>{format_time(clip.start_sec)} - {format_time(clip.end_sec)} · {clip.duration_sec:.0f}s</span>
              </div>
              <p>{html.escape(clip.preview_text)}</p>
              <div class="feed-clip-meta">{source}</div>
              <form method="post" action="/feed/play">
                <input type="hidden" name="index" value="{index}">
                <button type="submit" class="secondary">播放此视频</button>
              </form>
            </article>
            """
        )

    return f"""
      <div class="section-head">
        <div>
          <p class="panel-desc">由 {pool_points} 个复习点位择优拼成视频（相近标记会合并）· 空闲 30 分钟后会自动刷新 · ↑=上一视频 · ↓=下一视频 · Delete=删除 · ESC=关闭连播{due_hint}</p>
        </div>
      </div>
      {status_banner}
      <section class="feed-block">
        <div class="feed-head">
          <div>
            <h2>今日推荐</h2>
            <div class="feed-subtitle">{len(unplayed)} 个待听（共 {len(feed.clips)} 条）· 约 {total_sec / 60:.1f} 分钟 · 更新于 {feed.generated_at[11:16]} UTC</div>
          </div>
          <form method="post" action="/feed/play-all">
            <button type="submit">播放全部</button>
          </form>
        </div>
        <div class="feed-list">{''.join(clip_items)}</div>
      </section>
    """


def _today_progress_label(state: str) -> tuple[str, str]:
    return {
        "not_started": ("今日还没开始", "开始复习"),
        "in_progress": ("今日复习中", "复习"),
        "goal_done": ("今日目标已完成", "复习更多"),
        "extra_in_progress": ("加练进行中", "复习"),
        "all_done": ("复习池已清空", "去看新内容"),
        "cold_start": ("还没有复习信号", "先去播放看板看一集"),
    }.get(state, ("今日复习", "开始复习"))


def render_today_progress_card(
    pool_id: str,
    feed: Feed | None,
    *,
    feed_msg: str | None = None,
    feed_playing: bool = False,
) -> str:
    pool_stats = compute_pool_stats(pool_id)
    progress = compute_today_progress(pool_id, feed)
    title, cta = _today_progress_label(progress.state)
    pct = min(100.0, max(0.0, progress.progress_pct))
    disabled = " disabled" if progress.state in {"all_done", "cold_start"} else ""
    status = ""
    if feed_msg == "already_running" and feed_playing:
        status = '<p class="today-progress-status warn">连播已在进行中，已尝试切换到播放器窗口。</p>'
    elif feed_msg == "started":
        status = '<p class="today-progress-status ok">已开始连播，请查看播放器窗口。</p>'
    elif feed_msg == "empty":
        status = '<p class="today-progress-status warn">当前没有可播放的推荐视频。</p>'
    elif feed_msg == "failed":
        status = '<p class="today-progress-status warn">连播启动失败，请查看 ~/.english-player/logs/play_feed.log。</p>'
    elif feed_playing:
        status = '<p class="today-progress-status ok">连播进行中。再次点击会尝试切到播放器窗口。</p>'
    return f"""
      <section class="today-progress {html.escape(progress.state)}">
        <div class="today-progress-head">
          <div>
            <p class="today-progress-title">{html.escape(title)}</p>
            <p class="today-progress-sub">
              今日 {progress.today_played_sentences}/{progress.today_total_sentences} 句 ·
              视频 {progress.today_played_videos}/{progress.today_video_count} 条 ·
              复习池 {pool_stats.reviewing_total} 个点位 · 已掌握 {pool_stats.mastered_total}
            </p>
          </div>
          <form method="post" action="/feed/play-all" class="today-progress-cta">
            <button type="submit"{disabled}>{html.escape(cta)}</button>
          </form>
        </div>
        {status}
        <form method="post" action="/feed/daily-goal" class="daily-goal-form">
          <label for="daily-goal">每日目标</label>
          <select id="daily-goal" name="goal" onchange="this.form.submit()">
            {''.join(f'<option value="{n}"{" selected" if n == progress.daily_goal else ""}>{n} 句</option>' for n in (10, 20, 30, 40, 60))}
          </select>
        </form>
        <div class="progress-row">
          <span class="progress-label">今日进度</span>
          <div class="progress-track"><div class="progress-fill" style="width:{pct:.1f}%"></div></div>
          <span class="progress-num">{pct:.0f}%</span>
        </div>
      </section>
    """


def render_feed_section(
    pool_id: str,
    feed: Feed | None,
    pool_data: dict,
    due_count: int = 0,
    *,
    feed_view: str = "clips",
    feed_queue: str | None = None,
    feed_part: int = 1,
    feed_msg: str | None = None,
    feed_playing: bool = False,
) -> str:
    return f"""
    <div class="tab-panel-inner">
      {render_today_progress_card(
        pool_id,
        feed,
        feed_msg=feed_msg,
        feed_playing=feed_playing,
      )}
    </div>
    """


def render_context_lines(context: list[dict]) -> str:
    if not context:
        return '<p class="muted">暂无字幕语境（可能缺 ASS 或句索引）</p>'
    lines = []
    for line in context:
        role = line.get("role")
        en = html.escape((line.get("sentence_en") or "").strip())
        zh = (line.get("sentence_zh") or "").strip()
        zh_html = f' <span class="zh">{html.escape(zh)}</span>' if zh else ""
        time_label = html.escape(line.get("time_label") or "")
        if role == "highlight":
            lines.append(
                f'<div class="ctx-line highlight"><span class="ctx-time">{time_label}</span>'
                f'<span class="ctx-en">{en}</span>{zh_html}'
                f'<span class="ctx-tag">你标记的句子</span></div>'
            )
        else:
            lines.append(
                f'<div class="ctx-line"><span class="ctx-time">{time_label}</span>'
                f'<span class="ctx-en">{en}</span>{zh_html}</div>'
            )
    return "".join(lines)


MARKS_PART_SIZE = 25


def _marks_tab_href(ep: int | None = None, part: int | None = None) -> str:
    href = "/?tab=marks"
    if ep is not None:
        href += f"&ep={ep}"
        if part is not None and part > 1:
            href += f"&part={part}"
    return href


def render_mark_sentence_cards(ep: dict, sentences: list[dict]) -> str:
    cards = []
    for row in sentences:
        en = html.escape((row.get("sentence_en") or "").strip() or "(无英文字幕)")
        zh = (row.get("sentence_zh") or "").strip()
        zh_block = f'<p class="mark-zh">{html.escape(zh)}</p>' if zh else ""
        replay = int(row.get("watch_replay_count") or 0)
        feed_replay = int(row.get("feed_replay_count") or 0)
        mark_events = int(row.get("mark_events") or 0)
        replay_class = "zero" if replay <= 0 else ""
        cards.append(
            f"""
        <article class="mark-card">
          <div class="mark-card-head">
            <span class="mark-idx">#{row.get("sentence_idx") if row.get("sentence_idx") is not None else "?"}</span>
            <span class="mark-time">{html.escape(row.get("time_label") or "")}</span>
            <span class="mark-date">{html.escape(row.get("last_marked_at") or "")}</span>
          </div>
          <p class="mark-en">{en}</p>
          {zh_block}
          <div class="mark-stats">
            <span>标记 ×{mark_events}</span>
            <span class="{replay_class}">精听重听 ×{replay}</span>
            <span>Feed 重听 ×{feed_replay}</span>
          </div>
          <div class="mark-context">{render_context_lines(row.get("context") or [])}</div>
          <form method="post" action="/marks/play">
            <input type="hidden" name="episode" value="{ep["episode_num"]}">
            <input type="hidden" name="start" value="{row.get("time_pos") or 0}">
            <button type="submit" class="secondary">从这句播放</button>
          </form>
        </article>
            """
        )
    return "".join(cards)


def render_marks_subnav(
    episodes: list[dict],
    *,
    active_ep: int | None,
    active_part: int,
) -> str:
    overview_active = "active" if active_ep is None else ""
    items = [
        f'<a class="sub-tab {overview_active}" href="{_marks_tab_href()}">总览</a>',
    ]
    for ep in episodes:
        ep_num = ep["episode_num"]
        summary = ep.get("summary") or {}
        count = summary.get("sentence_count", len(ep.get("sentences") or []))
        cls = "active" if active_ep == ep_num else ""
        items.append(
            f'<a class="sub-tab {cls}" href="{_marks_tab_href(ep_num)}">'
            f'E{ep_num:02d} · {count}句</a>'
        )

    part_nav = ""
    if active_ep is not None:
        ep = next((e for e in episodes if e["episode_num"] == active_ep), None)
        if ep:
            part_count = (ep.get("summary") or {}).get(
                "part_count", episode_part_count(len(ep.get("sentences") or []))
            )
            if part_count > 1:
                part_items = []
                sentences = ep.get("sentences") or []
                for part in range(1, part_count + 1):
                    chunk = sentences_for_part(sentences, part)
                    start_idx = chunk[0].get("sentence_idx") if chunk else "?"
                    end_idx = chunk[-1].get("sentence_idx") if chunk else "?"
                    cls = "active" if active_part == part else ""
                    part_items.append(
                        f'<a class="part-tab {cls}" href="{_marks_tab_href(active_ep, part)}">'
                        f"第{part}段 · #{start_idx}–#{end_idx} · {len(chunk)}句</a>"
                    )
                part_nav = f'<nav class="part-tabs">{"".join(part_items)}</nav>'

    return f'<nav class="sub-tabs">{"".join(items)}</nav>{part_nav}'


def render_marks_overview(marks_view: dict) -> str:
    cards = []
    for ep in marks_view.get("episodes") or []:
        summary = ep.get("summary") or {}
        ep_num = ep["episode_num"]
        cards.append(
            f"""
        <a class="marks-ep-card" href="{_marks_tab_href(ep_num)}">
          <div class="marks-ep-card-head">
            <div class="episode-id">E{ep_num:02d}</div>
            <h2>{html.escape(ep["episode_title"])}</h2>
          </div>
          <div class="marks-ep-stats">
            <div><strong>{summary.get("sentence_count", 0)}</strong><span>标记句</span></div>
            <div><strong>{summary.get("mark_events", 0)}</strong><span>标记次数</span></div>
            <div><strong>{summary.get("watch_replay_total", 0)}</strong><span>精听重听</span></div>
            <div><strong>{summary.get("no_replay_count", 0)}</strong><span>未重听句</span></div>
          </div>
          <span class="marks-ep-link">查看本集标记 →</span>
        </a>
            """
        )
    return f"""
      <section class="marks-ep-grid">{''.join(cards)}</section>
    """


def render_marks_episode_detail(ep: dict, *, active_part: int) -> str:
    sentences = ep.get("sentences") or []
    part_count = (ep.get("summary") or {}).get(
        "part_count", episode_part_count(len(sentences))
    )
    part = max(1, min(active_part, part_count))
    chunk = sentences_for_part(sentences, part)
    summary = ep.get("summary") or {}
    part_hint = ""
    if part_count > 1:
        part_hint = f" · 第 {part}/{part_count} 段（每段约 {MARKS_PART_SIZE} 句）"

    return f"""
      <div class="marks-ep-detail-head">
        <h2>E{ep["episode_num"]:02d} · {html.escape(ep["episode_title"])}{part_hint}</h2>
        <p class="marks-ep-detail-meta">
          本集 {summary.get("sentence_count", 0)} 句标记 ·
          精听重听 {summary.get("watch_replay_total", 0)} 次 ·
          未重听 {summary.get("no_replay_count", 0)} 句
        </p>
      </div>
      <div class="marks-list">{render_mark_sentence_cards(ep, chunk)}</div>
    """


def render_marks_section(
    marks_view: dict,
    *,
    active_ep: int | None = None,
    active_part: int = 1,
) -> str:
    episodes = marks_view.get("episodes") or []
    if not episodes:
        return """
    <div class="tab-panel-inner">
      <p class="panel-desc">按集查看标记句。先选集，再看句子与语境。</p>
      <p class="empty">还没有标记记录。播放时按 <strong>M</strong> 标记你觉得重要的句子。</p>
    </div>
    """

    subnav = render_marks_subnav(
        episodes, active_ep=active_ep, active_part=active_part
    )
    desc = """
      <p class="panel-desc">
        按<strong>集</strong>浏览标记：上方切换集；句子多的集会自动拆成多段 Tab。
        精听重听 = 该句时间范围内按 Enter / ←；只按 M 标记则显示 0。
      </p>
    """
    global_summary = f"""
      <section class="marks-summary">
        <div><strong>{marks_view["episode_count"]}</strong><span>有标记的集</span></div>
        <div><strong>{marks_view["unique_sentences"]}</strong><span>标记句合计</span></div>
        <div><strong>{marks_view["total_mark_events"]}</strong><span>标记次数合计</span></div>
      </section>
    """

    if active_ep is None:
        body = render_marks_overview(marks_view)
    else:
        ep = next((e for e in episodes if e["episode_num"] == active_ep), None)
        if ep is None:
            body = render_marks_overview(marks_view)
        else:
            body = render_marks_episode_detail(ep, active_part=active_part)

    return f"""
    <div class="tab-panel-inner">
      {desc}
      {subnav}
      {global_summary if active_ep is None else ""}
      {body}
    </div>
    """


def _stat_delta_html(this_week: int | None) -> str:
    if this_week is None:
        return ""
    cls = "zero" if this_week == 0 else ""
    return f'<p class="stat-delta {cls}">本周 +{this_week}</p>'


def render_simple_stats_section(stats: dict) -> str:
    """三栏极简数据看板。"""
    blocks = [
        ("marked", "你标记的句子"),
        ("repeatedly_heard", "你反复听过的句子"),
        ("reviewed", "你复习过的句子"),
    ]
    cells = []
    for key, label in blocks:
        metric = stats[key]
        cells.append(
            f"""
        <div class="stat-block">
          <div class="stat-value">{metric["total"]}</div>
          <p class="stat-label">{html.escape(label)}</p>
          {_stat_delta_html(metric.get("this_week"))}
        </div>
            """
        )
    return f"""
    <div class="tab-panel-inner stats-page">
      <h2>学习数据</h2>
      <section class="stats-grid">{''.join(cells)}</section>
      <p class="stats-footer">数据更新于 {html.escape(stats["generated_at"])}</p>
    </div>
    """


def render_frequency_case_section() -> str:
    level_order = (
        ("easy", "基础高频骨架", "先练能立刻迁移到日常口语里的结构。"),
        ("medium", "进阶协商表达", "练怎么降低语气、谈条件、要求对方说清楚。"),
        ("hard", "高阶逻辑表达", "练承接上下文、表达预期、总结原因和立场。"),
    )
    cases_by_level: dict[str, list[dict]] = {}
    for case in FREQUENCY_CASES:
        cases_by_level.setdefault(str(case["level"]), []).append(case)

    level_cards = []
    for level, label, _description in level_order:
        items = cases_by_level.get(level, [])
        if not items:
            continue
        total_hits = sum(int(item["s04_count"]) + int(item["s05_count"]) for item in items)
        level_cards.append(
            f"""
        <a class="freq-level-card {level}" href="#freq-level-{level}">
          <span>{html.escape(label)}</span>
          <strong>{len(items)} 类</strong>
          <small>{total_hits} 次命中</small>
        </a>
            """
        )

    sections = []
    for level, label, description in level_order:
        items = cases_by_level.get(level, [])
        if not items:
            continue
        cards = []
        for item in items:
            example_html = []
            for example in item["examples"]:
                example_html.append(
                    f"""
              <li>
                <div class="freq-example-source">{html.escape(example["source"])}</div>
                <p class="freq-context muted">前：{html.escape(example["prev"])}</p>
                <p class="freq-target">{html.escape(example["target"])}</p>
                <p class="freq-context muted">后：{html.escape(example["next"])}</p>
                <p class="freq-context zh">译：{html.escape(example["zh"])}</p>
              </li>
                    """
                )
            cards.append(
                f"""
            <article class="freq-case-card {html.escape(str(item["level"]))}">
              <div class="freq-case-head">
                <div>
                  <span class="freq-badge {html.escape(str(item["level"]))}">{html.escape(str(item["level_label"]))}</span>
                  <h3>{html.escape(str(item["pattern"]))}</h3>
                </div>
                <div class="freq-counts">
                  <span>S04 <strong>{int(item["s04_count"])}</strong><small>{html.escape(str(item["s04_eps"]))}</small></span>
                  <span>S05 <strong>{int(item["s05_count"])}</strong><small>{html.escape(str(item["s05_eps"]))}</small></span>
                </div>
              </div>
              <p class="freq-why">{html.escape(str(item["why"]))}</p>
              <ol class="freq-examples">{''.join(example_html)}</ol>
            </article>
                """
            )
        sections.append(
            f"""
        <details class="freq-level-section {level}" id="freq-level-{level}" open>
          <summary>
            <span>{html.escape(label)}</span>
            <small>{html.escape(description)}</small>
          </summary>
          <section class="freq-case-grid">{''.join(cards)}</section>
        </details>
            """
        )

    return f"""
      <section class="frequency-lab">
        <div class="frequency-lab-head">
          <div>
            <h2>高频表达块 · 难度梯度</h2>
            <p>按 S04/S05 字幕里的表达块家族统计，不是完全相同句子；每个 case 都给次数、覆盖集数和真实上下文。</p>
          </div>
        </div>
        <nav class="freq-level-nav">{''.join(level_cards)}</nav>
        <section class="freq-levels">{''.join(sections)}</section>
      </section>
    """


def render_phrase_loop_section(pool_id: str) -> str:
    phrases = phrase_loops_for_pool(pool_id)
    if not phrases:
        return """
    <div class="tab-panel-inner phrase-page">
      <p class="empty">当前剧集还没有整理 Phrase Loop。</p>
    </div>
    """

    pool = load_pool(pool_id)
    episode_titles = {
        int(ep["num"]): str(ep["title"])
        for ep in pool.get("episodes", [])
    }
    level_meta = {
        "easy": ("基础表达", "句型清楚，适合先热身和建立口语块。"),
        "medium": ("进阶表达", "有真实口语结构、搭配或语气，适合重点循环。"),
        "hard": ("高阶表达", "句子更长、结构更多层，适合精听和跟读挑战。"),
    }
    level_order = ("easy", "medium", "hard")
    phrases_by_level: dict[str, list] = {}
    for item in phrases:
        level = getattr(item, "level", "medium")
        if level not in level_meta:
            level = "medium"
        phrases_by_level.setdefault(level, []).append(item)

    level_tabs = []
    level_sections = []
    first_level = next((level for level in level_order if phrases_by_level.get(level)), "medium")
    for level in level_order:
        level_items = phrases_by_level.get(level, [])
        if not level_items:
            continue
        label, description = level_meta[level]
        level_tabs.append(
            f"""
        <a class="phrase-level-chip {level}" href="#phrase-level-{level}">
          <span>{html.escape(label)}</span>
          <small>{len(level_items)} 句</small>
        </a>
            """
        )

        phrases_by_episode: dict[int, list] = {}
        for item in level_items:
            phrases_by_episode.setdefault(item.episode_num, []).append(item)

        episode_groups = []
        for episode_num in sorted(phrases_by_episode):
            items = phrases_by_episode[episode_num]
            title = episode_titles.get(episode_num, "")
            cards = []
            for item in items:
                context = "".join(f"<li>{html.escape(line)}</li>" for line in item.context_lines)
                level_label = getattr(item, "level_label", label) or label
                level_reason = getattr(item, "level_reason", "") or description
                cards.append(
                    f"""
                <article class="phrase-card {level}">
                  <div class="phrase-card-top">
                    <div class="phrase-scene">E{item.episode_num:02d} · {html.escape(item.scene_title)}</div>
                    <span class="phrase-level-badge {level}">{html.escape(level_label)}</span>
                  </div>
                  <h2>{html.escape(item.phrase)}</h2>
                  <p class="phrase-zh">{html.escape(item.zh)}</p>
                  <p class="phrase-level-reason">{html.escape(level_reason)}</p>
                  <ol class="phrase-context">{context}</ol>
                  <form method="post" action="/phrase/play">
                    <input type="hidden" name="slug" value="{html.escape(item.slug)}">
                    <button type="submit" class="phrase-play">从这里用 MPV 连续播放</button>
                  </form>
                </article>
                    """
                )
            episode_groups.append(
                f"""
            <details class="phrase-episode" {"open" if episode_num == min(phrases_by_episode) else ""}>
              <summary>
                <span>E{episode_num:02d} · {html.escape(title)}</span>
                <small>{len(items)} 句</small>
              </summary>
              <section class="phrase-grid">{''.join(cards)}</section>
            </details>
                """
            )
        level_sections.append(
            f"""
        <details class="phrase-level-section {level}" id="phrase-level-{level}" {"open" if level == first_level else ""}>
          <summary>
            <span>{html.escape(label)}</span>
            <small>{len(level_items)} 句</small>
          </summary>
          <p>{html.escape(description)}</p>
          <section class="phrase-episodes">{''.join(episode_groups)}</section>
        </details>
            """
        )

    return f"""
    <div class="tab-panel-inner phrase-page">
      <section class="phrase-hero">
        <div>
          <p>先按难度选一档；再打开某一集，挑一句丢回原剧语境里反复听。</p>
          <p class="phrase-keys">MPV 中：↓ 下一条 · ↑ 上一条 · ESC 退出</p>
        </div>
        <form method="post" action="/phrase/play-all">
          <button type="submit">用 MPV 连续播放全部</button>
        </form>
      </section>
      {render_frequency_case_section()}
      <nav class="phrase-level-nav">{''.join(level_tabs)}</nav>
      <section class="phrase-levels">{''.join(level_sections)}</section>
    </div>
    """


def render_subtitle_mode_control(subtitle_mode: str) -> str:
    subtitle_mode = normalize_subtitle_mode(subtitle_mode)
    english_checked = " checked" if subtitle_mode == "english" else ""
    none_checked = " checked" if subtitle_mode == "none" else ""
    return f"""
      <form method="post" action="/playback/subtitle-mode" class="subtitle-mode-form">
        <span class="setting-label">字幕</span>
        <label class="seg-option">
          <input type="radio" name="subtitle_mode" value="english"{english_checked} onchange="this.form.submit()">
          <span>纯英文字幕</span>
        </label>
        <label class="seg-option">
          <input type="radio" name="subtitle_mode" value="none"{none_checked} onchange="this.form.submit()">
          <span>无字幕</span>
        </label>
      </form>
    """


def render_board_section(stats, summary, *, subtitle_mode: str) -> str:
    cards = []
    for item in stats:
        progress_width = min(100, max(0, item.progress_pct))
        last = format_time(item.last_position_sec) if item.last_position_sec else "--:--"
        duration = format_time(item.duration_sec) if item.duration_sec else "?"
        cards.append(
            f"""
            <article class="card {item.status}">
              <div class="card-head">
                <div>
                  <div class="episode-id">E{item.episode_num:02d}</div>
                  <h2>{html.escape(item.title)}</h2>
                </div>
                <span class="badge">{status_label(item.status)}</span>
              </div>
              <div class="progress">
                <div class="progress-bar" style="width:{progress_width:.1f}%"></div>
              </div>
              <div class="meta">
                <span>{item.progress_pct:.1f}%</span>
                <span>上次 {last} / {duration}</span>
              </div>
              <div class="stats">
                <div><strong>{item.replay_count}</strong><span>回看次数</span></div>
                <div><strong>{item.unique_sentence_count}</strong><span>涉及句数</span></div>
                <div><strong>{item.manual_mark_count}</strong><span>手动标记</span></div>
                <div><strong>{item.sentence_count}</strong><span>总句数</span></div>
              </div>
              <form method="post" action="/play">
                <input type="hidden" name="episode" value="{item.episode_num}">
                <button type="submit">播放本集</button>
              </form>
            </article>
            """
        )
    return f"""
    <div class="tab-panel-inner">
      <section class="board-settings">
        {render_subtitle_mode_control(subtitle_mode)}
      </section>
      <section class="summary">
        <div><strong>{summary["episode_count"]}</strong><span>总集数</span></div>
        <div><strong>{summary["started_count"]}</strong><span>已开看</span></div>
        <div><strong>{summary["total_replay_count"]}</strong><span>总回看次数</span></div>
        <div><strong>{summary["total_unique_sentence_count"]}</strong><span>涉及句数</span></div>
      </section>
      <section class="grid">
        {''.join(cards)}
      </section>
    </div>
    """


def render_dashboard(
    pool_id: str,
    active_tab: str = "feed",
    *,
    feed_msg: str | None = None,
    feed_view: str = "clips",
    feed_queue: str | None = None,
    feed_part: int = 1,
    marks_ep: int | None = None,
    marks_part: int = 1,
) -> str:
    pool = load_pool(pool_id)
    feed = ensure_current_feed(pool_id)
    with connect() as conn:
        stats = episode_stats(conn, pool_id)
        due_count = due_sentence_count(conn, pool_id)
        marks_view = load_marks_dashboard(conn, pool_id)
        pool_data = load_recommendation_pool(conn, pool_id)
        simple_stats = load_simple_stats(conn, pool_id)
    summary = summary_stats(stats)
    feed_playing = feed_playback_running()
    subtitle_mode = load_subtitle_mode()

    if active_tab not in {"feed", "phrase", "board", "marks", "progress"}:
        active_tab = "feed"
    feed_active = "active" if active_tab == "feed" else ""
    phrase_active = "active" if active_tab == "phrase" else ""
    board_active = "active" if active_tab == "board" else ""
    marks_active = "active" if active_tab == "marks" else ""
    progress_active = "active" if active_tab == "progress" else ""
    feed_hidden = "" if active_tab == "feed" else " hidden"
    phrase_hidden = "" if active_tab == "phrase" else " hidden"
    board_hidden = "" if active_tab == "board" else " hidden"
    marks_hidden = "" if active_tab == "marks" else " hidden"
    progress_hidden = "" if active_tab == "progress" else " hidden"
    marks_refresh = _marks_tab_href(marks_ep, marks_part if marks_ep else None)
    if active_tab != "marks":
        marks_refresh = "/?tab=marks"
    if active_tab == "feed":
        refresh_href = _feed_tab_href(
            feed_view if feed_view == "pool" else "clips",
            queue=feed_queue,
            part=feed_part if feed_view == "pool" else None,
        )
    elif active_tab == "marks":
        refresh_href = marks_refresh
    elif active_tab == "progress":
        refresh_href = "/?tab=progress"
    elif active_tab == "phrase":
        refresh_href = "/?tab=phrase"
    else:
        refresh_href = f"/?tab={active_tab}"

    pool_options = []
    for item in list_pools():
        selected = " selected" if item["id"] == pool_id else ""
        label = item.get("title_zh") or item.get("title") or item["id"]
        pool_options.append(
            f'<option value="{html.escape(item["id"])}"{selected}>{html.escape(label)}</option>'
        )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(pool["title_zh"])} · English Player</title>
  <style>
    :root {{
      color-scheme: dark;
      --bg: #0f1115;
      --panel: #171a21;
      --text: #eef2f7;
      --muted: #9aa4b2;
      --accent: #6ea8fe;
      --green: #3ddc97;
      --amber: #ffbf69;
      --border: #2a3140;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: linear-gradient(180deg, #12151c 0%, var(--bg) 100%);
      color: var(--text);
      padding: 32px 20px 48px;
    }}
    .wrap {{ max-width: 1100px; margin: 0 auto; }}
    h1 {{ margin: 0 0 8px; font-size: 28px; }}
    .subtitle {{ color: var(--muted); margin-bottom: 24px; }}
    .tabs {{
      display: flex;
      gap: 8px;
      margin-bottom: 20px;
      border-bottom: 1px solid var(--border);
      padding-bottom: 0;
    }}
    .tab {{
      display: inline-block;
      padding: 12px 20px;
      color: var(--muted);
      text-decoration: none;
      font-size: 15px;
      font-weight: 500;
      border-bottom: 2px solid transparent;
      margin-bottom: -1px;
      transition: color 0.15s, border-color 0.15s;
    }}
    .tab:hover {{ color: var(--text); }}
    .tab.active {{
      color: var(--text);
      border-bottom-color: var(--accent);
    }}
    .tab-panel {{
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 18px;
      padding: 20px;
    }}
    .tab-panel.hidden {{ display: none; }}
    .tab-panel-inner {{ }}
    .panel-desc {{
      margin: 0;
      color: var(--muted);
      font-size: 14px;
      line-height: 1.5;
    }}
    .summary {{
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 12px;
      margin-bottom: 28px;
    }}
    .summary div {{
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 16px;
    }}
    .summary strong {{ display: block; font-size: 24px; margin-bottom: 4px; }}
    .summary span {{ color: var(--muted); font-size: 13px; }}
    .board-settings {{
      display: flex;
      justify-content: flex-end;
      margin-bottom: 16px;
    }}
    .subtitle-mode-form {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      padding: 6px;
      border: 1px solid var(--border);
      border-radius: 12px;
      background: #12151c;
    }}
    .setting-label {{
      color: var(--muted);
      font-size: 13px;
      padding: 0 8px;
    }}
    .seg-option {{
      position: relative;
      display: inline-flex;
      align-items: center;
      cursor: pointer;
    }}
    .seg-option input {{
      position: absolute;
      opacity: 0;
      pointer-events: none;
    }}
    .seg-option span {{
      min-width: 92px;
      text-align: center;
      border-radius: 8px;
      padding: 8px 12px;
      color: var(--muted);
      font-size: 13px;
      font-weight: 600;
    }}
    .seg-option input:checked + span {{
      background: var(--accent);
      color: #081018;
    }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
      gap: 16px;
    }}
    .card {{
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 18px;
      display: flex;
      flex-direction: column;
      gap: 12px;
    }}
    .card.in_progress {{ border-color: rgba(110, 168, 254, 0.45); }}
    .card.finished {{ border-color: rgba(61, 220, 151, 0.45); }}
    .card-head {{ display: flex; justify-content: space-between; gap: 12px; align-items: start; }}
    .episode-id {{ color: var(--accent); font-size: 12px; letter-spacing: 0.08em; text-transform: uppercase; }}
    h2 {{ margin: 4px 0 0; font-size: 18px; }}
    .badge {{
      background: #222834;
      color: var(--muted);
      border-radius: 999px;
      padding: 4px 10px;
      font-size: 12px;
      white-space: nowrap;
    }}
    .card.in_progress .badge {{ color: var(--accent); }}
    .card.finished .badge {{ color: var(--green); }}
    .progress {{
      height: 8px;
      background: #222834;
      border-radius: 999px;
      overflow: hidden;
    }}
    .progress-bar {{
      height: 100%;
      background: linear-gradient(90deg, var(--accent), #9ec5fe);
      border-radius: 999px;
    }}
    .card.finished .progress-bar {{ background: linear-gradient(90deg, var(--green), #8cf0c5); }}
    .meta {{
      display: flex;
      justify-content: space-between;
      color: var(--muted);
      font-size: 13px;
    }}
    .stats {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 10px;
    }}
    .stats div {{
      background: #12151c;
      border-radius: 12px;
      padding: 10px 12px;
    }}
    .stats strong {{ display: block; font-size: 20px; }}
    .stats span {{ color: var(--muted); font-size: 12px; }}
    button {{
      width: 100%;
      border: 0;
      border-radius: 12px;
      padding: 12px 14px;
      background: var(--accent);
      color: #081018;
      font-weight: 600;
      cursor: pointer;
    }}
    button:hover {{ filter: brightness(1.05); }}
    .toolbar {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 18px;
      gap: 12px;
      flex-wrap: wrap;
    }}
    .toolbar a {{
      color: var(--accent);
      text-decoration: none;
      font-size: 14px;
    }}
    .toolbar-actions {{
      display: flex;
      align-items: center;
      gap: 12px;
      flex-wrap: wrap;
    }}
    .pool-select-form {{
      display: flex;
      align-items: center;
      gap: 8px;
      color: var(--muted);
      font-size: 13px;
    }}
    .pool-select-form select {{
      background: #12151c;
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 7px 9px;
    }}
    .section-head {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      margin-bottom: 16px;
    }}
    .today-progress {{
      background: linear-gradient(135deg, rgba(110, 168, 254, 0.10), rgba(110, 168, 254, 0.02));
      border: 1px solid rgba(110, 168, 254, 0.28);
      border-radius: 16px;
      padding: 18px 20px;
      margin-bottom: 18px;
    }}
    .today-progress.goal_done {{
      background: linear-gradient(135deg, rgba(255, 191, 105, 0.14), rgba(255, 191, 105, 0.02));
      border-color: rgba(255, 191, 105, 0.45);
    }}
    .today-progress.all_done {{
      background: linear-gradient(135deg, rgba(61, 220, 151, 0.16), rgba(61, 220, 151, 0.03));
      border-color: rgba(61, 220, 151, 0.45);
    }}
    .today-progress-head {{
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 16px;
      margin-bottom: 14px;
    }}
    .today-progress-title {{ margin: 0 0 4px; font-size: 17px; font-weight: 700; }}
    .today-progress-sub {{ margin: 0; color: var(--muted); font-size: 13px; line-height: 1.5; }}
    .today-progress-cta button {{ width: auto; min-width: 130px; }}
    .today-progress-cta button:disabled {{ opacity: 0.5; cursor: not-allowed; }}
    .today-progress-status {{
      margin: 12px 0 0;
      padding: 9px 11px;
      border-radius: 8px;
      font-size: 13px;
      line-height: 1.45;
    }}
    .today-progress-status.ok {{
      color: #86efac;
      background: rgba(34, 197, 94, 0.12);
      border: 1px solid rgba(34, 197, 94, 0.32);
    }}
    .today-progress-status.warn {{
      color: #facc15;
      background: rgba(234, 179, 8, 0.12);
      border: 1px solid rgba(234, 179, 8, 0.35);
    }}
    .daily-goal-form {{ display: flex; gap: 8px; align-items: center; margin-bottom: 10px; font-size: 13px; color: var(--muted); }}
    .daily-goal-form select {{ background: #12151c; color: var(--text); border: 1px solid var(--border); border-radius: 8px; padding: 6px 8px; }}
    .progress-row {{ display: flex; align-items: center; gap: 12px; margin-top: 8px; }}
    .progress-label {{ flex: 0 0 76px; color: var(--muted); font-size: 12px; }}
    .progress-track {{ flex: 1; height: 10px; background: rgba(255, 255, 255, 0.06); border-radius: 999px; overflow: hidden; }}
    .progress-fill {{ height: 100%; background: linear-gradient(90deg, var(--accent), #89c0ff); border-radius: 999px; }}
    .progress-num {{ flex: 0 0 auto; color: var(--text); font-size: 13px; min-width: 44px; text-align: right; }}
    .feed-block + .feed-block {{
      margin-top: 20px;
      padding-top: 20px;
      border-top: 1px solid var(--border);
    }}
    .feed-head {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      margin-bottom: 12px;
    }}
    .feed-head h2 {{ margin: 0; font-size: 18px; }}
    .feed-subtitle {{ color: var(--muted); font-size: 13px; margin-top: 4px; }}
    .feed-list {{
      display: grid;
      gap: 12px;
    }}
    .feed-clip {{
      background: #12151c;
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 14px;
    }}
    .feed-clip-head {{
      display: flex;
      justify-content: space-between;
      gap: 12px;
      font-size: 14px;
      margin-bottom: 8px;
    }}
    .feed-clip-head span {{ color: var(--muted); white-space: nowrap; }}
    .feed-clip p {{
      margin: 0 0 8px;
      color: #d7dee8;
      font-size: 14px;
      line-height: 1.5;
    }}
    .feed-clip-meta {{
      color: var(--amber);
      font-size: 12px;
      margin-bottom: 10px;
    }}
    button.secondary {{
      background: #222834;
      color: var(--text);
      border: 1px solid var(--border);
    }}
    .feed-head button, .section-head button {{
      width: auto;
      min-width: 120px;
    }}
    .feed-clip button {{ width: auto; padding: 8px 12px; font-size: 13px; }}
    .empty {{ color: var(--muted); margin: 0; }}
    .feed-status {{
      margin: 0 0 14px;
      padding: 10px 12px;
      border-radius: 10px;
      font-size: 13px;
      line-height: 1.5;
    }}
    .feed-status.playing {{
      background: rgba(56, 189, 248, 0.12);
      border: 1px solid rgba(56, 189, 248, 0.35);
      color: #9bdcff;
    }}
    .feed-status.ok {{
      background: rgba(34, 197, 94, 0.12);
      border: 1px solid rgba(34, 197, 94, 0.35);
      color: #86efac;
    }}
    .feed-status.warn {{
      background: rgba(251, 191, 36, 0.12);
      border: 1px solid rgba(251, 191, 36, 0.35);
      color: #fcd34d;
    }}
    .marks-summary {{
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 12px;
      margin-bottom: 24px;
    }}
    .marks-summary div {{
      background: #12151c;
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 14px;
    }}
    .marks-summary strong {{ display: block; font-size: 22px; margin-bottom: 4px; }}
    .marks-summary span {{ color: var(--muted); font-size: 13px; }}
    .marks-episode {{ margin-bottom: 28px; }}
    .marks-episode-head {{
      display: flex;
      justify-content: space-between;
      align-items: baseline;
      gap: 12px;
      margin-bottom: 12px;
      padding-bottom: 8px;
      border-bottom: 1px solid var(--border);
    }}
    .marks-episode-head h2 {{ margin: 0; font-size: 18px; }}
    .marks-episode-head span {{ color: var(--muted); font-size: 13px; }}
    .marks-list {{ display: flex; flex-direction: column; gap: 14px; }}
    .mark-card {{
      background: #12151c;
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 16px;
    }}
    .mark-card-head {{
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      align-items: center;
      margin-bottom: 8px;
      font-size: 12px;
      color: var(--muted);
    }}
    .mark-idx {{ color: var(--accent); font-weight: 600; }}
    .mark-en {{ margin: 0 0 6px; font-size: 16px; line-height: 1.45; }}
    .mark-zh {{ margin: 0 0 10px; color: var(--muted); font-size: 14px; }}
    .mark-stats {{
      display: flex;
      flex-wrap: wrap;
      gap: 12px;
      margin-bottom: 12px;
      font-size: 13px;
    }}
    .mark-stats span {{
      background: #222834;
      border-radius: 999px;
      padding: 4px 10px;
    }}
    .mark-stats span.zero {{ color: #f87171; }}
    .mark-context {{
      border-left: 2px solid var(--border);
      padding-left: 12px;
      margin-bottom: 12px;
    }}
    .ctx-line {{
      margin: 0 0 8px;
      font-size: 14px;
      line-height: 1.45;
      color: var(--muted);
    }}
    .ctx-line.highlight {{
      color: var(--text);
      background: rgba(110, 168, 254, 0.1);
      border-radius: 8px;
      padding: 8px 10px;
      margin-left: -10px;
    }}
    .ctx-time {{
      display: inline-block;
      min-width: 44px;
      margin-right: 8px;
      font-size: 11px;
      color: var(--muted);
    }}
    .ctx-en {{ }}
    .ctx-line .zh {{ color: var(--muted); font-size: 13px; }}
    .ctx-tag {{
      display: inline-block;
      margin-left: 8px;
      font-size: 11px;
      color: var(--accent);
    }}
    .muted {{ color: var(--muted); font-size: 13px; }}
    .sub-tabs {{
      display: flex;
      flex-wrap: nowrap;
      gap: 8px;
      overflow-x: auto;
      padding-bottom: 8px;
      margin: 16px 0 12px;
      -webkit-overflow-scrolling: touch;
    }}
    .sub-tab, .part-tab {{
      flex: 0 0 auto;
      padding: 8px 14px;
      border-radius: 999px;
      background: #222834;
      color: var(--muted);
      text-decoration: none;
      font-size: 13px;
      white-space: nowrap;
    }}
    .sub-tab:hover, .part-tab:hover {{ color: var(--text); }}
    .sub-tab.active, .part-tab.active {{
      background: rgba(110, 168, 254, 0.2);
      color: var(--text);
      border: 1px solid rgba(110, 168, 254, 0.45);
    }}
    .part-tabs {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-bottom: 16px;
    }}
    .marks-ep-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
      gap: 14px;
    }}
    .marks-ep-card {{
      display: block;
      background: #12151c;
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 16px;
      text-decoration: none;
      color: inherit;
      transition: border-color 0.15s;
    }}
    .marks-ep-card:hover {{
      border-color: rgba(110, 168, 254, 0.55);
    }}
    .marks-ep-card-head h2 {{
      margin: 4px 0 12px;
      font-size: 17px;
    }}
    .marks-ep-stats {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 8px;
      margin-bottom: 12px;
    }}
    .marks-ep-stats div {{
      background: #0f1115;
      border-radius: 10px;
      padding: 10px;
    }}
    .marks-ep-stats strong {{ display: block; font-size: 18px; }}
    .marks-ep-stats span {{ color: var(--muted); font-size: 12px; }}
    .marks-ep-link {{ color: var(--accent); font-size: 13px; }}
    .marks-ep-detail-head {{
      margin-bottom: 16px;
      padding-bottom: 12px;
      border-bottom: 1px solid var(--border);
    }}
    .marks-ep-detail-head h2 {{ margin: 0 0 6px; font-size: 20px; }}
    .marks-ep-detail-meta {{ margin: 0; color: var(--muted); font-size: 14px; }}
    .pool-summary {{
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 10px;
      margin: 12px 0 16px;
    }}
    .pool-summary.compact {{
      grid-template-columns: repeat(3, minmax(0, 1fr));
    }}
    .pool-summary div {{
      background: #12151c;
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 12px;
    }}
    .pool-summary strong {{ display: block; font-size: 20px; margin-bottom: 2px; }}
    .pool-summary span {{ color: var(--muted); font-size: 12px; }}
    .pool-queue-grid {{
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 12px;
    }}
    .pool-queue-card {{
      display: block;
      padding: 16px;
      border-radius: 12px;
      background: #12151c;
      border: 1px solid var(--border);
      text-decoration: none;
      color: inherit;
    }}
    .pool-queue-card:hover {{ border-color: rgba(110, 168, 254, 0.5); }}
    .pool-queue-card strong {{ display: block; font-size: 18px; margin-bottom: 6px; }}
    .pool-queue-card span {{ color: var(--muted); font-size: 13px; }}
    .pool-list {{ display: flex; flex-direction: column; gap: 10px; }}
    .pool-row {{
      background: #12151c;
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 12px 14px;
    }}
    .pool-row-head {{
      display: flex;
      justify-content: space-between;
      gap: 8px;
      margin-bottom: 6px;
      font-size: 13px;
    }}
    .pool-row-head span {{ color: var(--muted); }}
    .pool-row p {{ margin: 0 0 8px; font-size: 14px; line-height: 1.4; }}
    .pool-row-meta {{
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      font-size: 12px;
      color: var(--muted);
    }}
    .stats-page {{ max-width: 720px; padding: 2.5rem 0; }}
    .stats-page h2 {{
      margin: 0 0 2rem;
      font-size: 22px;
      font-weight: 600;
    }}
    .stats-grid {{
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 2rem;
      text-align: center;
    }}
    .stat-value {{ font-size: 4.5rem; font-weight: 600; line-height: 1; }}
    .stat-label {{ color: var(--muted); margin-top: 0.75rem; font-size: 14px; line-height: 1.4; }}
    .stat-delta {{ color: var(--green); font-size: 0.875rem; margin-top: 0.5rem; }}
    .stat-delta.zero {{ color: var(--muted); }}
    .stats-footer {{ text-align: center; color: var(--muted); margin-top: 3rem; font-size: 0.85rem; }}
    .phrase-page {{
      padding: 2px 0 4px;
    }}
    .phrase-hero {{
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 16px;
      margin-bottom: 18px;
      padding: 4px 0 14px;
      border-bottom: 1px solid var(--border);
    }}
    .phrase-hero p {{
      margin: 0;
      max-width: 620px;
      color: var(--muted);
      font-size: 15px;
      line-height: 1.5;
    }}
    .phrase-hero form {{ margin: 0; flex: 0 0 auto; }}
    .phrase-hero button {{ width: auto; min-width: 180px; }}
    .phrase-keys {{ margin-top: 4px !important; font-size: 13px !important; }}
    .frequency-lab {{
      margin: 0 0 20px;
      padding: 16px;
      background: #10131a;
      border: 1px solid var(--border);
      border-radius: 10px;
    }}
    .frequency-lab-head {{
      display: flex;
      justify-content: space-between;
      gap: 16px;
      margin-bottom: 14px;
    }}
    .frequency-lab-head h2 {{
      margin: 0 0 6px;
      font-size: 20px;
      line-height: 1.2;
    }}
    .frequency-lab-head p {{
      margin: 0;
      max-width: 760px;
      color: var(--muted);
      font-size: 14px;
      line-height: 1.45;
    }}
    .freq-level-nav {{
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 10px;
      margin-bottom: 14px;
    }}
    .freq-level-card {{
      display: grid;
      grid-template-columns: 1fr auto;
      gap: 3px 10px;
      align-items: baseline;
      padding: 12px 14px;
      color: var(--text);
      text-decoration: none;
      background: #12151c;
      border: 1px solid var(--border);
      border-radius: 8px;
    }}
    .freq-level-card span {{ font-weight: 800; }}
    .freq-level-card strong {{ font-size: 18px; }}
    .freq-level-card small {{
      grid-column: 1 / -1;
      color: var(--muted);
      font-size: 12px;
    }}
    .freq-level-card.easy {{ border-color: rgba(80, 200, 140, 0.42); }}
    .freq-level-card.medium {{ border-color: rgba(110, 168, 254, 0.48); }}
    .freq-level-card.hard {{ border-color: rgba(244, 162, 97, 0.5); }}
    .freq-levels {{
      display: grid;
      gap: 12px;
    }}
    .freq-level-section {{
      background: #12151c;
      border: 1px solid var(--border);
      border-radius: 10px;
      overflow: hidden;
    }}
    .freq-level-section > summary {{
      cursor: pointer;
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      gap: 12px;
      padding: 14px 16px;
      color: var(--text);
      font-weight: 800;
    }}
    .freq-level-section > summary small {{
      color: var(--muted);
      font-size: 12px;
      font-weight: 600;
    }}
    .freq-case-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
      gap: 12px;
      padding: 0 16px 16px;
    }}
    .freq-case-card {{
      display: flex;
      flex-direction: column;
      gap: 10px;
      padding: 14px;
      background: #0f1218;
      border: 1px solid var(--border);
      border-radius: 8px;
    }}
    .freq-case-card.easy {{ border-color: rgba(80, 200, 140, 0.35); }}
    .freq-case-card.medium {{ border-color: rgba(110, 168, 254, 0.35); }}
    .freq-case-card.hard {{ border-color: rgba(244, 162, 97, 0.42); }}
    .freq-case-head {{
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 12px;
    }}
    .freq-badge {{
      display: inline-block;
      margin-bottom: 8px;
      padding: 4px 7px;
      border-radius: 999px;
      background: #8fbafe;
      color: #08111d;
      font-size: 11px;
      font-weight: 800;
      line-height: 1;
    }}
    .freq-badge.easy {{ background: #6ed7a5; }}
    .freq-badge.hard {{ background: #f4a261; }}
    .freq-case-card h3 {{
      margin: 0;
      font-size: 20px;
      line-height: 1.12;
    }}
    .freq-counts {{
      display: flex;
      gap: 8px;
      flex: 0 0 auto;
    }}
    .freq-counts span {{
      display: grid;
      min-width: 70px;
      padding: 8px;
      background: #151a23;
      border: 1px solid var(--border);
      border-radius: 8px;
      color: var(--muted);
      font-size: 11px;
    }}
    .freq-counts strong {{
      color: var(--text);
      font-size: 20px;
      line-height: 1.1;
    }}
    .freq-counts small {{
      color: var(--muted);
      font-size: 10px;
      line-height: 1.2;
      overflow-wrap: anywhere;
    }}
    .freq-why {{
      margin: 0;
      color: #c8d1de;
      font-size: 13px;
      line-height: 1.45;
    }}
    .freq-examples {{
      display: grid;
      gap: 9px;
      margin: 0;
      padding: 0;
      list-style: none;
    }}
    .freq-examples li {{
      padding: 10px;
      background: #151a23;
      border-radius: 8px;
    }}
    .freq-example-source {{
      margin-bottom: 6px;
      color: var(--accent);
      font-size: 12px;
      font-weight: 800;
    }}
    .freq-context {{
      margin: 0 0 4px;
      font-size: 12px;
      line-height: 1.35;
    }}
    .freq-context.muted {{ color: var(--muted); }}
    .freq-context.zh {{ color: #c8d1de; }}
    .freq-target {{
      margin: 6px 0;
      color: var(--text);
      font-size: 15px;
      font-weight: 800;
      line-height: 1.3;
    }}
    .phrase-level-nav {{
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 10px;
      margin: 0 0 14px;
    }}
    .phrase-level-chip {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      padding: 12px 14px;
      color: var(--text);
      text-decoration: none;
      background: #12151c;
      border: 1px solid var(--border);
      border-radius: 8px;
      font-weight: 700;
    }}
    .phrase-level-chip small {{
      color: var(--muted);
      font-size: 12px;
    }}
    .phrase-level-chip.easy {{ border-color: rgba(80, 200, 140, 0.42); }}
    .phrase-level-chip.medium {{ border-color: rgba(110, 168, 254, 0.48); }}
    .phrase-level-chip.hard {{ border-color: rgba(244, 162, 97, 0.5); }}
    .phrase-levels {{
      display: grid;
      gap: 14px;
    }}
    .phrase-level-section {{
      background: #10131a;
      border: 1px solid var(--border);
      border-radius: 10px;
      overflow: hidden;
    }}
    .phrase-level-section > summary {{
      cursor: pointer;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 15px 16px;
      font-size: 18px;
      font-weight: 800;
      color: var(--text);
    }}
    .phrase-level-section > summary small {{
      color: var(--muted);
      font-size: 12px;
      font-weight: 700;
    }}
    .phrase-level-section > p {{
      margin: -4px 16px 14px;
      color: var(--muted);
      font-size: 14px;
      line-height: 1.45;
    }}
    .phrase-level-section[open] {{
      border-color: rgba(110, 168, 254, 0.34);
    }}
    .phrase-level-section[open] > .phrase-episodes {{
      padding: 0 16px 16px;
    }}
    .phrase-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
      gap: 14px;
    }}
    .phrase-episodes {{
      display: grid;
      gap: 12px;
    }}
    .phrase-episode {{
      background: #12151c;
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 0;
      overflow: hidden;
    }}
    .phrase-episode summary {{
      cursor: pointer;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 14px 16px;
      font-weight: 700;
      color: var(--text);
    }}
    .phrase-episode summary small {{
      color: var(--muted);
      font-size: 12px;
      font-weight: 600;
    }}
    .phrase-episode[open] {{
      border-color: rgba(110, 168, 254, 0.45);
    }}
    .phrase-episode[open] .phrase-grid {{
      padding: 0 16px 16px;
    }}
    .phrase-card {{
      background: #12151c;
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 10px;
    }}
    .phrase-card.easy {{ border-color: rgba(80, 200, 140, 0.35); }}
    .phrase-card.medium {{ border-color: rgba(110, 168, 254, 0.35); }}
    .phrase-card.hard {{ border-color: rgba(244, 162, 97, 0.42); }}
    .phrase-card-top {{
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 10px;
    }}
    .phrase-scene {{
      color: var(--accent);
      font-size: 12px;
      font-weight: 700;
      letter-spacing: 0.04em;
    }}
    .phrase-level-badge {{
      flex: 0 0 auto;
      padding: 4px 7px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 800;
      line-height: 1;
      color: #08111d;
      background: #8fbafe;
    }}
    .phrase-level-badge.easy {{ background: #6ed7a5; }}
    .phrase-level-badge.hard {{ background: #f4a261; }}
    .phrase-card h2 {{
      margin: 0;
      font-size: 24px;
      line-height: 1.1;
    }}
    .phrase-zh {{
      margin: -2px 0 2px;
      color: var(--muted);
      font-size: 14px;
    }}
    .phrase-level-reason {{
      margin: -2px 0 0;
      color: #aeb8c5;
      font-size: 12px;
      line-height: 1.35;
    }}
    .phrase-context {{
      margin: 2px 0 4px;
      padding-left: 20px;
      color: #d7dee8;
      font-size: 13px;
      line-height: 1.45;
    }}
    .phrase-context li {{
      margin: 0 0 4px;
    }}
    .phrase-play {{
      margin-top: auto;
    }}
    @media (max-width: 800px) {{
      .summary {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
      .marks-summary {{ grid-template-columns: 1fr; }}
      .pool-summary {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
      .pool-queue-grid {{ grid-template-columns: 1fr; }}
      .freq-level-nav {{ grid-template-columns: 1fr; }}
      .freq-case-grid {{ grid-template-columns: 1fr; }}
      .freq-case-head {{ flex-direction: column; }}
      .phrase-level-nav {{ grid-template-columns: 1fr; }}
      .phrase-grid {{ grid-template-columns: 1fr; }}
      .board-settings {{ justify-content: stretch; }}
      .subtitle-mode-form {{ width: 100%; }}
      .seg-option {{ flex: 1; }}
      .seg-option span {{ width: 100%; }}
    }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="toolbar">
      <div>
        <h1>{html.escape(pool["title_zh"])}</h1>
        <div class="subtitle">{html.escape(pool["title"])} · 本地学习看板</div>
      </div>
      <div class="toolbar-actions">
        <form class="pool-select-form" method="get" action="/">
          <input type="hidden" name="tab" value="{html.escape(active_tab)}">
          <label for="pool-select">当前季</label>
          <select id="pool-select" name="pool" onchange="this.form.submit()">
            {''.join(pool_options)}
          </select>
        </form>
        <a href="{refresh_href}">刷新</a>
      </div>
    </div>
    <nav class="tabs">
      <a class="tab {feed_active}" href="/?tab=feed">今日推荐</a>
      <a class="tab {phrase_active}" href="/?tab=phrase">Phrase Loop</a>
      <a class="tab {progress_active}" href="/?tab=progress">学习数据</a>
      <a class="tab {board_active}" href="/?tab=board">播放看板</a>
      <a class="tab {marks_active}" href="/?tab=marks">标记</a>
    </nav>
    <section class="tab-panel{feed_hidden}" id="tab-feed">
      {render_feed_section(
        pool_id,
        feed,
        pool_data,
        due_count,
        feed_view=feed_view,
        feed_queue=feed_queue,
        feed_part=feed_part,
        feed_msg=feed_msg,
        feed_playing=feed_playing,
      )}
    </section>
    <section class="tab-panel{phrase_hidden}" id="tab-phrase">
      {render_phrase_loop_section(pool_id)}
    </section>
    <section class="tab-panel{progress_hidden}" id="tab-progress">
      {render_simple_stats_section(simple_stats)}
    </section>
    <section class="tab-panel{board_hidden}" id="tab-board">
      {render_board_section(stats, summary, subtitle_mode=subtitle_mode)}
    </section>
    <section class="tab-panel{marks_hidden}" id="tab-marks">
      {render_marks_section(marks_view, active_ep=marks_ep, active_part=marks_part)}
    </section>
  </div>
</body>
</html>"""


def launch_play(
    pool_id: str,
    episode_num: int,
    start: float | None = None,
    end: float | None = None,
    *,
    feed_mode: bool = False,
    feed_id: str | None = None,
    clip_index: int | None = None,
    phrase_loop=None,
    subtitle_mode: str | None = None,
) -> None:
    cmd = [sys.executable, str(PLAY_SCRIPT), "--pool", pool_id, "--episode", str(episode_num)]
    if subtitle_mode is not None:
        cmd.extend(["--subtitle-mode", normalize_subtitle_mode(subtitle_mode)])
    if start is not None:
        cmd.extend(["--start", str(start)])
    if end is not None:
        cmd.extend(["--end", str(end)])
    if feed_mode:
        cmd.append("--feed")
    if feed_id:
        cmd.extend(["--feed-id", feed_id])
    if clip_index is not None:
        cmd.extend(["--clip-index", str(clip_index)])
    if phrase_loop is not None:
        cmd.extend(
            [
                "--phrase-loop",
                "--phrase-loop-start",
                str(phrase_loop.loop_start),
                "--phrase-loop-end",
                str(phrase_loop.loop_end),
                "--phrase-focus-start",
                str(phrase_loop.focus_start),
                "--phrase-focus-end",
                str(phrase_loop.focus_end),
                "--phrase-text",
                phrase_loop.phrase,
            ]
        )
    subprocess.Popen(cmd, cwd=str(PROJECT_ROOT), start_new_session=True)


def launch_feed_clip(pool_id: str, feed: Feed, clip: Clip, clip_index: int) -> None:
    launch_play(
        pool_id,
        clip.episode_num,
        clip.start_sec,
        clip.end_sec,
        feed_mode=True,
        feed_id=feed.feed_id,
        clip_index=clip_index,
        subtitle_mode=load_subtitle_mode(),
    )


def launch_feed_all(pool_id: str, *, subtitle_mode: str | None = None) -> str:
    """Start sequential feed playback. Returns a status token for the dashboard."""
    reap_background_processes()
    if feed_playback_running():
        focus_mpv_window()
        return "already_running"

    PLAY_FEED_LOG.parent.mkdir(parents=True, exist_ok=True)
    log_handle = PLAY_FEED_LOG.open("a", encoding="utf-8")
    log_handle.write(f"\n--- play_feed start pool={pool_id} ---\n")
    log_handle.flush()
    proc = subprocess.Popen(
        [
            sys.executable,
            str(PLAY_FEED_SCRIPT),
            "--pool",
            pool_id,
            "--subtitle-mode",
            normalize_subtitle_mode(subtitle_mode or load_subtitle_mode()),
        ],
        cwd=str(PROJECT_ROOT),
        start_new_session=True,
        stdout=log_handle,
        stderr=subprocess.STDOUT,
    )
    track_background_process(proc, label="play_feed", log_path=PLAY_FEED_LOG)
    log_handle.close()

    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return "failed"
        if feed_playback_running() or wait_feed_mpv_ipc(FEED_MPV_IPC, timeout=0.05):
            return "started"
        time.sleep(0.05)
    return "started" if proc.poll() is None else "failed"


def launch_phrase_feed(pool_id: str, *, start_slug: str | None = None) -> str:
    PLAY_PHRASE_FEED_LOG.parent.mkdir(parents=True, exist_ok=True)
    log_handle = PLAY_PHRASE_FEED_LOG.open("a", encoding="utf-8")
    log_handle.write(f"\n--- play_phrase_feed start pool={pool_id} start_slug={start_slug or ''} ---\n")
    log_handle.flush()
    cmd = [sys.executable, str(PLAY_PHRASE_FEED_SCRIPT), "--pool", pool_id]
    if start_slug:
        cmd.extend(["--start-slug", start_slug])
    proc = subprocess.Popen(
        cmd,
        cwd=str(PROJECT_ROOT),
        start_new_session=True,
        stdout=log_handle,
        stderr=subprocess.STDOUT,
    )
    log_handle.close()
    time.sleep(0.2)
    if proc.poll() is not None:
        return "failed"
    return "started"


def _launch_unplayed_feed(pool_id: str, *, subtitle_mode: str | None = None) -> str:
    return launch_feed_all(pool_id, subtitle_mode=subtitle_mode)


def start_or_continue_feed(pool_id: str, *, subtitle_mode: str | None = None) -> str:
    """State-machine entrypoint for the dashboard's primary review button."""
    feed = load_current_feed(pool_id)
    progress = compute_today_progress(pool_id, feed)
    use_unplayed_wrapper = False
    if feed is None or progress.state == "not_started":
        feed = build_today_feed(pool_id)
        use_unplayed_wrapper = True
    elif progress.state == "goal_done":
        feed = append_extra(pool_id)

    if use_unplayed_wrapper:
        return _launch_unplayed_feed(pool_id, subtitle_mode=subtitle_mode)
    if not feed:
        return "empty"
    with connect() as conn:
        if not feed_unplayed_items(conn, feed):
            return "empty"
    return launch_feed_all(pool_id, subtitle_mode=subtitle_mode)


def make_handler(pool_id: str):
    class Handler(BaseHTTPRequestHandler):
        def current_pool_id(self, params: dict[str, list[str]] | None = None) -> str:
            requested = None
            if params:
                requested = params.get("pool", [None])[0]
            if not requested:
                cookie = SimpleCookie(self.headers.get("Cookie", ""))
                morsel = cookie.get(DASHBOARD_POOL_COOKIE)
                requested = morsel.value if morsel else None
            return valid_pool_id(requested, pool_id)

        def send_dashboard_headers(self, body: bytes, current_pool: str) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header(
                "Set-Cookie",
                f"{DASHBOARD_POOL_COOKIE}={current_pool}; Path=/; SameSite=Lax",
            )
            self.end_headers()

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path not in {"/", "/index.html"}:
                self.send_error(404)
                return
            params = parse_qs(parsed.query)
            current_pool = self.current_pool_id(params)
            tab = params.get("tab", ["feed"])[0]
            feed_msg = params.get("feed_msg", [None])[0]
            feed_view = "clips"
            feed_queue: str | None = None
            feed_part = 1
            marks_ep: int | None = None
            marks_part = 1
            if tab == "feed":
                feed_view = params.get("view", ["clips"])[0]
                if feed_view not in {"clips", "pool"}:
                    feed_view = "clips"
                feed_queue = params.get("queue", [None])[0]
                if feed_queue not in {"urgent", "due", "near_due"}:
                    feed_queue = None
                try:
                    feed_part = max(1, int(params.get("part", ["1"])[0]))
                except ValueError:
                    feed_part = 1
            if tab == "marks":
                ep_raw = params.get("ep", [None])[0]
                if ep_raw not in (None, ""):
                    try:
                        marks_ep = int(ep_raw)
                    except ValueError:
                        marks_ep = None
                part_raw = params.get("part", ["1"])[0]
                try:
                    marks_part = max(1, int(part_raw))
                except ValueError:
                    marks_part = 1
            body = render_dashboard(
                current_pool,
                active_tab=tab,
                feed_msg=feed_msg,
                feed_view=feed_view,
                feed_queue=feed_queue,
                feed_part=feed_part,
                marks_ep=marks_ep,
                marks_part=marks_part,
            ).encode("utf-8")
            self.send_dashboard_headers(body, current_pool)
            self.wfile.write(body)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length).decode("utf-8")
            params = parse_qs(body)
            current_pool = self.current_pool_id(params)

            feed_msg: str | None = None
            if parsed.path == "/playback/subtitle-mode":
                save_subtitle_mode(params.get("subtitle_mode", ["english"])[0])
            elif parsed.path in {"/play", "/marks/play"}:
                episode = int(params.get("episode", ["0"])[0])
                start_raw = params.get("start", [None])[0]
                start = float(start_raw) if start_raw not in (None, "") else None
                launch_play(current_pool, episode, start=start, subtitle_mode=load_subtitle_mode())
            elif parsed.path == "/feed/play":
                index = int(params.get("index", ["0"])[0])
                feed = ensure_current_feed(current_pool)
                if 0 <= index < len(feed.clips):
                    launch_feed_clip(current_pool, feed, feed.clips[index], index)
            elif parsed.path == "/feed/play-all":
                feed_msg = start_or_continue_feed(current_pool, subtitle_mode=load_subtitle_mode())
            elif parsed.path == "/feed/daily-goal":
                try:
                    goal = int(params.get("goal", ["30"])[0])
                except ValueError:
                    goal = 30
                with connect() as conn:
                    set_daily_goal(conn, current_pool, goal)
                    conn.commit()
                regenerate_current_feed(current_pool)
            elif parsed.path == "/phrase/play":
                slug = params.get("slug", [""])[0]
                phrase = phrase_loop_by_slug(current_pool, slug)
                if phrase is None:
                    self.send_error(404)
                    return
                feed_msg = launch_phrase_feed(current_pool, start_slug=slug)
            elif parsed.path == "/phrase/play-all":
                feed_msg = launch_phrase_feed(current_pool)
            else:
                self.send_error(404)
                return

            location_extra = ""
            if parsed.path in {"/play", "/playback/subtitle-mode"}:
                redirect_tab = "board"
            elif parsed.path == "/marks/play":
                redirect_tab = "marks"
                ep_play = params.get("episode", [None])[0]
                if ep_play:
                    location_extra = f"&ep={ep_play}"
            elif parsed.path in {"/phrase/play", "/phrase/play-all"}:
                redirect_tab = "phrase"
            else:
                redirect_tab = "feed"
            location = f"/?tab={redirect_tab}{location_extra}"
            if feed_msg:
                location += f"&feed_msg={feed_msg}"
            self.send_response(303)
            self.send_header("Location", location)
            self.send_header(
                "Set-Cookie",
                f"{DASHBOARD_POOL_COOKIE}={current_pool}; Path=/; SameSite=Lax",
            )
            self.end_headers()

        def log_message(self, format: str, *args) -> None:
            return

    return Handler


def serve(pool_id: str, port: int, open_browser: bool) -> int:
    init_db()
    handler = make_handler(pool_id)
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    url = f"http://127.0.0.1:{port}/"
    print(f"Dashboard running at {url}")
    print("Click an episode card to launch mpv.")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="English Player dashboard")
    parser.add_argument("--pool", default="bcs-s04")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-open", action="store_true")
    args = parser.parse_args()
    return serve(args.pool, args.port, open_browser=not args.no_open)


if __name__ == "__main__":
    raise SystemExit(main())
