# 03 推荐逻辑 · 技术方案

> **行为与 source of truth：** [`docs/product-specs/recommendation-feed.md`](../product-specs/recommendation-feed.md)
>
> **术语：** [`docs/terminology.md`](../terminology.md)
>
> **看板布局：** [`docs/product-specs/dashboard.md`](../product-specs/dashboard.md)
>
> **播放器交互：** [`docs/product-specs/playback.md`](../product-specs/playback.md)

本 doc 描述「重点句子驱动」推荐系统的实现。产品决策已在产品 spec 第八节拍板（Q1–Q11），本 doc 不重新决策行为，只描述如何用代码、SQL、数据结构实现它。

---

## 1. 整体数据流

```
   ┌─────────────────────────────────────────────────────────┐
   │ 1. 用户播放器内操作 (M / Enter / ← )                       │
   │    ↓ player.lua append JSONL                            │
   │    ~/.english-player/sessions/<sid>.jsonl               │
   └────────────────────┬────────────────────────────────────┘
                        │ play.py / play_feed.py 退出后
                        ▼
   ┌─────────────────────────────────────────────────────────┐
   │ 2. session_ingest.ingest_session_events                 │
   │    ├─ insert watch_events                               │
   │    ├─ signal_processor.process_watch_signals            │
   │    │     升级 sentence_review (status, 计数, stability)  │
   │    └─ 触发 marks export                                  │
   └────────────────────┬────────────────────────────────────┘
                        │ feed 模式额外触发
                        ▼
   ┌─────────────────────────────────────────────────────────┐
   │ 3. signal_processor.process_feed_clip                    │
   │    ├─ 计算干净通过 (3-句窗口判定)                          │
   │    ├─ +1 / 清零 clean_pass_count                         │
   │    └─ 第 2 次干净通过 → stability ≥ 14 天（仍 reviewing）   │
   │    或 process_feed_clip_abandoned (Delete)               │
   │    └─ 把视频里所有 reviewing 句标 status='abandoned'      │
   └────────────────────┬────────────────────────────────────┘
                        │ 看板访问时
                        ▼
   ┌─────────────────────────────────────────────────────────┐
   │ 4. recommender.build_today_feed                          │
   │    ├─ 读 user_settings.daily_goal (默认 30)              │
   │    ├─ 排序所有 status='reviewing' → 取 top N             │
   │    ├─ 聚类相邻 (同集 ≤60s) → 簇                          │
   │    ├─ 拼视频起止 (前1句语境 / 40s 下限 / ≥15s 沉默不跨)    │
   │    ├─ 超 5 分钟拆条                                       │
   │    └─ 写 feeds / feed_clips                              │
   └────────────────────┬────────────────────────────────────┘
                        ▼
   ┌─────────────────────────────────────────────────────────┐
   │ 5. dashboard.render                                      │
   │    今日复习卡：进度 / 每日目标 / 单主按钮 / 启动状态       │
   │    内部 feed 队列不在主界面逐条渲染                         │
   └─────────────────────────────────────────────────────────┘
```

关键文件（重构后）：

| 路径 | 角色 |
|------|------|
| [`tools/db.py`](../../tools/db.py) | SQLite schema、迁移 |
| [`tools/scheduler.py`](../../tools/scheduler.py) | 权重 / 遗忘曲线 / 干净通过判定的纯函数 |
| [`tools/recommender.py`](../../tools/recommender.py) | 排序、聚类、拼视频、写 feed |
| [`tools/daily_feed.py`](../../tools/daily_feed.py) | 一天一条 feed 的存取 + 复习更多追加 |
| [`tools/signal_processor.py`](../../tools/signal_processor.py) | 干净通过判定、状态机更新、放弃 |
| [`tools/session_ingest.py`](../../tools/session_ingest.py) | JSONL → DB |
| [`tools/coverage.py`](../../tools/coverage.py) | 「完整播过」判定（沿用） |
| [`tools/today_progress.py`](../../tools/today_progress.py) | 看板顶部进度 / 状态机 |
| [`tools/recommendation_pool.py`](../../tools/recommendation_pool.py) | 看板「复习池」侧栏数据 |
| [`tools/dashboard.py`](../../tools/dashboard.py) | HTML 渲染、HTTP 路由 |
| [`tools/feed.py`](../../tools/feed.py) | Clip / Feed dataclass + schema |
| [`tools/play.py`](../../tools/play.py) / [`tools/play_feed.py`](../../tools/play_feed.py) | mpv 调用与连播 |

