import Foundation

/// On-device forgetting-curve recommender & training generator.
/// Daily Feed strategy (Stratified Quota + Watched-Only Scope + Diversity Caps + Cooldown Decay):
/// - 4 stratified buckets (35% Marked / 30% Replayed / 20% Subtitle-Viewed / 15% Watched-Episode Review)
/// - Never spoils unwatched shows/progress (only falls back to cold-start when user has zero watch history)
/// - Feed exposure cooldown & clean-pass stability growth so watched clips cool down and resurface later
/// - Per-episode & per-pool diversity caps + interleaved ordering
/// - True "换一批" exclusion of currently shown batch
enum RecommenderEngine {
    private enum FeedBucket: Int, CaseIterable {
        case marked = 0
        case replayed = 1
        case subtitleViewed = 2
        case watchedReview = 3
    }

    private struct CandidateItem {
        let key: String // "\(episodeId)#\(sentence.idx)"
        let clipId: String // "\(episodeId)-\(sentence.idx)"
        let poolId: String
        let episode: EpisodeManifest
        let arrayIdx: Int
        let bucket: FeedBucket
        let reason: String
        let baseScore: Double
        let sortScore: Double
        let lastShownAt: Date?
        let isExcluded: Bool
        let isColdStart: Bool
    }

    static func cooldownFactor(lastShownAt: Date?, cleanPasses: Int, now: Date) -> Double {
        var factor = 1.0
        if let shown = lastShownAt {
            let hours = now.timeIntervalSince(shown) / 3600.0
            if hours >= 0 {
                if hours < 6.0 {
                    factor *= 0.12
                } else if hours < 24.0 {
                    factor *= 0.30
                } else if hours < 48.0 {
                    factor *= 0.55
                } else if hours < 72.0 {
                    factor *= 0.78
                }
            }
        }
        if cleanPasses >= 2 {
            factor *= 0.30
        } else if cleanPasses == 1 {
            factor *= 0.60
        }
        return factor
    }

    static func urgencyScore(
        for record: SentenceMemoryRecord,
        now: Date,
        recentFeedShownAt: Date? = nil
    ) -> Double {
        let effectiveFeedShown: Date? = {
            switch (record.lastFeedShownAt, recentFeedShownAt) {
            case let (a?, b?): return max(a, b)
            case let (a?, nil): return a
            case let (nil, b?): return b
            case (nil, nil): return nil
            }
        }()
        let lastTouch = max(record.lastReviewedAt, effectiveFeedShown ?? .distantPast)
        let elapsedDays = max(0.02, now.timeIntervalSince(lastTouch) / 86400.0)
        let stability = max(0.5, record.stabilityDays)
        let retrievability = exp(-elapsedDays / stability)
        let forgettingUrgency = 1.0 - retrievability
        let markBonus = record.isMarked ? 2.4 : 0.0
        let replayBonus = record.replayCount > 0
            ? min(2.2, log2(Double(record.replayCount) + 1.0) * 0.85)
            : 0.0
        let errorBonus = record.trainingAttempts > record.trainingCorrect
            ? min(2.0, Double(record.trainingAttempts - record.trainingCorrect) * 0.65)
            : 0.0
        let base = markBonus + replayBonus + errorBonus + forgettingUrgency * 2.2
        let cool = cooldownFactor(
            lastShownAt: effectiveFeedShown,
            cleanPasses: record.feedCleanPasses ?? 0,
            now: now
        )
        return base * cool
    }

    private static func isGoodDialogue(_ s: SentenceSegment) -> Bool {
        guard !s.autoShow else { return false }
        let t = s.textEn
        if t.contains("QQ群") || t.contains("字幕组") || t.contains("cXcY") || t.contains("人人影视") {
            return false
        }
        let hasLatin = t.unicodeScalars.contains {
            (0x41...0x5A).contains($0.value) || (0x61...0x7A).contains($0.value)
        }
        guard hasLatin else { return false }
        let words = t.split(separator: " ")
        return words.count >= 5 && s.duration >= 1.5
    }

    /// Deterministic FNV-1a 64-bit hash mapped to `[0, 1)` for stable day-level rotation.
    private static func stableUnitHash(_ text: String) -> Double {
        var hash: UInt64 = 14695981039346656037
        for byte in text.utf8 {
            hash ^= UInt64(byte)
            hash &*= 1099511628211
        }
        return Double(hash % 10_000) / 10_000.0
    }

    private static func utcDayTag(for date: Date) -> String {
        let fmt = DateFormatter()
        fmt.calendar = Calendar(identifier: .gregorian)
        fmt.locale = Locale(identifier: "en_US_POSIX")
        fmt.timeZone = TimeZone.current
        fmt.dateFormat = "yyyy-MM-dd"
        return fmt.string(from: date)
    }

    /// Single-pool daily feed delegates to the unified global engine scoped to `[pool]`.
    static func buildDailyFeed(
        pool: PoolManifest,
        state: AppLearningState,
        maxClips: Int = 24,
        now: Date = Date(),
        excludeClipIds: Set<String> = [],
        excludeSentenceKeys: Set<String> = [],
        shuffleJitter: Double = 0.0
    ) -> [FeedClip] {
        buildGlobalDailyFeed(
            pools: [pool],
            state: state,
            maxClips: maxClips,
            now: now,
            excludeClipIds: excludeClipIds,
            excludeSentenceKeys: excludeSentenceKeys,
            shuffleJitter: shuffleJitter
        )
    }

