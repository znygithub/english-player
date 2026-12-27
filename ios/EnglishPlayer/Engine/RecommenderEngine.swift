import Foundation

/// On-device forgetting-curve recommender & training generator.
/// Mirrors `feed.py` + `recommender.py` + `training.py` philosophy:
/// - Priority: Marked > Replayed > Unwatched cold-start exploration
/// - Forgetting curve retrievability: R = exp(-elapsedDays / stabilityDays)
/// - Context window expansion around target sentence for natural immersion
enum RecommenderEngine {
    static func urgencyScore(for record: SentenceMemoryRecord, now: Date) -> Double {
        let elapsedDays = max(0.05, now.timeIntervalSince(record.lastReviewedAt) / 86400.0)
        let stability = max(0.5, record.stabilityDays)
        let retrievability = exp(-elapsedDays / stability)
        let forgettingUrgency = 1.0 - retrievability
        let markBonus = record.isMarked ? 3.2 : 0.0
        let replayBonus = min(2.5, Double(record.replayCount) * 0.45)
        let errorBonus = record.trainingAttempts > record.trainingCorrect
            ? Double(record.trainingAttempts - record.trainingCorrect) * 0.7
            : 0.0
        return markBonus + replayBonus + errorBonus + forgettingUrgency * 2.0
    }

    /// Build today's continuous review feed clips (default 24 clips, ~18–32s each with surrounding context).
    static func buildDailyFeed(
        pool: PoolManifest,
        state: AppLearningState,
        maxClips: Int = 24,
        now: Date = Date()
    ) -> [FeedClip] {
        let epById = Dictionary(uniqueKeysWithValues: pool.episodes.map { ($0.id, $0) })

        // 1. Score all previously interacted sentences in this pool
        let records = state.sentenceMemory.values
            .filter { $0.poolId == pool.id && ($0.isMarked || $0.replayCount > 0) }
            .map { rec -> (SentenceMemoryRecord, Double) in
                (rec, urgencyScore(for: rec, now: now))
            }
            .sorted { $0.1 > $1.1 }

        var clips: [FeedClip] = []
        var occupiedRangesByEp: [String: [(Double, Double)]] = [:]

        func overlaps(_ epId: String, start: Double, end: Double) -> Bool {
            guard let ranges = occupiedRangesByEp[epId] else { return false }
            return ranges.contains { !(end < $0.0 + 1.0 || start > $0.1 - 1.0) }
        }

        func addClip(ep: EpisodeManifest, focusArrayIdx: Int, reason: String, score: Double, cold: Bool) {
            guard ep.sentences.indices.contains(focusArrayIdx) else { return }
            // Expand up to ±2 adjacent dialogue lines, stopping before long silent gaps (> 6s, e.g. opening credits!)
            var startIdx = focusArrayIdx
            while startIdx > max(0, focusArrayIdx - 2) {
                let gap = ep.sentences[startIdx].start - ep.sentences[startIdx - 1].end
                if gap > 6.0 { break }
                startIdx -= 1
            }
            var endIdx = focusArrayIdx
            while endIdx < min(ep.sentences.count - 1, focusArrayIdx + 2) {
                let gap = ep.sentences[endIdx + 1].start - ep.sentences[endIdx].end
                if gap > 6.0 { break }
                endIdx += 1
            }
            let startSec = max(0, ep.sentences[startIdx].start - 0.5)
            let endSec = min(max(ep.durationSec, ep.sentences[endIdx].end + 0.8), ep.sentences[endIdx].end + 0.8)
            guard !overlaps(ep.id, start: startSec, end: endSec) else { return }

            occupiedRangesByEp[ep.id, default: []].append((startSec, endSec))
            let focusSentence = ep.sentences[focusArrayIdx]
            clips.append(
                FeedClip(
                    id: "\(ep.id)-\(focusSentence.idx)",
                    poolId: pool.id,
                    episode: ep,
                    focusSentenceIdx: focusSentence.idx,
                    startSentenceIdx: ep.sentences[startIdx].idx,
                    endSentenceIdx: ep.sentences[endIdx].idx,
                    startSec: startSec,
                    endSec: endSec,
                    reasonLabel: reason,
                    urgencyScore: score,
                    isColdStart: cold
                )
            )
        }

        for (rec, score) in records {
            if clips.count >= maxClips { break }
            guard let ep = epById[rec.episodeId],
                  let arrIdx = ep.sentences.firstIndex(where: { $0.idx == rec.sentenceIdx })
            else { continue }
            let reason = rec.isMarked ? "重要标记" : "高频重听 \(rec.replayCount)次"
            addClip(ep: ep, focusArrayIdx: arrIdx, reason: reason, score: score, cold: false)
        }

        // 2. Cold-start exploration: fill remaining slots with rich dialogue moments across episodes
        if clips.count < maxClips {
            let sortedEps = pool.episodes.sorted { epA, epB in
                let pA = state.episodeProgress[epA.id]?.progressRatio ?? 0
                let pB = state.episodeProgress[epB.id]?.progressRatio ?? 0
                if (pA > 0 && pA < 0.9) != (pB > 0 && pB < 0.9) {
                    return pA > 0 && pA < 0.9
                }
                return epA.num < epB.num
            }
            // Round-robin across episodes so cold-start feed shows rich variety across chapters
            let pickFractions = [0.15, 0.35, 0.55, 0.75, 0.90]
            for round in 0..<pickFractions.count {
                if clips.count >= maxClips { break }
                for ep in sortedEps where !ep.sentences.isEmpty {
                    if clips.count >= maxClips { break }
                    let goodIndices = ep.sentences.enumerated().compactMap { (idx, s) -> Int? in
                        let t = s.textEn
                        if t.contains("QQ群") || t.contains("字幕组") || t.contains("cXcY") { return nil }
                        let hasLatin = t.unicodeScalars.contains { (0x41...0x5A).contains($0.value) || (0x61...0x7A).contains($0.value) }
                        guard hasLatin else { return nil }
                        let words = t.split(separator: " ")
                        return words.count >= 5 && s.duration >= 1.5 ? idx : nil
                    }
                    guard !goodIndices.isEmpty else { continue }
                    let pickPos = min(goodIndices.count - 1, max(0, Int(Double(goodIndices.count) * pickFractions[round])))
                    addClip(ep: ep, focusArrayIdx: goodIndices[pickPos], reason: "探索精听", score: 0.5, cold: true)
                }
            }
        }

        return clips
    }

