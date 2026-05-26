# 学习数据看板 · 极简三指标

> 用户原话："就是你标记了多少句？你反复听了的句子有多少句？以及你复习了多少句？"
>
> 之前的两个方向（"学到的台词" list、"成长"激励看板）都已被用户否决。本 plan 不再尝试综合判定（卡过/听透/出师/学会），只展示**用户行为的直接计数**。

## 一、产品设计

### 1. 唯一目标

一屏内、3 秒看懂：用户对自己学习状况有清晰反馈。**不发明任何系统术语**。

### 2. 页面只有三个数

| 用户看到 | 系统判定（用户无需知晓） | 数据来源 |
|---|---|---|
| **你标记了 N 句** | `mark_count >= 1` 的不同句子数（去重） | `sentence_memory_v2.mark_count` |
| **你反复听了 N 句** | `watch_replay_count >= 2` 的不同句子数（去重） | `sentence_memory_v2.watch_replay_count` |
| **你复习了 N 句** | `feed_replay_count >= 1` 的不同句子数（去重） | `sentence_memory_v2.feed_replay_count` |

> "反复" = 主动重听 ≥ 2 次，1 次只是"听了一遍"。

> "复习" = 在「今日推荐」里被播过（feed 内回看）。

每个数字下面附一行「**本周 +X**」，给进步感。

### 3. wireframe

```
┌────────────────────────────────────────────────────┐
│  学习数据                                           │
│                                                    │
│      213           87           54                 │
│   你标记了      你反复听了    你复习了              │
│     句            句            句                 │
│  本周 +6       本周 +3      本周 +12               │
│                                                    │
│  数据更新于 05-26 10:50                            │
└────────────────────────────────────────────────────┘
```

### 4. 不要的东西（明确清单）

- ❌ 任何台词列表（list / details 折叠都不要）
- ❌ 14 天热力图、节奏带
- ❌ 高光卡片、"正在变强"卡片
- ❌ CTA 按钮（看板已有「今日推荐」Tab）
- ❌ 任何系统造词："出师 / 卡过 / 听透 / 磨过 / 学会 / 掌握"
- ❌ 时间窗 tab（这一周 / 这一个月 / 全部）
- ❌ 进度条、徽章、颜色等级

### 5. Tab 改名

`「学到的台词」 → 「学习数据」`。URL `?tab=progress` 保持不变（向后兼容）。

### 6. 文案规则

- 第二人称："你" 而不是 "用户"
- 主体大数字（4–5rem），下方一行小字标签
- 「本周 +X」用绿色或 `↑`；为 0 时显示「本周 +0」中性灰，不显示负数（不存在减少的情况，因累计计数只增）
- 不出现「目标 N 句」「还差 X」等焦虑文案

## 二、技术方案

### 1. 数据层 · `tools/learning_progress.py`

新增极简函数：

```python
def load_simple_stats(conn: sqlite3.Connection, pool_id: str) -> dict:
    """三指标看板的极简数据。"""
    return {
        "marked": {"total": int, "this_week": int},
        "repeatedly_heard": {"total": int, "this_week": int},
        "reviewed": {"total": int, "this_week": int},
        "generated_at": "MM-DD HH:MM",
    }
```

#### SQL（核心）

```sql
-- 标记的句（累计）
SELECT COUNT(*) FROM sentence_memory_v2 m
JOIN episodes e ON e.id = m.episode_id
WHERE e.pool_id = ?
  AND COALESCE(m.mark_count, 0) >= 1;

-- 反复听的句（累计）
SELECT COUNT(*) FROM sentence_memory_v2 m
JOIN episodes e ON e.id = m.episode_id
WHERE e.pool_id = ?
  AND COALESCE(m.watch_replay_count, 0) >= 2;

-- 复习的句（累计）
SELECT COUNT(*) FROM sentence_memory_v2 m
JOIN episodes e ON e.id = m.episode_id
WHERE e.pool_id = ?
  AND COALESCE(m.feed_replay_count, 0) >= 1;
```

#### 本周增量

`sentence_memory_v2` 没有 `marked_at / replayed_at / reviewed_at` 字段。改用 `watch_events` 派生：

| 指标 | 本周新增定义 | SQL 思路 |
|---|---|---|
| 标记 | 本周首次发生 `mark` 事件且当前 `mark_count >= 1` 的句 | `SELECT COUNT(DISTINCT episode_id, sentence_idx) FROM watch_events WHERE pool_id 关联 AND event_type='mark' AND created_at >= NOW()-7d AND (episode_id, sentence_idx) NOT IN (本周前已标过的)` |
| 反复听 | 本周累积重听次数让 `watch_replay_count` 跨过 2 的句 | 同上思路：用 `watch_events` 过滤 `event_type='replay'` 按 (episode_id, sentence_idx) group by，计本周事件数；与本周前已有次数合算判定 |
| 复习 | 本周首次发生 `feed_replay`（feed_clips.played_at 在本周）覆盖到的句 | 用 `feed_clips.played_at >= NOW()-7d` 关联活跃句 |

