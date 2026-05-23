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
from feed import Clip, Feed, due_sentence_count
from forgetting import retrievability_label
from library import format_time, load_pool, status_label
from paths import PROJECT_ROOT
from play_feed import PLAY_FEED_LOG, feed_playback_running, focus_mpv_window
from rolling_feed import (
    ROLLING_SLOT,
    ensure_current_feed,
    regenerate_current_feed,
)
from scheduler import FEED_SIZE

DEFAULT_PORT = 8765
PLAY_SCRIPT = PROJECT_ROOT / "tools" / "play.py"
PLAY_FEED_SCRIPT = PROJECT_ROOT / "tools" / "play_feed.py"


def render_feed_section(
    feed: Feed | None,
    due_count: int = 0,
    *,
    feed_msg: str | None = None,
    feed_playing: bool = False,
) -> str:
    due_hint = f" · 待复习 {due_count} 句" if due_count else ""
    status_banner = ""
    if feed_playing:
        status_banner = """
      <p class="feed-status playing">连播进行中 · 播放器可能在后台，再点「播放全部」会尝试切到前台 · Cmd+ESC 退出连播</p>
        """
    if feed_msg == "already_running":
        status_banner = """
      <p class="feed-status warn">连播已在进行中，已尝试切换到播放器窗口</p>
        """
    elif feed_msg == "started":
        status_banner = """
      <p class="feed-status ok">已开始连播，请查看播放器窗口</p>
        """
    elif feed_msg == "empty":
        status_banner = """
      <p class="feed-status warn">当前没有可播放的推荐片段</p>
        """
    elif feed_msg == "failed":
        status_banner = """
      <p class="feed-status warn">连播启动失败，请查看 ~/.english-player/logs/play_feed.log</p>
        """
    if not feed or not feed.clips:
        return f"""
    <div class="tab-panel-inner">
      <div class="section-head">
        <div>
          <p class="panel-desc">基于遗忘曲线滚动推荐 · 看完后自动刷新 · ESC=下一段 · ESC×2=删除本段 · Cmd+ESC=退出连播{due_hint}</p>
        </div>
        <form method="post" action="/feed/regenerate">
          <button type="submit" class="secondary">重新生成</button>
        </form>
      </div>
      {status_banner}
      <p class="empty">暂无推荐，请先观看并产生回看记录，或点「重新生成」</p>
    </div>
    """

    total_sec = sum(c.duration_sec for c in feed.clips)
    clip_items = []
    for index, clip in enumerate(feed.clips):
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
                <button type="submit" class="secondary">播放此段</button>
              </form>
            </article>
            """
        )

    return f"""
    <div class="tab-panel-inner">
      <div class="section-head">
        <div>
          <p class="panel-desc">基于遗忘曲线滚动推荐 · 看完后自动刷新 · ESC=下一段 · ESC×2=删除本段 · Cmd+ESC=退出连播{due_hint}</p>
        </div>
        <form method="post" action="/feed/regenerate">
          <button type="submit" class="secondary">重新生成</button>
        </form>
      </div>
      {status_banner}
      <section class="feed-block">
        <div class="feed-head">
          <div>
            <h2>滚动推荐</h2>
            <div class="feed-subtitle">{len(feed.clips)}/{FEED_SIZE} 段 · 约 {total_sec / 60:.1f} 分钟 · 更新于 {feed.generated_at[11:16]} UTC</div>
          </div>
          <form method="post" action="/feed/play-all">
            <button type="submit">播放全部</button>
          </form>
        </div>
        <div class="feed-list">{''.join(clip_items)}</div>
      </section>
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
) -> str:
    pool = load_pool(pool_id)
    feed = ensure_current_feed(pool_id)
    with connect() as conn:
        stats = episode_stats(conn, pool_id)
        due_count = due_sentence_count(conn, pool_id)
    summary = summary_stats(stats)
    feed_playing = feed_playback_running()

    if active_tab not in {"feed", "board"}:
        active_tab = "feed"
    feed_active = "active" if active_tab == "feed" else ""
    board_active = "active" if active_tab == "board" else ""
    feed_hidden = "" if active_tab == "feed" else " hidden"
    board_hidden = "" if active_tab == "board" else " hidden"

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
    @media (max-width: 800px) {{
      .summary {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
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
      <a href="/?tab={active_tab}">刷新</a>
    </div>
    <nav class="tabs">
      <a class="tab {feed_active}" href="/?tab=feed">今日推荐</a>
      <a class="tab {board_active}" href="/?tab=board">播放看板</a>
    </nav>
    <section class="tab-panel{feed_hidden}" id="tab-feed">
      {render_feed_section(feed, due_count, feed_msg=feed_msg, feed_playing=feed_playing)}
    </section>
    <section class="tab-panel{board_hidden}" id="tab-board">
      {render_board_section(stats, summary)}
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
            body = render_dashboard(pool_id, active_tab=tab, feed_msg=feed_msg).encode("utf-8")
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
            if parsed.path == "/play":
                episode = int(params.get("episode", ["0"])[0])
                launch_play(pool_id, episode)
            elif parsed.path == "/feed/regenerate":
                regenerate_current_feed(pool_id)
            elif parsed.path == "/feed/play":
                index = int(params.get("index", ["0"])[0])
                feed = ensure_current_feed(pool_id)
                if 0 <= index < len(feed.clips):
                    launch_feed_clip(pool_id, feed, feed.clips[index], index)
            elif parsed.path == "/feed/play-all":
                feed = ensure_current_feed(pool_id)
                if feed.clips:
                    feed_msg = launch_feed_all(pool_id)
                else:
                    feed_msg = "empty"
            else:
                self.send_error(404)
                return

            redirect_tab = "board" if parsed.path == "/play" else "feed"
            location = f"/?tab={redirect_tab}"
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
