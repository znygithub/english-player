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
from urllib.parse import parse_qs, unquote, urlparse

from db import connect, episode_stats, init_db, set_daily_goal, summary_stats
from mobile_api import (
    apply_mobile_sync,
    build_mobile_pool_manifest,
    build_mobile_pools_payload,
    resolve_mobile_video_path,
    resolve_prep_guide_path,
)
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
from training import load_sentence_chinese, load_training_items, record_training_attempt
from training_media import ensure_training_clip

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


def render_training_section(pool_id: str, items: list[dict], *, feed=None) -> str:
    if len(items) < 3:
        feed_count = len(getattr(feed, "clips", []) or [])
        if feed is not None and feed_count == 0:
            title = "今日推荐暂时没有可训练的内容"
            description = "训练会直接使用今日推荐队列。今天尚未生成可播放的推荐片段，所以暂时没有题目。"
        else:
            title = "再听一点，就能开始训练"
            description = "训练题只使用今日推荐或你已经标记、回听、复习过的台词。先去看一会儿内容，留下至少 3 句学习记录。"
        return """
        <div class="training-empty">
          <div class="training-empty-icon">◌</div>
          <h2>__TITLE__</h2>
          <p>__DESCRIPTION__</p>
          <a href="/?tab=board">去看新内容</a>
        </div>
        """.replace("__TITLE__", html.escape(title)).replace("__DESCRIPTION__", html.escape(description))

    payload = json.dumps(items, ensure_ascii=False).replace("</", "<\\/")
    pool_payload = json.dumps(pool_id, ensure_ascii=False)
    template = r"""
    <div class="training-shell">
      <header class="training-topbar">
        <div class="training-progress-track" aria-label="关卡进度">
          <div class="training-progress-fill" id="training-progress-fill"></div>
        </div>
        <div class="training-stat hearts" title="本局红心"><span>♥</span><strong id="training-hearts">3</strong></div>
        <div class="training-stat streak" title="连续训练"><span>🔥</span><strong id="training-streak">0</strong></div>
        <div class="training-stat xp" title="累计经验"><span>✦</span><strong id="training-xp">0</strong></div>
      </header>

      <main class="training-stage" id="training-stage">
        <section class="training-welcome" id="training-welcome">
          <div class="training-orbit"><span>▶</span></div>
          <p class="training-eyebrow">基于你听过的内容</p>
          <h2>把“好像听懂了”<br>练成“我真的会了”</h2>
          <p class="training-intro">每组 10 道小题 · 约 6 分钟<br>听辨原句、补全原句、重组表达</p>
          <div class="training-preview-stats">
            <div><strong>__COUNT__</strong><span>句可训练</span></div>
            <div><strong>3</strong><span>种题型</span></div>
            <div><strong>+10</strong><span>每题 XP</span></div>
          </div>
          <button class="training-primary" id="training-start" type="button">开始今天的训练</button>
          <p class="training-footnote">严格按照复习列表优先级，全部来自当前季的真实台词</p>
        </section>

        <section class="training-question" id="training-question" hidden>
          <div class="training-media-wrap">
            <video id="training-media" playsinline preload="auto" aria-label="无字幕原片"></video>
            <button class="training-media-loading" id="training-media-loading" type="button">正在载入原片…</button>
            <div class="training-media-badge">原片 · 无字幕</div>
            <button class="training-media-speed" id="training-media-speed" type="button" title="切换语速 (S)">1.0x</button>
            <button class="training-media-context" id="training-media-context" type="button" title="切换上下文 (C)">听更多上下文</button>
            <button class="training-media-replay" id="training-media-replay" type="button" title="重播原片 (R)">↻ 重播</button>
          </div>
          <div class="training-unlock-bar" id="training-unlock-bar">
            <span class="training-unlock-status" id="training-unlock-status">60秒内盲听 3 遍后，第 4 遍自动显示英字（当前 0/3）</span>
            <div class="training-unlock-actions">
              <button class="training-unlock-btn" id="training-unlock-slow" type="button">0.75x 慢速听</button>
              <button class="training-unlock-btn en" id="training-unlock-en" type="button" hidden>隐藏英文字幕</button>
              <button class="training-unlock-btn zh" id="training-unlock-zh" type="button" hidden>隐藏中文字幕</button>
            </div>
          </div>
          <div class="training-hint-box" id="training-hint-box" hidden>
            <div class="training-hint-en" id="training-hint-en" hidden></div>
            <div class="training-hint-zh" id="training-hint-zh" hidden></div>
          </div>
          <div class="training-source-row">
            <span class="training-question-count" id="training-question-count"></span>
            <span class="training-source" id="training-source"></span>
          </div>
          <p class="training-prompt" id="training-prompt"></p>
          <div class="training-quote" id="training-quote"></div>
          <div class="training-answer-area" id="training-answer-area"></div>
        </section>

        <section class="training-complete" id="training-complete" hidden>
          <div class="training-complete-badge">✓</div>
          <p class="training-eyebrow">今日训练完成</p>
          <h2>你把听过的内容<br>又变扎实了一点</h2>
          <div class="training-result-grid">
            <div><strong id="training-score">0/10</strong><span>答对</span></div>
            <div><strong id="training-earned">+0</strong><span>获得 XP</span></div>
            <div><strong id="training-final-streak">0 天</strong><span>连续训练</span></div>
          </div>
          <button class="training-primary" id="training-restart" type="button">再练一组</button>
          <a class="training-secondary-link" href="/?tab=feed">回到今日推荐</a>
        </section>
      </main>

      <aside class="training-feedback" id="training-feedback" hidden>
        <div class="training-feedback-copy">
          <div class="training-feedback-icon" id="training-feedback-icon"></div>
          <div>
            <strong id="training-feedback-title"></strong>
            <p id="training-feedback-detail"></p>
          </div>
        </div>
        <button class="training-next" id="training-next" type="button">继续</button>
      </aside>
    </div>

    <script>
    (() => {
      const items = __ITEMS__;
      const poolId = __POOL__;
      const groupSize = 10;
      let total = groupSize;
      const types = ["listen", "cloze", "order", "listen", "cloze"];
      const $ = (id) => document.getElementById(id);
      const shuffle = (values) => {
        const result = [...values];
        for (let i = result.length - 1; i > 0; i--) {
          const j = Math.floor(Math.random() * (i + 1));
          [result[i], result[j]] = [result[j], result[i]];
        }
        return result;
      };
      const storageKey = `english-player-training:${poolId}`;
      let saved = {};
      try { saved = JSON.parse(localStorage.getItem(storageKey) || "{}"); } catch (_) {}
      let session = [];
      let index = 0;
      let correct = 0;
      let hearts = 3;
      let locked = false;
      let current = null;
      let currentType = "listen";
      let currentMediaMode = "core";
      const speeds = [1, 0.85, 0.75];
      let playbackRate = speeds.includes(Number(saved.speed)) ? Number(saved.speed) : 1;
      const prefetchedUrls = new Set();
      let unlockState = null;
      let orderAnswer = [];
      const legacyCompleted = Math.ceil((saved.xp || 0) / (groupSize * 10)) * groupSize;
      let groupOffset = Number.isFinite(saved.nextOffset) ? saved.nextOffset : legacyCompleted;
      const sessionErrors = {};

      const wordTokens = (text) => text.match(/[A-Za-z]+(?:['’][A-Za-z]+)?|[0-9]+/g) || [];
      const comparable = (value) => value.toLowerCase().replace(/[’]/g, "'");
      const dayKey = (date) => {
        const y = date.getFullYear();
        const m = String(date.getMonth() + 1).padStart(2, "0");
        const d = String(date.getDate()).padStart(2, "0");
        return `${y}-${m}-${d}`;
      };
      const yesterdayKey = () => {
        const d = new Date(); d.setDate(d.getDate() - 1); return dayKey(d);
      };
      const mediaUrlFor = (item, useContext) => {
        const query = new URLSearchParams({
          episode: item.episode,
          start: useContext ? item.context_start : item.start,
          end: useContext ? item.context_end : item.end,
          pool: poolId
        });
        return `/training/media?${query.toString()}`;
      };
      const prefetchNextClip = () => {
        const nextItem = session[index + 1];
        if (!nextItem) return;
        const url = mediaUrlFor(nextItem, false);
        if (prefetchedUrls.has(url)) return;
        prefetchedUrls.add(url);
        fetch(url, { headers: { Range: "bytes=0-1023" } }).catch(() => {});
      };
      const applySpeed = () => {
        const video = $("training-media");
        if (video) video.playbackRate = playbackRate;
        const btn = $("training-media-speed");
        if (btn) btn.textContent = `${playbackRate.toFixed(playbackRate === 1 ? 1 : 2)}x`;
      };
      const UNLOCK_WINDOW_MS = 60000;
      const resetUnlockState = () => {
        unlockState = {
          listenTimes: [],
          enUnlocked: false,
          enShown: false,
          enShownAt: 0,
          zhUnlocked: false,
          zhShown: false,
          zhText: null,
          countedThisPass: false,
        };
        renderUnlockBar();
      };
      const pruneRecentListens = (now) => {
        if (!unlockState) return 0;
        unlockState.listenTimes = unlockState.listenTimes.filter(ts => (now - ts) <= UNLOCK_WINDOW_MS);
        return unlockState.listenTimes.length;
      };
      const renderUnlockBar = () => {
        if (!unlockState) return;
        const statusEl = $("training-unlock-status");
        const slowBtn = $("training-unlock-slow");
        const enBtn = $("training-unlock-en");
        const zhBtn = $("training-unlock-zh");
        const hintBox = $("training-hint-box");
        const hintEn = $("training-hint-en");
        const hintZh = $("training-hint-zh");

        slowBtn.hidden = unlockState.enUnlocked;
        enBtn.hidden = !unlockState.enUnlocked;
        zhBtn.hidden = !unlockState.zhUnlocked;

        const recent = pruneRecentListens(Date.now());
        if (!unlockState.enUnlocked) {
          statusEl.textContent = `60秒内盲听 3 遍后，第 4 遍自动显示英字（当前 ${Math.min(recent, 3)}/3）`;
        } else if (!unlockState.zhUnlocked) {
          enBtn.textContent = unlockState.enShown ? "隐藏英文字幕" : "显示英文字幕";
          statusEl.textContent = "已自动显示英文字幕 · 带着英字再重播 1 遍自动出中文";
        } else {
          enBtn.textContent = unlockState.enShown ? "隐藏英文字幕" : "显示英文字幕";
          zhBtn.textContent = unlockState.zhShown ? "隐藏中文字幕" : "显示中文字幕";
          statusEl.textContent = "已自动显示中英字幕";
        }

        hintEn.hidden = !unlockState.enShown;
        if (unlockState.enShown && current) hintEn.textContent = current.english;
        hintZh.hidden = !unlockState.zhShown;
        if (unlockState.zhShown) hintZh.textContent = unlockState.zhText || "加载中…";
        hintBox.hidden = !(unlockState.enShown || unlockState.zhShown);
      };
      const loadAndShowZh = async () => {
        if (!unlockState || !current) return;
        unlockState.enShown = true;
        unlockState.zhShown = true;
        renderUnlockBar();
        if (unlockState.zhText === null) {
          try {
            const q = new URLSearchParams({
              pool: poolId,
              episode_id: current.episode_id,
              sentence_idx: current.sentence_idx,
            });
            const res = await fetch(`/training/hint?${q.toString()}`);
            const data = await res.json();
            unlockState.zhText = data.chinese || "该句暂无中文字幕";
          } catch (_) {
            unlockState.zhText = "中文字幕加载失败";
          }
          renderUnlockBar();
        }
      };
      const recordClipListenPass = (fromReplay = false) => {
        if (!unlockState || unlockState.countedThisPass) return;
        const now = Date.now();
        if (fromReplay && unlockState.lastRecordAt && (now - unlockState.lastRecordAt) < 150) return;
        unlockState.countedThisPass = true;
        unlockState.lastRecordAt = now;
        pruneRecentListens(now);
        unlockState.listenTimes.push(now);
        const recent = unlockState.listenTimes.length;
        if (!unlockState.enUnlocked && recent >= 4) {
          unlockState.enUnlocked = true;
          unlockState.enShown = true;
          unlockState.enShownAt = now;
        } else if (unlockState.enUnlocked && unlockState.enShown && !unlockState.zhUnlocked && (fromReplay || (now - unlockState.enShownAt) >= 400)) {
          unlockState.zhUnlocked = true;
          loadAndShowZh();
          return;
        }
        renderUnlockBar();
      };
      const toggleEnHint = () => {
        if (!unlockState || !unlockState.enUnlocked) return;
        unlockState.enShown = !unlockState.enShown;
        if (!unlockState.enShown) unlockState.zhShown = false;
        renderUnlockBar();
      };
      const toggleZhHint = async () => {
        if (!unlockState || !unlockState.zhUnlocked || !current) return;
        if (unlockState.zhShown) {
          unlockState.zhShown = false;
          renderUnlockBar();
          return;
        }
        await loadAndShowZh();
      };
      const refreshStats = () => {
        $("training-hearts").textContent = hearts;
        $("training-xp").textContent = saved.xp || 0;
        $("training-streak").textContent = saved.streak || 0;
      };
      refreshStats();

      function begin() {
        if (!session.length) prepareSession();
        index = 0; correct = 0; hearts = 3; locked = false;
        $("training-welcome").hidden = true;
        $("training-complete").hidden = true;
        $("training-question").hidden = false;
        $("training-feedback").hidden = true;
        refreshStats();
        renderQuestion();
      }

      function renderQuestion() {
        locked = false;
        current = session[index];
        const type = types[index % types.length];
        currentType = type;
        $("training-progress-fill").style.width = `${(index / total) * 100}%`;
        $("training-question-count").textContent = `第 ${index + 1} 题 / ${total}`;
        $("training-source").textContent = `复习优先级 ${current.priority_rank} · ${current.source}`;
        $("training-feedback").hidden = true;
        $("training-next").hidden = false;
        $("training-answer-area").innerHTML = "";
        currentMediaMode = "core";
        $("training-media-context").textContent = "听更多上下文";
        resetUnlockState();
        playCurrentClip(false);
        prefetchNextClip();
        if (type === "listen") renderListening();
        if (type === "cloze") renderCloze();
        if (type === "order") renderOrder();
      }

      function playCurrentClip(useContext) {
        const video = $("training-media");
        const loading = $("training-media-loading");
        currentMediaMode = useContext ? "context" : "core";
        $("training-media-context").textContent = useContext ? "听核心句" : "听更多上下文";
        video.autoplay = true;
        loading.textContent = "正在载入原片…";
        loading.hidden = false;
        const mediaUrl = mediaUrlFor(current, useContext);
        if (video.getAttribute("src") !== mediaUrl) {
          video.pause();
          video.src = mediaUrl;
          video.load();
        }
        applySpeed();
        const play = video.play();
        if (play) play.catch(() => { loading.textContent = "点击画面开始播放"; });
      }

      function prepareSession() {
        if (groupOffset >= items.length) {
          items.sort((a, b) =>
            (sessionErrors[b.id] || 0) - (sessionErrors[a.id] || 0)
            || a.priority_rank - b.priority_rank
          );
          groupOffset = 0;
          saved.nextOffset = 0;
          localStorage.setItem(storageKey, JSON.stringify(saved));
        }
        session = items.slice(groupOffset, groupOffset + groupSize);
        total = session.length;
        current = session[0];
        const query = new URLSearchParams({
          episode: current.episode, start: current.start, end: current.end, pool: poolId
        });
        const video = $("training-media");
        video.src = `/training/media?${query.toString()}`;
        video.load();
      }

      function answerButton(label, onClick) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "training-option";
        button.textContent = label;
        button.addEventListener("click", () => onClick(button));
        return button;
      }

      function renderListening() {
        $("training-prompt").textContent = "哪一句是你刚刚听到的？";
        $("training-quote").innerHTML = '<span class="training-listening-cue">只看画面和听声音，然后选择原句</span>';
        const distractors = shuffle(items.filter(x => x.id !== current.id)).slice(0, 2);
        const choices = shuffle([current, ...distractors]);
        const grid = document.createElement("div"); grid.className = "training-options";
        choices.forEach(choice => grid.appendChild(answerButton(choice.english, button => grade(
          choice.id === current.id, button, current.english
        ))));
        $("training-answer-area").appendChild(grid);
      }

      function clozeWord(item) {
        const words = item.english.match(/[A-Za-z]+(?:['’][A-Za-z]+)?/g) || [];
        return [...words].sort((a, b) => b.length - a.length).find(w => w.length >= 4) || words[words.length - 1];
      }

      function renderCloze() {
        const missing = clozeWord(current);
        const escaped = missing.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
        $("training-prompt").textContent = "补全你听过的原句";
        $("training-quote").innerHTML = current.english.replace(new RegExp(escaped, "i"), '<span class="training-blank">&nbsp;</span>');
        const seenWords = new Set([comparable(missing)]);
        const others = [];
        for (const w of items.map(clozeWord).filter(Boolean)) {
          const key = comparable(w);
          if (!seenWords.has(key)) {
            seenWords.add(key);
            others.push(w);
          }
        }
        const choices = shuffle([missing, ...shuffle(others).slice(0, 3)]);
        const grid = document.createElement("div"); grid.className = "training-options compact";
        choices.forEach(choice => grid.appendChild(answerButton(choice, button => grade(
          comparable(choice) === comparable(missing), button, current.english
        ))));
        $("training-answer-area").appendChild(grid);
      }

      function renderOrder() {
        $("training-prompt").textContent = "按原来的顺序拼出这句台词";
        $("training-quote").innerHTML = '<span class="training-listening-cue">只根据刚才听到的内容排序</span>';
        const tokens = wordTokens(current.english);
        orderAnswer = [];
        const answerZone = document.createElement("div"); answerZone.className = "training-order-answer";
        answerZone.setAttribute("aria-label", "你的答案");
        const bank = document.createElement("div"); bank.className = "training-word-bank";
        const renderTokens = () => {
          answerZone.innerHTML = ""; bank.innerHTML = "";
          orderAnswer.forEach((entry, answerIndex) => {
            const button = answerButton(entry.token, () => { orderAnswer.splice(answerIndex, 1); renderTokens(); });
            button.className = "training-word selected"; answerZone.appendChild(button);
          });
          shuffled.forEach((entry) => {
            if (orderAnswer.includes(entry)) return;
            const button = answerButton(entry.token, () => { orderAnswer.push(entry); renderTokens(); });
            button.className = "training-word"; bank.appendChild(button);
          });
        };
        const shuffled = shuffle(tokens.map((token, tokenIndex) => ({ token, tokenIndex })));
        const check = document.createElement("button"); check.type = "button"; check.className = "training-check"; check.textContent = "检查答案";
        check.addEventListener("click", () => {
          if (orderAnswer.length !== tokens.length || locked) return;
          const submitted = orderAnswer.map(entry => comparable(entry.token));
          const expected = tokens.map(token => comparable(token));
          grade(submitted.every((token, i) => token === expected[i]), check, current.english);
        });
        renderTokens();
        $("training-answer-area").append(answerZone, bank, check);
      }

      function grade(isCorrect, selected, english) {
        if (locked) return;
        locked = true;
        if (isCorrect) {
          correct += 1;
          saved.xp = (saved.xp || 0) + 10;
          selected.classList.add("correct");
          $("training-feedback").className = "training-feedback correct";
          $("training-feedback-icon").textContent = "✓";
          $("training-feedback-title").textContent = index > 0 && correct === index + 1 ? "连击！" : "答对了";
          $("training-next").hidden = true;
        } else {
          hearts = Math.max(0, hearts - 1);
          sessionErrors[current.id] = (sessionErrors[current.id] || 0) + 1;
          selected.classList.add("wrong");
          $("training-feedback").className = "training-feedback wrong";
          $("training-feedback-icon").textContent = "×";
          $("training-feedback-title").textContent = "差一点，记住这句";
        }
        localStorage.setItem(storageKey, JSON.stringify(saved));
        const gradeBody = new URLSearchParams({
          pool: poolId,
          episode_id: current.episode_id,
          sentence_idx: current.sentence_idx,
          question_type: currentType,
          is_correct: isCorrect ? "1" : "0"
        });
        fetch("/training/grade", { method: "POST", body: gradeBody }).catch(() => {});
        refreshStats();
        $("training-feedback-detail").textContent = english;
        $("training-feedback").hidden = false;
        $("training-feedback").scrollIntoView({ behavior: "smooth", block: "nearest" });
        if (isCorrect) window.setTimeout(advanceQuestion, 700);
      }

      function advanceQuestion() {
        index += 1;
        index >= total ? finish() : renderQuestion();
      }

      function finish() {
        const today = dayKey(new Date());
        if (saved.lastDay !== today) {
          saved.streak = saved.lastDay === yesterdayKey() ? (saved.streak || 0) + 1 : 1;
          saved.lastDay = today;
        }
        saved.nextOffset = groupOffset + total;
        localStorage.setItem(storageKey, JSON.stringify(saved));
        $("training-progress-fill").style.width = "100%";
        $("training-question").hidden = true;
        $("training-feedback").hidden = true;
        $("training-complete").hidden = false;
        $("training-score").textContent = `${correct}/${total}`;
        $("training-earned").textContent = `+${correct * 10}`;
        $("training-final-streak").textContent = `${saved.streak} 天`;
        refreshStats();
      }

      $("training-start").addEventListener("click", begin);
      $("training-restart").addEventListener("click", () => {
        groupOffset = Number.isFinite(saved.nextOffset) ? saved.nextOffset : groupOffset + total;
        session = [];
        begin();
      });
      $("training-next").addEventListener("click", advanceQuestion);
      $("training-media").addEventListener("playing", () => $("training-media-loading").hidden = true);
      $("training-media").addEventListener("waiting", () => {
        if ($("training-media").ended) return;
        $("training-media-loading").textContent = "正在载入原片…";
        $("training-media-loading").hidden = false;
      });
      $("training-media").addEventListener("ended", () => {
        $("training-media-loading").hidden = true;
        recordClipListenPass();
        if (unlockState) unlockState.countedThisPass = false;
      });
      $("training-media").addEventListener("play", () => {
        const video = $("training-media");
        if (unlockState && video.currentTime < 0.25) {
          const now = Date.now();
          if (!unlockState.lastRecordAt || (now - unlockState.lastRecordAt) >= 350) {
            unlockState.countedThisPass = false;
            if (unlockState.enUnlocked && unlockState.enShown && !unlockState.zhUnlocked) {
              recordClipListenPass(true);
            }
          }
        }
      });
      $("training-media").addEventListener("error", () => {
        $("training-media-loading").textContent = "片段加载失败，可以继续答题";
        $("training-media-loading").hidden = false;
      });
      $("training-media-loading").addEventListener("click", () => $("training-media").play());
      $("training-media-speed").addEventListener("click", () => {
        const nextIdx = (speeds.indexOf(playbackRate) + 1) % speeds.length;
        playbackRate = speeds[nextIdx];
        saved.speed = playbackRate;
        localStorage.setItem(storageKey, JSON.stringify(saved));
        applySpeed();
      });
      $("training-media-context").addEventListener("click", () => {
        playCurrentClip(currentMediaMode !== "context");
      });
      $("training-media-replay").addEventListener("click", () => {
        const video = $("training-media");
        if (unlockState) unlockState.countedThisPass = false;
        recordClipListenPass(true);
        video.currentTime = 0;
        applySpeed();
        video.play();
      });
      $("training-unlock-slow").addEventListener("click", () => {
        const video = $("training-media");
        playbackRate = 0.75;
        saved.speed = playbackRate;
        localStorage.setItem(storageKey, JSON.stringify(saved));
        if (unlockState) unlockState.countedThisPass = false;
        recordClipListenPass(true);
        video.currentTime = 0;
        applySpeed();
        video.play();
      });
      $("training-unlock-en").addEventListener("click", toggleEnHint);
      $("training-unlock-zh").addEventListener("click", toggleZhHint);
      document.addEventListener("keydown", (event) => {
        if ($("training-question").hidden) return;
        if (event.metaKey || event.ctrlKey || event.altKey) return;
        const tag = (event.target && event.target.tagName) || "";
        if (tag === "INPUT" || tag === "TEXTAREA") return;
        const key = event.key.toLowerCase();
        if (key === "r") {
          event.preventDefault();
          $("training-media-replay").click();
        } else if (key === "f") {
          event.preventDefault();
          toggleEnHint();
        } else if (key === "g") {
          event.preventDefault();
          toggleZhHint();
        } else if (event.code === "Space") {
          event.preventDefault();
          const video = $("training-media");
          if (video.paused) { applySpeed(); video.play(); } else { video.pause(); }
        } else if (key === "c") {
          event.preventDefault();
          $("training-media-context").click();
        } else if (key === "s") {
          event.preventDefault();
          $("training-media-speed").click();
        } else if (event.key === "Enter") {
          if (!$("training-feedback").hidden && !$("training-next").hidden) {
            event.preventDefault();
            $("training-next").click();
          } else {
            const checkBtn = document.querySelector("#training-answer-area .training-check");
            if (checkBtn) { event.preventDefault(); checkBtn.click(); }
          }
        } else if (!locked && ["1", "2", "3", "4"].includes(event.key)) {
          const opts = document.querySelectorAll("#training-answer-area .training-option");
          const target = opts[Number(event.key) - 1];
          if (target) { event.preventDefault(); target.click(); }
        }
      });
      applySpeed();
      prepareSession();
    })();
    </script>
    """
    return (
        template.replace("__ITEMS__", payload)
        .replace("__POOL__", pool_payload)
        .replace("__COUNT__", str(len(items)))
    )