    /// Global cross-pool daily feed with:
    /// - 4-bucket stratified quotas: Marked (35%), Replayed (30%), Subtitle-Viewed (20%), Watched-Episode Review (15%)
    /// - Strictly watched episodes only (no spoilers from unwatched shows; cold-start only when zero history exists)
    /// - Feed cooldown decay + clean-pass pacing
    /// - Per-episode & per-pool diversity caps + interleaved playback order
    /// - True "换一批" exclusion via `excludeClipIds` / `excludeSentenceKeys` + `shuffleJitter`
    static func buildGlobalDailyFeed(
        pools: [PoolManifest],
        state: AppLearningState,
        maxClips: Int = 24,
        now: Date = Date(),
        excludeClipIds: Set<String> = [],
        excludeSentenceKeys: Set<String> = [],
        shuffleJitter: Double = 0.0
    ) -> [FeedClip] {
        guard !pools.isEmpty, maxClips > 0 else { return [] }

        var epLookup: [String: (pool: PoolManifest, episode: EpisodeManifest)] = [:]
        var sentenceArrIdxLookup: [String: [Int: Int]] = [:]
        for p in pools {
            for ep in p.episodes {
                epLookup[ep.id] = (p, ep)
                var idxMap: [Int: Int] = [:]
                idxMap.reserveCapacity(ep.sentences.count)
                for (arrIdx, sent) in ep.sentences.enumerated() {
                    idxMap[sent.idx] = arrIdx
                }
                sentenceArrIdxLookup[ep.id] = idxMap
            }
        }

        let recentShownMap = state.recentFeedClipShownAt ?? [:]
        let dayTag = utcDayTag(for: now)

        func jitteredScore(_ base: Double, key: String) -> Double {
            if shuffleJitter > 0 {
                let delta = Double.random(in: -shuffleJitter...shuffleJitter)
                return max(0.01, base * (1.0 + delta))
            }
            // Mild deterministic daily tie-breaker (±4%) so equal-score sentences rotate day to day
            let h = stableUnitHash("\(dayTag)|\(key)") * 0.08 - 0.04
            return max(0.01, base * (1.0 + h))
        }

        var buckets: [FeedBucket: [CandidateItem]] = [
            .marked: [],
            .replayed: [],
            .subtitleViewed: [],
            .watchedReview: [],
        ]
        var seenSentenceKeys = Set<String>()

        // Collect listened sentence indices from dailyActivity (supports both sentence.idx and array idx safely)
        var listenedKeysByEp: [String: Set<Int>] = [:]
        for act in state.dailyActivity.values {
            for rawKey in (act.listenedSentenceKeys ?? []) {
                let parts = rawKey.split(separator: "#", maxSplits: 1)
                if parts.count == 2, let idx = Int(parts[1]) {
                    listenedKeysByEp[String(parts[0]), default: []].insert(idx)
                }
            }
        }

        // Track max endSec of memory records per episode (helps establish watched horizon)
        var maxMemoryEndByEp: [String: Double] = [:]

        // 1. Bucket 1 (Marked) & Bucket 2 (Replayed) from sentenceMemory
        let allMemory = Array(state.sentenceMemory.values)

        // First pass: Marked sentences (highest signal ownership)
        for rec in allMemory where rec.isMarked {
            guard let found = epLookup[rec.episodeId],
                  let arrIdx = sentenceArrIdxLookup[rec.episodeId]?[rec.sentenceIdx],
                  found.episode.sentences.indices.contains(arrIdx)
            else { continue }
            let sent = found.episode.sentences[arrIdx]
            maxMemoryEndByEp[rec.episodeId] = max(maxMemoryEndByEp[rec.episodeId] ?? 0, sent.end)
            guard !sent.autoShow else { continue }
            let key = "\(rec.episodeId)#\(sent.idx)"
            guard seenSentenceKeys.insert(key).inserted else { continue }
            let clipId = "\(rec.episodeId)-\(sent.idx)"
            let lastShown = maxDate(rec.lastFeedShownAt, recentShownMap[key])
            let base = urgencyScore(for: rec, now: now, recentFeedShownAt: recentShownMap[key])
            let excluded = excludeClipIds.contains(clipId) || excludeSentenceKeys.contains(key)
            buckets[.marked, default: []].append(
                CandidateItem(
                    key: key,
                    clipId: clipId,
                    poolId: found.pool.id,
                    episode: found.episode,
                    arrayIdx: arrIdx,
                    bucket: .marked,
                    reason: "重要标记",
                    baseScore: base,
                    sortScore: jitteredScore(base, key: key),
                    lastShownAt: lastShown,
                    isExcluded: excluded,
                    isColdStart: false
                )
            )
        }

        // Second pass: Replayed-only sentences
        for rec in allMemory where !rec.isMarked && rec.replayCount > 0 {
            guard let found = epLookup[rec.episodeId],
                  let arrIdx = sentenceArrIdxLookup[rec.episodeId]?[rec.sentenceIdx],
                  found.episode.sentences.indices.contains(arrIdx)
            else { continue }
            let sent = found.episode.sentences[arrIdx]
            maxMemoryEndByEp[rec.episodeId] = max(maxMemoryEndByEp[rec.episodeId] ?? 0, sent.end)
            guard !sent.autoShow else { continue }
            let key = "\(rec.episodeId)#\(sent.idx)"
            guard seenSentenceKeys.insert(key).inserted else { continue }
            let clipId = "\(rec.episodeId)-\(sent.idx)"
            let lastShown = maxDate(rec.lastFeedShownAt, recentShownMap[key])
            let base = urgencyScore(for: rec, now: now, recentFeedShownAt: recentShownMap[key])
            let excluded = excludeClipIds.contains(clipId) || excludeSentenceKeys.contains(key)
            buckets[.replayed, default: []].append(
                CandidateItem(
                    key: key,
                    clipId: clipId,
                    poolId: found.pool.id,
                    episode: found.episode,
                    arrayIdx: arrIdx,
                    bucket: .replayed,
                    reason: "高频重听 \(rec.replayCount)次",
                    baseScore: base,
                    sortScore: jitteredScore(base, key: key),
                    lastShownAt: lastShown,
                    isExcluded: excluded,
                    isColdStart: false
                )
            )
        }

        // 2. Bucket 3 (Subtitle-Viewed) across all watched episodes
        let epsWithSubs = state.episodeProgress.values
            .filter { !($0.subtitleViewedIndices ?? []).isEmpty }
            .sorted { $0.lastWatchedAt > $1.lastWatchedAt }

        for prog in epsWithSubs {
            guard let found = epLookup[prog.episodeId],
                  let indices = prog.subtitleViewedIndices
            else { continue }
            let ep = found.episode
            for arrIdx in indices {
                guard ep.sentences.indices.contains(arrIdx) else { continue }
                let sent = ep.sentences[arrIdx]
                guard !sent.autoShow else { continue }
                let key = "\(ep.id)#\(sent.idx)"
                guard seenSentenceKeys.insert(key).inserted else { continue }
                let clipId = "\(ep.id)-\(sent.idx)"
                let lastShown = recentShownMap[key]
                let lastTouch = max(prog.lastWatchedAt, lastShown ?? .distantPast)
                let elapsedDays = max(0.05, now.timeIntervalSince(lastTouch) / 86400.0)
                let forgettingUrgency = 1.0 - exp(-elapsedDays / 1.5)
                let cool = cooldownFactor(lastShownAt: lastShown, cleanPasses: 0, now: now)
                let base = (1.6 + forgettingUrgency * 1.8) * cool
                let excluded = excludeClipIds.contains(clipId) || excludeSentenceKeys.contains(key)
                buckets[.subtitleViewed, default: []].append(
                    CandidateItem(
                        key: key,
                        clipId: clipId,
                        poolId: found.pool.id,
                        episode: ep,
                        arrayIdx: arrIdx,
                        bucket: .subtitleViewed,
                        reason: "看过字幕",
                        baseScore: base,
                        sortScore: jitteredScore(base, key: key),
                        lastShownAt: lastShown,
                        isExcluded: excluded,
                        isColdStart: false
                    )
                )
            }
        }

        // 3. Bucket 4 (Watched-Episode Review): high-quality dialogue ONLY from watched parts of watched episodes
        var watchedEpisodes: [(pool: PoolManifest, ep: EpisodeManifest, lastWatchedAt: Date, horizonSec: Double)] = []
        for (epId, pair) in epLookup {
            let prog = state.episodeProgress[epId]
            let progMax = max(prog?.maxPositionSec ?? 0, prog?.lastPositionSec ?? 0)
            let memMax = maxMemoryEndByEp[epId] ?? 0
            let hasSubViews = !(prog?.subtitleViewedIndices ?? []).isEmpty
            let hasListened = !(listenedKeysByEp[epId]?.isEmpty ?? true)
            let hasInteracted = (prog?.replayCount ?? 0) > 0 || (prog?.markCount ?? 0) > 0 || memMax > 0
            guard progMax > 1.0 || hasSubViews || hasListened || hasInteracted else { continue }
            let lastWatched = prog?.lastWatchedAt ?? .distantPast
            let horizon = max(progMax, memMax) + 15.0
            watchedEpisodes.append((pair.pool, pair.episode, lastWatched, horizon))
        }
        watchedEpisodes.sort { a, b in
            if a.lastWatchedAt != b.lastWatchedAt { return a.lastWatchedAt > b.lastWatchedAt }
            return a.ep.num < b.ep.num
        }

        let hasAnyWatchHistory = !watchedEpisodes.isEmpty ||
            !(buckets[.marked]?.isEmpty ?? true) ||
            !(buckets[.replayed]?.isEmpty ?? true) ||
            !(buckets[.subtitleViewed]?.isEmpty ?? true)

        for (epRank, entry) in watchedEpisodes.enumerated() {
            let ep = entry.ep
            let listenedSet = listenedKeysByEp[ep.id] ?? []
            let eligibleIndices: [Int] = ep.sentences.enumerated().compactMap { (arrIdx, s) -> Int? in
                guard isGoodDialogue(s) else { return nil }
                let key = "\(ep.id)#\(s.idx)"
                guard !seenSentenceKeys.contains(key) else { return nil }
                let withinWatchedProgress = (entry.horizonSec > 16.0 && s.end <= entry.horizonSec)
                let wasListened = listenedSet.contains(s.idx) || listenedSet.contains(arrIdx)
                guard withinWatchedProgress || wasListened else { return nil }
                return arrIdx
            }
            guard !eligibleIndices.isEmpty else { continue }

            // Sample up to 12 evenly-spaced moments across the watched portion (with day/shuffle rotation offset)
            let sampleCount = min(12, eligibleIndices.count)
            let phaseSeed: Double = shuffleJitter > 0
                ? Double.random(in: 0..<1)
                : stableUnitHash("\(dayTag)|\(ep.id)")
            let step = Double(eligibleIndices.count) / Double(sampleCount)
            let recencyBoost = max(0.0, 0.7 - Double(epRank) * 0.08)

            var pickedPos = Set<Int>()
            for i in 0..<sampleCount {
                let rawPos = Int(((Double(i) + phaseSeed) * step).rounded(.down)) % eligibleIndices.count
                guard pickedPos.insert(rawPos).inserted else { continue }
                let arrIdx = eligibleIndices[rawPos]
                let sent = ep.sentences[arrIdx]
                let key = "\(ep.id)#\(sent.idx)"
                guard seenSentenceKeys.insert(key).inserted else { continue }
                let clipId = "\(ep.id)-\(sent.idx)"
                let lastShown = recentShownMap[key]
                let cool = cooldownFactor(lastShownAt: lastShown, cleanPasses: 0, now: now)
                let base = (1.1 + recencyBoost) * cool
                let excluded = excludeClipIds.contains(clipId) || excludeSentenceKeys.contains(key)
                buckets[.watchedReview, default: []].append(
                    CandidateItem(
                        key: key,
                        clipId: clipId,
                        poolId: entry.pool.id,
                        episode: ep,
                        arrayIdx: arrIdx,
                        bucket: .watchedReview,
                        reason: "已看回顾",
                        baseScore: base,
                        sortScore: jitteredScore(base, key: key),
                        lastShownAt: lastShown,
                        isExcluded: excluded,
                        isColdStart: false
                    )
                )
            }
        }

        // Sort each bucket by sortScore desc
        for b in FeedBucket.allCases {
            buckets[b]?.sort { $0.sortScore > $1.sortScore }
        }

        // 4. Compute diversity caps across active fresh candidates
        let allFresh = FeedBucket.allCases.flatMap { (buckets[$0] ?? []).filter { !$0.isExcluded } }
        let activePools = Set(allFresh.map(\.poolId))
        let activeEpisodes = Set(allFresh.map { $0.episode.id })
        let maxPerEpisode = activeEpisodes.count >= 4
            ? max(3, Int(ceil(Double(maxClips) * 0.20)))
            : max(6, Int(ceil(Double(maxClips) * 0.50)))
        let maxPerPool = activePools.count >= 2
            ? max(6, Int(ceil(Double(maxClips) * 0.45)))
            : maxClips

        // Stratified quotas: 35% Marked, 30% Replayed, 20% Subtitle-Viewed, 15% Watched-Review
        let markedQuota = max(1, Int((Double(maxClips) * 0.35).rounded()))
        let replayedQuota = max(1, Int((Double(maxClips) * 0.30).rounded()))
        let subQuota = max(1, Int((Double(maxClips) * 0.20).rounded()))
        let watchedQuota = max(0, maxClips - markedQuota - replayedQuota - subQuota)
        let quotas: [FeedBucket: Int] = [
            .marked: markedQuota,
            .replayed: replayedQuota,
            .subtitleViewed: subQuota,
            .watchedReview: watchedQuota,
        ]

        var selected: [(clip: FeedClip, bucket: FeedBucket)] = []
        var occupiedRangesByEp: [String: [(Double, Double)]] = [:]
        var usedKeys = Set<String>()
        var poolCounts: [String: Int] = [:]
        var epCounts: [String: Int] = [:]

        func overlaps(_ epId: String, start: Double, end: Double) -> Bool {
            guard let ranges = occupiedRangesByEp[epId] else { return false }
            return ranges.contains { !(end < $0.0 + 1.0 || start > $0.1 - 1.0) }
        }

        func tryAccept(_ cand: CandidateItem, enforceCaps: Bool) -> Bool {
            guard selected.count < maxClips else { return false }
            guard !usedKeys.contains(cand.key) else { return false }
            if enforceCaps {
                if (poolCounts[cand.poolId] ?? 0) >= maxPerPool { return false }
                if (epCounts[cand.episode.id] ?? 0) >= maxPerEpisode { return false }
            }
            let ep = cand.episode
            guard ep.sentences.indices.contains(cand.arrayIdx) else { return false }
            let focusSentence = ep.sentences[cand.arrayIdx]
            guard !focusSentence.autoShow else { return false }

            // Expand up to ±2 adjacent dialogue lines, stopping before >6s silent gaps
            var startIdx = cand.arrayIdx
            while startIdx > max(0, cand.arrayIdx - 2) {
                let gap = ep.sentences[startIdx].start - ep.sentences[startIdx - 1].end
                if gap > 6.0 { break }
                startIdx -= 1
            }
            var endIdx = cand.arrayIdx
            while endIdx < min(ep.sentences.count - 1, cand.arrayIdx + 2) {
                let gap = ep.sentences[endIdx + 1].start - ep.sentences[endIdx].end
                if gap > 6.0 { break }
                endIdx += 1
            }
            let startSec = max(0, ep.sentences[startIdx].start - 0.5)
            let endSec = min(max(ep.durationSec, ep.sentences[endIdx].end + 0.8), ep.sentences[endIdx].end + 0.8)
            guard !overlaps(ep.id, start: startSec, end: endSec) else { return false }

            occupiedRangesByEp[ep.id, default: []].append((startSec, endSec))
            usedKeys.insert(cand.key)
            poolCounts[cand.poolId, default: 0] += 1
            epCounts[ep.id, default: 0] += 1
            let clip = FeedClip(
                id: cand.clipId,
                poolId: cand.poolId,
                episode: ep,
                focusSentenceIdx: focusSentence.idx,
                startSentenceIdx: ep.sentences[startIdx].idx,
                endSentenceIdx: ep.sentences[endIdx].idx,
                startSec: startSec,
                endSec: endSec,
                reasonLabel: cand.reason,
                urgencyScore: cand.baseScore,
                isColdStart: cand.isColdStart
            )
            selected.append((clip, cand.bucket))
            return true
        }

        // Pool-diverse picker inside a bucket so one show doesn't monopolize a bucket
        var bucketPoolPicked: [FeedBucket: [String: Int]] = [:]
        func pickBestFromBucket(_ bucket: FeedBucket, allowExcluded: Bool, enforceCaps: Bool) -> Bool {
            guard let list = buckets[bucket], !list.isEmpty else { return false }
            let bPoolCounts = bucketPoolPicked[bucket] ?? [:]
            var bestIdx: Int? = nil
            var bestAdjusted: Double = -Double.infinity

            for (i, cand) in list.enumerated() {
                if !allowExcluded && cand.isExcluded { continue }
                if usedKeys.contains(cand.key) { continue }
                if enforceCaps {
                    if (poolCounts[cand.poolId] ?? 0) >= maxPerPool { continue }
                    if (epCounts[cand.episode.id] ?? 0) >= maxPerEpisode { continue }
                }
                let poolPenalty = Double(bPoolCounts[cand.poolId] ?? 0) * 0.35
                let adjusted = cand.sortScore - poolPenalty
                if adjusted > bestAdjusted {
                    bestAdjusted = adjusted
                    bestIdx = i
                }
            }
            guard let idx = bestIdx else { return false }
            let chosen = list[idx]
            if tryAccept(chosen, enforceCaps: enforceCaps) {
                bucketPoolPicked[bucket, default: [:]][chosen.poolId, default: 0] += 1
                return true
            }
            // Mark overlapped candidate as skipped so we don't spin on it forever
            usedKeys.insert(chosen.key)
            return pickBestFromBucket(bucket, allowExcluded: allowExcluded, enforceCaps: enforceCaps)
        }

        // Phase 1: Fill each bucket up to its stratified quota (fresh only, caps enforced)
        for bucket in FeedBucket.allCases {
            let quota = quotas[bucket] ?? 0
            var picked = 0
            while picked < quota && selected.count < maxClips {
                if pickBestFromBucket(bucket, allowExcluded: false, enforceCaps: true) {
                    picked += 1
                } else {
                    break
                }
            }
        }

        // Phase 2: Dynamic quota backfill across buckets (round-robin, fresh only, caps enforced)
        var madeProgress = true
        while selected.count < maxClips && madeProgress {
            madeProgress = false
            for bucket in FeedBucket.allCases where selected.count < maxClips {
                if pickBestFromBucket(bucket, allowExcluded: false, enforceCaps: true) {
                    madeProgress = true
                }
            }
        }

        // Phase 3: Relax per-episode/per-pool caps if fresh candidates still exist
        if selected.count < maxClips {
            let remainingFresh = allFresh
                .filter { !usedKeys.contains($0.key) }
                .sorted { $0.sortScore > $1.sortScore }
            for cand in remainingFresh {
                if selected.count >= maxClips { break }
                _ = tryAccept(cand, enforceCaps: false)
            }
        }

        // Phase 4: Only when fresh pool is exhausted (e.g. small library on "换一批"), backfill from excluded oldest-shown first
        if selected.count < maxClips {
            let excludedPool = FeedBucket.allCases
                .flatMap { (buckets[$0] ?? []).filter { $0.isExcluded && !usedKeys.contains($0.key) } }
                .sorted { a, b in
                    let da = a.lastShownAt ?? .distantPast
                    let db = b.lastShownAt ?? .distantPast
                    if da != db { return da < db }
                    return a.sortScore > b.sortScore
                }
            for cand in excludedPool {
                if selected.count >= maxClips { break }
                _ = tryAccept(cand, enforceCaps: false)
            }
        }

        // Phase 5: True brand-new cold-start fallback ONLY when user has zero watch history across all pools
        if selected.isEmpty && !hasAnyWatchHistory {
            let allPairs: [(pool: PoolManifest, ep: EpisodeManifest)] = pools.flatMap { p in
                p.episodes.prefix(2).map { (p, $0) }
            }
            let pickFractions = [0.18, 0.42, 0.68, 0.85]
            for frac in pickFractions {
                if selected.count >= maxClips { break }
                for entry in allPairs where !entry.ep.sentences.isEmpty {
                    if selected.count >= maxClips { break }
                    let goodIndices = entry.ep.sentences.enumerated().compactMap { (idx, s) -> Int? in
                        isGoodDialogue(s) ? idx : nil
                    }
                    guard !goodIndices.isEmpty else { continue }
                    let pickPos = min(goodIndices.count - 1, max(0, Int(Double(goodIndices.count) * frac)))
                    let arrIdx = goodIndices[pickPos]
                    let sent = entry.ep.sentences[arrIdx]
                    let cand = CandidateItem(
                        key: "\(entry.ep.id)#\(sent.idx)",
                        clipId: "\(entry.ep.id)-\(sent.idx)",
                        poolId: entry.pool.id,
                        episode: entry.ep,
                        arrayIdx: arrIdx,
                        bucket: .watchedReview,
                        reason: "探索精听",
                        baseScore: 0.5,
                        sortScore: 0.5,
                        lastShownAt: nil,
                        isExcluded: false,
                        isColdStart: true
                    )
                    _ = tryAccept(cand, enforceCaps: false)
                }
            }
        }

        return interleaveSelected(selected)
    }