> 实现时如果 `watch_events` 没有事件类型枚举或字段名不同，先 grep 现有 schema；不要假设字段。如果某指标的本周增量难以精确派生，**先返回 `null`，UI 隐藏「本周 +X」行**，不要瞎猜数字。

### 2. 渲染层 · `tools/dashboard.py`

#### 删除

- `_progress_headline()`、`render_progress_section()`（约 540–660 行的 learnings 实现）
- 全部 `learnings-*` CSS（约 1200–1300 行的样式块）
- `?range=week|month|all` 与 `?offset=` 参数处理
- `render_dashboard` 里 `headline_learnings` / `list_learnings` / `show_month_fallback` 等

#### 新增

```python
def render_simple_stats_section(stats: dict) -> str:
    """三栏极简数据看板。"""
```

调用方式：

```python
with connect() as conn:
    stats = load_simple_stats(conn, pool_id)
# ...
section = render_simple_stats_section(stats)
```

Tab 标签：

```html
<a class="tab {progress_active}" href="/?tab=progress">学习数据</a>
```

#### CSS（新增 `.stat-*` 命名）

```css
.stats-page { max-width: 720px; padding: 2.5rem 0; }
.stats-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 2rem;
  text-align: center;
}
.stat-value { font-size: 4.5rem; font-weight: 600; line-height: 1; }
.stat-label { color: var(--muted); margin-top: 0.75rem; }
.stat-delta { color: var(--green); font-size: 0.875rem; margin-top: 0.5rem; }
.stat-delta.zero { color: var(--muted); }
.stats-footer { text-align: center; color: var(--muted); margin-top: 3rem; font-size: 0.85rem; }
```

### 3. 影响清单

| 文件 | 改动 |
|---|---|
| [tools/learning_progress.py](../../../tools/learning_progress.py) | 新增 `load_simple_stats`；保留 `graduations_today/this_week/snapshot/count_new_graduations`（**仍被 notify_feed.py 与 play_feed.py 使用**，不删）；保留 `_sentence_preview` `_parse_iso` 工具；可删 `load_learnings / load_learning_progress / render_journey / format_timecode_ms / _learned_*` 等仅服务旧 list 的代码（一次性清理） |
| [tools/dashboard.py](../../../tools/dashboard.py) | 删 `render_progress_section` 及全部 learnings 渲染；新增 `render_simple_stats_section`；删 `?range=` `?offset=` 解析；Tab 标签改名 |
| [tools/test_learning_progress.py](../../../tools/test_learning_progress.py) | 改写为 `test_load_simple_stats`：用内存 DB 构造 mark/replay/feed 数据，断言三指标 + 本周增量 |
| [docs/product-specs/dashboard.md](../../../docs/product-specs/dashboard.md) | 「学到的台词」章节整段替换为「学习数据」三指标定义 |
| [docs/terminology.md](../../../docs/terminology.md) | 删除「出师 / learned」整段（看板里不再使用） |

### 4. 不动

- `notify_feed.py`：保留出师文案三级 fallback（通知层仍可用「学会的句」叙事）。**注意**：用户对术语反感主要是看板内可见的部分。系统通知保留与否后续再问，本 plan 不改。
- `play_feed.py` 段末 OSD 同上保留。
- 数据库 schema 不变。
- 出师判定常量（`GRADUATION_MIN_*`）保留供 notify/OSD 使用。

## 三、验收

1. 打开 `/?tab=progress`，1 秒内可见 3 个数字大字 + 标签 + 本周 +X
2. 页面无任何台词、列表、折叠区
3. Tab 标签为「学习数据」
4. 数字与 SQL 手动验算一致
5. 单测通过

## 四、与之前 plan 的关系

- `growth-feedback-strategy_a3955d1a.plan.md`（用户首次反馈"看不懂"）—— 已被推翻
- `motivation-growth-dashboard.plan.md`（激励叙事方案）—— 已被推翻

这两个 plan 文件目前在 `~/.cursor/plans/`，不在项目目录下。本次执行完成后，把本文件归档到 `docs/exec-plans/completed/`。

## 五、执行交接

本 plan 由 Composer 2.5 (`composer-2.5-fast`) 执行；执行完成后：

- 重启 dashboard 看板
- 浏览器打开 `http://127.0.0.1:8765/?tab=progress` 截图给用户
- 同步更新文档（产品规格 / 术语表）
