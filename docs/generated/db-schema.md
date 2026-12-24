# Database Schema

> 由 `tools/db.py`、`tools/feed.py` 维护。改表结构时请同步更新本文件。

数据库路径：`~/.english-player/db.sqlite`

## episodes

剧集索引，来自 `library.py index`。

| 列 | 类型 | 说明 |
|----|------|------|
| id | TEXT PK | `{pool_id}-e{num:02d}` |
| pool_id | TEXT | 资源池 ID |
| episode_num | INTEGER | 集号 |
| title | TEXT | 集标题 |
| video_path | TEXT | 视频绝对路径 |
| ass_path | TEXT | ASS 字幕绝对路径 |
| duration_sec | REAL | ffprobe 时长 |
| sentence_count | INTEGER | 解析后的句数 |
| last_position_sec | REAL | 续播进度（只增不减） |

## watch_sessions

每次选集播放一条会话。

| 列 | 类型 | 说明 |
|----|------|------|
| id | TEXT PK | UUID |
| episode_id | TEXT FK | → episodes.id |
| started_at | TEXT | ISO8601 UTC |
| ended_at | TEXT | 结束时间 |
| last_position_sec | REAL | 会话最远位置 |
| replay_count | INTEGER | 回看次数汇总 |
| unique_sentence_count | INTEGER | 涉及句数汇总 |

## watch_events

播放过程中的明细事件（来自 `sessions/*.jsonl`）。

| 列 | 类型 | 说明 |
|----|------|------|
| id | INTEGER PK | 自增 |
| session_id | TEXT FK | → watch_sessions.id |
| episode_id | TEXT FK | → episodes.id |
| event_type | TEXT | `replay`, `prev_sentence`, `next_sentence`, `manual_mark`, `progress`, `shutdown`, feed 动作等 |
| time_pos | REAL | 播放位置（秒） |
| sentence_idx | INTEGER | 字幕句索引 |
| important | INTEGER | 1 = 重要句 |
| sentence_en | TEXT | 英文句（标记时回填） |
| sentence_zh | TEXT | 中文句 |
| ai_note | TEXT | 如 `user_marked_important` |
| created_at | TEXT | ISO8601 UTC |

**索引：** `(episode_id, event_type)`、`(episode_id, important)`

## feeds

每日推荐批次。

| 列 | 类型 | 说明 |
|----|------|------|
| id | TEXT PK | `{pool_id}-{YYYY-MM-DD}-{slot}` |
| pool_id | TEXT | 资源池 |
| slot | TEXT | `noon` / `evening` |
| feed_date | TEXT | 日期 |
| generated_at | TEXT | 生成时间 |

**唯一约束：** `(pool_id, slot, feed_date)`

## feed_clips

批次内的片段。

| 列 | 类型 | 说明 |
|----|------|------|
| id | INTEGER PK | 自增 |
| feed_id | TEXT FK | → feeds.id |
| clip_index | INTEGER | 批内序号 |
| episode_id | TEXT | 来源集 |
| start_sec | REAL | 片段起点 |
| end_sec | REAL | 片段终点 |
| score | REAL | 推荐得分 |
| preview_text | TEXT | 台词预览 |
| source | TEXT | `watch` / `fallback` |
| played_at | TEXT | Feed 播放时间 |
| anchor_sentence_idx | INTEGER | 锚点句 |
| grade | TEXT | 播放后评级（v2） |
| replay_count | INTEGER | Feed 内重听次数 |
| difficulty_at_play | REAL | 播放时难度快照 |
| stability_at_play | REAL | 播放时稳定性快照 |

## sentence_memory

遗忘曲线 v1 状态（逐步迁移至 v2）。

| 列 | 类型 | 说明 |
|----|------|------|
| episode_id | TEXT | 复合 PK |
| sentence_idx | INTEGER | 复合 PK |
| stability_days | REAL | 记忆稳定性（天） |
| review_count | INTEGER | 复习次数 |
| last_watch_at | TEXT | 最后精听时间 |
| last_feed_at | TEXT | 最后 Feed 曝光时间 |
| primary_event | TEXT | 主要行为类型 |

## sentence_memory_v2

信号驱动的记忆调度（FSRS 思路，非背单词 SRS）。

| 列 | 类型 | 说明 |
|----|------|------|
| episode_id, sentence_idx | | 复合 PK |
| stability_days | REAL | 稳定性 |
| difficulty | REAL | 难度 |
| watch_exposure_count | INTEGER | 精听曝光 |
| feed_exposure_count | INTEGER | Feed 曝光 |
| total_replay_count | INTEGER | 总回看 |
| first_seen_at, last_watch_at, last_feed_at | TEXT | 时间戳 |
| importance | REAL | 重要性得分 |
| marked, mark_count | | 标记状态 |
| watch_replay_count | INTEGER | 精听回看 |
| retired | INTEGER | 是否退役 |
| feed_replay_count | INTEGER | Feed 内重听 |
| consecutive_clean_passes | INTEGER | 连续顺利通过次数 |

## training_attempts

训练答题历史，用于将易错句提前到后续训练队列。

| 列 | 类型 | 说明 |
|----|------|------|
| id | INTEGER | 自增主键 |
| pool_id, episode_id, sentence_idx | | 训练句定位 |
| question_type | TEXT | `listen` / `cloze` / `order` |
| is_correct | INTEGER | 1 正确，0 错误 |
| created_at | TEXT | 答题时间 |

## 文件系统（非 SQLite）

| 路径 | 说明 |
|------|------|
| `~/.english-player/sessions/<session_id>.jsonl` | 原始播放事件 |
| `~/.english-player/sessions/<session_id>.ipc.sock` | mpv IPC（Darwin） |
| `~/.english-player/feeds/*.json` | 推荐生成快照 |
| `~/.english-player/training-clips/*.mp4` | 训练题按需生成的无字幕 H.264/AAC 原片缓存 |
| `<ass_path>.segments.json` | ASS 句轴缓存 |