    private static func maxDate(_ a: Date?, _ b: Date?) -> Date? {
        switch (a, b) {
        case let (x?, y?): return max(x, y)
        case let (x?, nil): return x
        case let (nil, y?): return y
        case (nil, nil): return nil
        }
    }

    /// Interleave selected clips so adjacent cards alternate across shows, episodes, and ALL 4 source buckets
    /// right from the first few swipes, while keeping the highest-urgency clip at position #1.
    private static func interleaveSelected(_ items: [(clip: FeedClip, bucket: FeedBucket)]) -> [FeedClip] {
        guard items.count > 2 else {
            return items.sorted { $0.clip.urgencyScore > $1.clip.urgencyScore }.map(\.clip)
        }

        // Normalize urgency within each bucket to [0, 1] + gentle bucket priority so subtitle-viewed
        // and watched-review clips weave into the top 10 instead of piling up at the tail.
        let bucketPriority: [FeedBucket: Double] = [
            .marked: 0.24,
            .replayed: 0.21,
            .subtitleViewed: 0.14,
            .watchedReview: 0.08,
        ]
        var normalizedByClipId: [String: Double] = [:]
        for b in FeedBucket.allCases {
            let group = items.filter { $0.bucket == b }.sorted { $0.clip.urgencyScore > $1.clip.urgencyScore }
            let denom = Double(max(1, group.count - 1))
            for (rank, entry) in group.enumerated() {
                let pct = group.count == 1 ? 1.0 : (1.0 - Double(rank) / denom)
                normalizedByClipId[entry.clip.id] = pct + (bucketPriority[b] ?? 0)
            }
        }

        var remaining = items.sorted { $0.clip.urgencyScore > $1.clip.urgencyScore }
        var ordered: [(clip: FeedClip, bucket: FeedBucket)] = []
        ordered.reserveCapacity(items.count)
        // Always open with the single highest-urgency clip overall
        ordered.append(remaining.removeFirst())

        while !remaining.isEmpty {
            let last = ordered[ordered.count - 1]
            let prev2SameBucket = ordered.count >= 2 && ordered[ordered.count - 2].bucket == last.bucket
            let recentBuckets = Set(ordered.suffix(3).map(\.bucket))
            var bestIdx = 0
            var bestVal = -Double.infinity

            for (i, cand) in remaining.enumerated() {
                var val = normalizedByClipId[cand.clip.id] ?? 0.5
                if cand.clip.episode.id == last.clip.episode.id {
                    val -= 1.2
                }
                if cand.clip.poolId == last.clip.poolId {
                    val -= 0.55
                }
                if cand.bucket == last.bucket {
                    val -= (prev2SameBucket ? 0.95 : 0.45)
                } else if !recentBuckets.contains(cand.bucket) {
                    val += 0.28
                }
                if val > bestVal {
                    bestVal = val
                    bestIdx = i
                }
            }
            ordered.append(remaining.remove(at: bestIdx))
        }
        return ordered.map(\.clip)
    }

