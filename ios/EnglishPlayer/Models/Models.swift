import Foundation

// MARK: - Pool & Episode Manifests (compatible with Mac mobile_api.py)

struct MobilePoolsResponse: Codable {
    let version: Int
    let pools: [MobilePoolSummary]
}

struct MobilePoolSummary: Codable, Identifiable, Hashable {
    let id: String
    let title: String
    let titleZh: String
    let episodeCount: Int
    let availableEpisodes: Int
    let totalBytes: Int64
    let totalSentences: Int

    enum CodingKeys: String, CodingKey {
        case id, title
        case titleZh = "title_zh"
        case episodeCount = "episode_count"
        case availableEpisodes = "available_episodes"
        case totalBytes = "total_bytes"
        case totalSentences = "total_sentences"
    }
}

struct PoolManifest: Codable, Identifiable, Hashable {
    let version: Int?
    let id: String
    let title: String
    let titleZh: String
    let episodes: [EpisodeManifest]

    enum CodingKeys: String, CodingKey {
        case version, id, title
        case titleZh = "title_zh"
        case episodes
    }
}

struct EpisodeManifest: Codable, Identifiable, Hashable {
    let id: String
    let num: Int
    let title: String
    let video: String
    let fileSize: Int64?
    let durationSec: Double
    let lastPositionSec: Double?
    let sentenceCount: Int
    let sentences: [SentenceSegment]
    let hasPrep: Bool?
    let prepFile: String?

    enum CodingKeys: String, CodingKey {
        case id, num, title, video
        case fileSize = "file_size"
        case durationSec = "duration_sec"
        case lastPositionSec = "last_position_sec"
        case sentenceCount = "sentence_count"
        case sentences
        case hasPrep = "has_prep"
        case prepFile = "prep_file"
    }

    var code: String {
        String(format: "E%02d", num)
    }
}

struct SentenceSegment: Codable, Identifiable, Hashable {
    let idx: Int
    let start: Double
    let end: Double
    let textEn: String
    let textZh: String
    let autoShow: Bool

    var id: Int { idx }

    var duration: Double {
        max(0.1, end - start)
    }

    init(idx: Int, start: Double, end: Double, textEn: String, textZh: String, autoShow: Bool = false) {
        self.idx = idx
        self.start = start
        self.end = end
        self.textEn = textEn
        self.textZh = textZh
        self.autoShow = autoShow
    }

    enum CodingKeys: String, CodingKey {
        case idx, start, end
        case textEn = "text_en"
        case textZh = "text_zh"
        case autoShow = "auto_show"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        idx = try c.decode(Int.self, forKey: .idx)
        start = try c.decode(Double.self, forKey: .start)
        end = try c.decode(Double.self, forKey: .end)
        textEn = try c.decode(String.self, forKey: .textEn)
        textZh = try c.decodeIfPresent(String.self, forKey: .textZh) ?? ""
        autoShow = try c.decodeIfPresent(Bool.self, forKey: .autoShow) ?? false
    }
}

// MARK: - Local Learning State (persisted in Documents/state.json)

struct EpisodeProgress: Codable, Hashable {
    var episodeId: String
    var poolId: String
    var lastPositionSec: Double
    var maxPositionSec: Double
    var durationSec: Double
    var replayCount: Int
    var markCount: Int
    var lastWatchedAt: Date
    /// Unique 0-based sentence indices (excluding auto_show lines) where the user viewed subtitles.
    var subtitleViewedIndices: [Int]? = nil

    var progressRatio: Double {
        guard durationSec > 0 else { return 0 }
        return min(1.0, max(0.0, max(lastPositionSec, maxPositionSec) / durationSec))
    }

    var subtitleViewedCount: Int {
        subtitleViewedIndices?.count ?? 0
    }

    func subtitleViewedPercent(for episode: EpisodeManifest) -> Int {
        let blindTotal = episode.sentences.filter { !$0.autoShow }.count
        let denom = blindTotal > 0 ? blindTotal : episode.sentenceCount
        guard denom > 0 else { return 0 }
        let ratio = Double(subtitleViewedCount) / Double(denom)
        return min(100, max(0, Int((ratio * 100.0).rounded())))
    }

