import Foundation
import AVFoundation
import UIKit
import Network
import BackgroundTasks

@MainActor
final class LibraryStore: ObservableObject {
    static let nightlySyncTaskId = "ai.areta.englishplayer.nightly-sync"
    static weak var sharedForBackgroundSync: LibraryStore? = nil
    private static var bgTaskRegistered = false

    @Published private(set) var pools: [PoolManifest] = []
    @Published var state: AppLearningState = AppLearningState()
    @Published private(set) var thumbnails: [String: UIImage] = [:]
    @Published private(set) var speakingNotes: [String: SpeakingCardNote] = [:]
    @Published var syncStatusMessage: String = ""
    @Published var isSyncing: Bool = false
    @Published var downloadProgress: Double = 0
    @Published var remotePools: [MobilePoolSummary] = []

    let documentsURL: URL
    let libraryRootURL: URL
    private let stateURL: URL
    private let thumbCacheURL: URL
    private var lastActivitySaveAt: TimeInterval = 0
    private var nightlyTimer: Timer? = nil

    init() {
        let fm = FileManager.default
        self.documentsURL = fm.urls(for: .documentDirectory, in: .userDomainMask).first!
        self.libraryRootURL = documentsURL.appendingPathComponent("Library", isDirectory: true)
        self.stateURL = documentsURL.appendingPathComponent("state.json")
        self.thumbCacheURL = documentsURL.appendingPathComponent("Thumbnails", isDirectory: true)

        try? fm.createDirectory(at: libraryRootURL, withIntermediateDirectories: true)
        try? fm.createDirectory(at: thumbCacheURL, withIntermediateDirectories: true)

        loadState()
        loadSpeakingNotes()
        scanLocalLibrary()
    }

    var currentPool: PoolManifest? {
        if let match = pools.first(where: { $0.id == state.selectedPoolId }) {
            return match
        }
        return pools.first
    }

    func selectPool(_ poolId: String) {
        state.selectedPoolId = poolId
        saveState()
        if let pool = currentPool {
            prefetchThumbnails(for: pool)
        }
    }

    // MARK: - Local Library Discovery (Offline-first)

    func scanLocalLibrary() {
        let fm = FileManager.default
        guard let entries = try? fm.contentsOfDirectory(
            at: libraryRootURL,
            includingPropertiesForKeys: [.isDirectoryKey],
            options: [.skipsHiddenFiles]
        ) else { return }

        var loaded: [PoolManifest] = []
        let decoder = JSONDecoder()

        for dir in entries {
            let manifestURL = dir.appendingPathComponent("manifest.json")
            guard fm.fileExists(atPath: manifestURL.path),
                  let data = try? Data(contentsOf: manifestURL),
                  let manifest = try? decoder.decode(PoolManifest.self, from: data)
            else { continue }
            loaded.append(manifest)
        }

        loaded.sort { $0.id < $1.id }
        self.pools = loaded
        loadSpeakingNotes()

        if !loaded.isEmpty && !loaded.contains(where: { $0.id == state.selectedPoolId }) {
            state.selectedPoolId = loaded.first!.id
            saveState()
        }

        if let pool = currentPool {
            prefetchThumbnails(for: pool)
        }
    }

    func videoURL(for episode: EpisodeManifest, in poolId: String) -> URL {
        libraryRootURL
            .appendingPathComponent(poolId, isDirectory: true)
            .appendingPathComponent(episode.video)
    }

    func hasLocalVideo(for episode: EpisodeManifest, in poolId: String) -> Bool {
        FileManager.default.fileExists(atPath: videoURL(for: episode, in: poolId).path)
    }

    func prepGuideURL(for episode: EpisodeManifest, in poolId: String) -> URL? {
        let rel = episode.prepFile ?? String(format: "prep/e%02d.html", episode.num)
        let candidate = libraryRootURL
            .appendingPathComponent(poolId, isDirectory: true)
            .appendingPathComponent(rel)
        return FileManager.default.fileExists(atPath: candidate.path) ? candidate : nil
    }