    /// Global cross-pool Training session (all shows by default, or optionally filtered to `filterPoolId`).
    static func buildGlobalTrainingSession(
        pools: [PoolManifest],
        state: AppLearningState,
        filterPoolId: String? = nil,
        count: Int = 5,
        now: Date = Date()
    ) -> [TrainingItem] {
        let targetPools = filterPoolId.flatMap { id in pools.filter { $0.id == id } } ?? pools
        guard !targetPools.isEmpty else { return [] }
        let types: [TrainingQuestionType] = [.listen, .cloze, .order, .listen, .cloze]

        var epLookup: [String: (pool: PoolManifest, episode: EpisodeManifest)] = [:]
        for p in targetPools {
            for ep in p.episodes {
                epLookup[ep.id] = (p, ep)
            }
        }

        var candidates: [(PoolManifest, EpisodeManifest, SentenceSegment, String)] = []
        var seenIds = Set<String>()

        // 1. Marked & replayed across target pools
        let scored = state.sentenceMemory.values
            .filter { epLookup[$0.episodeId] != nil && ($0.isMarked || $0.replayCount > 0) }
            .sorted { urgencyScore(for: $0, now: now) > urgencyScore(for: $1, now: now) }

        for rec in scored {
            guard let found = epLookup[rec.episodeId],
                  let sent = found.episode.sentences.first(where: { $0.idx == rec.sentenceIdx }),
                  !sent.autoShow
            else { continue }
            guard sent.textEn.split(separator: " ").count >= 4 else { continue }
            let key = "\(found.episode.id)#\(sent.idx)"
            if seenIds.insert(key).inserted {
                let reason = rec.isMarked ? "重要标记" : "重听 \(rec.replayCount)次"
                candidates.append((found.pool, found.episode, sent, "\(found.pool.titleZh) · \(found.episode.code) · \(reason)"))
            }
        }

        // 2. Subtitle-viewed across target pools
        if candidates.count < count {
            let epsWithSubs = state.episodeProgress.values
                .filter { epLookup[$0.episodeId] != nil && !($0.subtitleViewedIndices ?? []).isEmpty }
                .sorted { $0.lastWatchedAt > $1.lastWatchedAt }
            for prog in epsWithSubs {
                guard let found = epLookup[prog.episodeId], let indices = prog.subtitleViewedIndices else { continue }
                for arrIdx in indices.reversed() {
                    guard found.episode.sentences.indices.contains(arrIdx) else { continue }
                    let sent = found.episode.sentences[arrIdx]
                    guard !sent.autoShow, sent.textEn.split(separator: " ").count >= 4 else { continue }
                    let key = "\(found.episode.id)#\(sent.idx)"
                    if seenIds.insert(key).inserted {
                        candidates.append((found.pool, found.episode, sent, "\(found.pool.titleZh) · \(found.episode.code) · 看过字幕"))
                    }
                    if candidates.count >= count * 2 { break }
                }
                if candidates.count >= count * 2 { break }
            }
        }

        // 3. Fallback from watched / available episodes
        if candidates.count < count {
            let sortedEps = targetPools.flatMap { p in p.episodes.map { (p, $0) } }.sorted { a, b in
                let dA = state.episodeProgress[a.1.id]?.lastWatchedAt ?? .distantPast
                let dB = state.episodeProgress[b.1.id]?.lastWatchedAt ?? .distantPast
                if dA != dB { return dA > dB }
                return a.1.num < b.1.num
            }
            for (p, ep) in sortedEps {
                for sent in ep.sentences {
                    guard !sent.autoShow else { continue }
                    let words = sent.textEn.split(separator: " ")
                    guard words.count >= 5 && words.count <= 14 && sent.duration >= 1.3 else { continue }
                    let key = "\(ep.id)#\(sent.idx)"
                    if seenIds.insert(key).inserted {
                        candidates.append((p, ep, sent, "\(p.titleZh) · \(ep.code)"))
                    }
                    if candidates.count >= count * 3 { break }
                }
                if candidates.count >= count * 3 { break }
            }
        }

        return candidates.prefix(count).enumerated().map { (rank, entry) in
            let (p, ep, sent, label) = entry
            let arrIdx = ep.sentences.firstIndex(where: { $0.idx == sent.idx }) ?? 0
            let prevStart = arrIdx > 0 ? ep.sentences[arrIdx - 1].start : max(0, sent.start - 2.0)
            let nextEnd = arrIdx + 1 < ep.sentences.count ? ep.sentences[arrIdx + 1].end : sent.end + 2.0
            return TrainingItem(
                id: "\(ep.id)#\(sent.idx)",
                poolId: p.id,
                episode: ep,
                sentence: sent,
                contextStartSec: max(0, prevStart - 0.3),
                contextEndSec: nextEnd + 0.4,
                priorityRank: rank + 1,
                sourceLabel: label,
                questionType: types[rank % types.count]
            )
        }
    }