    var status: EpisodeStatus {
        if progressRatio >= 0.90 { return .completed }
        if lastPositionSec > 1.0 || maxPositionSec > 1.0 || replayCount > 0 { return .inProgress }
        return .unwatched
    }
}

enum EpisodeStatus: String, Codable {
    case unwatched = "未看"
    case inProgress = "进行中"
    case completed = "已看完"
}

struct SentenceMemoryRecord: Codable, Identifiable, Hashable {
    var id: String { "\(episodeId)#\(sentenceIdx)" }
    var poolId: String
    var episodeId: String
    var episodeNum: Int
    var episodeTitle: String
    var sentenceIdx: Int
    var startSec: Double
    var endSec: Double
    var textEn: String
    var textZh: String
    var replayCount: Int
    var isMarked: Bool
    var lastReviewedAt: Date
    var stabilityDays: Double
    var trainingAttempts: Int
    var trainingCorrect: Int
    /// Number of times this sentence was played in Today Feed.
    var feedShownCount: Int? = nil
    /// Most recent Today Feed exposure timestamp (drives cooldown & forgetting curve).
    var lastFeedShownAt: Date? = nil
    /// Consecutive clean Today Feed reviews without replay/mark/subtitle peek.
    var feedCleanPasses: Int? = nil
    /// Number of times practiced in Daily Speaking (今日开口).
    var speakingCount: Int? = nil
    /// Most recent Daily Speaking review timestamp.
    var lastSpokenAt: Date? = nil
    /// Independent forgetting-curve stability (in days) for Daily Speaking.
    var speakingStabilityDays: Double? = nil
}

struct DailyActivity: Codable, Hashable {
    var dayKey: String // yyyy-MM-dd
    var sentencesTouched: Int
    var replays: Int
    var marks: Int
    var trainingCompleted: Int
    var listeningSeconds: Double? = nil
    /// Per-device listening seconds (e.g. ["mac": 1200, "ios": 600]) so repeated two-way syncs NEVER double-count.
    var listeningSecondsByDevice: [String: Double]? = nil
    /// Legacy scalar count (kept for backward compatibility)
    var subtitleViewedSentences: Int? = nil
    /// Unique "episodeId#sentenceIdx" keys of regular (non-autoShow) sentences listened to on this day.
    var listenedSentenceKeys: [String]? = nil
    /// Unique "episodeId#sentenceIdx" keys of regular (non-autoShow) sentences where subtitles were viewed on this day.
    var subtitleViewedSentenceKeys: [String]? = nil

    var totalListeningSeconds: Double {
        if let byDev = listeningSecondsByDevice, !byDev.isEmpty {
            return byDev.values.reduce(0, +)
        }
        return listeningSeconds ?? 0
    }

    var totalUniqueSentences: Int {
        if let listened = listenedSentenceKeys {
            let subSet = Set(subtitleViewedSentenceKeys ?? [])
            return Set(listened).union(subSet).count
        }
        return sentencesTouched
    }

    var blindSentencesCount: Int {
        if let listened = listenedSentenceKeys {
            let subSet = Set(subtitleViewedSentenceKeys ?? [])
            return Set(listened).subtracting(subSet).count
        }
        return max(0, sentencesTouched - (subtitleViewedSentences ?? 0))
    }
}

struct TrainingStats: Codable, Hashable {
    var xp: Int = 0
    var streak: Int = 0
    var lastDayKey: String = ""
    var totalSessions: Int = 0
}

struct SavedFeedClipSpec: Codable, Hashable {
    let id: String
    let episodeId: String
    let focusSentenceIdx: Int
    let startSentenceIdx: Int
    let endSentenceIdx: Int
    let startSec: Double
    let endSec: Double
    let reasonLabel: String
    let isColdStart: Bool
}