被删除：旧 `tools/feed_composer.py`、`tools/rolling_feed.py`、`tools/forgetting.py`（被 scheduler.py 全面替代）。

---

## 2. 数据模型

### 2.1 既有表（沿用）

| 表 | 用途 |
|----|------|
| `episodes` | 集 manifest（pool_id、episode_num、video_path、ass_path…） |
| `watch_sessions` | mpv 一次播放会话 |
| `watch_events` | 每次按键事件（manual_mark / replay / prev_sentence / progress / shutdown） |
| `feeds` | 每个 pool 每天 1 条 feed（去掉了 slot 概念，但字段保留兼容） |
| `feed_clips` | feed 里的每段视频 |

### 2.2 `sentence_memory_v2` 字段升级（核心存储）

本表继续作为「每个重点句子」的存储。重命名上一版的几个字段以匹配产品语义，新增 4 个字段：

```sql
CREATE TABLE sentence_memory_v2 (
    episode_id    TEXT NOT NULL,
    sentence_idx  INTEGER NOT NULL,

    -- 行为强度计数（拆开三种行为）
    mark_count            INTEGER DEFAULT 0,    -- M / 右 Shift 标记
    replay_only_count     INTEGER DEFAULT 0,    -- Enter/← 单次重听
    prev_sentence_count   INTEGER DEFAULT 0,    -- Enter/← 连按 2 次跳上一句
    watch_replay_count    INTEGER DEFAULT 0,    -- = replay_only_count + prev_sentence_count（保留作汇总）

    -- 时间戳
    first_seen_at   TEXT,
    last_watch_at   TEXT,   -- 最后一次「在剧里操作过」时间
    last_feed_at    TEXT,   -- 最后一次「在推荐视频里被播」时间

    -- 状态（核心）
    status          TEXT NOT NULL DEFAULT 'reviewing',
                    -- 'reviewing' | 'abandoned'  （legacy 'mastered' 不再写入）
    status_changed_at TEXT,

    -- 干净通过计数
    clean_pass_count          INTEGER DEFAULT 0,  -- ≥2 → 逻辑「已掌握」+ stability ≥ 14d

    -- 遗忘曲线
    stability_days  REAL DEFAULT 0.5,
    difficulty      REAL DEFAULT 0.5,           -- 仍用作 stability 增长系数的调节

    -- 节奏惩罚提示
    heard           INTEGER DEFAULT 0,    -- 整集播放中精听过 → 节奏惩罚 ×0.6
    heard_at        TEXT,

    -- 旧字段兼容（保留但不依赖）
    retired                 INTEGER DEFAULT 0,
    importance              REAL DEFAULT 0.0,
    marked                  INTEGER DEFAULT 0,
    feed_exposure_count     INTEGER DEFAULT 0,
    watch_exposure_count    INTEGER DEFAULT 0,
    total_replay_count      INTEGER DEFAULT 0,
    feed_replay_count       INTEGER DEFAULT 0,
    consecutive_clean_passes INTEGER DEFAULT 0,

    PRIMARY KEY (episode_id, sentence_idx)
);
```

> **为什么不新建表？** 现有数据已在 `sentence_memory_v2`，没有「全部重置」的必要。新增字段 + 一次性迁移把旧数据映射到新状态，零数据丢失，向前一直加列即可。

#### 状态机字段语义

- `status='reviewing'`：句子在复习池里，参与排序（含逻辑「已掌握」子集）。
- `status='abandoned'`：用户连播按 Delete 时 clip 内活跃 reviewing 句子批量打。
- **逻辑「已掌握」**：`status='reviewing' AND clean_pass_count >= 2`；stability 被拉到 ≥ 14 天，权重极低但仍参与 `score_candidates`。
- legacy `status='mastered'`：一次性迁移回 `reviewing` + stability ≥ 14；新逻辑不再写入。
- 用户重新按 M / Enter / ← 操作已放弃句 → `reviewing`；操作已掌握句 → `clean_pass_count=0` + stability 重置为 `initial_stability(...)`。

迁移规则（`db.ensure_memory_v2_schema` 中执行一次）：