    /// Build a 5-question Training session strictly following priority order (Marked > Replayed > Cold start).
    static func buildTrainingSession(
        pool: PoolManifest,
        state: AppLearningState,
        count: Int = 5,
        now: Date = Date()
    ) -> [TrainingItem] {
        let epById = Dictionary(uniqueKeysWithValues: pool.episodes.map { ($0.id, $0) })
        let types: [TrainingQuestionType] = [.listen, .cloze, .order, .listen, .cloze]

        var candidates: [(EpisodeManifest, SentenceSegment, String)] = []
        var seenIds = Set<String>()

        // High priority from memory
        let scored = state.sentenceMemory.values
            .filter { $0.poolId == pool.id && ($0.isMarked || $0.replayCount > 0) }
            .sorted { urgencyScore(for: $0, now: now) > urgencyScore(for: $1, now: now) }

        for rec in scored {
            guard let ep = epById[rec.episodeId],
                  let sent = ep.sentences.first(where: { $0.idx == rec.sentenceIdx })
            else { continue }
            let wordCount = sent.textEn.split(separator: " ").count
            guard wordCount >= 4 else { continue }
            let key = "\(ep.id)#\(sent.idx)"
            if seenIds.insert(key).inserted {
                let label = rec.isMarked ? "\(ep.code) · 重要标记" : "\(ep.code) · 重听 \(rec.replayCount)次"
                candidates.append((ep, sent, label))
            }
        }

        // Fill remaining from pool episodes (well-formed 5–14 word sentences)
        if candidates.count < count {
            for ep in pool.episodes.sorted(by: { $0.num < $1.num }) {
                for sent in ep.sentences {
                    let words = sent.textEn.split(separator: " ")
                    guard words.count >= 5 && words.count <= 14 && sent.duration >= 1.3 else { continue }
                    let key = "\(ep.id)#\(sent.idx)"
                    if seenIds.insert(key).inserted {
                        candidates.append((ep, sent, "\(ep.code) · \(ep.title)"))
                    }
                    if candidates.count >= count * 3 { break }
                }
                if candidates.count >= count * 3 { break }
            }
        }

        return candidates.prefix(count).enumerated().map { (rank, entry) in
            let (ep, sent, label) = entry
            let arrIdx = ep.sentences.firstIndex(where: { $0.idx == sent.idx }) ?? 0
            let prevStart = arrIdx > 0 ? ep.sentences[arrIdx - 1].start : max(0, sent.start - 2.0)
            let nextEnd = arrIdx + 1 < ep.sentences.count ? ep.sentences[arrIdx + 1].end : sent.end + 2.0
            return TrainingItem(
                id: "\(ep.id)#\(sent.idx)",
                poolId: pool.id,
                episode: ep,
                sentence: sent,
                contextStartSec: max(0, prevStart - 0.3),
                contextEndSec: nextEnd + 0.4,
                priorityRank: rank + 1,
                sourceLabel: label,
                questionType: types[rank % types.count]
            )
        }
    }

