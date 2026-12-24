import Foundation
import AVFoundation
import UIKit

@MainActor
final class LibraryStore: ObservableObject {
    @Published private(set) var pools: [PoolManifest] = []
    @Published var state: AppLearningState = AppLearningState()
    @Published private(set) var thumbnails: [String: UIImage] = [:]
    @Published var syncStatusMessage: String = ""
    @Published var isSyncing: Bool = false
    @Published var downloadProgress: Double = 0
    @Published var remotePools: [MobilePoolSummary] = []

    let documentsURL: URL
    let libraryRootURL: URL
    private let stateURL: URL
    private let thumbCacheURL: URL

    init() {
        let fm = FileManager.default
        self.documentsURL = fm.urls(for: .documentDirectory, in: .userDomainMask).first!
        self.libraryRootURL = documentsURL.appendingPathComponent("Library", isDirectory: true)
        self.stateURL = documentsURL.appendingPathComponent("state.json")
        self.thumbCacheURL = documentsURL.appendingPathComponent("Thumbnails", isDirectory: true)

        try? fm.createDirectory(at: libraryRootURL, withIntermediateDirectories: true)
        try? fm.createDirectory(at: thumbCacheURL, withIntermediateDirectories: true)

        loadState()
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
        rec.stabilityDays = min(14.0, rec.stabilityDays * 1.15)
        state.sentenceMemory[key] = rec

        bumpDailyActivity(sentences: 1, replays: 1, marks: 0, training: 0)
        saveState()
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
        state.sentenceMemory[key] = rec

        var prog = progress(for: episode, poolId: poolId)
        prog.markCount = state.sentenceMemory.values.filter { $0.episodeId == episode.id && $0.isMarked }.count
        state.episodeProgress[episode.id] = prog

        if rec.isMarked {
            bumpDailyActivity(sentences: 1, replays: 0, marks: 1, training: 0)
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
        bumpDailyActivity(sentences: 1, replays: 0, marks: 0, training: 1)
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

    func todaySentencesCount() -> Int {
        state.dailyActivity[Self.dayKey()]?.sentencesTouched ?? 0
    }

    func recent7DaysActivity() -> [DailyActivity] {
        let cal = Calendar.current
        return (0..<7).reversed().map { offset in
            let d = cal.date(byAdding: .day, value: -offset, to: Date()) ?? Date()
            let key = Self.dayKey(for: d)
            return state.dailyActivity[key] ?? DailyActivity(dayKey: key, sentencesTouched: 0, replays: 0, marks: 0, trainingCompleted: 0)
        }
    }

    private func bumpDailyActivity(sentences: Int, replays: Int, marks: Int, training: Int) {
        let key = Self.dayKey()
        var day = state.dailyActivity[key] ?? DailyActivity(dayKey: key, sentencesTouched: 0, replays: 0, marks: 0, trainingCompleted: 0)
        day.sentencesTouched += sentences
        day.replays += replays
        day.marks += marks
        day.trainingCompleted += training
        state.dailyActivity[key] = day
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
        let base = state.macServerURL.trimmingCharacters(in: .whitespacesAndNewlines).trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        guard let url = URL(string: "\(base)/api/mobile/sync") else { return }
        isSyncing = true
        syncStatusMessage = "正在同步播放进度到 Mac…"
        defer { isSyncing = false }

        let payload: [String: Any] = [
            "progress": state.episodeProgress.values.map { p in
                [
                    "episode_id": p.episodeId,
                    "last_position_sec": p.lastPositionSec
                ]
            }
        ]
        do {
            var req = URLRequest(url: url)
            req.httpMethod = "POST"
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try JSONSerialization.data(withJSONObject: payload)
            let (_, resp) = try await URLSession.shared.data(for: req)
            if let http = resp as? HTTPURLResponse, http.statusCode == 200 {
                syncStatusMessage = "已同步 \(state.episodeProgress.count) 集观看进度到 Mac"
            } else {
                syncStatusMessage = "同步失败，请检查 Mac 服务状态"
            }
        } catch {
            syncStatusMessage = "同步出错：\(error.localizedDescription)"
        }
    }
}
