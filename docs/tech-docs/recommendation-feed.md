# 03 推荐逻辑 · 技术方案

行为与验收见 [../product-specs/recommendation-feed.md](../product-specs/recommendation-feed.md)。术语见 [../terminology.md](../terminology.md)。看板 UI 路由见 [dashboard.md](dashboard.md)。ASS / 入库见 [playback.md](playback.md)。

## 两个计数

| 概念 | 代码 |
|------|------|
| 复习点位 | `sentence_memory_v2` 行 / `recommendation_pool.available_sentence_count` |
| 推荐视频 | `feed_clips` 行 / `Feed.clips` / `FEED_SIZE` 上限 |

## 关键文件

| 路径 | 用途 |
|------|------|
| [`tools/forgetting.py`](../../tools/forgetting.py) | 遗忘曲线：可提取性、紧迫度、稳定性 |
| [`tools/feed.py`](../../tools/feed.py) | 拼段、`generate_feed`、`mark_clip_played`、`ensure_today_feeds` |
| [`tools/play_feed.py`](../../tools/play_feed.py) | 顺序连播 |
| [`tools/session_actions.py`](../../tools/session_actions.py) | 读 JSONL feed 动作优先级 |
| [`library/*.json`](../../library/) | 资源池 manifest |
| [`tools/notify_feed.py`](../../tools/notify_feed.py) | 生成 feed + macOS 通知 |
| [`tools/install_reminders.sh`](../../tools/install_reminders.sh) | 安装 launchd 定时任务 |
| [`launchd/*.plist`](../../launchd/) | 12:30 午间 / 21:00 晚间 |
| [`tools/export_marks.py`](../../tools/export_marks.py) | 重要句导出（见 02 模块） |
| [`tools/player.lua`](../../tools/player.lua) | `--script-opts=player-mode=feed` 时推荐快捷键绑定 |
| [`tools/dashboard.py`](../../tools/dashboard.py) | `render_feed_section`、POST `/feed/*` |

## CLI

```bash
python tools/library.py index --pool bcs-s04
python tools/play_feed.py --slot noon [--pool bcs-s04]
python tools/play.py --pool bcs-s04 --episode 5 --start 100 --end 160 --feed --feed-id … --clip-index 0

# 定时提醒（安装后自动 12:30 / 21:00）
tools/install_reminders.sh
python tools/notify_feed.py --slot noon|evening [--no-regenerate]
```

## 拼段算法（feed.py）

常量：`CLIP_TARGET_SEC=60`，`CLIP_MIN/MAX=40/90`，`CLIPS_PER_SLOT=5`。

### 遗忘曲线模型（forgetting.py）

基于 Ebbinghaus 遗忘曲线 + FSRS 思路，**不是背单词 SRS**，只决定「哪段语境该再推」：

| 概念 | 含义 |
|------|------|
| **稳定性 S** | 记忆能维持多少天（播放 feed 后 ×2，精听回看后 ×1.3） |
| **可提取性 R(t)** | `R = exp(ln(0.85) × t / S)`，预测当前还能记住多少 |
| **紧迫度** | `importance × (1 - R)`，快忘 + 曾标记/重听 → 优先推荐 |
| **间隔惩罚** | 近 3 天内已推过的同片段 ×0.35，避免重复轰炸 |

**初始稳定性**（首次标记/重听）：M 标记 0.5 天 · Enter 重听 1 天 · ← 跳句 1.5 天

**状态表** `sentence_memory`：`(episode_id, sentence_idx, stability_days, review_count, last_watch_at, last_feed_at)`

**Feed 播放** → `mark_clip_played()` 写 `feed_clips.played_at` 并延长稳定性。

### 权重（PM 行为 → 代码）

| 用户行为 | event_type | 权重 |
|----------|------------|------|
| M / 右 Shift 标记 | `manual_mark` | 5× |
| Enter 重听 | `replay` | 2× |
| ← / 双 Enter | `prev_sentence` | 1× |

数据源：`watch_events` 按 `(episode_id, sentence_idx)` 聚合。

### 流程

