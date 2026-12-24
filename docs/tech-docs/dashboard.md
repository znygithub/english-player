# 01 看板 · 技术方案

行为与验收见 [../product-specs/dashboard.md](../product-specs/dashboard.md)。推荐生成与播放见 [recommendation-feed.md](recommendation-feed.md)。

## 入口

[`tools/dashboard.py`](../../tools/dashboard.py) — `ThreadingHTTPServer` 绑定 `127.0.0.1`，默认端口 `8765`。

```bash
python tools/dashboard.py [--pool bcs-s04] [--port 8765] [--no-open]
```

- 默认 `--pool bcs-s04`；须已 `library.py index`
- 默认自动打开浏览器；`--no-open` 仅打印 URL
- 服务进程需保持运行；关闭终端即停止

## 路由

| 路径 | 实现 |
|------|------|
| `GET /`, `/index.html` | `render_dashboard(pool_id, active_tab)` → HTML；`?tab=feed\|board`（默认 `feed`） |
| `POST /play` | `launch_play(pool_id, episode_num)` → `play.py --pool … --episode N` |
| `POST /feed/play-all` | 兼容路由；顶部主 CTA 调 `start_or_continue_feed()` → `play_feed.py` |
| `POST /feed/daily-goal` | 写每日目标并重排今日队列 |
| `POST /feed/play` | 内部/调试路由；看板不展示逐条播放入口 |
| `POST /training/play` | 校验当前季、集号和时间范围后启动原片片段，返回 `204` 保持答题页状态 |
| `POST /training/grade` | 校验当前季、句子和题型后写入 `training_attempts`，返回 `204` |
| `GET /training/media` | 校验当前季、集号和不超过 30 秒的时间范围，生成或读取无字幕 MP4 缓存，支持 HTTP Range |

POST 统一 `303` → `/?tab=feed` 或 `/?tab=board`（播放类操作回 feed Tab，整集播放回 board Tab）。子进程用 `subprocess.Popen(..., start_new_session=True)` detached。无 AJAX / toast。

## 页面结构

- **Tab 导航**：`今日推荐`（`?tab=feed`）、`Phrase Loop`、`学习数据`、`播放看板`（`?tab=board`）、`标记`
- `render_feed_section()`：只渲染今日复习卡 + 单主按钮；不渲染逐条推荐卡片
- `render_board_section()`：汇总 4 格 + 剧集卡片，仅 board Tab 内容
- `render_training_section()`：服务端注入当前季候选台词，浏览器完成每组最多 10 题的交互、即时反馈与本地习惯数据；未练台词耗尽前不循环

## 渲染

- `render_dashboard()`：`load_pool` → `load_current_feed()`（只读）→ `episode_stats()` / `summary_stats()` → 内联 HTML/CSS
- `render_feed_section()`：`compute_today_progress()` + `compute_pool_stats()`；启动状态 `feed_msg` 显示在今日复习卡内
- `training.load_training_items()`：以今日推荐为第一层，再综合 `scheduler.sentence_weight()`、标记次数和训练错题次数排序；从字幕补齐核心句与前后上下文时间，移除展示标点且不向页面发送中文翻译
- `training_media.ensure_training_clip()`：用 H.264/AAC 生成 540p 浏览器片段，`-sn` 排除字幕流，缓存后复用
- 时间格式化：`library.format_time`；状态文案：`library.status_label`

## 数据读取与指标映射

[`tools/db.py`](../../tools/db.py)：

| 函数 | 用途 |
|------|------|
| `episode_stats(conn, pool_id)` | 每集进度、回看、句数、标记、status |
| `summary_stats(stats)` | 顶部 4 格汇总 |

| 表 | 本模块 |
|----|--------|
| `episodes` | 卡片进度、时长、句数 |
| `watch_events` | 聚合回看 / 涉及句数 / manual_mark |
| `feeds` / `feed_clips` | 今日复习进度与内部队列（写入在 `daily_feed.py` / `recommender.py`） |
| `training_attempts` | 每次训练的句子、题型、对错与时间，用于后续训练重排 |

**PM 指标 → SQL 口径：**

| 看板指标 | 实现 |
|----------|------|
| 已开看 | `last_position_sec > 0`（`status != not_started`） |
| 回看次数 | `watch_events` 中 `event_type IN ('replay', 'prev_sentence')` 计数 |
| 涉及句数 | 上述事件中 `COUNT(DISTINCT sentence_idx)` |
| 手动标记 | `event_type = 'manual_mark'` 计数 |
| 已看完 | `progress_pct >= 90`（`last_position_sec / duration_sec`） |

本地库：`~/.english-player/db.sqlite`

## 边界实现

| 情况 | 实现 |
|------|------|
| 未 index | `episode_stats` 返回空列表 |
| ffprobe 失败 | `duration_sec` 为 NULL → 进度 0%、时长 `?` |
| 空 feed clip | 主 CTA 返回 `empty`，卡片内提示暂无可播放推荐 |
| clip index 越界 | handler 忽略，仍 303 |
| 重复 POST 推荐主 CTA | 若 `play_feed.py` 已持锁，聚焦现有 mpv，不启动第二个连播 |
| 端口占用 | `OSError`，需 `--port` |

## 依赖关系

```mermaid
flowchart LR
  Dash[dashboard.py] --> DB[(db.sqlite)]
  Dash --> Feed[feed.ensure_today_feeds]
  Dash --> Play[play.py]
  Dash --> PlayFeed[play_feed.py]
```