struct AppLearningState: Codable {
    var dailyGoal: Int = 30
    var selectedPoolId: String = "shang-chi"
    var macServerURL: String = "http://192.168.1.3:18765"
    var episodeProgress: [String: EpisodeProgress] = [:]
    var sentenceMemory: [String: SentenceMemoryRecord] = [:]
    var dailyActivity: [String: DailyActivity] = [:]
    var trainingStats: TrainingStats = TrainingStats()
    var lastFeedClipIdByPool: [String: String]? = [:]
    var lastFeedPositionByPool: [String: Double]? = [:]
    var feedOrderByPool: [String: [String]]? = [:]
    var savedFeedClipsByPool: [String: [SavedFeedClipSpec]]? = [:]
    var feedDayKeyByPool: [String: String]? = [:]
    /// Lightweight cooldown map (`episodeId#sentenceIdx` -> last shown Date) covering ALL feed sources.
    var recentFeedClipShownAt: [String: Date]? = [:]
    var lastPlayedEpisodeIdByPool: [String: String]? = [:]
    var feedUpdatedAt: Date? = nil
    var lastSyncedAt: Date? = nil
    var lastSyncedDayKey: String? = nil
}

// MARK: - Shared CRDT Two-Way State Merger (Idempotent Mac <-> iOS LAN Sync)