    static func clozeWord(in sentence: String) -> String {
        let words = sentence
            .components(separatedBy: CharacterSet.alphanumerics.union(CharacterSet(charactersIn: "'’")).inverted)
            .filter { !$0.isEmpty }
        let sorted = words.sorted { $0.count > $1.count }
        return sorted.first(where: { $0.count >= 4 }) ?? words.last ?? ""
    }

    static func normalizedComparable(_ token: String) -> String {
        token.lowercased().filter { $0.isLetter || $0.isNumber || $0 == "'" }
    }

    // MARK: - Daily Speaking Deck (今日开口 · 遗忘曲线 + 4 级补足 + 跨剧原片回音)

    private static let speakingStopWords: Set<String> = [
        "the", "and", "that", "this", "with", "have", "from", "they", "your", "what",
        "about", "just", "like", "know", "into", "some", "been", "were", "when", "there",
        "their", "would", "could", "should", "going", "gonna", "really", "think", "right",
        "here", "well", "them", "then", "than", "only", "very", "much", "more", "also",
        "back", "down", "over", "make", "take", "want", "need", "come", "look", "good",
        "time", "year", "people", "something", "anything", "nothing", "everything", "because",
        "through", "before", "after", "still", "never", "always", "every", "first", "other",
        "where", "which", "while", "those", "these", "being", "doing", "didn", "don", "won",
        "can", "isn", "aren", "wasn", "weren", "hasn", "haven", "hadn", "you", "are", "not",
        "for", "but", "all", "out", "get", "one", "was", "had", "his", "her", "she", "him",
        "who", "how", "why", "now", "too", "see", "say", "got", "let", "put", "way", "day",
        "man", "two", "our", "may", "its", "did", "has", "will", "yes", "yeah", "okay", "sure",
        "oh", "uh", "um", "well", "please", "sorry", "thank", "thanks", "hello", "hey",
        "maybe", "little", "thing", "things", "gotta", "wanna", "kind", "sort", "actually",
        "probably", "pretty", "already", "around", "again", "before", "today", "tomorrow",
        "night", "morning", "house", "room", "money", "dollars", "cents", "people", "someone"
    ]

    /// Filter out rare sci-fi/period-jargon/trivial one-off lines that aren't worth drilling for spoken English.
    private static func isGoodSpeakingCandidate(_ sent: SentenceSegment, hasCuratedNote: Bool) -> Bool {
        if hasCuratedNote { return true }
        guard !sent.autoShow else { return false }
        let t = sent.textEn.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty else { return false }
        if t.contains("QQ群") || t.contains("字幕组") || t.contains("cXcY") || t.contains("人人影视") {
            return false
        }
        let low = t.lowercased()
        let skipJargon = [
            "thermoluminescence", "chiffonier", "claymore", "ordnance", "codex",
            "soul sucker", "soul suckers", "artefact", "salamanca", "gravenhorst",
            "greyhound", "methuen", "gibson hotel", "scorsese", "scampi"
        ]
        if skipJargon.contains(where: { low.contains($0) }) { return false }
        let words = t.split(separator: " ")
        guard words.count >= 3 && words.count <= 22 && sent.duration >= 1.0 && sent.duration <= 9.0 else {
            return false
        }
        return true
    }

    /// Pick a meaningful search phrase when no curated note exists for a sentence.
    static func extractTargetPhrase(from sentence: String) -> String {
        let low = sentence.lowercased()
        let idiomPatterns = [
            "took the liberty of", "take the liberty of", "in person", "vouch for",
            "stumble on", "stumble across", "a lot to take in", "take it in",
            "get used to", "getting used to", "fill this prescription", "fill a prescription",
            "only have myself to blame", "have myself to blame", "for granted", "hand in hand",
            "faintest idea", "caught a cold", "catch a cold", "paid in full", "hang a right",
            "get me back", "picked on", "off guard", "mixed up", "bump into", "run along",
            "for that matter", "cross to bear", "shake off", "stick to", "feel the need",
            "in trouble", "make sense", "over the holidays", "keep her in bed",
            "put these on", "heat up", "throw up", "threw up", "prosecuting",
            "compensated", "relapse", "gloating", "intimidating", "commission",
            "prescription", "refills", "mocking", "apiece", "eloquent", "scarcely"
        ]
        for pat in idiomPatterns {
            if low.contains(pat) { return pat }
        }
        let tokens = sentence
            .components(separatedBy: CharacterSet.letters.inverted)
            .filter { $0.count >= 5 && !speakingStopWords.contains($0.lowercased()) }
        if let best = tokens.max(by: { $0.count < $1.count }) {
            return best.lowercased()
        }
        return clozeWord(in: sentence).lowercased()
    }