```sql
-- 1. 添加新列
ALTER TABLE sentence_memory_v2 ADD COLUMN status TEXT NOT NULL DEFAULT 'reviewing';
ALTER TABLE sentence_memory_v2 ADD COLUMN status_changed_at TEXT;
ALTER TABLE sentence_memory_v2 ADD COLUMN clean_pass_count INTEGER DEFAULT 0;
ALTER TABLE sentence_memory_v2 ADD COLUMN replay_only_count INTEGER DEFAULT 0;
ALTER TABLE sentence_memory_v2 ADD COLUMN prev_sentence_count INTEGER DEFAULT 0;

-- 2. retired → abandoned
UPDATE sentence_memory_v2 SET status='abandoned' WHERE retired = 1;

-- 3. 旧 consecutive_clean_passes >= 2 → 保留 reviewing，拉 stability
UPDATE sentence_memory_v2
SET clean_pass_count = consecutive_clean_passes,
    stability_days = MAX(COALESCE(stability_days, 0.5), 14.0)
WHERE retired = 0 AND status = 'reviewing'
  AND COALESCE(consecutive_clean_passes, 0) >= 2;

-- 6. Q12 一次性：legacy status='mastered' → reviewing + stability ≥ 14
UPDATE sentence_memory_v2
SET status = 'reviewing',
    stability_days = MAX(COALESCE(stability_days, 0.5), 14.0)
WHERE status = 'mastered';

-- 4. clean_pass_count 由 consecutive_clean_passes 继承
UPDATE sentence_memory_v2
SET clean_pass_count = COALESCE(consecutive_clean_passes, 0)
WHERE clean_pass_count = 0;

-- 5. replay_only_count / prev_sentence_count 由 watch_events 重建
INSERT-OR-aggregate 见 db._migrate_split_replay_counts (Python)
```

### 2.3 新增 `user_settings`

```sql
CREATE TABLE user_settings (
    pool_id        TEXT PRIMARY KEY,
    daily_goal     INTEGER NOT NULL DEFAULT 30,
    updated_at     TEXT
);
```

只存「每日目标」一项（Q1: 默认 30，预设 10/20/30/50/80/100/150/200）。
跨用户隔离 by pool_id，本地工具实际只有一个用户，但保留扩展性。

### 2.4 `feed_clips` 字段升级

```sql
ALTER TABLE feed_clips ADD COLUMN review_indices TEXT;  -- JSON list[int]
ALTER TABLE feed_clips ADD COLUMN is_extra INTEGER DEFAULT 0;
                              -- 0=今日目标, 1=「复习更多」追加
```

- `review_indices`：拼视频时，本视频时间范围内所有 `status='reviewing'` 且参与本次 top-N 的句子 idx 列表。播放干净通过判定、删除连坐放弃，都基于这个列表。
- `is_extra`：状态机用——`is_extra=0` 全部 played 时即「今日达成」。

`feeds` 表保留原结构，`slot` 字段统一写 `'daily'`（兼容旧 noon/evening 不再用）。每天每池一条记录，`feed_date = YYYY-MM-DD`。

---

## 3. 算法实现

### 3.1 行为强度（因子 A）

```python
def behavior_intensity(mark_count, replay_only_count, prev_sentence_count):
    return 5.0 * mark_count + 2.0 * replay_only_count + 1.0 * prev_sentence_count
```

来源：`watch_events` JSONL：
- `manual_mark` → `mark_count++`
- `replay` → `replay_only_count++`
- `prev_sentence` → `prev_sentence_count++`

> ⚠ `watch_event_merge.collapse_replay_into_prev` 已保证 Enter→Enter 0.45s 内合并成单个 `prev_sentence`，不会重复计数。

### 3.2 该再听了（因子 B）

复用 Ebbinghaus / FSRS 思路：

```python
R(t, S) = exp(ln(0.85) * t / S)
forgetting_score = max(0.0, 1.0 - R)

# t = days since last user action OR last feed playback (取较近)
last_seen = max(last_watch_at, last_feed_at)
elapsed_days = (now - last_seen) / 86400
```

稳定度 S 更新：
- 首次入池：`S = 0.4`（M 标） / `0.6`（Enter 重听） / `0.8`（跳上一句）—— 较快遗忘
- 每次干净通过：`S = grow(S, 2×)`；**当 `clean_pass_count` 达到 2**：`S = max(S, 14.0)`（`MASTERED_STABILITY_DAYS`）
- 整集精听过（`heard=1`）：`S *= 1.3`
- 重听 / 重标 in feed：`S` 不变（但 re-mark 已掌握句会重置 S）

### 3.3 节奏惩罚（因子 C）