enum StateSyncMerger {
    /// Merge `local` and `remote` learning states idempotently without losing progress or double-counting time/sentences.
    static func merge(local: AppLearningState, remote: AppLearningState, syncTime: Date = Date()) -> AppLearningState {
        var out = local

        // 1. Merge sentenceMemory (newer lastReviewedAt wins for isMarked/stability; max for counts & feed cooldown)
        var mergedMemory = local.sentenceMemory
        for (key, rRec) in remote.sentenceMemory {
            if let lRec = mergedMemory[key] {
                let newer = rRec.lastReviewedAt >= lRec.lastReviewedAt ? rRec : lRec
                let lFeedAt = lRec.lastFeedShownAt
                let rFeedAt = rRec.lastFeedShownAt
                let mergedFeedAt: Date? = {
                    switch (lFeedAt, rFeedAt) {
                    case let (a?, b?): return max(a, b)
                    case let (a?, nil): return a
                    case let (nil, b?): return b
                    case (nil, nil): return nil
                    }
                }()
                let mergedFeedCount: Int? = {
                    let lc = lRec.feedShownCount ?? 0
                    let rc = rRec.feedShownCount ?? 0
                    let m = max(lc, rc)
                    return (lRec.feedShownCount == nil && rRec.feedShownCount == nil) ? nil : m
                }()
                let mergedSpokenAt: Date? = {
                    switch (lRec.lastSpokenAt, rRec.lastSpokenAt) {
                    case let (a?, b?): return max(a, b)
                    case let (a?, nil): return a
                    case let (nil, b?): return b
                    case (nil, nil): return nil
                    }
                }()
                let mergedSpeakingCount: Int? = {
                    let lc = lRec.speakingCount ?? 0
                    let rc = rRec.speakingCount ?? 0
                    let m = max(lc, rc)
                    return (lRec.speakingCount == nil && rRec.speakingCount == nil) ? nil : m
                }()
                let spokenNewer = (rRec.lastSpokenAt ?? .distantPast) >= (lRec.lastSpokenAt ?? .distantPast) ? rRec : lRec
                let mergedSpeakingStability: Double? = spokenNewer.speakingStabilityDays ?? lRec.speakingStabilityDays ?? rRec.speakingStabilityDays
                let lTouch = max(lRec.lastReviewedAt, lRec.lastFeedShownAt ?? .distantPast)
                let rTouch = max(rRec.lastReviewedAt, rRec.lastFeedShownAt ?? .distantPast)
                let touchNewer = rTouch >= lTouch ? rRec : lRec
                mergedMemory[key] = SentenceMemoryRecord(
                    poolId: newer.poolId,
                    episodeId: newer.episodeId,
                    episodeNum: newer.episodeNum,
                    episodeTitle: newer.episodeTitle,
                    sentenceIdx: newer.sentenceIdx,
                    startSec: newer.startSec,
                    endSec: newer.endSec,
                    textEn: newer.textEn.isEmpty ? lRec.textEn : newer.textEn,
                    textZh: newer.textZh.isEmpty ? lRec.textZh : newer.textZh,
                    replayCount: max(lRec.replayCount, rRec.replayCount),
                    isMarked: newer.isMarked,
                    lastReviewedAt: max(lRec.lastReviewedAt, rRec.lastReviewedAt),
                    stabilityDays: touchNewer.stabilityDays,
                    trainingAttempts: max(lRec.trainingAttempts, rRec.trainingAttempts),
                    trainingCorrect: max(lRec.trainingCorrect, rRec.trainingCorrect),
                    feedShownCount: mergedFeedCount,
                    lastFeedShownAt: mergedFeedAt,
                    feedCleanPasses: touchNewer.feedCleanPasses,
                    speakingCount: mergedSpeakingCount,
                    lastSpokenAt: mergedSpokenAt,
                    speakingStabilityDays: mergedSpeakingStability
                )
            } else {
                mergedMemory[key] = rRec
            }
        }
        out.sentenceMemory = mergedMemory

        // 2. Merge episodeProgress (newer lastWatchedAt wins for lastPositionSec; union for subtitleViewedIndices)
        var mergedEpisodes = local.episodeProgress
        for (epId, rEp) in remote.episodeProgress {
            if let lEp = mergedEpisodes[epId] {
                let newer = rEp.lastWatchedAt >= lEp.lastWatchedAt ? rEp : lEp
                let subSet = Set(lEp.subtitleViewedIndices ?? []).union(rEp.subtitleViewedIndices ?? [])
                let markCnt = mergedMemory.values.filter { $0.episodeId == epId && $0.isMarked }.count
                mergedEpisodes[epId] = EpisodeProgress(
                    episodeId: epId,
                    poolId: newer.poolId,
                    lastPositionSec: newer.lastPositionSec,
                    maxPositionSec: max(lEp.maxPositionSec, rEp.maxPositionSec),
                    durationSec: max(lEp.durationSec, rEp.durationSec),
                    replayCount: max(lEp.replayCount, rEp.replayCount),
                    markCount: max(markCnt, max(lEp.markCount, rEp.markCount)),
                    lastWatchedAt: max(lEp.lastWatchedAt, rEp.lastWatchedAt),
                    subtitleViewedIndices: subSet.isEmpty ? nil : subSet.sorted()
                )
            } else {
                mergedEpisodes[epId] = rEp
            }
        }
        out.episodeProgress = mergedEpisodes

        // 3. Merge dailyActivity (CRDT set union for sentences/subtitle views, per-device max-then-sum for listening time)
        var mergedDaily = local.dailyActivity
        for (dayKey, rDay) in remote.dailyActivity {
            if let lDay = mergedDaily[dayKey] {
                mergedDaily[dayKey] = mergeDay(lDay, rDay)
            } else {
                mergedDaily[dayKey] = rDay
            }
        }
        out.dailyActivity = mergedDaily

        // 4. Merge trainingStats
        out.trainingStats = TrainingStats(
            xp: max(local.trainingStats.xp, remote.trainingStats.xp),
            streak: max(local.trainingStats.streak, remote.trainingStats.streak),
            lastDayKey: max(local.trainingStats.lastDayKey, remote.trainingStats.lastDayKey),
            totalSessions: max(local.trainingStats.totalSessions, remote.trainingStats.totalSessions)
        )

        // 5. Merge lastPlayedEpisodeIdByPool (prefer pool's most recently watched episode)
        var mergedLastEp = local.lastPlayedEpisodeIdByPool ?? [:]
        for (poolId, rEpId) in (remote.lastPlayedEpisodeIdByPool ?? [:]) {
            if let lEpId = mergedLastEp[poolId],
               let lDate = mergedEpisodes[lEpId]?.lastWatchedAt,
               let rDate = mergedEpisodes[rEpId]?.lastWatchedAt {
                mergedLastEp[poolId] = rDate > lDate ? rEpId : lEpId
            } else {
                mergedLastEp[poolId] = rEpId
            }
        }
        out.lastPlayedEpisodeIdByPool = mergedLastEp

        // 6. Merge Today Feed state (queue, order, current clip & checkpoint — newer feedUpdatedAt wins on conflict)
        let localFeedTime = local.feedUpdatedAt ?? .distantPast
        let remoteFeedTime = remote.feedUpdatedAt ?? .distantPast
        let remoteFeedIsNewer = remoteFeedTime >= localFeedTime

        func mergeDict<V>(_ l: [String: V]?, _ r: [String: V]?) -> [String: V] {
            var res = l ?? [:]
            for (k, v) in (r ?? [:]) {
                if res[k] == nil || remoteFeedIsNewer {
                    res[k] = v
                }
            }
            return res
        }
        out.savedFeedClipsByPool = mergeDict(local.savedFeedClipsByPool, remote.savedFeedClipsByPool)
        out.feedDayKeyByPool = mergeDict(local.feedDayKeyByPool, remote.feedDayKeyByPool)
        out.feedOrderByPool = mergeDict(local.feedOrderByPool, remote.feedOrderByPool)
        out.lastFeedClipIdByPool = mergeDict(local.lastFeedClipIdByPool, remote.lastFeedClipIdByPool)
        out.lastFeedPositionByPool = mergeDict(local.lastFeedPositionByPool, remote.lastFeedPositionByPool)
        if local.recentFeedClipShownAt != nil || remote.recentFeedClipShownAt != nil {
            var mergedShown = local.recentFeedClipShownAt ?? [:]
            for (k, rDate) in (remote.recentFeedClipShownAt ?? [:]) {
                if let lDate = mergedShown[k] {
                    mergedShown[k] = max(lDate, rDate)
                } else {
                    mergedShown[k] = rDate
                }
            }
            let cutoff = syncTime.addingTimeInterval(-86400 * 30)
            let pruned = mergedShown
                .filter { $0.value >= cutoff }
                .sorted { $0.value > $1.value }
                .prefix(400)
            out.recentFeedClipShownAt = Dictionary(uniqueKeysWithValues: pruned.map { ($0.key, $0.value) })
        }
        if local.feedUpdatedAt != nil || remote.feedUpdatedAt != nil {
            out.feedUpdatedAt = max(localFeedTime, remoteFeedTime)
        }

        out.lastSyncedAt = syncTime
        let fmt = DateFormatter()
        fmt.calendar = Calendar(identifier: .gregorian)
        fmt.locale = Locale(identifier: "en_US_POSIX")
        fmt.dateFormat = "yyyy-MM-dd"
        out.lastSyncedDayKey = fmt.string(from: syncTime)
        return out
    }