def render_board_section(stats, summary, *, subtitle_mode: str, pool_id: str = "") -> str:
    resume_item = None
    watched_candidates = [
        item for item in stats
        if item.last_watched_at or (item.last_position_sec and item.last_position_sec > 1)
    ]
    if watched_candidates:
        resume_item = max(
            watched_candidates,
            key=lambda it: (it.last_watched_at or "", it.last_position_sec or 0.0),
        )
    elif stats:
        resume_item = stats[0]

    resume_html = ""
    if resume_item is not None:
        r_last = format_time(resume_item.last_position_sec) if resume_item.last_position_sec else "00:00"
        r_dur = format_time(resume_item.duration_sec) if resume_item.duration_sec else "?"
        r_label = "继续上次播放" if watched_candidates else "开始精听"
        resume_html = f"""
      <section class="board-settings" style="display:flex;align-items:center;justify-content:space-between;gap:14px;border:1px solid rgba(56,139,253,0.45);background:linear-gradient(90deg,rgba(56,139,253,0.16),rgba(22,27,34,0.92));padding:14px 16px;border-radius:14px;">
        <div style="min-width:0;">
          <div style="font-size:12px;color:#93c5fd;font-weight:600;margin-bottom:4px;">{r_label} · E{resume_item.episode_num:02d}</div>
          <div style="font-size:16px;font-weight:700;color:#f0f6fc;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">{html.escape(resume_item.title)}</div>
          <div style="font-size:12px;color:#8b949e;margin-top:3px;">上次 {r_last} / {r_dur} · {resume_item.progress_pct:.1f}%</div>
        </div>
        <form method="post" action="/play" style="margin:0;flex-shrink:0;">
          <input type="hidden" name="episode" value="{resume_item.episode_num}">
          <button type="submit" style="white-space:nowrap;padding:10px 18px;font-weight:600;">▶ {r_label}</button>
        </form>
      </section>"""

    cards = []
    for item in stats:
        progress_width = min(100, max(0, item.progress_pct))
        last = format_time(item.last_position_sec) if item.last_position_sec else "--:--"
        duration = format_time(item.duration_sec) if item.duration_sec else "?"
        has_prep = resolve_prep_guide_path(pool_id, item.episode_num) is not None
        prep_btn = (
            f'<a class="prep-btn" href="/prep/{html.escape(pool_id)}/{item.episode_num}">听前预习</a>'
            if has_prep
            else ""
        )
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
              <div class="card-actions">
                {prep_btn}
                <form method="post" action="/play">
                  <input type="hidden" name="episode" value="{item.episode_num}">
                  <button type="submit">播放本集</button>
                </form>
              </div>
            </article>
            """
        )
    return f"""
    <div class="tab-panel-inner">
      {resume_html}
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
        training_items = load_training_items(conn, pool_id, feed=feed)
    summary = summary_stats(stats)
    feed_playing = feed_playback_running()
    subtitle_mode = load_subtitle_mode()

    if active_tab not in {"feed", "training", "phrase", "board", "marks", "progress"}:
        active_tab = "feed"
    feed_active = "active" if active_tab == "feed" else ""
    training_active = "active" if active_tab == "training" else ""
    phrase_active = "active" if active_tab == "phrase" else ""
    board_active = "active" if active_tab == "board" else ""
    marks_active = "active" if active_tab == "marks" else ""
    progress_active = "active" if active_tab == "progress" else ""
    feed_hidden = "" if active_tab == "feed" else " hidden"
    training_hidden = "" if active_tab == "training" else " hidden"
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
    elif active_tab == "training":
        refresh_href = "/?tab=training"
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
    .card-actions {{
      display: flex;
      gap: 10px;
      align-items: stretch;
    }}
    .card-actions form {{ flex: 1; margin: 0; }}
    .prep-btn {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      padding: 12px 14px;
      border-radius: 12px;
      background: rgba(59, 130, 246, 0.14);
      border: 1px solid rgba(96, 165, 250, 0.35);
      color: #93c5fd;
      text-decoration: none;
      font-size: 14px;
      font-weight: 600;
      white-space: nowrap;
      transition: background 0.15s, border-color 0.15s;
    }}
    .prep-btn:hover {{
      background: rgba(59, 130, 246, 0.24);
      border-color: rgba(96, 165, 250, 0.55);
    }}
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
    .training-panel {{
      padding: 0;
      overflow: hidden;
      background:
        radial-gradient(circle at 50% 0%, rgba(74, 222, 128, 0.10), transparent 34%),
        #10141a;
      border-color: #2b3538;
    }}
    .training-welcome[hidden], .training-question[hidden],
    .training-complete[hidden], .training-feedback[hidden],
    .training-media-loading[hidden] {{ display: none; }}
    .training-shell {{ min-height: 650px; display: flex; flex-direction: column; }}
    .training-topbar {{
      display: grid;
      grid-template-columns: minmax(160px, 1fr) auto auto auto;
      align-items: center;
      gap: 20px;
      padding: 18px 28px;
      border-bottom: 1px solid rgba(255,255,255,.07);
    }}
    .training-progress-track {{ height: 12px; background: #252c31; border-radius: 999px; overflow: hidden; }}
    .training-progress-fill {{
      width: 0;
      height: 100%;
      border-radius: inherit;
      background: linear-gradient(90deg, #57d978, #92ee72);
      box-shadow: 0 0 16px rgba(87,217,120,.28);
      transition: width .35s ease;
    }}
    .training-stat {{ display: flex; align-items: center; gap: 6px; font-size: 17px; }}
    .training-stat strong {{ font-size: 14px; }}
    .training-stat.hearts span {{ color: #ff667d; }}
    .training-stat.streak span {{ filter: saturate(.8); }}
    .training-stat.xp span {{ color: #77c9ff; }}
    .training-stage {{
      flex: 1;
      width: min(720px, calc(100% - 40px));
      margin: 0 auto;
      padding: 54px 0 42px;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    .training-welcome, .training-complete {{ width: 100%; text-align: center; }}
    .training-orbit {{
      position: relative;
      display: grid;
      place-items: center;
      width: 92px;
      height: 92px;
      margin: 0 auto 26px;
      color: #101811;
      background: linear-gradient(145deg, #9bf07b, #50d677);
      border: 10px solid rgba(100,222,119,.13);
      outline: 1px solid rgba(106,229,127,.30);
      border-radius: 50%;
      font-size: 24px;
      box-shadow: 0 18px 48px rgba(54,196,94,.18);
    }}
    .training-orbit span {{ transform: translateX(2px); }}
    .training-eyebrow {{
      margin: 0 0 12px;
      color: #68df82;
      font-size: 12px;
      font-weight: 800;
      letter-spacing: .14em;
      text-transform: uppercase;
    }}
    .training-welcome h2, .training-complete h2 {{
      margin: 0;
      font-size: clamp(30px, 5vw, 46px);
      line-height: 1.14;
      letter-spacing: -.035em;
    }}
    .training-intro {{ margin: 18px 0 26px; color: #9aa7ad; font-size: 15px; line-height: 1.7; }}
    .training-preview-stats, .training-result-grid {{
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 10px;
      width: min(500px, 100%);
      margin: 0 auto 28px;
    }}
    .training-preview-stats div, .training-result-grid div {{
      padding: 15px 10px;
      background: rgba(255,255,255,.035);
      border: 1px solid rgba(255,255,255,.07);
      border-radius: 14px;
    }}
    .training-preview-stats strong, .training-result-grid strong {{ display: block; font-size: 20px; color: #f4f8f5; }}
    .training-preview-stats span, .training-result-grid span {{ display: block; margin-top: 3px; color: #859198; font-size: 11px; }}
    .training-primary {{
      width: min(360px, 100%);
      padding: 15px 24px;
      color: #0e1b12;
      background: linear-gradient(180deg, #86eb74, #5ad56f);
      border: 0;
      border-bottom: 4px solid #35a954;
      border-radius: 14px;
      font-size: 15px;
      font-weight: 850;
      letter-spacing: .02em;
      box-shadow: 0 12px 28px rgba(57,186,88,.16);
    }}
    .training-primary:hover {{ background: linear-gradient(180deg, #96f486, #69df7c); }}
    .training-primary:active {{ transform: translateY(2px); border-bottom-width: 2px; }}
    .training-footnote {{ margin: 14px 0 0; color: #6f7a80; font-size: 11px; }}
    .training-question {{ width: 100%; align-self: stretch; }}
    .training-media-wrap {{
      position: relative;
      width: 100%;
      aspect-ratio: 16 / 9;
      margin: -26px 0 24px;
      overflow: hidden;
      background: #050708;
      border: 1px solid #30393d;
      border-radius: 16px;
      box-shadow: 0 22px 55px rgba(0,0,0,.25);
    }}
    .training-media-wrap video {{ width: 100%; height: 100%; display: block; object-fit: contain; background: #050708; }}
    .training-media-loading {{
      position: absolute;
      inset: 0;
      display: grid;
      place-items: center;
      color: #aab5b0;
      background: radial-gradient(circle, #161d1a, #070a09 70%);
      border: 0;
      font-size: 13px;
      cursor: pointer;
      z-index: 3;
    }}
    .training-media-badge {{
      position: absolute;
      top: 12px;
      left: 12px;
      padding: 6px 9px;
      color: #d8e4dc;
      background: rgba(5,8,7,.75);
      border: 1px solid rgba(255,255,255,.16);
      border-radius: 999px;
      backdrop-filter: blur(8px);
      font-size: 10px;
      font-weight: 800;
      letter-spacing: .06em;
      pointer-events: none;
      z-index: 2;
    }}
    .training-media-speed {{
      position: absolute;
      right: 12px;
      top: 12px;
      width: auto;
      padding: 6px 11px;
      color: #eef7f0;
      background: rgba(5,8,7,.78);
      border: 1px solid rgba(255,255,255,.20);
      border-radius: 999px;
      backdrop-filter: blur(8px);
      font-size: 11px;
      font-weight: 800;
      font-variant-numeric: tabular-nums;
      z-index: 4;
    }}
    .training-media-replay {{
      position: absolute;
      right: 12px;
      bottom: 12px;
      width: auto;
      padding: 8px 12px;
      color: #eef7f0;
      background: rgba(5,8,7,.78);
      border: 1px solid rgba(255,255,255,.20);
      border-radius: 999px;
      backdrop-filter: blur(8px);
      font-size: 12px;
      font-weight: 800;
      z-index: 4;
    }}
    .training-media-context {{
      position: absolute;
      left: 12px;
      bottom: 12px;
      width: auto;
      padding: 8px 12px;
      color: #eef7f0;
      background: rgba(5,8,7,.78);
      border: 1px solid rgba(255,255,255,.20);
      border-radius: 999px;
      backdrop-filter: blur(8px);
      font-size: 12px;
      font-weight: 800;
      z-index: 4;
    }}
    .training-unlock-bar {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      margin: 0 0 14px;
      padding: 10px 14px;
      background: rgba(255,255,255,.035);
      border: 1px solid rgba(255,255,255,.09);
      border-radius: 12px;
      font-size: 12px;
    }}
    .training-unlock-status {{
      color: #9bb0a2;
      font-weight: 700;
    }}
    .training-unlock-actions {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
    }}
    .training-unlock-btn {{
      width: auto;
      padding: 6px 12px;
      border-radius: 999px;
      border: 1px solid rgba(255,255,255,.18);
      background: rgba(255,255,255,.07);
      color: #eef7f0;
      font-size: 12px;
      font-weight: 800;
      cursor: pointer;
    }}
    .training-unlock-btn.en {{
      border-color: rgba(89,216,116,.55);
      background: rgba(89,216,116,.18);
      color: #b7f7c4;
    }}
    .training-unlock-btn.zh {{
      border-color: rgba(245,184,76,.60);
      background: rgba(245,184,76,.18);
      color: #ffe3a8;
    }}
    .training-hint-box {{
      margin: 0 0 14px;
      padding: 12px 16px;
      border-radius: 12px;
      background: rgba(16,24,20,.9);
      border: 1px solid rgba(89,216,116,.28);
    }}
    .training-hint-en {{
      color: #f3faf5;
      font-size: 15px;
      font-weight: 700;
      line-height: 1.5;
    }}
    .training-hint-zh {{
      margin-top: 6px;
      color: #ffe09e;
      font-size: 14px;
      line-height: 1.5;
    }}
    .training-source-row {{ display: flex; align-items: center; justify-content: space-between; gap: 16px; }}
    .training-question-count {{ color: #68df82; font-size: 12px; font-weight: 800; letter-spacing: .08em; }}
    .training-source {{
      max-width: 65%;
      overflow: hidden;
      color: #87939a;
      font-size: 12px;
      text-overflow: ellipsis;
      white-space: nowrap;
    }}
    .training-prompt {{ margin: 28px 0 12px; color: #f2f6f3; font-size: 24px; font-weight: 800; }}
    .training-quote {{
      min-height: 112px;
      display: flex;
      align-items: center;
      margin: 0 0 28px;
      padding: 24px 26px;
      color: #edf5ef;
      background: rgba(255,255,255,.035);
      border: 1px solid rgba(255,255,255,.08);
      border-left: 4px solid #59d874;
      border-radius: 4px 16px 16px 4px;
      font-family: Georgia, "Times New Roman", serif;
      font-size: clamp(22px, 4vw, 30px);
      line-height: 1.4;
    }}
    .training-listening-cue {{ color: #93a19a; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; font-size: 15px; }}
    .training-blank {{ display: inline-block; width: 96px; margin: 0 4px -3px; border-bottom: 3px solid #69df80; }}
    .training-options {{ display: grid; grid-template-columns: 1fr; gap: 11px; }}
    .training-options.compact {{ grid-template-columns: repeat(2, 1fr); }}
    .training-option, .training-word {{
      color: #dfe8e2;
      background: #191f24;
      border: 1px solid #384249;
      border-bottom: 3px solid #303a40;
      border-radius: 12px;
      text-align: left;
      transition: background .12s, border-color .12s, transform .12s;
    }}
    .training-option {{ padding: 14px 16px; font-size: 14px; }}
    .training-option:hover, .training-word:hover {{ background: #20282d; border-color: #58666d; }}
    .training-option.correct, .training-check.correct {{ background: rgba(74,222,128,.15); border-color: #59d876; color: #8ff09f; }}
    .training-option.wrong, .training-check.wrong {{ background: rgba(255,89,109,.14); border-color: #ff687a; color: #ff94a2; }}
    .training-order-answer {{
      min-height: 70px;
      display: flex;
      flex-wrap: wrap;
      align-content: flex-start;
      gap: 8px;
      margin-bottom: 18px;
      padding: 10px 0 16px;
      border-bottom: 2px solid #293238;
    }}
    .training-word-bank {{ display: flex; flex-wrap: wrap; gap: 8px; min-height: 54px; }}
    .training-word {{ padding: 9px 12px; font-size: 15px; }}
    .training-word.selected {{ color: #9be9a7; border-color: #4ea961; }}
    .training-check {{
      width: 100%;
      margin-top: 22px;
      padding: 13px;
      color: #dfe8e2;
      background: #20282d;
      border: 1px solid #445057;
      border-radius: 12px;
      font-weight: 800;
    }}
    .training-feedback {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 24px;
      padding: 22px max(28px, calc((100% - 720px) / 2));
      border-top: 1px solid;
    }}
    .training-feedback.correct {{ background: #142a1c; border-color: #2d6d3d; }}
    .training-feedback.wrong {{ background: #30191e; border-color: #71303b; }}
    .training-feedback-copy {{ display: flex; align-items: flex-start; gap: 14px; min-width: 0; }}
    .training-feedback-icon {{
      flex: 0 0 auto;
      display: grid;
      place-items: center;
      width: 38px;
      height: 38px;
      border: 2px solid currentColor;
      border-radius: 50%;
      font-size: 22px;
      font-weight: 900;
    }}
    .training-feedback.correct .training-feedback-icon, .training-feedback.correct .training-feedback-copy strong {{ color: #79e591; }}
    .training-feedback.wrong .training-feedback-icon, .training-feedback.wrong .training-feedback-copy strong {{ color: #ff8291; }}
    .training-feedback-copy strong {{ font-size: 17px; }}
    .training-feedback-copy p {{ margin: 5px 0 8px; color: #b5c0ba; font-size: 13px; line-height: 1.45; }}
    .training-next {{
      flex: 0 0 auto;
      width: 150px;
      padding: 12px 18px;
      color: #102015;
      background: #71df85;
      border: 0;
      border-bottom: 3px solid #3fa855;
      border-radius: 11px;
      font-weight: 850;
    }}
    .training-complete-badge {{
      display: grid;
      place-items: center;
      width: 78px;
      height: 78px;
      margin: 0 auto 24px;
      color: #102015;
      background: #71df85;
      border-radius: 50%;
      font-size: 38px;
      font-weight: 900;
      box-shadow: 0 0 0 12px rgba(113,223,133,.10);
    }}
    .training-complete .training-result-grid {{ margin-top: 30px; }}
    .training-secondary-link {{ display: block; margin-top: 17px; color: #89959b; font-size: 13px; text-decoration: none; }}
    .training-empty {{ max-width: 520px; margin: 0 auto; padding: 100px 24px; text-align: center; }}
    .training-empty-icon {{ color: #65dc7d; font-size: 70px; line-height: 1; }}
    .training-empty h2 {{ margin: 18px 0 10px; font-size: 28px; }}
    .training-empty p {{ margin: 0 auto 24px; color: var(--muted); line-height: 1.7; }}
    .training-empty a {{ display: inline-block; padding: 12px 22px; color: #102015; background: #71df85; border-radius: 10px; font-weight: 800; text-decoration: none; }}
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
      .training-topbar {{ grid-template-columns: 1fr auto auto; gap: 12px; padding: 16px; }}
      .training-stat.xp {{ display: none; }}
      .training-stage {{ width: calc(100% - 28px); padding: 36px 0 30px; }}
      .training-shell {{ min-height: 600px; }}
      .training-preview-stats, .training-result-grid {{ gap: 6px; }}
      .training-options.compact {{ grid-template-columns: 1fr; }}
      .training-feedback {{ align-items: stretch; flex-direction: column; padding: 18px; }}
      .training-next {{ width: 100%; }}
      .training-media-wrap {{ margin-top: -14px; border-radius: 12px; }}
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
      <a class="tab {board_active}" href="/?tab=board">播放看板</a>
      <a class="tab {training_active}" href="/?tab=training">训练</a>
      <a class="tab {phrase_active}" href="/?tab=phrase">Phrase Loop</a>
      <a class="tab {progress_active}" href="/?tab=progress">学习数据</a>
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
    <section class="tab-panel training-panel{training_hidden}" id="tab-training">
      {render_training_section(pool_id, training_items, feed=feed)}
    </section>
    <section class="tab-panel{phrase_hidden}" id="tab-phrase">
      {render_phrase_loop_section(pool_id)}
    </section>
    <section class="tab-panel{progress_hidden}" id="tab-progress">
      {render_simple_stats_section(simple_stats)}
    </section>
    <section class="tab-panel{board_hidden}" id="tab-board">
      {render_board_section(stats, summary, subtitle_mode=subtitle_mode, pool_id=pool_id)}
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
            params = parse_qs(parsed.query)
            current_pool = self.current_pool_id(params)
            if parsed.path == "/api/mobile/pools":
                with connect() as conn:
                    payload = build_mobile_pools_payload(conn)
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if parsed.path.startswith("/api/mobile/pool/") and parsed.path.endswith("/manifest"):
                parts = [p for p in parsed.path.split("/") if p]
                if len(parts) != 5:
                    self.send_error(400)
                    return
                req_pool_id = unquote(parts[3])
                with connect() as conn:
                    manifest = build_mobile_pool_manifest(conn, req_pool_id)
                if manifest is None:
                    self.send_error(404)
                    return
                body = json.dumps(manifest, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if parsed.path.startswith("/api/mobile/prep/"):
                parts = [p for p in parsed.path.split("/") if p]
                if len(parts) != 5:
                    self.send_error(400)
                    return
                req_pool_id = unquote(parts[3])
                try:
                    ep_num = int(parts[4])
                except ValueError:
                    self.send_error(400)
                    return
                prep_path = resolve_prep_guide_path(req_pool_id, ep_num)
                if prep_path is None:
                    self.send_error(404)
                    return
                body = prep_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if parsed.path.startswith("/prep/"):
                parts = [p for p in parsed.path.split("/") if p]
                if len(parts) != 3:
                    self.send_error(400)
                    return
                req_pool_id = unquote(parts[1])
                try:
                    ep_num = int(parts[2])
                except ValueError:
                    self.send_error(400)
                    return
                prep_path = resolve_prep_guide_path(req_pool_id, ep_num)
                if prep_path is None:
                    self.send_error(404)
                    return
                raw_html = prep_path.read_text(encoding="utf-8")
                nav_bar = (
                    '<div style="position:sticky;top:0;z-index:50;background:rgba(11,14,20,0.92);'
                    'backdrop-filter:blur(10px);border-bottom:1px solid rgba(255,255,255,0.08);'
                    'padding:10px 16px;margin:0 -16px 8px;display:flex;align-items:center;'
                    'justify-content:space-between;gap:12px;">'
                    f'<a href="/?pool={html.escape(req_pool_id)}&tab=board" '
                    'style="color:#cbd5e1;text-decoration:none;font-size:13px;font-weight:600;'
                    'padding:7px 12px;border-radius:10px;background:#1d2432;border:1px solid rgba(255,255,255,0.08);">'
                    '← 返回播放看板</a>'
                    f'<form method="post" action="/play" style="margin:0;">'
                    f'<input type="hidden" name="pool" value="{html.escape(req_pool_id)}">'
                    f'<input type="hidden" name="episode" value="{ep_num}">'
                    '<button type="submit" style="border:0;cursor:pointer;background:#3b82f6;color:#fff;'
                    'font-size:13px;font-weight:700;padding:8px 16px;border-radius:10px;">'
                    '▶ 准备好了，开始盲听本集</button></form></div>'
                )
                injected = raw_html.replace("<body>", "<body>\n" + nav_bar, 1)
                body = injected.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if parsed.path.startswith("/api/mobile/video/"):
                parts = [p for p in parsed.path.split("/") if p]
                if len(parts) != 5:
                    self.send_error(400)
                    return
                req_pool_id = unquote(parts[3])
                req_filename = unquote(parts[4])
                video_path = resolve_mobile_video_path(req_pool_id, req_filename)
                if video_path is None:
                    self.send_error(404)
                    return
                size = video_path.stat().st_size
                range_header = self.headers.get("Range", "")
                range_start = 0
                range_end = size - 1
                status = 200
                if range_header.startswith("bytes="):
                    try:
                        range_spec = range_header.removeprefix("bytes=").split(",", 1)[0]
                        start_raw, end_raw = range_spec.split("-", 1)
                        range_start = int(start_raw) if start_raw else 0
                        range_end = int(end_raw) if end_raw else size - 1
                        range_end = min(range_end, size - 1)
                        if not 0 <= range_start <= range_end:
                            raise ValueError
                        status = 206
                    except ValueError:
                        self.send_error(416)
                        return
                length = range_end - range_start + 1
                self.send_response(status)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Length", str(length))
                self.send_header("Accept-Ranges", "bytes")
                if status == 206:
                    self.send_header(
                        "Content-Range", f"bytes {range_start}-{range_end}/{size}"
                    )
                self.end_headers()
                with video_path.open("rb") as file:
                    file.seek(range_start)
                    remaining = length
                    while remaining > 0:
                        chunk = file.read(min(256 * 1024, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
                return
            if parsed.path == "/training/hint":
                episode_id = params.get("episode_id", [""])[0]
                try:
                    sentence_idx = int(params.get("sentence_idx", ["-1"])[0])
                except (TypeError, ValueError):
                    self.send_error(400)
                    return
                if not episode_id or sentence_idx < 0:
                    self.send_error(400)
                    return
                with connect() as conn:
                    chinese = load_sentence_chinese(
                        conn,
                        pool_id=current_pool,
                        episode_id=episode_id,
                        sentence_idx=sentence_idx,
                    )
                body = json.dumps({"chinese": chinese}, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if parsed.path == "/training/media":
                try:
                    episode = int(params.get("episode", ["0"])[0])
                    start = float(params.get("start", ["0"])[0])
                    end = float(params.get("end", ["0"])[0])
                except (TypeError, ValueError):
                    self.send_error(400)
                    return
                if start < 0 or end <= start or end - start > 30:
                    self.send_error(400)
                    return
                with connect() as conn:
                    row = conn.execute(
                        """
                        SELECT video_path FROM episodes
                        WHERE pool_id = ? AND episode_num = ?
                        """,
                        (current_pool, episode),
                    ).fetchone()
                if not row:
                    self.send_error(404)
                    return
                video_path = Path(str(row["video_path"] or ""))
                if not video_path.exists():
                    self.send_error(404)
                    return
                try:
                    media_path = ensure_training_clip(
                        video_path,
                        pool_id=current_pool,
                        episode=episode,
                        start=start,
                        end=end,
                    )
                except (OSError, subprocess.SubprocessError):
                    self.send_error(500)
                    return

                size = media_path.stat().st_size
                range_header = self.headers.get("Range", "")
                range_start = 0
                range_end = size - 1
                status = 200
                if range_header.startswith("bytes="):
                    try:
                        range_spec = range_header.removeprefix("bytes=").split(",", 1)[0]
                        start_raw, end_raw = range_spec.split("-", 1)
                        range_start = int(start_raw) if start_raw else 0
                        range_end = int(end_raw) if end_raw else size - 1
                        range_end = min(range_end, size - 1)
                        if not 0 <= range_start <= range_end:
                            raise ValueError
                        status = 206
                    except ValueError:
                        self.send_error(416)
                        return
                length = range_end - range_start + 1
                self.send_response(status)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Length", str(length))
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Cache-Control", "private, max-age=86400")
                if status == 206:
                    self.send_header(
                        "Content-Range", f"bytes {range_start}-{range_end}/{size}"
                    )
                self.end_headers()
                with media_path.open("rb") as file:
                    file.seek(range_start)
                    self.wfile.write(file.read(length))
                return
            if parsed.path not in {"/", "/index.html"}:
                self.send_error(404)
                return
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
            if parsed.path == "/api/mobile/sync":
                try:
                    payload = json.loads(body or "{}")
                except json.JSONDecodeError:
                    self.send_error(400)
                    return
                with connect() as conn:
                    res = apply_mobile_sync(conn, payload)
                    conn.commit()
                resp = json.dumps(res, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
                return
            params = parse_qs(body)
            current_pool = self.current_pool_id(params)

            feed_msg: str | None = None
            if parsed.path == "/training/grade":
                try:
                    episode_id = params.get("episode_id", [""])[0]
                    sentence_idx = int(params.get("sentence_idx", ["-1"])[0])
                    question_type = params.get("question_type", [""])[0]
                    is_correct_raw = params.get("is_correct", [""])[0]
                except (TypeError, ValueError):
                    self.send_error(400)
                    return
                if (
                    not episode_id
                    or sentence_idx < 0
                    or question_type not in {"listen", "cloze", "order"}
                    or is_correct_raw not in {"0", "1"}
                ):
                    self.send_error(400)
                    return
                with connect() as conn:
                    episode_exists = conn.execute(
                        "SELECT 1 FROM episodes WHERE id = ? AND pool_id = ?",
                        (episode_id, current_pool),
                    ).fetchone()
                    if not episode_exists:
                        self.send_error(404)
                        return
                    record_training_attempt(
                        conn,
                        pool_id=current_pool,
                        episode_id=episode_id,
                        sentence_idx=sentence_idx,
                        question_type=question_type,
                        is_correct=is_correct_raw == "1",
                    )
                    conn.commit()
                self.send_response(204)
                self.end_headers()
                return
            if parsed.path == "/training/play":
                try:
                    episode = int(params.get("episode", ["0"])[0])
                    start = float(params.get("start", ["0"])[0])
                    end = float(params.get("end", ["0"])[0])
                except (TypeError, ValueError):
                    self.send_error(400)
                    return
                pool = load_pool(current_pool)
                valid_episodes = {int(item["num"]) for item in pool.get("episodes", [])}
                if episode not in valid_episodes or start < 0 or end <= start:
                    self.send_error(400)
                    return
                launch_play(
                    current_pool,
                    episode,
                    start=start,
                    end=end,
                    subtitle_mode=load_subtitle_mode(),
                )
                self.send_response(204)
                self.end_headers()
                return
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


def serve(pool_id: str, port: int, open_browser: bool, host: str = "127.0.0.1") -> int:
    init_db()
    handler = make_handler(pool_id)
    server = ThreadingHTTPServer((host, port), handler)
    url = f"http://{host}:{port}/"
    print(f"Dashboard running at {url}")
    print("Click an episode card to launch mpv.")
    if open_browser:
        webbrowser.open(f"http://127.0.0.1:{port}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="English Player dashboard")
    parser.add_argument("--pool", default="bcs-s04")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--no-open", action="store_true")
    args = parser.parse_args()
    return serve(args.pool, args.port, open_browser=not args.no_open, host=args.host)


if __name__ == "__main__":
    raise SystemExit(main())