```python
def pacing_penalty(row, now):
    pen = 1.0
    if row.last_feed_at and days_since(row.last_feed_at, now) <= 2:
        pen *= 0.5
    if row.clean_pass_count >= 1:
        pen *= 0.4
    if row.heard == 1:
        pen *= 0.6
    return pen
```

> **设计意图：** 所有惩罚都是乘法系数，永远 > 0。即使被惩罚到 0.5×0.4×0.6 = 0.12，只要遗忘度足够高，仍可能进 top N。这就是产品 spec 反复强调的"相对权重，不是硬过滤"。

### 3.4 句子总权重

```python
def sentence_weight(row, now):
    a = behavior_intensity(row.mark_count, row.replay_only_count, row.prev_sentence_count)
    if a == 0:
        return 0.0          # 还没有任何信号 → 不进池子
    elapsed = days_since(max(row.last_watch_at, row.last_feed_at), now)
    b = 1.0 - retrievability(elapsed, row.stability_days)
    c = pacing_penalty(row, now)
    return a * b * c
```

新用户：没有任何 `last_feed_at` / `clean_pass_count` / `heard` → 所有惩罚都是 1，直接按 `a * b` 排序。

### 3.5 干净通过判定

播放器播过一条 feed clip 时，调用 `signal_processor.process_feed_clip(events_path, clip, conn)`：

```python
def process_feed_clip(events_path, clip, conn):
    sentences = load_or_parse_sentences(ass_path)
    review_indices = clip.review_indices  # 从 feed_clips JSON 读
    events_in_clip = [
        e for e in load_events_jsonl(events_path)
        if clip.start_sec - 0.5 <= e["time_pos"] <= clip.end_sec + 0.5
    ]

    # 1. 找出本 clip 实际播过的最远位置
    max_t = max((e["time_pos"] for e in events_in_clip), default=clip.start_sec)

    # 2. 哪些 sentence idx 在本 clip 时间范围内被「挣扎过」
    struggle_indices = set()
    for e in events_in_clip:
        if e["type"] in {"manual_mark", "replay", "prev_sentence"}:
            idx = e.get("sentence_idx") or sentence_at_time(sentences, e["time_pos"])
            if idx is not None:
                struggle_indices.add(int(idx))

    # 3. 逐个 reviewing 句子判定
    for x in review_indices:
        sentence_x = sentences[x]
        if max_t < sentence_x.end - 0.5:
            continue                # 没完整播到 X，不计数

        window = {x - 1, x, x + 1} & set(range(len(sentences)))
        if struggle_indices & window:
            # 窗口内有挣扎 → 清零
            _set_clean_pass(conn, episode_id, x, 0)
        else:
            new_count = current_clean_pass(conn, episode_id, x) + 1
            _set_clean_pass(conn, episode_id, x, new_count)
            _grow_stability(conn, episode_id, x)
            if new_count >= 2:
                _set_stability(conn, episode_id, x, max(current, 14.0))
                # status stays 'reviewing' — no _set_status('mastered')
```

**邻居牵连**：B 出问题（在 B 的 time 范围内有 replay event），则 A 的窗口 {A-1, A, B}（B = A+1）包含 B，A 也清零。这是 spec 第 5.4 节的明确要求。

### 3.6 已放弃判定

```python
def process_feed_clip_abandoned(conn, clip, ...):
    # clip.review_indices 在生成 feed 时已存
    for idx in clip.review_indices:
        row = get_memory_v2(conn, clip.episode_id, idx)
        if row and row["status"] == "reviewing" and row["clean_pass_count"] < 2:
            _set_status(conn, clip.episode_id, idx, "abandoned")
            # logically mastered (clean_pass_count >= 2) 不受影响
            # 已 abandoned 子句天然 idempotent
```

入口：`play_feed.run_feed` 在 `action == "remove_clip"` 时调 `daily_feed.remove_clip_and_abandon`，后者读 `clip.review_indices` JSON，逐个调 `_set_status`。

### 3.7 复活逻辑

`session_ingest.process_watch_signals` 处理新的 manual_mark / replay / prev_sentence 时，对每个被操作的句子：

```python
if existing_status == "abandoned":
    set_status(..., "reviewing")
if clean_pass_count >= 2:
    clean_pass_count = 0
    stability_days = initial_stability(mark_count, replay_only_count, prev_sentence_count)
    # 行为强度计数累加（标 / 重听等会让权重立刻翻高）
```