    func localStorageBytes(for poolId: String) -> Int64 {
        let dir = libraryRootURL.appendingPathComponent(poolId, isDirectory: true)
        guard let files = try? FileManager.default.contentsOfDirectory(at: dir, includingPropertiesForKeys: [.fileSizeKey]) else {
            return 0
        }
        return files.reduce(Int64(0)) { acc, url in
            let resolved = url.resolvingSymlinksInPath()
            let size = (try? resolved.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0
            return acc + Int64(size)
        }
    }

    // MARK: - Thumbnails

    func prefetchThumbnails(for pool: PoolManifest) {
        for ep in pool.episodes {
            if thumbnails[ep.id] != nil { continue }
            let cacheFile = thumbCacheURL.appendingPathComponent("\(ep.id).jpg")
            if let data = try? Data(contentsOf: cacheFile), let img = UIImage(data: data) {
                thumbnails[ep.id] = img
                continue
            }
            let url = videoURL(for: ep, in: pool.id)
            guard FileManager.default.fileExists(atPath: url.path) else { continue }
            let targetSec = min(max(3.0, ep.durationSec * 0.18), 35.0)
            let epId = ep.id
            Task.detached(priority: .utility) { [weak self] in
                let asset = AVURLAsset(url: url)
                let gen = AVAssetImageGenerator(asset: asset)
                gen.appliesPreferredTrackTransform = true
                gen.maximumSize = CGSize(width: 640, height: 360)
                let cmTime = CMTime(seconds: targetSec, preferredTimescale: 600)
                if let cgImage = try? gen.copyCGImage(at: cmTime, actualTime: nil) {
                    let image = UIImage(cgImage: cgImage)
                    if let jpeg = image.jpegData(compressionQuality: 0.78) {
                        try? jpeg.write(to: cacheFile, options: .atomic)
                    }
                    await self?.setThumbnail(image, for: epId)
                }
            }
        }
    }

    private func setThumbnail(_ image: UIImage, for episodeId: String) {
        thumbnails[episodeId] = image
    }

    /// Natural aspect ratio (width / height) of an episode derived from its thumbnail, defaulting to 16:9.
    func aspectRatio(for episode: EpisodeManifest) -> CGFloat {
        if let thumb = thumbnails[episode.id], thumb.size.height > 1 {
            let ratio = thumb.size.width / thumb.size.height
            if ratio.isFinite && ratio > 0.3 && ratio < 4.0 {
                return ratio
            }
        }
        return 16.0 / 9.0
    }

    // MARK: - State Persistence & Event Recording

    private func loadState() {
        guard let data = try? Data(contentsOf: stateURL) else { return }
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        if let decoded = try? decoder.decode(AppLearningState.self, from: data) {
            self.state = decoded
        }
    }

    func saveState() {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        encoder.dateEncodingStrategy = .iso8601
        if let data = try? encoder.encode(state) {
            try? data.write(to: stateURL, options: .atomic)
        }
    }

    static func dayKey(for date: Date = Date()) -> String {
        let fmt = DateFormatter()
        fmt.calendar = Calendar.current
        fmt.locale = Locale(identifier: "en_US_POSIX")
        fmt.dateFormat = "yyyy-MM-dd"
        return fmt.string(from: date)
    }

    func progress(for episode: EpisodeManifest, poolId: String) -> EpisodeProgress {
        if let existing = state.episodeProgress[episode.id] {
            return existing
        }
        return EpisodeProgress(
            episodeId: episode.id,
            poolId: poolId,
            lastPositionSec: episode.lastPositionSec ?? 0,
            maxPositionSec: episode.lastPositionSec ?? 0,
            durationSec: episode.durationSec,
            replayCount: 0,
            markCount: 0,
            lastWatchedAt: .distantPast
        )
    }

    func markEpisodeVisited(poolId: String, episode: EpisodeManifest) {
        var map = state.lastPlayedEpisodeIdByPool ?? [:]
        map[poolId] = episode.id
        state.lastPlayedEpisodeIdByPool = map
        var prog = progress(for: episode, poolId: poolId)
        prog.lastWatchedAt = Date()
        state.episodeProgress[episode.id] = prog
        saveState()
    }

    func lastPlayedEpisode(in pool: PoolManifest) -> (episode: EpisodeManifest, progress: EpisodeProgress, hasHistory: Bool)? {
        if let savedId = state.lastPlayedEpisodeIdByPool?[pool.id],
           let ep = pool.episodes.first(where: { $0.id == savedId }),
           hasLocalVideo(for: ep, in: pool.id) {
            return (ep, progress(for: ep, poolId: pool.id), true)
        }
        let watched = pool.episodes
            .filter { hasLocalVideo(for: $0, in: pool.id) }
            .map { ($0, progress(for: $0, poolId: pool.id)) }
            .filter { $0.1.lastWatchedAt > .distantPast || $0.1.lastPositionSec > 1.0 }
            .sorted { $0.1.lastWatchedAt > $1.1.lastWatchedAt }
        if let best = watched.first {
            return (best.0, best.1, true)
        }
        if let first = pool.episodes.first(where: { hasLocalVideo(for: $0, in: pool.id) }) {
            return (first, progress(for: first, poolId: pool.id), false)
        }
        return nil
    }

    func updatePlaybackPosition(poolId: String, episode: EpisodeManifest, positionSec: Double) {
        var prog = progress(for: episode, poolId: poolId)
        prog.lastPositionSec = positionSec
        prog.maxPositionSec = max(prog.maxPositionSec, positionSec)
        if prog.durationSec <= 0 { prog.durationSec = episode.durationSec }
        prog.lastWatchedAt = Date()
        state.episodeProgress[episode.id] = prog
        var map = state.lastPlayedEpisodeIdByPool ?? [:]
        map[poolId] = episode.id
        state.lastPlayedEpisodeIdByPool = map
        saveState()
    }

    // MARK: - Douyin Feed Resume Memory

    func savedFeedClipId(for poolId: String) -> String? {
        state.lastFeedClipIdByPool?[poolId]
    }

    func savedFeedPosition(for poolId: String) -> Double? {
        state.lastFeedPositionByPool?[poolId]
    }

    func savedFeedOrder(for poolId: String) -> [String]? {
        state.feedOrderByPool?[poolId]
    }

    static let globalFeedKey = "__global__"

    func poolTitle(for poolId: String) -> String {
        pools.first(where: { $0.id == poolId })?.titleZh ?? poolId
    }

    func findEpisode(poolId: String, episodeId: String) -> EpisodeManifest? {
        if let p = pools.first(where: { $0.id == poolId }),
           let ep = p.episodes.first(where: { $0.id == episodeId }) {
            return ep
        }
        for p in pools {
            if let ep = p.episodes.first(where: { $0.id == episodeId }) {
                return ep
            }
        }
        return nil
    }

    func isGlobalFeedFreshForToday() -> Bool {
        state.feedDayKeyByPool?[Self.globalFeedKey] == Self.dayKey()
    }

    func savedGlobalFeedClips() -> [FeedClip]? {
        guard isGlobalFeedFreshForToday(),
              let specs = state.savedFeedClipsByPool?[Self.globalFeedKey],
              !specs.isEmpty
        else { return nil }
        var epLookup: [String: (String, EpisodeManifest)] = [:]
        for p in pools {
            for ep in p.episodes { epLookup[ep.id] = (p.id, ep) }
        }
        let hydrated: [FeedClip] = specs.compactMap { s in
            guard let (pid, ep) = epLookup[s.episodeId], hasLocalVideo(for: ep, in: pid) else { return nil }
            return FeedClip(
                id: s.id,
                poolId: pid,
                episode: ep,
                focusSentenceIdx: s.focusSentenceIdx,
                startSentenceIdx: s.startSentenceIdx,
                endSentenceIdx: s.endSentenceIdx,
                startSec: s.startSec,
                endSec: s.endSec,
                reasonLabel: s.reasonLabel,
                urgencyScore: 1.0,
                isColdStart: s.isColdStart
            )
        }
        return hydrated.isEmpty ? nil : hydrated
    }

    func saveGlobalFeedClips(_ clips: [FeedClip]) {
        saveFeedClips(clips, for: Self.globalFeedKey)
    }

    func savedFeedClips(for pool: PoolManifest) -> [FeedClip]? {
        guard let specs = state.savedFeedClipsByPool?[pool.id], !specs.isEmpty else { return nil }
        let epById = Dictionary(uniqueKeysWithValues: pool.episodes.map { ($0.id, $0) })
        let hydrated: [FeedClip] = specs.compactMap { s in
            guard let ep = epById[s.episodeId] else { return nil }
            return FeedClip(
                id: s.id,
                poolId: pool.id,
                episode: ep,
                focusSentenceIdx: s.focusSentenceIdx,
                startSentenceIdx: s.startSentenceIdx,
                endSentenceIdx: s.endSentenceIdx,
                startSec: s.startSec,
                endSec: s.endSec,
                reasonLabel: s.reasonLabel,
                urgencyScore: 1.0,
                isColdStart: s.isColdStart
            )
        }
        return hydrated.isEmpty ? nil : hydrated
    }

    func saveFeedClips(_ clips: [FeedClip], for poolId: String) {
        let specs = clips.map { c in
            SavedFeedClipSpec(
                id: c.id,
                episodeId: c.episode.id,
                focusSentenceIdx: c.focusSentenceIdx,
                startSentenceIdx: c.startSentenceIdx,
                endSentenceIdx: c.endSentenceIdx,
                startSec: c.startSec,
                endSec: c.endSec,
                reasonLabel: c.reasonLabel,
                isColdStart: c.isColdStart
            )
        }
        var map = state.savedFeedClipsByPool ?? [:]
        map[poolId] = specs
        state.savedFeedClipsByPool = map
        var dayMap = state.feedDayKeyByPool ?? [:]
        dayMap[poolId] = Self.dayKey()
        state.feedDayKeyByPool = dayMap
        state.feedUpdatedAt = Date()
        saveState()
    }

    /// Record Today Feed exposure (and optional clean pass) so watched clips cool down and rotate naturally.
    func recordFeedClipExposure(clip: FeedClip, completedCleanly: Bool, now: Date = Date()) {
        let key = "\(clip.episode.id)#\(clip.focusSentenceIdx)"
        var shownMap = state.recentFeedClipShownAt ?? [:]
        shownMap[key] = now
        let cutoff = now.addingTimeInterval(-86400 * 30)
        if shownMap.count > 420 {
            let pruned = shownMap
                .filter { $0.value >= cutoff }
                .sorted { $0.value > $1.value }
                .prefix(400)
            shownMap = Dictionary(uniqueKeysWithValues: pruned.map { ($0.key, $0.value) })
        }
        state.recentFeedClipShownAt = shownMap

        if var rec = state.sentenceMemory[key] {
            rec.lastFeedShownAt = now
            rec.feedShownCount = (rec.feedShownCount ?? 0) + 1
            if completedCleanly {
                let passes = (rec.feedCleanPasses ?? 0) + 1
                rec.feedCleanPasses = passes
                var nextStability = min(30.0, max(rec.stabilityDays, 0.7) * 1.65)
                if passes >= 2 {
                    nextStability = max(nextStability, 7.0)
                }
                rec.stabilityDays = nextStability
            }
            state.sentenceMemory[key] = rec
        }
        saveState()
    }

    func saveFeedOrder(_ clipIds: [String], for poolId: String) {
        var orders = state.feedOrderByPool ?? [:]
        orders[poolId] = clipIds
        state.feedOrderByPool = orders
        saveState()
    }

    func saveFeedCheckpoint(poolId: String, clipId: String, positionSec: Double) {
        var clipMap = state.lastFeedClipIdByPool ?? [:]
        clipMap[poolId] = clipId
        state.lastFeedClipIdByPool = clipMap

        var posMap = state.lastFeedPositionByPool ?? [:]
        posMap[poolId] = positionSec
        state.lastFeedPositionByPool = posMap
        state.feedUpdatedAt = Date()
        saveState()
    }

    func recordReplay(poolId: String, episode: EpisodeManifest, sentence: SentenceSegment) {
        var prog = progress(for: episode, poolId: poolId)
        prog.replayCount += 1
        prog.lastWatchedAt = Date()
        state.episodeProgress[episode.id] = prog

        let key = "\(episode.id)#\(sentence.idx)"
        var rec = state.sentenceMemory[key] ?? SentenceMemoryRecord(
            poolId: poolId,
            episodeId: episode.id,
            episodeNum: episode.num,
            episodeTitle: episode.title,
            sentenceIdx: sentence.idx,
            startSec: sentence.start,
            endSec: sentence.end,
            textEn: sentence.textEn,
            textZh: sentence.textZh,
            replayCount: 0,
            isMarked: false,
            lastReviewedAt: Date(),
            stabilityDays: 1.0,
            trainingAttempts: 0,
            trainingCorrect: 0
        )
        rec.replayCount += 1
        rec.lastReviewedAt = Date()
        rec.stabilityDays = max(0.5, rec.stabilityDays * 0.85)
        rec.feedCleanPasses = 0
        state.sentenceMemory[key] = rec

        if !sentence.autoShow {
            bumpDailyActivity(replays: 1, marks: 0, training: 0, sentenceKey: key)
        }
        saveState()
    }

    /// Accumulate real active audio playback duration on iOS (counts whenever playing, never when paused).
    func recordLiveAudioTick(dt: Double) {
        guard dt > 0 && dt <= 1.5 else { return }
        let key = Self.dayKey()
        var day = state.dailyActivity[key] ?? DailyActivity(
            dayKey: key,
            sentencesTouched: 0,
            replays: 0,
            marks: 0,
            trainingCompleted: 0,
            listeningSeconds: 0,
            listeningSecondsByDevice: [:],
            subtitleViewedSentences: 0,
            listenedSentenceKeys: [],
            subtitleViewedSentenceKeys: []
        )
        var byDev = day.listeningSecondsByDevice ?? [:]
        if byDev["ios"] == nil && byDev.isEmpty, let legacy = day.listeningSeconds, legacy > 0 {
            byDev["ios"] = legacy
        }
        byDev["ios"] = (byDev["ios"] ?? 0) + dt
        day.listeningSecondsByDevice = byDev
        day.listeningSeconds = byDev.values.reduce(0, +)
        state.dailyActivity[key] = day

        let now = ProcessInfo.processInfo.systemUptime
        if (now - lastActivitySaveAt) >= 5.0 {
            lastActivitySaveAt = now
            saveState()
        }
    }

    /// Record unique regular (non-autoShow) sentence listened to today on iOS.
    func recordLiveSentenceListened(episodeId: String, sentenceIdx: Int, autoShow: Bool) {
        guard !autoShow, sentenceIdx >= 0 else { return }
        let key = "\(episodeId)#\(sentenceIdx)"
        let today = Self.dayKey()
        var day = state.dailyActivity[today] ?? DailyActivity(
            dayKey: today,
            sentencesTouched: 0,
            replays: 0,
            marks: 0,
            trainingCompleted: 0,
            listeningSeconds: 0,
            listeningSecondsByDevice: [:],
            subtitleViewedSentences: 0,
            listenedSentenceKeys: [],
            subtitleViewedSentenceKeys: []
        )
        var listenedSet = Set(day.listenedSentenceKeys ?? [])
        if listenedSet.insert(key).inserted {
            day.listenedSentenceKeys = Array(listenedSet)
            let viewedSet = Set(day.subtitleViewedSentenceKeys ?? [])
            day.sentencesTouched = listenedSet.union(viewedSet).count
            state.dailyActivity[today] = day
            let now = ProcessInfo.processInfo.systemUptime
            if (now - lastActivitySaveAt) >= 5.0 {
                lastActivitySaveAt = now
                saveState()
            }
        }
    }

    /// Record unique subtitle view for a regular (non-autoShow) sentence on iOS (per-episode % + daily blind/total).
    func recordSubtitleViewed(poolId: String, episode: EpisodeManifest, sentenceIdx: Int) {
        guard sentenceIdx >= 0 else { return }
        if episode.sentences.indices.contains(sentenceIdx), episode.sentences[sentenceIdx].autoShow {
            return
        }
        var dirty = false
        var prog = progress(for: episode, poolId: poolId)
        var epSet = Set(prog.subtitleViewedIndices ?? [])
        if epSet.insert(sentenceIdx).inserted {
            prog.subtitleViewedIndices = epSet.sorted()
            prog.lastWatchedAt = Date()
            state.episodeProgress[episode.id] = prog
            dirty = true
        }

        let today = Self.dayKey()
        let sentKey = "\(episode.id)#\(sentenceIdx)"
        var day = state.dailyActivity[today] ?? DailyActivity(
            dayKey: today,
            sentencesTouched: 0,
            replays: 0,
            marks: 0,
            trainingCompleted: 0,
            listeningSeconds: 0,
            listeningSecondsByDevice: [:],
            subtitleViewedSentences: 0,
            listenedSentenceKeys: [],
            subtitleViewedSentenceKeys: []
        )
        var listenedSet = Set(day.listenedSentenceKeys ?? [])
        var viewedSet = Set(day.subtitleViewedSentenceKeys ?? [])
        let insL = listenedSet.insert(sentKey).inserted
        let insV = viewedSet.insert(sentKey).inserted
        if insL || insV {
            day.listenedSentenceKeys = Array(listenedSet)
            day.subtitleViewedSentenceKeys = Array(viewedSet)
            day.sentencesTouched = listenedSet.union(viewedSet).count
            day.subtitleViewedSentences = viewedSet.count
            state.dailyActivity[today] = day
            dirty = true
        }
        if dirty {
            saveState()
        }
    }

    @discardableResult
    func toggleMark(poolId: String, episode: EpisodeManifest, sentence: SentenceSegment) -> Bool {
        let key = "\(episode.id)#\(sentence.idx)"
        var rec = state.sentenceMemory[key] ?? SentenceMemoryRecord(
            poolId: poolId,
            episodeId: episode.id,
            episodeNum: episode.num,
            episodeTitle: episode.title,
            sentenceIdx: sentence.idx,
            startSec: sentence.start,
            endSec: sentence.end,
            textEn: sentence.textEn,
            textZh: sentence.textZh,
            replayCount: 0,
            isMarked: false,
            lastReviewedAt: Date(),
            stabilityDays: 0.7,
            trainingAttempts: 0,
            trainingCorrect: 0
        )
        rec.isMarked.toggle()
        rec.lastReviewedAt = Date()
        if rec.isMarked {
            rec.feedCleanPasses = 0
            rec.stabilityDays = min(rec.stabilityDays, 1.0)
        }
        state.sentenceMemory[key] = rec

        var prog = progress(for: episode, poolId: poolId)
        prog.markCount = state.sentenceMemory.values.filter { $0.episodeId == episode.id && $0.isMarked }.count
        state.episodeProgress[episode.id] = prog

        if rec.isMarked {
            bumpDailyActivity(replays: 0, marks: 1, training: 0, sentenceKey: sentence.autoShow ? nil : key)
        }
        saveState()
        return rec.isMarked
    }

    func isSentenceMarked(episodeId: String, sentenceIdx: Int) -> Bool {
        state.sentenceMemory["\(episodeId)#\(sentenceIdx)"]?.isMarked ?? false
    }

    func recordTrainingGrade(item: TrainingItem, isCorrect: Bool) {
        let key = "\(item.episode.id)#\(item.sentence.idx)"
        var rec = state.sentenceMemory[key] ?? SentenceMemoryRecord(
            poolId: item.poolId,
            episodeId: item.episode.id,
            episodeNum: item.episode.num,
            episodeTitle: item.episode.title,
            sentenceIdx: item.sentence.idx,
            startSec: item.sentence.start,
            endSec: item.sentence.end,
            textEn: item.sentence.textEn,
            textZh: item.sentence.textZh,
            replayCount: 0,
            isMarked: false,
            lastReviewedAt: Date(),
            stabilityDays: 1.0,
            trainingAttempts: 0,
            trainingCorrect: 0
        )
        rec.trainingAttempts += 1
        if isCorrect {
            rec.trainingCorrect += 1
            rec.stabilityDays = min(30.0, rec.stabilityDays * 1.6)
        } else {
            rec.stabilityDays = max(0.5, rec.stabilityDays * 0.65)
        }
        rec.lastReviewedAt = Date()
        state.sentenceMemory[key] = rec

        if isCorrect {
            state.trainingStats.xp += 10
        }
        if !item.sentence.autoShow {
            bumpDailyActivity(replays: 0, marks: 0, training: 1, sentenceKey: key)
        }
        saveState()
    }

    func recordTrainingSessionComplete() {
        let today = Self.dayKey()
        let yesterday = Self.dayKey(for: Calendar.current.date(byAdding: .day, value: -1, to: Date()) ?? Date())
        if state.trainingStats.lastDayKey != today {
            if state.trainingStats.lastDayKey == yesterday {
                state.trainingStats.streak += 1
            } else {
                state.trainingStats.streak = 1
            }
            state.trainingStats.lastDayKey = today
        }
        state.trainingStats.totalSessions += 1
        saveState()
    }

    func loadSpeakingNotes() {
        let notesURL = documentsURL.appendingPathComponent("speaking-notes.json")
        guard let data = try? Data(contentsOf: notesURL),
              let decoded = try? JSONDecoder().decode([String: SpeakingCardNote].self, from: data)
        else { return }
        speakingNotes = decoded
    }

    func todaySpeakingCount() -> Int {
        state.dailyActivity[Self.dayKey()]?.trainingCompleted ?? 0
    }

    /// Record completion of a Daily Speaking card (每日说) and advance its forgetting-curve stability.
    func recordSpeakingComplete(
        poolId: String,
        episode: EpisodeManifest,
        sentence: SentenceSegment,
        usedSlow: Bool,
        replayCount: Int
    ) {
        let now = Date()
        let today = Self.dayKey(for: now)
        let key = "\(episode.id)#\(sentence.idx)"
        var rec = state.sentenceMemory[key] ?? SentenceMemoryRecord(
            poolId: poolId,
            episodeId: episode.id,
            episodeNum: episode.num,
            episodeTitle: episode.title,
            sentenceIdx: sentence.idx,
            startSec: sentence.start,
            endSec: sentence.end,
            textEn: sentence.textEn,
            textZh: sentence.textZh,
            replayCount: 0,
            isMarked: false,
            lastReviewedAt: now,
            stabilityDays: 1.0,
            trainingAttempts: 0,
            trainingCorrect: 0
        )

        let prevCount = rec.speakingCount ?? 0
        let prevStability = max(0.8, rec.speakingStabilityDays ?? 1.0)
        let struggled = usedSlow || replayCount >= 3
        let nextStability: Double
        if prevCount == 0 {
            nextStability = struggled ? 1.2 : 2.0
        } else {
            nextStability = min(45.0, prevStability * (struggled ? 1.4 : 2.4))
        }

        rec.speakingCount = prevCount + 1
        rec.lastSpokenAt = now
        rec.speakingStabilityDays = nextStability
        rec.trainingAttempts += 1
        rec.trainingCorrect += 1
        rec.stabilityDays = min(60.0, max(rec.stabilityDays, nextStability))
        rec.lastReviewedAt = now
        state.sentenceMemory[key] = rec

        state.trainingStats.xp += 15
        if state.trainingStats.lastDayKey != today {
            let yesterday = Self.dayKey(for: Calendar.current.date(byAdding: .day, value: -1, to: now) ?? now)
            state.trainingStats.streak = (state.trainingStats.lastDayKey == yesterday) ? (state.trainingStats.streak + 1) : 1
            state.trainingStats.lastDayKey = today
        }
        var act = state.dailyActivity[today] ?? DailyActivity(dayKey: today, sentencesTouched: 0, replays: 0, marks: 0, trainingCompleted: 0)
        act.trainingCompleted += 1
        state.dailyActivity[today] = act
        saveState()
    }

    func todaySentencesCount() -> Int {
        state.dailyActivity[Self.dayKey()]?.totalUniqueSentences ?? 0
    }

    func todayBlindSentencesCount() -> Int {
        state.dailyActivity[Self.dayKey()]?.blindSentencesCount ?? 0
    }

    func todayListeningSeconds() -> Double {
        state.dailyActivity[Self.dayKey()]?.totalListeningSeconds ?? 0
    }

    func recent7DaysActivity() -> [DailyActivity] {
        let cal = Calendar.current
        return (0..<7).reversed().map { offset in
            let d = cal.date(byAdding: .day, value: -offset, to: Date()) ?? Date()
            let key = Self.dayKey(for: d)
            return state.dailyActivity[key] ?? DailyActivity(dayKey: key, sentencesTouched: 0, replays: 0, marks: 0, trainingCompleted: 0)
        }
    }

    private func bumpDailyActivity(replays: Int, marks: Int, training: Int, sentenceKey: String? = nil) {
        let key = Self.dayKey()
        var day = state.dailyActivity[key] ?? DailyActivity(
            dayKey: key,
            sentencesTouched: 0,
            replays: 0,
            marks: 0,
            trainingCompleted: 0,
            listeningSeconds: 0,
            listeningSecondsByDevice: [:],
            subtitleViewedSentences: 0,
            listenedSentenceKeys: [],
            subtitleViewedSentenceKeys: []
        )
        day.replays += replays
        day.marks += marks
        day.trainingCompleted += training
        if let sKey = sentenceKey {
            var listenedSet = Set(day.listenedSentenceKeys ?? [])
            if listenedSet.insert(sKey).inserted {
                day.listenedSentenceKeys = Array(listenedSet)
            }
            let viewedSet = Set(day.subtitleViewedSentenceKeys ?? [])
            day.sentencesTouched = listenedSet.union(viewedSet).count
        }
        state.dailyActivity[key] = day
    }

    // MARK: - 23:30 Nightly & Auto LAN Bidirectional Sync (Bonjour + Direct Fallback)

    static func registerNightlyBackgroundSync() {
        guard !bgTaskRegistered else { return }
        bgTaskRegistered = true
        BGTaskScheduler.shared.register(forTaskWithIdentifier: nightlySyncTaskId, using: nil) { task in
            guard let refreshTask = task as? BGAppRefreshTask else {
                task.setTaskCompleted(success: false)
                return
            }
            Task { @MainActor in
                let store = sharedForBackgroundSync ?? LibraryStore()
                store.scheduleNextNightlySync()
                let workTask = Task { @MainActor in
                    let ok = await store.syncBidirectionalWithMac(silent: true)
                    refreshTask.setTaskCompleted(success: ok)
                }
                refreshTask.expirationHandler = {
                    workTask.cancel()
                }
            }
        }
    }

    /// Next 23:30 local wall-clock time for automatic home Wi-Fi sync.
    static func nextNightlySyncDate(from now: Date = Date()) -> Date {
        let cal = Calendar.current
        var comps = cal.dateComponents([.year, .month, .day], from: now)
        comps.hour = 23
        comps.minute = 30
        comps.second = 0
        if let tonight = cal.date(from: comps), tonight > now.addingTimeInterval(60) {
            return tonight
        }
        let tomorrow = cal.date(byAdding: .day, value: 1, to: now) ?? now.addingTimeInterval(86400)
        var tComps = cal.dateComponents([.year, .month, .day], from: tomorrow)
        tComps.hour = 23
        tComps.minute = 30
        tComps.second = 0
        return cal.date(from: tComps) ?? now.addingTimeInterval(86400)
    }

    func scheduleNextNightlySync() {
        let req = BGAppRefreshTaskRequest(identifier: Self.nightlySyncTaskId)
        req.earliestBeginDate = Self.nextNightlySyncDate()
        try? BGTaskScheduler.shared.submit(req)
    }

    func startNightlyInAppTimer() {
        nightlyTimer?.invalidate()
        // Lightweight 60s check while app is active or playing background audio to fire right at 23:30
        nightlyTimer = Timer.scheduledTimer(withTimeInterval: 60, repeats: true) { [weak self] _ in
            Task { @MainActor [weak self] in
                guard let self else { return }
                let now = Date()
                let cal = Calendar.current
                let hour = cal.component(.hour, from: now)
                let minute = cal.component(.minute, from: now)
                let todayKey = Self.dayKey(for: now)
                if hour == 23 && minute >= 30 && self.state.lastSyncedDayKey != todayKey {
                    _ = await self.syncBidirectionalWithMac(silent: true)
                }
            }
        }
    }

    func syncIfNeededOnForeground() async {
        let now = Date()
        let cal = Calendar.current
        let hour = cal.component(.hour, from: now)
        let todayKey = Self.dayKey(for: now)
        let lastSyncAge = state.lastSyncedAt.map { now.timeIntervalSince($0) } ?? .infinity
        let needsNightly = (hour >= 23 && state.lastSyncedDayKey != todayKey)
        let needsCatchUp = (state.lastSyncedDayKey != todayKey && lastSyncAge > 3600) || lastSyncAge > 1800
        if needsNightly || needsCatchUp {
            _ = await syncBidirectionalWithMac(silent: true)
        }
    }

    /// Resolve Mac's native Swift LAN Sync endpoint (prefers Bonjour `_englishplayer._tcp` auto-discovery, falls back to saved IP:18765).
    private func discoverMacSyncEndpoint(timeoutSec: Double = 2.0) async -> NWEndpoint? {
        await withCheckedContinuation { cont in
            let queue = DispatchQueue(label: "ai.areta.englishplayer.bonjour")
            let params = NWParameters.tcp
            let browser = NWBrowser(for: .bonjour(type: "_englishplayer._tcp", domain: nil), using: params)
            var finished = false
            let finish: (NWEndpoint?) -> Void = { ep in
                guard !finished else { return }
                finished = true
                browser.cancel()
                cont.resume(returning: ep)
            }
            browser.browseResultsChangedHandler = { results, _ in
                if let first = results.first {
                    finish(first.endpoint)
                }
            }
            browser.stateUpdateHandler = { state in
                if case .failed = state {
                    finish(nil)
                }
            }
            browser.start(queue: queue)
            queue.asyncAfter(deadline: .now() + timeoutSec) {
                finish(nil)
            }
        }
    }

    private func sendHTTPPostViaNWEndpoint(_ endpoint: NWEndpoint, path: String, body: Data) async throws -> Data {
        try await withCheckedThrowingContinuation { cont in
            let queue = DispatchQueue(label: "ai.areta.englishplayer.nw-sync")
            let conn = NWConnection(to: endpoint, using: .tcp)
            var finished = false
            let finish: (Result<Data, Error>) -> Void = { result in
                guard !finished else { return }
                finished = true
                conn.cancel()
                cont.resume(with: result)
            }

            let reqHeader =
                "POST \(path) HTTP/1.1\r\n" +
                "Host: englishplayer.local\r\n" +
                "Content-Type: application/json\r\n" +
                "Content-Length: \(body.count)\r\n" +
                "Connection: close\r\n\r\n"
            var reqBytes = Data(reqHeader.utf8)
            reqBytes.append(body)

            var responseBuffer = Data()
            func readLoop() {
                conn.receive(minimumIncompleteLength: 1, maximumLength: 262_144) { data, _, isComplete, err in
                    if let data, !data.isEmpty {
                        responseBuffer.append(data)
                    }
                    if isComplete {
                        let sep = Data("\r\n\r\n".utf8)
                        if let range = responseBuffer.range(of: sep) {
                            let bodyData = responseBuffer.subdata(in: range.upperBound..<responseBuffer.count)
                            finish(.success(bodyData))
                        } else {
                            finish(.failure(URLError(.badServerResponse)))
                        }
                        return
                    }
                    if let err {
                        finish(.failure(err))
                        return
                    }
                    readLoop()
                }
            }

            conn.stateUpdateHandler = { state in
                switch state {
                case .ready:
                    conn.send(content: reqBytes, completion: .contentProcessed { err in
                        if let err {
                            finish(.failure(err))
                        } else {
                            readLoop()
                        }
                    })
                case .failed(let err):
                    finish(.failure(err))
                default:
                    break
                }
            }
            conn.start(queue: queue)
            queue.asyncAfter(deadline: .now() + 8.0) {
                finish(.failure(URLError(.timedOut)))
            }
        }
    }

    private func fallbackSyncURL() -> URL? {
        var raw = state.macServerURL.trimmingCharacters(in: .whitespacesAndNewlines)
        if raw.isEmpty { raw = "http://192.168.1.3:18765" }
        if !raw.contains("://") { raw = "http://\(raw)" }
        guard var comps = URLComponents(string: raw) else { return nil }
        // Native Mac sync server listens on 18765 (upgrade legacy 8765 automatically for state sync)
        if comps.port == nil || comps.port == 8765 {
            comps.port = 18765
        }
        comps.path = "/api/sync/state"
        return comps.url
    }

    /// Two-way CRDT sync with Mac over home LAN (auto-discovers via Bonjour, falls back to IP:18765).
    @discardableResult
    func syncBidirectionalWithMac(silent: Bool = false) async -> Bool {
        if isSyncing { return false }
        isSyncing = true
        if !silent { syncStatusMessage = "正在局域网寻找 Mac 并双向同步…" }
        defer { isSyncing = false }

        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601

        guard let payload = try? encoder.encode(state) else { return false }

        var mergedBytes: Data? = nil

        // 1. Prefer Bonjour auto-discovery (works even when Mac IP changes on Wi-Fi)
        if let endpoint = await discoverMacSyncEndpoint(timeoutSec: 2.0) {
            mergedBytes = try? await sendHTTPPostViaNWEndpoint(endpoint, path: "/api/sync/state", body: payload)
        }

        // 2. Fallback to configured Mac IP on port 18765
        if mergedBytes == nil, let url = fallbackSyncURL() {
            var req = URLRequest(url: url)
            req.httpMethod = "POST"
            req.timeoutInterval = 5
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = payload
            if let (data, resp) = try? await URLSession.shared.data(for: req),
               let http = resp as? HTTPURLResponse, http.statusCode == 200 {
                mergedBytes = data
            }
        }

        guard let respData = mergedBytes,
              let remoteMerged = try? decoder.decode(AppLearningState.self, from: respData)
        else {
            if !silent {
                syncStatusMessage = "未连接到 Mac（请确认与 Mac 在同一 Wi-Fi 且 Mac 端已打开）"
            }
            return false
        }

        self.state = StateSyncMerger.merge(local: self.state, remote: remoteMerged)
        self.saveState()
        self.scheduleNextNightlySync()

        let fmt = DateFormatter()
        fmt.dateFormat = "HH:mm"
        syncStatusMessage = "双向同步成功（\(fmt.string(from: Date()))）· 已与 Mac 完全一致"
        return true
    }

    // MARK: - Mac Wi-Fi Sync

    func fetchRemotePools() async {
        let base = state.macServerURL.trimmingCharacters(in: .whitespacesAndNewlines).trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        guard let url = URL(string: "\(base)/api/mobile/pools") else {
            syncStatusMessage = "服务器地址格式无效"
            return
        }
        isSyncing = true
        syncStatusMessage = "正在连接 Mac…"
        defer { isSyncing = false }

        do {
            var req = URLRequest(url: url)
            req.timeoutInterval = 8
            let (data, resp) = try await URLSession.shared.data(for: req)
            guard let http = resp as? HTTPURLResponse, http.statusCode == 200 else {
                syncStatusMessage = "Mac 未响应（请确认 Mac 端已开启 --host 0.0.0.0）"
                return
            }
            let decoded = try JSONDecoder().decode(MobilePoolsResponse.self, from: data)
            remotePools = decoded.pools
            syncStatusMessage = "已连接 Mac · 发现 \(decoded.pools.count) 个资源池"
        } catch {
            syncStatusMessage = "连接失败：\(error.localizedDescription)"
        }
    }

    func downloadPoolFromMac(poolId: String) async {
        let base = state.macServerURL.trimmingCharacters(in: .whitespacesAndNewlines).trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        guard let manifestURL = URL(string: "\(base)/api/mobile/pool/\(poolId)/manifest") else { return }

        isSyncing = true
        downloadProgress = 0
        syncStatusMessage = "正在获取 \(poolId) 剧集清单与字幕…"
        defer { isSyncing = false }

        do {
            let (mData, mResp) = try await URLSession.shared.data(from: manifestURL)
            guard let http = mResp as? HTTPURLResponse, http.statusCode == 200 else {
                syncStatusMessage = "清单拉取失败"
                return
            }
            let manifest = try JSONDecoder().decode(PoolManifest.self, from: mData)
            let poolDir = libraryRootURL.appendingPathComponent(poolId, isDirectory: true)
            try FileManager.default.createDirectory(at: poolDir, withIntermediateDirectories: true)
            try mData.write(to: poolDir.appendingPathComponent("manifest.json"), options: .atomic)

            // Download any available HTML pre-listening study guides for this pool
            let prepDir = poolDir.appendingPathComponent("prep", isDirectory: true)
            try? FileManager.default.createDirectory(at: prepDir, withIntermediateDirectories: true)
            for ep in manifest.episodes where ep.hasPrep == true {
                if let prepURL = URL(string: "\(base)/api/mobile/prep/\(poolId)/\(ep.num)"),
                   let (pData, pResp) = try? await URLSession.shared.data(from: prepURL),
                   let pHttp = pResp as? HTTPURLResponse, pHttp.statusCode == 200 {
                    let fname = String(format: "e%02d.html", ep.num)
                    try? pData.write(to: prepDir.appendingPathComponent(fname), options: .atomic)
                }
            }

            let total = max(1, manifest.episodes.count)
            for (idx, ep) in manifest.episodes.enumerated() {
                let dest = poolDir.appendingPathComponent(ep.video)
                if FileManager.default.fileExists(atPath: dest.path) {
                    downloadProgress = Double(idx + 1) / Double(total)
                    continue
                }
                syncStatusMessage = "正在下载 \(ep.code) \(ep.title) (\(idx + 1)/\(total))…"
                let encodedName = ep.video.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? ep.video
                guard let vURL = URL(string: "\(base)/api/mobile/video/\(poolId)/\(encodedName)") else { continue }
                let (tmpURL, vResp) = try await URLSession.shared.download(from: vURL)
                if let vHttp = vResp as? HTTPURLResponse, vHttp.statusCode == 200 {
                    try? FileManager.default.removeItem(at: dest)
                    try FileManager.default.moveItem(at: tmpURL, to: dest)
                }
                downloadProgress = Double(idx + 1) / Double(total)
            }

            scanLocalLibrary()
            selectPool(poolId)
            syncStatusMessage = "已完成 \(manifest.titleZh) 全部同步"
        } catch {
            syncStatusMessage = "下载出错：\(error.localizedDescription)"
        }
    }

    func pushProgressToMac() async {
        _ = await syncBidirectionalWithMac(silent: false)
    }
}