    private static func mergeDay(_ a: DailyActivity, _ b: DailyActivity) -> DailyActivity {
        // Set union of listened & subtitle-viewed sentences
        let hasKeys = (a.listenedSentenceKeys != nil || b.listenedSentenceKeys != nil ||
                       a.subtitleViewedSentenceKeys != nil || b.subtitleViewedSentenceKeys != nil)
        let listenedSet = Set(a.listenedSentenceKeys ?? []).union(b.listenedSentenceKeys ?? [])
        let viewedSet = Set(a.subtitleViewedSentenceKeys ?? []).union(b.subtitleViewedSentenceKeys ?? [])

        let mergedTouched = hasKeys ? listenedSet.union(viewedSet).count : max(a.sentencesTouched, b.sentencesTouched)
        let mergedViewedCount = hasKeys ? viewedSet.count : max(a.subtitleViewedSentences ?? 0, b.subtitleViewedSentences ?? 0)

        // Per-device listening seconds: take max per device, then sum across devices (idempotent!)
        var byDev: [String: Double] = [:]
        if let aDev = a.listeningSecondsByDevice, !aDev.isEmpty {
            for (k, v) in aDev { byDev[k] = max(byDev[k] ?? 0, v) }
        } else if let aSec = a.listeningSeconds, aSec > 0 {
            byDev["legacy"] = max(byDev["legacy"] ?? 0, aSec)
        }
        if let bDev = b.listeningSecondsByDevice, !bDev.isEmpty {
            for (k, v) in bDev { byDev[k] = max(byDev[k] ?? 0, v) }
        } else if let bSec = b.listeningSeconds, bSec > 0 {
            byDev["legacy"] = max(byDev["legacy"] ?? 0, bSec)
        }
        let totalSec = byDev.values.reduce(0, +)

        return DailyActivity(
            dayKey: a.dayKey,
            sentencesTouched: mergedTouched,
            replays: max(a.replays, b.replays),
            marks: max(a.marks, b.marks),
            trainingCompleted: max(a.trainingCompleted, b.trainingCompleted),
            listeningSeconds: totalSec,
            listeningSecondsByDevice: byDev.isEmpty ? nil : byDev,
            subtitleViewedSentences: mergedViewedCount,
            listenedSentenceKeys: hasKeys ? Array(listenedSet).sorted() : nil,
            subtitleViewedSentenceKeys: hasKeys ? Array(viewedSet).sorted() : nil
        )
    }
}