### 3.8 拼视频算法（recommender.py）

```python
def build_today_feed(pool_id, daily_goal=None, extra=False):
    # daily_goal 默认从 user_settings 读
    candidates = sorted_review_candidates(conn, pool_id)
    if not candidates:
        return EmptyFeed(reason="cold_start")
    target = daily_goal or get_daily_goal(conn, pool_id)
    if extra:
        already_in_today = set(...)        # 已在今天 feed 里的句子
        candidates = [c for c in candidates if c.key not in already_in_today]
    top_n = candidates[:target]

    clips = cluster_to_clips(top_n)
    clips = split_oversize_clips(clips)
    clips = dedupe_overlapping(clips)
    clips.sort(key=lambda c: (-c.total_weight, c.episode_num, c.start_sec))
    return clips
```

#### 聚类

```python
def cluster_to_clips(top_n_with_weights):
    # 按 (episode_num, start_sec) 排序
    sorted_pts = sorted(top_n_with_weights, key=lambda r: (r.episode_id, r.start_sec))
    clusters = []
    current = []
    for pt in sorted_pts:
        if (current
            and pt.episode_id == current[-1].episode_id
            and pt.start_sec - current[-1].end_sec <= 60.0):
            current.append(pt)
        else:
            if current:
                clusters.append(current)
            current = [pt]
    if current:
        clusters.append(current)
    return [region_from_cluster(c) for c in clusters]
```

#### 起止与沉默

```python
def region_from_cluster(cluster, sentences):
    SILENCE = 15.0
    TARGET = 60.0
    MIN_DUR = 15.0
    MAX_DUR = 300.0

    first_idx = cluster[0].sentence_idx
    last_idx  = cluster[-1].sentence_idx

    # 起点：扩 1 句语境（无论是不是重点句），但不跨 ≥15s 沉默
    start_idx = first_idx
    if first_idx > 0:
        prev_end = sentences[first_idx - 1].end
        if sentences[first_idx].start - prev_end < SILENCE:
            start_idx = first_idx - 1

    # 终点：先取簇最晚句结束；若 < 40s，往后扩 1-2 句凑时长
    end_idx = last_idx
    while end_idx + 1 < len(sentences):
        cur_dur = sentences[end_idx].end - sentences[start_idx].start
        if cur_dur >= 40.0:
            break
        next_gap = sentences[end_idx + 1].start - sentences[end_idx].end
        if next_gap >= SILENCE:
            break
        end_idx += 1

    return Region(
        episode_id   = cluster[0].episode_id,
        start_sec    = sentences[start_idx].start,
        end_sec      = sentences[end_idx].end,
        review_idxs  = [pt.sentence_idx for pt in cluster],
    )
```

#### 拆条（> 5 分钟）

```python
def split_oversize_clip(clip, sentences):
    if clip.duration_sec <= 300:
        return [clip]
    # 1. 找簇内最大 gap
    review = sorted(clip.review_idxs)
    gaps = [(review[i+1] - review[i],
             sentences[review[i]].end,
             sentences[review[i+1]].start,
             i)
            for i in range(len(review) - 1)]
    biggest = max(gaps, key=lambda g: g[2] - g[1])
    gap_sec = biggest[2] - biggest[1]
    if gap_sec >= 30.0:
        split_idx = biggest[3]
        left  = review[:split_idx + 1]
        right = review[split_idx + 1:]
    else:
        # 二等分，落在某句结尾
        mid_t = (clip.start_sec + clip.end_sec) / 2
        ...
    return [Region(left...), Region(right...)]
```

#### 去重叠

```python
def dedupe_overlapping(clips):
    # 同集内若两条 clip 时间重叠，保留 review 加权和较高的那条
    by_ep = defaultdict(list)
    for c in clips:
        by_ep[c.episode_id].append(c)
    kept = []
    for ep, clips_ep in by_ep.items():
        clips_ep.sort(key=lambda c: -sum_weights(c.review_idxs))
        used = []
        for c in clips_ep:
            if not any(overlaps(c, k) for k in used):
                used.append(c)
        kept.extend(used)
    return kept
```

#### 排序展示

```python
final = sorted(
    clips,
    key=lambda c: (
        -sum_weights(c.review_idxs),  # 主：总权重降序
        c.episode_num,                # 次：集号升序
        c.start_sec,                  # 三：起点升序
    ),
)
```

同集多条连续展示自然满足（episode_num 相同的会挨着）。