    static func speakingForgettingUrgency(for rec: SentenceMemoryRecord, now: Date) -> Double {
        guard let lastSpoken = rec.lastSpokenAt else { return 0.0 }
        let elapsedDays = max(0.01, now.timeIntervalSince(lastSpoken) / 86400.0)
        let stability = max(0.75, rec.speakingStabilityDays ?? 1.0)
        // Retrievability drops from 1 -> 0 as elapsed exceeds stability
        let retrievability = exp(-elapsedDays / stability)
        return 1.0 - retrievability
    }

    /// Search all local pools for real cross-show echo clips using the same expression/phrase.
    static func findCrossShowEchoes(
        targetPhrase: String,
        primaryPoolId: String,
        primaryEpisodeId: String,
        primarySentenceIdx: Int,
        pools: [PoolManifest],
        echoNotes: [String: SpeakingEchoNote]?,
        limit: Int = 2
    ) -> [SpeakingEchoItem] {
        let needle = targetPhrase.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard needle.count >= 4 else { return [] }

        // Build clean word-boundary regex for accurate matches
        let escaped = NSRegularExpression.escapedPattern(for: needle)
        let pattern = "\\b\(escaped)\\w*\\b"
        guard let regex = try? NSRegularExpression(pattern: pattern, options: [.caseInsensitive]) else {
            return []
        }

        var otherShowMatches: [SpeakingEchoItem] = []
        var sameShowOtherEpMatches: [SpeakingEchoItem] = []
        var seenPoolIds = Set<String>()

        for pool in pools {
            for ep in pool.episodes {
                for sent in ep.sentences {
                    if ep.id == primaryEpisodeId && sent.idx == primarySentenceIdx { continue }
                    guard !sent.autoShow, sent.duration >= 1.1, sent.duration <= 7.5 else { continue }
                    let en = sent.textEn.trimmingCharacters(in: .whitespacesAndNewlines)
                    let words = en.split(separator: " ")
                    guard words.count >= 3 && words.count <= 18 else { continue }
                    let nsRange = NSRange(en.startIndex..<en.endIndex, in: en)
                    guard let m = regex.firstMatch(in: en, options: [], range: nsRange),
                          let range = Range(m.range, in: en)
                    else { continue }

                    let key = "\(ep.id)#\(sent.idx)"
                    let note = echoNotes?[key]
                    let item = SpeakingEchoItem(
                        id: key,
                        poolId: pool.id,
                        poolTitleZh: pool.titleZh,
                        episode: ep,
                        sentence: sent,
                        matchedPhrase: String(en[range]),
                        simpleEn: note?.simpleEn,
                        zh: note?.zh ?? sent.textZh
                    )

                    if pool.id != primaryPoolId {
                        otherShowMatches.append(item)
                    } else if ep.id != primaryEpisodeId {
                        sameShowOtherEpMatches.append(item)
                    }
                }
            }
        }

        // Prefer curated echoNotes first, then diverse shows (one per pool before repeating)
        let prioritize: (SpeakingEchoItem, SpeakingEchoItem) -> Bool = { a, b in
            let aHas = (echoNotes?[a.id] != nil) ? 1 : 0
            let bHas = (echoNotes?[b.id] != nil) ? 1 : 0
            if aHas != bHas { return aHas > bHas }
            return a.sentence.textEn.count < b.sentence.textEn.count
        }
        otherShowMatches.sort(by: prioritize)
        sameShowOtherEpMatches.sort(by: prioritize)

        var picked: [SpeakingEchoItem] = []
        for item in otherShowMatches {
            if picked.count >= limit { break }
            if !seenPoolIds.contains(item.poolId) || otherShowMatches.count <= limit {
                seenPoolIds.insert(item.poolId)
                picked.append(item)
            }
        }
        if picked.count < limit {
            for item in otherShowMatches where !picked.contains(where: { $0.id == item.id }) {
                if picked.count >= limit { break }
                picked.append(item)
            }
        }
        if picked.count < limit {
            for item in sameShowOtherEpMatches where !picked.contains(where: { $0.id == item.id }) {
                if picked.count >= limit { break }
                picked.append(item)
            }
        }
        return picked
    }