1. `sentence_urgency_scores()`：行为权重 × 遗忘曲线紧迫度
2. `clips_from_scores()`：每集取紧迫度最高句 → `region_from_indices()` → 去重叠 + 3 天间隔惩罚
3. 候选 `< 5`：`cold_start_clips()` 补 `source=fallback`
4. `select_clips(slot)`：
   - `noon`：优先 R < 0.85（待复习）+ 高紧迫度，尽量多集
   - `evening`：高 importance 巩固，兼顾集数分散
5. `save_feed()` → `feeds` + `feed_clips`；播放后 `mark_clip_played()` 更新 `sentence_memory`

`feed_id = {pool_id}-{YYYY-MM-DD}-{slot}`；`ensure_today_feeds()` 缺则 `generate_feed()`。

## 播放

**单段：** `dashboard` POST `/feed/play` → `play.py --episode --start --end --feed --feed-id --clip-index`  
删段：`read_feed_action` → `remove_clip` 时 `play.py` 调 `remove_clip_from_feed()`。

**连播：** `play_feed.py` → 单 mpv 窗口循环切段（`start_feed_mpv` + IPC `english-player-new-clip`）。快捷键由 `player.lua` 写入动作事件：↓ → `next_clip`，Delete / Backspace → `remove_clip`，ESC → `quit_all`：

```text
quit_all     → break
remove_clip  → remove_clip_from_feed(slot, index); retire clip 覆盖到的活跃 sentence_memory_v2 点位；continue（index 不变）
next_clip    → index++
```

不用 EDL（`write_edl` 存在但未接入 play 路径）。

`remove_clip_from_feed()` 会按 clip 的 `start_sec` / `end_sec` 找出同一 episode 中与该时间范围重叠、`retired=0` 且 `importance>0` 的推荐池点位，并批量 `retire_sentence()`。若找不到活跃点位，则退回到旧逻辑，只 retire `anchor_sentence_idx`。

## Feed 动作（session_actions.py）

扫描 JSONL 全部 `type`，优先级：`quit_all` > `remove_clip` > `next_clip` > `prev_clip` > `end`；默认 `end`。

player.lua：连播模式下 ↓ → `next_clip`，↑ → `prev_clip`，Delete / Backspace → `remove_clip`，ESC / Meta+ESC → `quit_all`。单段推荐仍保留 ESC 0.45s 防抖：单次退出，连按删除后退出。

## SQLite / 文件

| 表 / 路径 | 内容 |
|-----------|------|
| `feeds` | pool、slot、feed_date、generated_at |
| `feed_clips` | clip_index、起止、score、preview、source、played_at、anchor_sentence_idx |
| `sentence_memory` | 每句稳定性、复习次数、最后精听/Feed 时间 |
| `~/.english-player/feeds/*.json` | 生成快照 |

## 资源池 bcs-s04

Manifest：[`library/bcs-s04.json`](../../library/bcs-s04.json) — `video_dir` / `ass_dir` + 每集 `num`、`video`、`ass`、`title`。

扩展：新增 `library/<pool-id>.json`，`index` / `play` / `feed` / `dashboard` 加 `--pool`。

## 边界实现

| 情况 | 实现 |
|------|------|
| 当日 feed 已存在 | `load_feed` 命中则跳过 `generate_feed` |
| 连播删到 0 段 | while 循环自然结束，打印 Feed finished |
| mpv 非 0 退出 | `play_feed` 非 feed 动作时仍 index++ |
| 重新生成 | `dashboard` POST `/feed/regenerate` 对 noon+evening 各 `generate_feed()`（覆盖 DB） |

## 定时通知

- `launchd/com.english-player.feed-{noon,evening}.plist` → `tools/run_notify.sh` → `notify_feed.py --slot …`
- 默认：**12:30** 午间、**21:00** 晚间；通知前默认 `generate_feed()` 刷新当日 batch
- 日志：`~/.english-player/logs/notify-{noon,evening}.{log,err}`

## 待做

- 通知点击深链至看板
- 可选：推送后 HTML 摘要页
- 可选：根据用户历史拟合个性化遗忘曲线参数