### 3.9 today_progress.py 顶部三块的实际数据

```python
@dataclass
class PoolStats:        # 顶部第 1 块「你的复习池」
    marked_total: int         # 累计被 M 标过的句子（即 mark_count >= 1 的数量）
    replayed_total: int       # 累计回看过的句子（watch_replay_count >= 1）
    mastered_total: int       # reviewing AND clean_pass_count >= 2
    abandoned_total: int      # status='abandoned'
    reviewing_total: int      # active queue: reviewing AND clean_pass_count < 2
    estimated_videos: int     # 当前复习池能拼出大约几条视频（按 daily_goal 估算）

@dataclass
class TodayProgress:    # 顶部第 2 块「今日复习」
    daily_goal: int               # user_settings.daily_goal
    today_total_sentences: int    # 今日 feed 里 reviewing 句子总数（≤ daily_goal）
    today_played_sentences: int   # 今天已被播完 clip 覆盖的 reviewing 句子数
    today_video_count: int        # 今日 feed clip 总数
    today_played_videos: int      # 已播完的 clip 数
    today_heard_lines: int        # 已听过的字幕台词总数（含语境）
    mastered_today: int           # 今天升级到 mastered 的句子数
    state: str  # 'not_started' | 'in_progress' | 'goal_done' | 'extra_in_progress' | 'all_done' | 'cold_start'
```

`state` 状态机：
- `cold_start`：复习池 `reviewing` 数 == 0 且无历史信号 → 引导文案，**无主按钮**
- `not_started`：池有句子，但今天 feed 不存在或 `played_count == 0` → 主按钮「开始复习」；看板渲染路径**不预生成** feed
- `in_progress`：有未播的非 extra clip → 主按钮「复习」
- `goal_done`：今日目标 clip 全部播完、无未播 extra → 主按钮「复习更多」
- `extra_in_progress`：有未播的 `is_extra=1` clip → 主按钮「复习」
- `all_done`：活跃复习池（`reviewing` 且 `clean_pass_count < 2`）== 0 → 灰按钮「去看新内容」

### 3.10 主按钮路由与「复习更多」

看板只有**一个主 CTA**，产品语义统一为 `start_or_continue_feed`：

| `state` | 服务端行为 |
|---------|------------|
| `not_started` | 若无 feed → `build_today_feed`；然后 `play_feed` 从第一条未播 clip 连播 |
| `in_progress` / `extra_in_progress` | 直接 `play_feed` 从第一条未播 clip 连播 |
| `goal_done` | `append_extra(count=daily_goal)` → 连播 |

当前实现可继续复用兼容路由 POST `/feed/play-all`，但它只允许由顶部主 CTA 调用，按钮文案不得出现「播放全部」。若后续重命名为 `/feed/start-or-continue`，行为必须保持一致。

**已删除的 UI 路由**（函数层保留供脚本/测试）：
- ~~POST `/feed/regenerate`~~ — 队列模型无「重新生成」
- ~~POST `/feed/play-all` 作为可见「播放全部」入口~~ — 合并入主按钮；路由名可作为兼容实现细节保留
- ~~POST `/feed/load-more`~~ — 合并入 `start-or-continue`（`goal_done` 分支）

保留：
- POST `/feed/daily-goal` { goal=N }：写 `user_settings.daily_goal`，触发 `regenerate_today_feed` 重排（已播 clip 保留 `played_at`）
- POST `/feed/play` { index=N }：单条 clip 播放（内部/调试；今日推荐主界面不展示逐条卡片）

**看板渲染约束：**
- `?tab=feed` 只渲染今日复习卡 + 单主按钮；不渲染 `.feed-list`、`.feed-clip`、推荐池子 Tab、二级播放按钮。
- 启动成功/失败/已有连播的状态提示显示在今日复习卡内。
- 隐藏 Tab（如 Phrase Loop、播放看板）可以有自己的按钮，但不得在今日推荐可见区域制造第二个推荐播放入口。

**连播进程约束：**
- `play_feed.py` 必须持有 `play_feed.lock`，且控制进程存活期间才算连播进行中。
- `feed_playback_running()` 如果能拿到锁，必须把 stale lock 清掉并返回 false；不能只因锁文件里有 zombie PID 就认为连播存在。
- 若 `play_feed.py` 异常退出，异常必须写入 `~/.english-player/logs/play_feed.log`。
- 启动新 feed 前若发现遗留 `feed_mpv.ipc.sock`，先尝试 IPC `quit` 清理旧 mpv，避免只剩孤儿 mpv 播整集。
- 手动 `↓` 产生 `next_clip`，表示跳过当前视频；不标记 `played_at`，不执行 clean-pass / mastered 更新。只有自然 `end` 才算完整播放。

