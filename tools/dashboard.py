#!/usr/bin/env python3
"""Local HTML dashboard for episode progress."""

from __future__ import annotations

import argparse
import html
import json
import subprocess
import sys
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from db import connect, episode_stats, init_db, summary_stats
from feed import Clip, Feed, due_sentence_count, feed_unplayed_items
from forgetting import retrievability_label
from library import format_time, load_pool, status_label
from paths import PROJECT_ROOT
from play_feed import PLAY_FEED_LOG, feed_playback_running, focus_mpv_window
from rolling_feed import (
    ROLLING_SLOT,
    ensure_current_feed,
    regenerate_current_feed,
)
from marks_export import (
    episode_part_count,
    load_marks_dashboard,
    sentences_for_part,
)
from recommendation_pool import (
    QUEUE_LABELS,
    load_recommendation_pool,
    pool_list_part_count,
    slice_pool_items,
)
from learning_progress import load_simple_stats
from scheduler import FEED_SIZE

DEFAULT_PORT = 8765
PLAY_SCRIPT = PROJECT_ROOT / "tools" / "play.py"
PLAY_FEED_SCRIPT = PROJECT_ROOT / "tools" / "play_feed.py"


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
          <p class="panel-desc">由 {pool_points} 个复习点位择优拼成视频（相近标记会合并）· 播完可点「重新生成」换一批 · 空闲 30 分钟后也会自动刷新 · ↑=上一视频 · ↓=下一视频 · Delete=删除 · ESC=关闭连播{due_hint}</p>
        </div>
        <form method="post" action="/feed/regenerate">
          <button type="submit" class="secondary">重新生成</button>
        </form>
      </div>
      {status_banner}
      <p class="empty">暂无推荐视频，请先观看并产生回看记录，或点「重新生成」</p>
    """

    with connect() as conn:
        unplayed = feed_unplayed_items(conn, feed)
    total_sec = sum(c.duration_sec for _, c in unplayed)
    clip_items = []
    for index, clip in unplayed:
        if clip.source == "watch":
            label = retrievability_label(clip.retrievability)
            source = f"基于回看 · {label}"
        elif clip.source in ("urgent", "due", "near_due"):
            label = retrievability_label(clip.retrievability)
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
          <p class="panel-desc">由 {pool_points} 个复习点位择优拼成视频（相近标记会合并）· 播完可点「重新生成」换一批 · 空闲 30 分钟后也会自动刷新 · ↑=上一视频 · ↓=下一视频 · Delete=删除 · ESC=关闭连播{due_hint}</p>
        </div>
        <form method="post" action="/feed/regenerate">
          <button type="submit" class="secondary">重新生成</button>
        </form>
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


def render_feed_section(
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
    clips_active = "active" if feed_view == "clips" else ""
    pool_active = "active" if feed_view == "pool" else ""
    clip_count = 0
    if feed and feed.clips:
        with connect() as conn:
            clip_count = len(feed_unplayed_items(conn, feed))
    nav = f"""
      <nav class="sub-tabs">
        <a class="sub-tab {clips_active}" href="{_feed_tab_href("clips")}">今日推荐 · {clip_count}/{pool_data["feed_size"]} 个视频</a>
        <a class="sub-tab {pool_active}" href="{_feed_tab_href("pool")}">推荐池 · {pool_data["available_sentence_count"]} 个点位</a>
      </nav>
    """
    if feed_view == "pool":
        body = render_feed_pool_section(
            pool_data, active_queue=feed_queue, active_part=feed_part
        )
    else:
        body = render_feed_clips_section(
            feed,
            pool_data,
            due_count,
            feed_msg=feed_msg,
            feed_playing=feed_playing,
        )

    return f"""
    <div class="tab-panel-inner">
      {nav}
      {body}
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