    /// Global cross-pool daily feed: pulls spaced-repetition clips across ALL shows/movies the user owns,
    /// completely independent of which show is currently open in the Playback Board.
    /// Priority: Marked > Replayed > Subtitle-Viewed > Watched-episode exploration > Cold-start exploration.
    static func buildGlobalDailyFeed(
        pools: [PoolManifest],
        state: AppLearningState,
        maxClips: Int = 24,
        now: Date = Date()
    ) -> [FeedClip] {
        guard !pools.isEmpty else { return [] }
        var epLookup: [String: (pool: PoolManifest, episode: EpisodeManifest)] = [:]
        for p in pools {
            for ep in p.episodes {
                epLookup[ep.id] = (p, ep)
            }
        }

        var clips: [FeedClip] = []
        var occupiedRangesByEp: [String: [(Double, Double)]] = [:]

        func overlaps(_ epId: String, start: Double, end: Double) -> Bool {
            guard let ranges = occupiedRangesByEp[epId] else { return false }
            return ranges.contains { !(end < $0.0 + 1.0 || start > $0.1 - 1.0) }
        }

        func addClip(poolId: String, ep: EpisodeManifest, focusArrayIdx: Int, reason: String, score: Double, cold: Bool) {
            guard ep.sentences.indices.contains(focusArrayIdx) else { return }
            let focusSentence = ep.sentences[focusArrayIdx]
            guard !focusSentence.autoShow else { return }
            var startIdx = focusArrayIdx
            while startIdx > max(0, focusArrayIdx - 2) {
                let gap = ep.sentences[startIdx].start - ep.sentences[startIdx - 1].end
                if gap > 6.0 { break }
                startIdx -= 1
            }
            var endIdx = focusArrayIdx
            while endIdx < min(ep.sentences.count - 1, focusArrayIdx + 2) {
                let gap = ep.sentences[endIdx + 1].start - ep.sentences[endIdx].end
                if gap > 6.0 { break }
                endIdx += 1
            }
            let startSec = max(0, ep.sentences[startIdx].start - 0.5)
            let endSec = min(max(ep.durationSec, ep.sentences[endIdx].end + 0.8), ep.sentences[endIdx].end + 0.8)
            guard !overlaps(ep.id, start: startSec, end: endSec) else { return }

            occupiedRangesByEp[ep.id, default: []].append((startSec, endSec))
            clips.append(
                FeedClip(
                    id: "\(ep.id)-\(focusSentence.idx)",
                    poolId: poolId,
                    episode: ep,
                    focusSentenceIdx: focusSentence.idx,
                    startSentenceIdx: ep.sentences[startIdx].idx,
                    endSentenceIdx: ep.sentences[endIdx].idx,
                    startSec: startSec,
                    endSec: endSec,
                    reasonLabel: reason,
                    urgencyScore: score,
                    isColdStart: cold
                )
            )
        }

        // 1. Marked & replayed sentences across ALL pools
        let memoryRecords = state.sentenceMemory.values
            .filter { $0.isMarked || $0.replayCount > 0 }
            .map { rec -> (SentenceMemoryRecord, Double) in
                (rec, urgencyScore(for: rec, now: now))
            }
            .sorted { $0.1 > $1.1 }

        for (rec, score) in memoryRecords {
            if clips.count >= maxClips { break }
            guard let found = epLookup[rec.episodeId],
                  let arrIdx = found.episode.sentences.firstIndex(where: { $0.idx == rec.sentenceIdx })
            else { continue }
            let reason = rec.isMarked ? "重要标记" : "高频重听 \(rec.replayCount)次"
            addClip(poolId: found.pool.id, ep: found.episode, focusArrayIdx: arrIdx, reason: reason, score: score, cold: false)
        }

        // 2. Subtitle-viewed sentences across ALL pools (sentences the user needed subtitles to understand!)
        if clips.count < maxClips {
            let epsWithSubs = state.episodeProgress.values
                .filter { !($0.subtitleViewedIndices ?? []).isEmpty }
                .sorted { $0.lastWatchedAt > $1.lastWatchedAt }
            for prog in epsWithSubs {
                if clips.count >= maxClips { break }
                guard let found = epLookup[prog.episodeId],
                      let indices = prog.subtitleViewedIndices
                else { continue }
                for arrIdx in indices.reversed() {
                    if clips.count >= maxClips { break }
                    addClip(poolId: found.pool.id, ep: found.episode, focusArrayIdx: arrIdx, reason: "看过字幕", score: 2.2, cold: false)
                }
            }
        }

        // 3. Round-robin exploration across ALL pools (most recently watched episodes first!)
        if clips.count < maxClips {
            let allPairs: [(pool: PoolManifest, ep: EpisodeManifest)] = pools.flatMap { p in
                p.episodes.map { (p, $0) }
            }.sorted { a, b in
                let dateA = state.episodeProgress[a.ep.id]?.lastWatchedAt ?? .distantPast
                let dateB = state.episodeProgress[b.ep.id]?.lastWatchedAt ?? .distantPast
                if dateA != dateB { return dateA > dateB }
                return a.ep.num < b.ep.num
            }
            let pickFractions = [0.18, 0.42, 0.68, 0.85]
            for round in 0..<pickFractions.count {
                if clips.count >= maxClips { break }
                for entry in allPairs where !entry.ep.sentences.isEmpty {
                    if clips.count >= maxClips { break }
                    let goodIndices = entry.ep.sentences.enumerated().compactMap { (idx, s) -> Int? in
                        guard !s.autoShow else { return nil }
                        let t = s.textEn
                        if t.contains("QQ群") || t.contains("字幕组") || t.contains("cXcY") { return nil }
                        let hasLatin = t.unicodeScalars.contains { (0x41...0x5A).contains($0.value) || (0x61...0x7A).contains($0.value) }
                        guard hasLatin else { return nil }
                        let words = t.split(separator: " ")
                        return words.count >= 5 && s.duration >= 1.5 ? idx : nil
                    }
                    guard !goodIndices.isEmpty else { continue }
                    let pickPos = min(goodIndices.count - 1, max(0, Int(Double(goodIndices.count) * pickFractions[round])))
                    addClip(poolId: entry.pool.id, ep: entry.ep, focusArrayIdx: goodIndices[pickPos], reason: "跨剧精听", score: 0.5, cold: true)
                }
            }
        }

        return clips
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
}