**预生成策略：**
- `dashboard.render` → `load_current_feed` only（无 feed 时不调用 `ensure_today_feed`）
- `notify_feed.py` / `scheduler_tick.py` → 仍可 `ensure_today_feed`（推送通知需要已知 clip 数）

### 3.11 跨天

每次访问看板时：

```python
feed = load_current_feed(pool_id)  # 只读，不自动 build
progress = compute_today_progress(pool_id, feed)
# not_started 且无 feed → 展示「开始复习」，等用户点击再 build_today_feed
```

昨天的 `feeds`/`feed_clips` 行保留在 DB（用于学习数据查询），但不再被 dashboard 使用。`session_ingest` 不做跨天迁移（产品 Q6：不迁移）。

### 3.12 冷启动 & 终态

```python
def feed_for_today(pool_id):
    reviewing_count = count_status(conn, pool_id, 'reviewing')
    if reviewing_count == 0:
        if any_history_signal(conn, pool_id):
            return Feed(empty, state='all_done')   # 全部学完
        return Feed(empty, state='cold_start')     # 还没标过任何句
    return build_today_feed(pool_id)
```

---

## 4. 历史代码删除 / 改名

| 旧 | 新 |
|----|----|
| `feed_composer.py` 的三队列 (urgent/due/near_due) | **删除**，由单一权重排序替代 |
| `feed_composer.cold_start_candidates` | **删除**，冷启动改为引导消息 |
| `feed_composer.compose_feed` 含 `include_advance` 提前复习 | **删除**，整合到 `recommender.append_extra` |
| `scheduler.FEED_SIZE = 50` 硬上限 | **删除**，由 daily_goal 自然控制 |
| `scheduler.SAME_EPISODE_MAX_PER_FEED` / `SAME_EPISODE_MAX_ROLLING` | **删除**，无硬过滤 |
| `scheduler.WEEKLY_CAP_PER_SENTENCE` | **删除** |
| `scheduler.COOLDOWN_SAME_CLIP_DAYS` / `COOLDOWN_MINUTES` | **保留为常量**（2 天用于节奏惩罚） |
| `scheduler.R_URGENT / R_DUE / R_NEAR_DUE` | **删除**，无队列概念 |
| `rolling_feed.py`（regenerate / append / load_current_feed / maybe_regenerate） | **替换为** `daily_feed.py`（更直白命名） |
| `forgetting.py` 旧公式 | **删除** |
| `sentence_memory` (v1) 表 | 保留兼容，但代码不再写入 |
| `dashboard.py` advance / 提前复习 UI | **替换为** 单一主 CTA「开始复习 / 复习 / 复习更多」 |
| `dashboard.py` `/feed/regenerate` / `/feed/load-more` | **删除可见入口**；统一主 CTA 行为 |
| `dashboard.py` `/feed/play-all` | **保留兼容路由可选**，只能承载顶部主 CTA；页面文案不得出现「播放全部」 |

`feed.py` 保留：`Clip`、`Feed` dataclass、`ensure_feed_schema`、`load_feed`、`save_feed`、`feed_unplayed_items`、`active_memory_indices_in_range`。删除：`clips_from_scores`、`cold_start_clips`、`select_clips`、`_candidates_to_clips`、`mark_clip_played`、`remove_clip_from_feed`（后两个迁到 `daily_feed.py`）、`due_sentence_count`、`sentence_urgency_scores`、`recent_feed_penalty`、`region_from_indices`。

---

## 5. CLI / 入口

```bash
# 看板（保留）
python tools/dashboard.py --pool bcs-s04 --port 8765

# 单次播放 (保留)
python tools/play.py --pool bcs-s04 --episode 5

# 推荐连播（保留入口名，内部走 daily_feed）
python tools/play_feed.py --pool bcs-s04

# 索引集
python tools/library.py index --pool bcs-s04

# 提醒（保留，调用 daily_feed.ensure_today_feed）
python tools/notify_feed.py --slot noon --pool bcs-s04
```

---

## 6. 测试策略

`python3 -m unittest discover -s tools` 必须全部通过。

新增 / 重写测试（至少 5 个关键单测）：