def render_board_section(stats, summary) -> str:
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

    if active_tab not in {"feed", "board", "marks", "progress"}:
        active_tab = "feed"
    feed_active = "active" if active_tab == "feed" else ""
    board_active = "active" if active_tab == "board" else ""
    marks_active = "active" if active_tab == "marks" else ""
    progress_active = "active" if active_tab == "progress" else ""
    feed_hidden = "" if active_tab == "feed" else " hidden"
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
    else:
        refresh_href = f"/?tab={active_tab}"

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
    }}
    .toolbar a {{
      color: var(--accent);
      text-decoration: none;
      font-size: 14px;
    }}
    .section-head {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      margin-bottom: 16px;
    }}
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
    @media (max-width: 800px) {{
      .summary {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
      .marks-summary {{ grid-template-columns: 1fr; }}
      .pool-summary {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
      .pool-queue-grid {{ grid-template-columns: 1fr; }}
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
      <a href="{refresh_href}">刷新</a>
    </div>
    <nav class="tabs">
      <a class="tab {feed_active}" href="/?tab=feed">今日推荐</a>
      <a class="tab {progress_active}" href="/?tab=progress">学习数据</a>
      <a class="tab {board_active}" href="/?tab=board">播放看板</a>
      <a class="tab {marks_active}" href="/?tab=marks">标记</a>
    </nav>
    <section class="tab-panel{feed_hidden}" id="tab-feed">
      {render_feed_section(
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
    <section class="tab-panel{progress_hidden}" id="tab-progress">
      {render_simple_stats_section(simple_stats)}
    </section>
    <section class="tab-panel{board_hidden}" id="tab-board">
      {render_board_section(stats, summary)}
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
) -> None:
    cmd = [sys.executable, str(PLAY_SCRIPT), "--pool", pool_id, "--episode", str(episode_num)]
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
    )


def launch_feed_all(pool_id: str) -> str:
    """Start sequential feed playback. Returns a status token for the dashboard."""
    if feed_playback_running():
        focus_mpv_window()
        return "already_running"

    PLAY_FEED_LOG.parent.mkdir(parents=True, exist_ok=True)
    log_handle = PLAY_FEED_LOG.open("a", encoding="utf-8")
    log_handle.write(f"\n--- play_feed start pool={pool_id} ---\n")
    log_handle.flush()
    proc = subprocess.Popen(
        [sys.executable, str(PLAY_FEED_SCRIPT), "--pool", pool_id],
        cwd=str(PROJECT_ROOT),
        start_new_session=True,
        stdout=log_handle,
        stderr=subprocess.STDOUT,
    )
    log_handle.close()

    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return "failed"
        if feed_playback_running():
            return "started"
        time.sleep(0.05)
    return "started" if feed_playback_running() else "failed"


def make_handler(pool_id: str):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path not in {"/", "/index.html"}:
                self.send_error(404)
                return
            params = parse_qs(parsed.query)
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
                pool_id,
                active_tab=tab,
                feed_msg=feed_msg,
                feed_view=feed_view,
                feed_queue=feed_queue,
                feed_part=feed_part,
                marks_ep=marks_ep,
                marks_part=marks_part,
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length).decode("utf-8")
            params = parse_qs(body)

            feed_msg: str | None = None
            if parsed.path in {"/play", "/marks/play"}:
                episode = int(params.get("episode", ["0"])[0])
                start_raw = params.get("start", [None])[0]
                start = float(start_raw) if start_raw not in (None, "") else None
                launch_play(pool_id, episode, start=start)
            elif parsed.path == "/feed/regenerate":
                regenerate_current_feed(pool_id)
            elif parsed.path == "/feed/play":
                index = int(params.get("index", ["0"])[0])
                feed = ensure_current_feed(pool_id)
                if 0 <= index < len(feed.clips):
                    launch_feed_clip(pool_id, feed, feed.clips[index], index)
            elif parsed.path == "/feed/play-all":
                feed = ensure_current_feed(pool_id)
                with connect() as conn:
                    unplayed = feed_unplayed_items(conn, feed) if feed else []
                if unplayed:
                    feed_msg = launch_feed_all(pool_id)
                else:
                    feed_msg = "empty"
            else:
                self.send_error(404)
                return

            location_extra = ""
            if parsed.path == "/play":
                redirect_tab = "board"
            elif parsed.path == "/marks/play":
                redirect_tab = "marks"
                ep_play = params.get("episode", [None])[0]
                if ep_play:
                    location_extra = f"&ep={ep_play}"
            else:
                redirect_tab = "feed"
            location = f"/?tab={redirect_tab}{location_extra}"
            if feed_msg:
                location += f"&feed_msg={feed_msg}"
            self.send_response(303)
            self.send_header("Location", location)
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
