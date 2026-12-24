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

    var id: Int { idx }

    var duration: Double {
        max(0.1, end - start)
    }

    enum CodingKeys: String, CodingKey {
        case idx, start, end
        case textEn = "text_en"
        case textZh = "text_zh"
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

    var progressRatio: Double {
        guard durationSec > 0 else { return 0 }
        return min(1.0, max(0.0, max(lastPositionSec, maxPositionSec) / durationSec))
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
}

struct DailyActivity: Codable, Hashable {
    var dayKey: String // yyyy-MM-dd
    var sentencesTouched: Int
    var replays: Int
    var marks: Int
    var trainingCompleted: Int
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
    var macServerURL: String = "http://192.168.1.3:8765"
    var episodeProgress: [String: EpisodeProgress] = [:]
    var sentenceMemory: [String: SentenceMemoryRecord] = [:]
    var dailyActivity: [String: DailyActivity] = [:]
    var trainingStats: TrainingStats = TrainingStats()
    var lastFeedClipIdByPool: [String: String]? = [:]
    var lastFeedPositionByPool: [String: Double]? = [:]
    var feedOrderByPool: [String: [String]]? = [:]
    var savedFeedClipsByPool: [String: [SavedFeedClipSpec]]? = [:]
    var lastPlayedEpisodeIdByPool: [String: String]? = [:]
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