1. **`test_recommender.py::test_clean_pass_with_neighbor_struggle`** — 邻居 B 出问题导致 A / C 也清零
2. **`test_recommender.py::test_cluster_packs_close_marks_in_one_clip`** — 同集相邻 ≤60s 合并 / 单句独立 / 15s 沉默
3. **`test_recommender.py::test_split_oversize_clip_over_5_min`** — > 5 分钟拆条
4. **`test_recommender.py::test_two_clean_passes_sets_high_stability_stays_reviewing`** — clean_pass_count 2 时 stability ≥ 14、仍 reviewing
5. **`test_recommender.py::test_mastered_sentence_still_scored_but_low_weight`** — 已掌握句仍在候选里但权重远低于新 mark
6. **`test_recommender.py::test_legacy_mastered_rows_migrated_to_reviewing`** — 旧 mastered 行回写 reviewing + stability ≥ 14
7. **`test_recommender.py::test_delete_abandons_all_reviewing_in_clip`** — 连播 Delete 整条作废
6. **`test_recommender.py::test_cross_day_does_not_migrate`** — 跨天 feed 由新 daily_goal 重排
7. **`test_scheduler.py::test_behavior_intensity_weights`** — 5/2/1 权重
8. **`test_scheduler.py::test_pacing_penalty_multiplicative`** — 系数乘法、最小新用户为 1.0
9. **`test_today_progress.py::test_state_machine_transitions`** — 进行中 → 达成 → 额外 → 终态

端到端 smoke：

```bash
# 1. 模拟 watch session 写入若干 manual_mark / replay
# 2. 触发 build_today_feed
# 3. 断言 feed.clips 数量 > 0、每条 clip 含 review_indices
# 4. 模拟连播一条 clip，注入 events 没有 replay → 断言 clean_pass_count + 1
# 5. 再播一次 → 断言 status 仍 reviewing、stability >= 14
# 6. 删除另一条 clip → 断言该 clip review_indices 全部 status='abandoned'
# 7. dashboard.render → 关键文本「已掌握」「已放弃」「复习更多」存在
```

---

## 7. 数据库迁移可逆性

- 所有 ALTER TABLE 都是 ADD COLUMN，旧字段保留，旧代码若残留可读到旧值。
- `status` 字段一次性回填，幂等：同一脚本再跑一次结果不变（用 `WHERE status='reviewing' AND retired=1` 之类的限定）。
- 备份建议：本地工具，没有用户数据安全风险，用户自带备份脚本。如需回滚，`UPDATE sentence_memory_v2 SET status='reviewing' WHERE 1` 即恢复全员复习中（数据计数本身不变）。

---

## 8. 边界情况

| 场景 | 实现 |
|------|------|
| 复习池 0 句（全新用户） | `feed.state='cold_start'`；dashboard 渲染引导提示 + 「打开第 1 集」按钮 |
| 复习池非空、目标 = 0 | feed.clips = []，进度 0/0，引导调整目标 |
| 目标 > 池子剩余 | top N 截到池子大小，进度按实际 |
| 同一天再次访问 | `load_feed(today)` 直接返回已生成快照 |
| 调整目标 | 立即重排，已播 clip 的 `played_at` 保留；新 top 中已经 played 的句子不再次入 clip |
| 「复习更多」 | 追加 is_extra=1 的 clip 到底部，原有顺序不动 |
| 全部已掌握 + 已放弃（无活跃句） | `state='all_done'`，dashboard 显示终态 |
| 已掌握句再被 M 标 | `clean_pass_count=0`，stability 重置，回到正常权重 |
| 已 abandoned 的句子再被 M 标 | 同上 |
| 连播 Delete 视频 | `daily_feed.remove_clip_and_abandon` → 把 clip.review_indices 全部 status='abandoned'，下一条视频 |
| 单段播放（非连播）按 ESC×2 删 | 同上路径（语义统一） |

---

## 9. 待做 / 后续

- 复活时清零 clean_pass_count + 重置 stability（Q12：用户再标说明需要重新巩固）
- 通知点击深链：保留 `tools/notify_feed.py`，可后续接 `&clip_index=` 跳到对应 clip。
- 旧 `sentence_memory` (v1) 表清理：等数据稳定后可 `DROP TABLE`。
- 节奏惩罚系数（0.5 / 0.4 / 0.6）目前是 hard-coded；后续可放到 `user_settings` 让高阶用户自定义。
