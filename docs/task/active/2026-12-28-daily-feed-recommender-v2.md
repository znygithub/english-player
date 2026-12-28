# 每日推荐算法优化（分层配额 + 打散 + 刷过冷却 + 跨天刷新 + 真·换一批）

**创建时间：** 2026-12-28
**状态：** 已完成，待用户真机体验确认后归档
**涉及端：** macOS 原生应用 + iOS 原生应用（共用 `RecommenderEngine.swift` & `Models.swift`）

---

## 一、问题诊断

旧版 `RecommenderEngine.buildGlobalDailyFeed` 存在 5 个核心缺陷：

1. **硬性串行填满导致「重要标记」霸榜**：先遍历 `isMarked || replayCount > 0` 直接塞满 24 条；且 `markBonus = 3.2` 高于重听上限 `2.5`，只要标记数 ≥ 24，全部 24 条都会被「重要标记」占满，高频重听、看过字幕、已看剧集回顾一条都进不来。
2. **「换一批」只是原批次洗牌**：`buildGlobalDailyFeed` 完全确定性，点击「换一批」只是把同一批 top 24 调用 `.shuffle()`，没有排除当前批次。
3. **跨天不自动刷新**：`savedFeedClipsByPool["__global__"]` 没有记录生成日期，跨天打开依然复用旧批次。
4. **缺少单剧 / 单集分散度限制与穿插排序**：同一集可占 9~24 条，连续刷到同一集或同一来源。
5. **缺少推荐流曝光与冷却反馈**：在每日推荐里刷完片段后不会记录 `lastFeedShownAt` / `feedCleanPasses`，导致高分句长期霸榜；此外 Mac mpv `syncActiveMPVProgress` 未将 `replay` 写入 `sentenceMemory`，iOS `recordReplay` 误将 `stabilityDays` 乘 `1.15`（应下降）。

---

## 二、产品需求（已与用户确认）

1. **分层配额混合（仅限已看剧集，不推完全未看过的剧）**：
   - 重要标记：35%（24 条中占 8 条）
   - 高频重听：30%（7 条）
   - 看过字幕：20%（5 条）
   - 已看回顾（已看进度内的优质盲听句，绝不剧透未看进度）：15%（4 条）
   - 若某桶候选不足，剩余名额自动顺延回填给其他有候选的桶；仅在用户完全没有看过任何一集时兜底冷启动探索。
2. **单剧 / 单集上限打散 + 穿插排序**：
   - 多集活跃时限制单集上限（≤ 20% 且 ≥ 3 条，即 24 条内每集 ≤ 5 条）；多剧活跃时限制单剧上限（≤ 45%，即 ≤ 11 条）。
   - 最终播放序列穿插排布：首条取最高紧急度，后续对连续同集、同剧、连续同类型桶施加软惩罚，刷起来更有新鲜感。
3. **刷过即冷却（遗忘曲线衰减）**：
   - 推荐流中播放/刷过某片段即记录曝光时间 `lastFeedShownAt` 与全类型冷却表 `recentFeedClipShownAt`。
   - 短期冷却系数：6h 内 ×0.12、24h 内 ×0.30、48h 内 ×0.55、72h 内 ×0.78。
   - 若本段未发生重听/看字幕/重标（干净通过），`feedCleanPasses += 1` 且拉大 `stabilityDays`（≥2 次干净通过至少拉到 7 天），待遗忘曲线衰减后再自然浮起；若再次重听或标记则清零 `feedCleanPasses` 并降低 `stabilityDays`。
   - 冷却字段纳入 Mac ↔ iOS 局域网 CRDT 双向同步合并。
4. **跨天自动刷新**：
   - 记录 `feedDayKeyByPool["__global__"]`（`yyyy-MM-dd`），跨天自动按最新权重重新生成。
5. **真·「换一批」**：
   - 传入当前批次 `excludeClipIds` 与 `excludeSentenceKeys`，配合轻度扰动 `shuffleJitter` 优先抽出全新候选；仅当剩余新候选不足时再按最久未刷顺序回补。

---

## 三、技术方案

1. **`ios/EnglishPlayer/Models/Models.swift`**：
   - `SentenceMemoryRecord` 增加可选字段 `feedShownCount: Int?`、`lastFeedShownAt: Date?`、`feedCleanPasses: Int?`（默认 `nil`，100% 兼容旧 JSON）。
   - `AppLearningState` 增加 `feedDayKeyByPool: [String: String]?` 与 `recentFeedClipShownAt: [String: Date]?`。
   - `StateSyncMerger.merge` 增加上述字段的幂等 CRDT 合并逻辑（`recentFeedClipShownAt` 取最新时间并裁剪至最近 400 条）。
2. **`ios/EnglishPlayer/Engine/RecommenderEngine.swift`**：
   - 重写 `buildGlobalDailyFeed`，支持 `excludeClipIds`、`excludeSentenceKeys`、`shuffleJitter`，实现 4 桶分层配额、已看进度防剧透、冷却/遗忘曲线评分、单剧单集上限控制与穿插排序。
   - `buildDailyFeed` 统一委托给 `buildGlobalDailyFeed`，消除重复逻辑。
3. **`desktop/MacLibraryStore.swift` & `ios/EnglishPlayer/Storage/LibraryStore.swift`**：
   - `savedGlobalFeedClips()` 校验 `feedDayKey == today`，跨天自动失效。
   - 新增 `recordFeedClipExposure(clip:completedCleanly:)` 记录曝光与干净通过。
   - 修复 iOS `recordReplay` 中 `stabilityDays` 增长方向错误（改为 `max(0.5, * 0.85)` + 清零 `feedCleanPasses`）。
   - 修复 Mac `syncActiveMPVProgress` 中 `replay` / `prev_sentence` 事件写入 `sentenceMemory`（并标记当前 feed clip 存在挣扎）。
4. **`desktop/MacThemeAndViews.swift` & `ios/EnglishPlayer/Views/TodayFeedView.swift`**：
   - 「换一批」传入当前 `clips` 的排除集合与 `shuffleJitter: 0.35`。
   - 推荐流播放/切段/首轮循环结束时上报 `recordFeedClipExposure`。
   - 跨天回到前台或切回今日推荐 Tab 时自动检查并刷新当日批次。

---

## 四、验收标准

1. **分层混合**：当存在 54 条标记 + 228 条重听 + 162 条看过字幕 + 已看剧集时，24 条每日推荐必须同时包含四类来源（而非 24 条全标记），且零未看剧集剧透。
2. **打散生效**：多剧多集场景下，单集 ≤ 5 条、单剧 ≤ 11 条，且相邻片段尽量不重复同一集/同一部剧。
3. **刷过冷却**：对某条片段调用 `recordFeedClipExposure` 后，重新生成推荐时该片段权重明显下降并退后。
4. **真·换一批**：连续点击「换一批」会换出不同片段（与上一批重合度极低，池子充足时为 0 重合）。
5. **跨天自动刷新**：保存的昨日批次在次日读取返回 `nil` 并自动生成今日新批次。
6. **编译与单测**：
   - 扩展 `ios/EnglishPlayerTests/EngineTests.swift` 覆盖上述全部场景，通过 Swift 测试。
   - Mac 原生应用 `./desktop/build_app.sh` 编译通过；iOS 工程 `xcodebuild` 编译与单测通过。
   - 用用户真实 `~/.english-player/mac-state.json` 数据做只读模拟验证推荐分布效果。
