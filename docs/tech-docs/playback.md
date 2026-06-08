# 02 播放过程中的逻辑 · 技术方案

行为与验收见 [../product-specs/playback.md](../product-specs/playback.md)。Feed 连播与 ESC 见 [recommendation-feed.md](recommendation-feed.md)。

## 关键文件

| 层 | 文件 |
|----|------|
| 启动 | [`tools/play.py`](../../tools/play.py) |
| 快捷键 / 事件 | [`tools/player.lua`](../../tools/player.lua) |
| macOS 右 Shift 监听 | [`tools/modifier_mark_helper.py`](../../tools/modifier_mark_helper.py)（首选）；[`tools/macos_modifier_mark.swift`](../../tools/macos_modifier_mark.swift)（备用） |
| 窗口参数 | [`tools/mpv_opts.py`](../../tools/mpv_opts.py) |
| 索引 / list | [`tools/library.py`](../../tools/library.py) |
| ASS 解析 | [`tools/subtitle_parser.py`](../../tools/subtitle_parser.py) |
| 入库 | [`tools/session_ingest.py`](../../tools/session_ingest.py)、[`tools/db.py`](../../tools/db.py) |
| 导出重要句 | [`tools/export_marks.py`](../../tools/export_marks.py)、[`tools/marks_export.py`](../../tools/marks_export.py) |

## CLI 入口

```bash
# 建立索引
python tools/library.py index [--pool bcs-s04]

# 终端查进度
python tools/library.py list [--pool bcs-s04]

# 选集播放
python tools/play.py --pool bcs-s04 --episode 5
python tools/play.py --pool bcs-s04 --episode 5 --start 120.5
python tools/play.py --pool bcs-s04 --episode 5 --start 100 --end 160 --feed   # clip + feed ESC

# 导出重要句（手动，可选）
python tools/export_marks.py [--pool bcs-s04] [-o path.json]

# 直接路径试播（无 session / 无 DB）
python tools/play.py /path/video.mp4 [--ass /path/sub.ass]
```

**自动导出（默认）：** 播放中按 M 标记后约 1s 内、以及退出入库后，自动写入项目目录：

- `exports/important_sentences.md` — 给 AI 阅读的文档（含前后各 3 句语境，并标出用户 highlight 的句子）
- `exports/important_sentences.json` — 结构化数据（每条含 `context` + `highlight` 字段）

实时监听：`play.py` → `marks_export_watcher.py`；入库后刷新：`session_ingest.py` → `marks_export.py`。

- Manifest：`library/<pool-id>.json`
- `index`：解析 ASS 句轴、`ffprobe` 时长 → upsert `episodes`
- `--episode`：读 DB `last_position_sec` 作起点（`--start` 优先）
- `--end`：与 `--start` 合用，mpv `--length=` 限制 clip 区间

## play.py 组装 mpv

```text
mpv --start=… [--length=…] VIDEO
  --sub-file=ASS --sub-visibility=no
  --script=player.lua
  --script-opts=player-session_id=…,player-events_file=…[,player-mode=feed,…]   # 合并为一条
  --input-ipc-server=…/sessions/<id>.ipc.sock                                    # Darwin + 有 session
```

**注意：** 多个 `--script-opts` 后者覆盖前者，须合并为逗号分隔的一条（否则 feed 模式参数会丢失）。

`play_episode()`：建 session → 启动 marks 导出监听 → `launch_mpv` → `ingest_session_events`（入库后再次导出）→（feed 时）`read_feed_action`。

直接路径：仅 `launch_mpv`，无 session / ingest / IPC。

未安装 mpv：报错 `brew install mpv`，exit 1。

## macOS 右 Shift 标记链路

mpv 收不到单独的 `flagsChanged`（修饰键），Darwin 上额外：

1. `play.py` 主进程调用 `ensure_modifier_mark_accessibility()`（`AXIsProcessTrustedWithOptions` + **CFBoolean** prompt）
2. 未授权 → 打开系统设置辅助功能页；mpv IPC `show-text` 提示用 M
3. 授权后 → `subprocess` 启动 `modifier_mark_helper.py`（同 `sys.executable`，继承权限）
4. 助手监听 keycode `0x3C`（kVK_RightShift）→ IPC `script-message mark-important` + `show-text`

## player.lua 要点

