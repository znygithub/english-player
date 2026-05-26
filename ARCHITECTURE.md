# Architecture

English Player 是一个**本地优先**的 Python + mpv 工具链：解析 ASS 字幕、记录精听行为、生成每日推荐片段，并通过 Web 看板提供入口。

## 系统概览

```mermaid
flowchart TB
  subgraph ui [入口]
    Dash[dashboard.py 看板]
    List[library.py list]
    Play[play.py 选集播放]
    FeedPlay[play_feed.py 推荐连播]
  end

  subgraph core [核心]
    Lib[library.py manifest]
    Parser[subtitle_parser.py]
    Feed[feed.py 推荐生成]
    DB[(SQLite ~/.english-player/db.sqlite)]
  end

  subgraph player [播放]
    Mpv[mpv]
    Lua[player.lua 快捷键与事件]
  end

  subgraph jobs [定时]
    Launchd[launchd plists]
    Notify[notify_feed.py]
    Tick[scheduler_tick.py]
  end

  Dash --> Feed
  Dash --> Play
  Dash --> FeedPlay
  List --> DB
  Lib --> Parser --> DB
  Play --> Mpv
  FeedPlay --> Play
  Play --> Lua
  Lua -->|JSONL| Ingest[session_ingest.py] --> DB
  Feed --> DB
  Launchd --> Notify
  Launchd --> Tick
  Notify --> Feed
```

## 模块边界

| 模块 | 职责 | 主要文件 | 产品规格 |
|------|------|----------|----------|
| 资源库 | manifest 管理、ASS 解析、索引 | `library.py`, `subtitle_parser.py` | [playback](docs/product-specs/playback.md) |
| 播放 | mpv 启动、句级快捷键、会话记录 | `play.py`, `player.lua`, `session_ingest.py` | [playback](docs/product-specs/playback.md) |
| 看板 | 本地 Web UI、进度聚合、播放入口 | `dashboard.py`, `db.py` | [dashboard](docs/product-specs/dashboard.md) |
| 推荐 | 拼段、遗忘曲线、连播、通知 | `feed.py`, `forgetting.py`, `play_feed.py` | [recommendation-feed](docs/product-specs/recommendation-feed.md) |
| 导出 | 重要句 Markdown/JSON | `export_marks.py`, `marks_export.py` | [playback](docs/product-specs/playback.md) |

## 数据流

### 观看会话

```mermaid
sequenceDiagram
  participant Play as play.py
  participant Mpv as mpv + player.lua
  participant JSONL as sessions/*.jsonl
  participant Ingest as session_ingest.py
  participant DB as db.sqlite

  Play->>Mpv: 启动 + script-opts + IPC
  Mpv->>JSONL: replay / mark / progress 事件
  Mpv-->>Play: 退出
  Play->>Ingest: ingest_session_events
  Ingest->>DB: watch_events / episodes
```

### 推荐生成

1. 从 `watch_events` 聚合每句行为权重（标记 > 重听 > 跳句）
2. `forgetting.py` 计算可提取性与紧迫度
3. `feed.py` 扩展语境、去重叠、选 5 段/批
4. 候选不足时用 `cold_start_clips()` 填充探索片段
5. 写入 `feeds` / `feed_clips`；播放后更新 `sentence_memory`

## 运行时数据

| 路径 | 内容 |
|------|------|
| `~/.english-player/db.sqlite` | 剧集、会话、事件、推荐、记忆状态 |
| `~/.english-player/sessions/*.jsonl` | 单次播放的原始事件流 |
| `~/.english-player/feeds/*.json` | 推荐生成快照 |
| `~/.english-player/logs/` | launchd / 连播日志 |
| `exports/` | 重要句导出（项目目录） |

## 技术栈

- **Python 3.10+** — CLI、HTTP 看板、SQLite、推荐逻辑
- **mpv + Lua** — 播放与快捷键（`player.lua`）
- **Swift / CGEventTap** — macOS 右 Shift 修饰键监听（可选）
- **stdlib HTTP** — `ThreadingHTTPServer`，无前端框架
- **launchd** — 午间/晚间通知与定时 tick

## 扩展点

- 新资源池：添加 `library/<pool-id>.json`，各命令加 `--pool`
- 新行为信号：在 `player.lua` 写事件 → `session_ingest.py` 入库 → `feed.py` 调权重
- 通知深链：扩展 `notify_feed.py` + 看板路由（见 [PLANS.md](docs/PLANS.md)）

## 相关文档

- [技术文档索引](docs/tech-docs/index.md)
- [产品规格索引](docs/product-specs/index.md)
- [数据库 Schema](docs/generated/db-schema.md)
- [可靠性](docs/RELIABILITY.md) · [安全](docs/SECURITY.md)
