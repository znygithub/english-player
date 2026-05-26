# 术语表

产品与看板统一使用下面两个概念，**不要混用「段」**：

## 复习点位（review point）

- **是什么：** 一句字幕上的学习锚点——通常来自按 **M** 标记，或 Enter/← 重听等行为在记忆里登记的「这一句」。
- **怎么数：** 按 `(集, sentence_idx)` 计数。同一句话标 3 次仍算 **1 个点位**（但 `mark_count` 可大于 1）。
- **存在哪：** 主要在 `sentence_memory_v2` 与「推荐池」视图；算法按点位算遗忘曲线、优先级、是否听过（`heard`）。
- **看板展示：** 「推荐池 · N 个复习点位」。

相近的多个点位（例如 3:00 / 3:30 / 4:00 各标一次）在池子里仍是 **3 个点位**，调度时各自有优先级。

## 推荐视频（feed video / clip）

- **是什么：** 今日推荐列表里 **一行 = 一条可播放视频**（mpv 打开的一段连续起止时间，目标约 40～90 秒，常接近 1 分钟）。
- **怎么数：** 按 `feed_clips` / 今日列表条目计数。上限 `FEED_SIZE`（默认 50）指的是 **50 个视频**，不是 50 个点位。
- **和点位的关系：** 拼视频时，**相近且尚未听过的标记点位** 会 **合并进同一个视频**；已听过的点位不再参与该簇。因此 **视频数 ≤ 点位数**。
- **看板展示：** 「今日推荐 · N 个视频」；每条卡片上的「播放此视频」。

## 对照示例

| 你的操作 | 复习点位 | 推荐视频 |
|----------|----------|----------|
| 3:00、3:30、4:00 各按一次 M | **3 个** | 首次可能只排 **1 个**（合并成一条视频） |
| 看到 3:00 就停，4:00 未听 | 仍 3 个；其中 2 个已 `heard` | 下次多为 **1 个**（主要围绕 4:00） |
| 今日列表显示 21 条 | 池内可有数百个待复习点位 | **21 个视频** |

## 相关文档

- 推荐规则：[product-specs/recommendation-feed.md](product-specs/recommendation-feed.md)
- 看板展示：[product-specs/dashboard.md](product-specs/dashboard.md)
- 覆盖与合并实现：[tech-docs/recommendation-feed.md](tech-docs/recommendation-feed.md)（`coverage.py` / `_candidates_to_clips`）

## 出师 / learned（系统内部）

- **看板内不再使用**「出师 / learned」等术语；「学习数据」Tab 只展示标记 / 反复听 / 复习三个行为计数。
- **仍用于内部判定**：`notify_feed` 通知文案与 `play_feed` 段末 OSD 继续沿用综合判定阈值（`mark_count`、`watch_replay_count`、`feed_replay_count`、`consecutive_clean_passes`、`stability_days` 等，见 `tools/learning_progress.py`）。