    /// Build Daily Speaking Deck (今日开口):
    /// Default 5 cards/day (up to 2 due forgetting-curve reviews + 3 new):
    ///   Tier 1: Due speaking reviews (exp(-t/S) forgetting curve)
    ///   Tier 2: Bookmarked (marked) new sentences (curated notes prioritized, recent first)
    ///   Tier 3: High-replay (>= 3) unbookmarked sentences
    ///   Tier 4: Watched-episode fallback (prefers lines with cross-show echoes; never spoils unwatched episodes)
    static func buildDailySpeakingDeck(
        pools: [PoolManifest],
        state: AppLearningState,
        notes: [String: SpeakingCardNote],
        count: Int = 15,
        excludeIds: Set<String> = [],
        now: Date = Date()
    ) -> [SpeakingCardItem] {
        guard !pools.isEmpty, count > 0 else { return [] }

        var epLookup: [String: (pool: PoolManifest, episode: EpisodeManifest)] = [:]
        for p in pools {
            for ep in p.episodes {
                epLookup[ep.id] = (p, ep)
            }
        }

        var chosen: [SpeakingCardItem] = []
        var seen = excludeIds
        let todayStr = utcDayTag(for: now)

        func makeCard(
            pool: PoolManifest,
            ep: EpisodeManifest,
            sent: SentenceSegment,
            rec: SentenceMemoryRecord?,
            source: SpeakingCardSource,
            badge: String
        ) -> SpeakingCardItem {
            let key = "\(ep.id)#\(sent.idx)"
            let note = notes[key]
            let phrase = note?.phrase ?? extractTargetPhrase(from: sent.textEn)
            let echoes = findCrossShowEchoes(
                targetPhrase: phrase,
                primaryPoolId: pool.id,
                primaryEpisodeId: ep.id,
                primarySentenceIdx: sent.idx,
                pools: pools,
                echoNotes: note?.echoNotes,
                limit: 2
            )
            return SpeakingCardItem(
                id: key,
                poolId: pool.id,
                poolTitleZh: pool.titleZh,
                episode: ep,
                sentence: sent,
                source: source,
                reasonBadge: badge,
                targetPhrase: phrase,
                simpleEn: note?.simpleEn,
                zh: note?.zh ?? sent.textZh,
                echoes: echoes,
                variations: note?.variations ?? [],
                speakingCount: rec?.speakingCount ?? 0,
                stabilityDays: rec?.speakingStabilityDays ?? 1.0
            )
        }

        // Tier 1: Due Speaking Reviews (forgetting curve, max 2 of 5 so new phrases keep flowing)
        let reviewQuota = max(1, count * 2 / 5)
        let dueReviews = state.sentenceMemory.values
            .filter { rec in
                guard epLookup[rec.episodeId] != nil,
                      let lastSpoken = rec.lastSpokenAt,
                      (rec.speakingStabilityDays ?? 1.0) < 30.0
                else { return false }
                // Skip sentences already practiced today
                if utcDayTag(for: lastSpoken) == todayStr { return false }
                let hoursSince = now.timeIntervalSince(lastSpoken) / 3600.0
                let stabilityHours = max(16.0, (rec.speakingStabilityDays ?? 1.0) * 20.0)
                return hoursSince >= stabilityHours
            }
            .sorted { speakingForgettingUrgency(for: $0, now: now) > speakingForgettingUrgency(for: $1, now: now) }

        for rec in dueReviews {
            if chosen.count >= reviewQuota { break }
            let key = "\(rec.episodeId)#\(rec.sentenceIdx)"
            guard !seen.contains(key),
                  let found = epLookup[rec.episodeId],
                  let sent = found.episode.sentences.first(where: { $0.idx == rec.sentenceIdx }),
                  isGoodSpeakingCandidate(sent, hasCuratedNote: notes[key] != nil)
            else { continue }
            seen.insert(key)
            let daysAgo = max(1, Int(now.timeIntervalSince(rec.lastSpokenAt ?? now) / 86400.0))
            chosen.append(makeCard(
                pool: found.pool, ep: found.episode, sent: sent, rec: rec,
                source: .dueReview, badge: "\(daysAgo)天前练过 · 复习"
            ))
        }

        // Tier 2: Bookmarked (isMarked) sentences not yet spoken (curated notes & newest prioritized)
        let markedPool = state.sentenceMemory.values
            .filter { rec in
                guard epLookup[rec.episodeId] != nil, rec.isMarked else { return false }
                if let lastSpoken = rec.lastSpokenAt, utcDayTag(for: lastSpoken) == todayStr { return false }
                return (rec.speakingCount ?? 0) == 0
            }
            .sorted { a, b in
                let aNote = notes["\(a.episodeId)#\(a.sentenceIdx)"] != nil ? 1 : 0
                let bNote = notes["\(b.episodeId)#\(b.sentenceIdx)"] != nil ? 1 : 0
                if aNote != bNote { return aNote > bNote }
                return urgencyScore(for: a, now: now) > urgencyScore(for: b, now: now)
            }

        for rec in markedPool {
            if chosen.count >= count { break }
            let key = "\(rec.episodeId)#\(rec.sentenceIdx)"
            guard !seen.contains(key),
                  let found = epLookup[rec.episodeId],
                  let sent = found.episode.sentences.first(where: { $0.idx == rec.sentenceIdx }),
                  isGoodSpeakingCandidate(sent, hasCuratedNote: notes[key] != nil)
            else { continue }
            seen.insert(key)
            chosen.append(makeCard(
                pool: found.pool, ep: found.episode, sent: sent, rec: rec,
                source: .marked, badge: "你标记过"
            ))
        }

        // Tier 3: High-replay (>= 3) unbookmarked sentences (fallback when marks are insufficient)
        if chosen.count < count {
            let replayedPool = state.sentenceMemory.values
                .filter { rec in
                    guard epLookup[rec.episodeId] != nil, !rec.isMarked, rec.replayCount >= 3 else { return false }
                    if let lastSpoken = rec.lastSpokenAt, utcDayTag(for: lastSpoken) == todayStr { return false }
                    return (rec.speakingCount ?? 0) == 0
                }
                .sorted { a, b in
                    let aNote = notes["\(a.episodeId)#\(a.sentenceIdx)"] != nil ? 1 : 0
                    let bNote = notes["\(b.episodeId)#\(b.sentenceIdx)"] != nil ? 1 : 0
                    if aNote != bNote { return aNote > bNote }
                    if a.replayCount != b.replayCount { return a.replayCount > b.replayCount }
                    return a.lastReviewedAt > b.lastReviewedAt
                }

            for rec in replayedPool {
                if chosen.count >= count { break }
                let key = "\(rec.episodeId)#\(rec.sentenceIdx)"
                guard !seen.contains(key),
                      let found = epLookup[rec.episodeId],
                      let sent = found.episode.sentences.first(where: { $0.idx == rec.sentenceIdx }),
                      isGoodSpeakingCandidate(sent, hasCuratedNote: notes[key] != nil)
                else { continue }
                seen.insert(key)
                chosen.append(makeCard(
                    pool: found.pool, ep: found.episode, sent: sent, rec: rec,
                    source: .replayed, badge: "重听 \(rec.replayCount)次"
                ))
            }
        }

        // Tier 4: Fallback from watched episodes (prefers curated notes or sentences with real cross-show echoes)
        if chosen.count < count {
            // First check any remaining curated notes in watched or available episodes
            let watchedEpIds = Set(state.episodeProgress.values.filter { $0.maxPositionSec > 10 || $0.replayCount > 0 }.map(\.episodeId))
            let sortedEps = pools.flatMap { p in p.episodes.map { (p, $0) } }.sorted { a, b in
                let aWatched = watchedEpIds.contains(a.1.id) ? 1 : 0
                let bWatched = watchedEpIds.contains(b.1.id) ? 1 : 0
                if aWatched != bWatched { return aWatched > bWatched }
                let dA = state.episodeProgress[a.1.id]?.lastWatchedAt ?? .distantPast
                let dB = state.episodeProgress[b.1.id]?.lastWatchedAt ?? .distantPast
                return dA > dB
            }

            for (pool, ep) in sortedEps {
                if chosen.count >= count { break }
                let maxPos = state.episodeProgress[ep.id]?.maxPositionSec ?? 0
                for sent in ep.sentences {
                    if chosen.count >= count { break }
                    let key = "\(ep.id)#\(sent.idx)"
                    guard !seen.contains(key) else { continue }
                    let hasNote = notes[key] != nil
                    if !hasNote && maxPos > 10 && sent.start > maxPos { continue }
                    guard isGoodSpeakingCandidate(sent, hasCuratedNote: hasNote) else { continue }
                    let rec = state.sentenceMemory[key]
                    if let lastSpoken = rec?.lastSpokenAt, utcDayTag(for: lastSpoken) == todayStr { continue }
                    let card = makeCard(
                        pool: pool, ep: ep, sent: sent, rec: rec,
                        source: .watchedFill, badge: "已看精选补足"
                    )
                    if hasNote || !card.echoes.isEmpty || watchedEpIds.isEmpty {
                        seen.insert(key)
                        chosen.append(card)
                    }
                }
            }
        }

        return chosen
    }
}