- `mp.add_forced_key_binding`：ENTER / LEFT（0.45s 连按判 prev，单次 replay）、RIGHT、M/m（覆盖静音）、darwin 上 `0x3C`
- `mp.register_script_message("mark-important", mark_sentence)` — 供 IPC 助手调用
- `mark_sentence()`：JSONL 追加 `manual_mark` + `important:true` + `ai_note:user_marked_important`；OSD「已标记 · 重要句」
- feed 连播时 ↓ → `next_clip`，Delete / Backspace → `remove_clip`，ESC / Meta+ESC → `quit_all`；单段推荐时 ESC 单次退出、连按删除后退出
- `time-pos` observe → 每 10s `progress`；`shutdown` → `shutdown` 事件
- 整集模式 ESC 不绑定（feed 外 `on_esc` 直接 return）

## subtitle_parser.py

- 读 ASS `Dialogue` → start / end / 英文（优先 `{\fs14}…` 双语行）
- 编码 UTF-8 / UTF-16 LE；缓存 `<ass>.segments.json`

## 会话记录与入库

### 播放中

- 选集模式：每次播放创建 `session_id`，Lua 向 `~/.english-player/sessions/<id>.jsonl` 追加 JSON 行
- 事件类型：`replay`、`prev_sentence`、`next_sentence`、`manual_mark`、`progress`（约每 10s）、`shutdown`
- 重听后 1 秒内触发上一句：Lua 撤销刚写入的 `replay`，只保留 `prev_sentence`；入库时 `watch_event_merge.py` 再次合并相邻 replay→prev
- feed 动作：`next_clip` / `remove_clip` / `quit_all`（仅 `--feed`，由 `session_actions.py` 消费）

### session_ingest.py

- 逐行 JSONL → `insert_event`；缺 `sentence_idx` 时用 `sentence_at_time(sentences, time_pos)`
- `manual_mark` / `important` → `important=1`，`ai_note` 默认 `user_marked_important`
- 回填 `sentence_en` / `sentence_zh` 自 ASS 句轴
- `replay` / `prev_sentence` 计 replay 次数与 unique 句集
- `finish_session` + `update_episode_progress`（`MAX(last_position_sec, …)`，不回退）

### PM 指标 → 实现映射

| 业务指标 | 实现 |
|----------|------|
| 回看次数 | `watch_events` 中 `replay` + `prev_sentence` COUNT |
| 涉及句数 | 上述事件 DISTINCT `sentence_idx` |
| 手动标记 | `manual_mark` COUNT |
| 观看进度 | 会话内最大 `time_pos` → `episodes.last_position_sec`（MAX 更新） |

## SQLite

| 表 | 字段 / 用途 |
|----|----------------|
| `episodes` | manifest 镜像、`last_position_sec`、`sentence_count`、`duration_sec` |
| `watch_sessions` | 每次播放一条 |
| `watch_events` | 明细 + `sentence_idx` + `important` + `sentence_en/zh` + `ai_note` |

路径：`~/.english-player/db.sqlite`，`~/.english-player/sessions/*.jsonl`

## 数据流

```mermaid
sequenceDiagram
  participant Play as play.py
  participant Helper as modifier_mark_helper.py
  participant Mpv as mpv+player.lua
  participant JSONL as sessions/*.jsonl
  participant Ingest as session_ingest.py
  participant DB as db.sqlite

  Play->>Mpv: 启动 + script-opts + IPC socket
  Play->>Helper: 右 Shift 监听（Darwin）
  Helper->>Mpv: IPC mark-important
  Mpv->>JSONL: 追加事件
  Mpv-->>Play: 退出
  Play->>Ingest: ingest_session_events
  Ingest->>DB: watch_events / episodes
```

## 边界实现

| 情况 | 实现 |
|------|------|
| manifest / 视频 / 字幕缺失 | `play.py` 启动前 FileNotFoundError |
| 直接路径模式 | 无 `events_file`，无 ingest，无 Shift 助手 |
| `--end <= --start` | 不设置 `--length` |
| mpv 窗口 | 默认居中 90%；**推荐连播**（`play_feed.py`）正常路径全程单实例 mpv，`--keep-open=always`，段末 IPC 切 `loadfile` 不关窗，外接屏位置自然保留。切换后必须验证 mpv 已落到目标 `path/time-pos`；若 IPC 切换失败，可重启 mpv 作为异常兜底。单独开集仍每次新 mpv，可选读 `~/.english-player/mpv_window.json` 恢复坐标 |
| 连播控制进程 | `play_feed.py` 必须持续存活并消费 `next_clip` / `end` / `remove_clip` / `quit_all` 事件；只剩 mpv 进程不算连播进行中。启动新连播前需清理 stale lock 与遗留 `feed_mpv.ipc.sock`。 |
| 辅助功能未授权 | 不启 helper；mpv OSD + stderr 提示；M 仍可用 |
| helper 启动后立刻退出 | `proc.poll()` 检测，打印 stderr |