// MARK: - Feed & Training Domain Models

struct FeedClip: Identifiable, Hashable {
    let id: String
    let poolId: String
    let episode: EpisodeManifest
    let focusSentenceIdx: Int
    let startSentenceIdx: Int
    let endSentenceIdx: Int
    let startSec: Double
    let endSec: Double
    let reasonLabel: String
    let urgencyScore: Double
    let isColdStart: Bool

    var duration: Double {
        max(1.0, endSec - startSec)
    }

    var focusSentence: SentenceSegment? {
        episode.sentences.first(where: { $0.idx == focusSentenceIdx })
    }
}

enum TrainingQuestionType: String, CaseIterable {
    case listen = "听辨"
    case cloze = "补全"
    case order = "排序"
}

struct TrainingItem: Identifiable, Hashable {
    let id: String
    let poolId: String
    let episode: EpisodeManifest
    let sentence: SentenceSegment
    let contextStartSec: Double
    let contextEndSec: Double
    let priorityRank: Int
    let sourceLabel: String
    let questionType: TrainingQuestionType
}

// MARK: - Daily Speaking (今日开口) Models

struct SpeakingVariation: Codable, Hashable, Identifiable {
    var id: String { "\(scene):\(textEn)" }
    let scene: String
    let textEn: String
    let highlight: String?
}

struct SpeakingCardNote: Codable, Hashable {
    let phrase: String
    let simpleEn: String
    let zh: String?
    let variations: [SpeakingVariation]
    let echoNotes: [String: SpeakingEchoNote]?
}

struct SpeakingEchoNote: Codable, Hashable {
    let simpleEn: String
    let zh: String?
}

struct SpeakingEchoItem: Identifiable, Hashable {
    let id: String // "\(episode.id)#\(sentence.idx)"
    let poolId: String
    let poolTitleZh: String
    let episode: EpisodeManifest
    let sentence: SentenceSegment
    let matchedPhrase: String
    let simpleEn: String?
    let zh: String
}

enum SpeakingCardSource: String, Hashable {
    case dueReview = "曲线复习"
    case marked = "已标记"
    case replayed = "高频重听"
    case watchedFill = "已看补足"
}

struct SpeakingCardItem: Identifiable, Hashable {
    let id: String // "\(episode.id)#\(sentence.idx)"
    let poolId: String
    let poolTitleZh: String
    let episode: EpisodeManifest
    let sentence: SentenceSegment
    let source: SpeakingCardSource
    let reasonBadge: String
    let targetPhrase: String
    let simpleEn: String?
    let zh: String
    let echoes: [SpeakingEchoItem]
    let variations: [SpeakingVariation]
    let speakingCount: Int
    let stabilityDays: Double
}

// MARK: - Active Player Launch Request

enum PlayerLaunchMode: Identifiable, Hashable {
    case episode(poolId: String, episode: EpisodeManifest, startAt: Double?)
    case feed(poolId: String, clips: [FeedClip], startIndex: Int)

    var id: String {
        switch self {
        case .episode(let poolId, let ep, let startAt):
            return "ep:\(poolId):\(ep.id):\(Int(startAt ?? -1))"
        case .feed(let poolId, let clips, let idx):
            return "feed:\(poolId):\(clips.count):\(idx)"
        }
    }
}
