import Foundation
import AppKit
import AVFoundation
import NaturalLanguage

// MARK: - Raw Local Library JSON Models (reads /Users/neil/english-player/library/*.json directly)

private struct LocalPoolFile: Decodable {
    let id: String
    let title: String
    let titleZh: String?
    let videoDir: String?
    let assDir: String?
    let episodes: [LocalEpisodeEntry]

    enum CodingKeys: String, CodingKey {
        case id, title
        case titleZh = "title_zh"
        case videoDir = "video_dir"
        case assDir = "ass_dir"
        case episodes
    }
}

private struct LocalEpisodeEntry: Decodable {
    let num: Int
    let title: String
    let video: String
    let ass: String?
}

private struct SegmentsCacheFile: Decodable {
    let sentences: [SentenceSegment]
}

// MARK: - Pure-Swift ASS / Segments Parser (Zero Python Dependency)

enum ASSParser {
    static func loadSentences(assURL: URL?) -> [SentenceSegment] {
        guard let assURL else { return [] }
        let fm = FileManager.default

        // 1. Prefer pre-parsed `.ass.segments.json` cache when present, valid, and free of legacy ASS-header leaks
        let cacheURL = URL(fileURLWithPath: assURL.path + ".segments.json")
        if fm.fileExists(atPath: cacheURL.path),
           let data = try? Data(contentsOf: cacheURL),
           let decoded = try? JSONDecoder().decode(SegmentsCacheFile.self, from: data),
           !decoded.sentences.isEmpty,
           !decoded.sentences.prefix(20).contains(where: { $0.textEn.contains("0000,0000") }) {
            return decoded.sentences
        }

        // 2. Fallback: parse raw `.ass` directly in Swift
        guard fm.fileExists(atPath: assURL.path),
              let content = readTextAuto(url: assURL)
        else { return [] }

        return parseASS(content)
    }

    private static func readTextAuto(url: URL) -> String? {
        guard let data = try? Data(contentsOf: url) else { return nil }
        if let utf8 = String(data: data, encoding: .utf8) { return utf8 }
        if let utf16 = String(data: data, encoding: .utf16) { return utf16 }
        let gb18030 = String.Encoding(rawValue: CFStringConvertEncodingToNSStringEncoding(CFStringEncoding(CFStringEncodings.GB_18030_2000.rawValue)))
        if let gb = String(data: data, encoding: gb18030) { return gb }
        return String(data: data, encoding: .isoLatin1)
    }

    private static func parseTimestamp(_ raw: String) -> Double? {
        let parts = raw.trimmingCharacters(in: .whitespaces).split(separator: ":")
        guard parts.count == 3,
              let h = Double(parts[0]),
              let m = Double(parts[1]),
              let s = Double(parts[2])
        else { return nil }
        return h * 3600 + m * 60 + s
    }

    private static func stripASSTags(_ s: String) -> String {
        var result = ""
        var depth = 0
        for ch in s {
            if ch == "{" {
                depth += 1
            } else if ch == "}" {
                if depth > 0 { depth -= 1 }
            } else if depth == 0 {
                result.append(ch)
            }
        }
        return result
            .replacingOccurrences(of: "\\h", with: " ")
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private static func containsCJK(_ s: String) -> Bool {
        for scalar in s.unicodeScalars {
            let v = scalar.value
            if (0x4E00...0x9FFF).contains(v) || (0x3400...0x4DBF).contains(v) {
                return true
            }
        }
        return false
    }

    private static func containsLatin(_ s: String) -> Bool {
        for scalar in s.unicodeScalars {
            let v = scalar.value
            if (0x0041...0x005A).contains(v) || (0x0061...0x007A).contains(v) {
                return true
            }
        }
        return false
    }

    private static func parseASS(_ content: String) -> [SentenceSegment] {
        struct RawCue {
            let start: Double
            let end: Double
            let en: String
            let zh: String
        }

        var cues: [RawCue] = []
        for rawLine in content.components(separatedBy: .newlines) {
            let line = rawLine.trimmingCharacters(in: .whitespaces)
            guard line.hasPrefix("Dialogue:") else { continue }
            let body = line.dropFirst("Dialogue:".count)
            // Split into at most 10 comma-separated fields; field 9 is Text
            var fields: [String] = []
            var current = ""
            for ch in body {
                if ch == "," && fields.count < 9 {
                    fields.append(current)
                    current = ""
                } else {
                    current.append(ch)
                }
            }
            fields.append(current)
            guard fields.count >= 10,
                  let start = parseTimestamp(fields[1]),
                  let end = parseTimestamp(fields[2]),
                  end > start + 0.05
            else { continue }

            let rawText = fields[9]
            // Skip positioned signs/titles (`\pos(` or `\an8`)
            if rawText.contains("\\pos(") || rawText.contains("\\an8") { continue }

            let normalized = rawText
                .replacingOccurrences(of: "\\N", with: "\n")
                .replacingOccurrences(of: "\\n", with: "\n")
            let subLines = normalized
                .components(separatedBy: "\n")
                .map { stripASSTags($0) }
                .filter { !$0.isEmpty }

            var enParts: [String] = []
            var zhParts: [String] = []
            for part in subLines {
                if containsCJK(part) {
                    zhParts.append(part)
                } else if containsLatin(part) {
                    enParts.append(part)
                }
            }

            let en = enParts.joined(separator: " ").trimmingCharacters(in: .whitespacesAndNewlines)
            let zh = zhParts.joined(separator: " ").trimmingCharacters(in: .whitespacesAndNewlines)
            guard !en.isEmpty else { continue }
            cues.append(RawCue(start: start, end: end, en: en, zh: zh))
        }

        cues.sort { a, b in
            if abs(a.start - b.start) > 0.01 { return a.start < b.start }
            return a.end < b.end
        }

        let recognizer = NLLanguageRecognizer()
        var results: [SentenceSegment] = []
        for cue in cues {
            if let last = results.last,
               abs(last.start - cue.start) < 0.05 && abs(last.end - cue.end) < 0.05 && last.textEn == cue.en {
                continue
            }
            let autoShow = isNonEnglishText(cue.en, recognizer: recognizer)
            results.append(SentenceSegment(
                idx: results.count,
                start: cue.start,
                end: cue.end,
                textEn: cue.en,
                textZh: cue.zh,
                autoShow: autoShow
            ))
        }
        return results
    }

    /// Built-in universal non-English detector for fallback raw `.ass` parsing (matches `tools/non_english_tagger.py`).
    private static func isNonEnglishText(_ raw: String, recognizer: NLLanguageRecognizer) -> Bool {
        let text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return false }
        // Ignore leaked CJK fansub credits
        if text.range(of: "[\\u{3400}-\\u{9FFF}]", options: .regularExpression) != nil {
            return false
        }
        // Non-Latin scripts (Cyrillic, Greek, Hebrew, Arabic, Kana, Hangul) or Spanish inverted punctuation
        if text.range(of: "[¿¡\\u{0370}-\\u{03FF}\\u{0400}-\\u{04FF}\\u{0590}-\\u{05FF}\\u{0600}-\\u{06FF}\\u{3040}-\\u{30FF}\\u{AC00}-\\u{D7AF}]", options: .regularExpression) != nil {
            return true
        }
        let words = text.split { !$0.isLetter && $0 != "'" }
        guard words.count >= 2 else { return false }
        recognizer.reset()
        recognizer.processString(text)
        let hyps = recognizer.languageHypotheses(withMaximum: 3)
        let enProb = hyps[.english] ?? 0.0
        guard let top = hyps.max(by: { $0.value < $1.value }), top.key != .english else {
            return false
        }
        let hasDiacritic = text.range(of: "[\\u{00C0}-\\u{00FF}]", options: .regularExpression) != nil
        if hasDiacritic {
            return top.value >= 0.65 && enProb <= 0.05
        }
        return words.count >= 3 && top.value >= 0.88 && enProb <= 0.02
    }
}

// MARK: - Native macOS Local Library & Persistence Store (Zero Local Server!)

struct ResolvedEpisodeMedia {
    let videoURL: URL
    let assURL: URL?
    let segmentsURL: URL?
    let prepURL: URL?
    let isNativePlayable: Bool
}

struct WeekDayActivity: Identifiable {
    let id: String          // yyyy-MM-dd
    let shortWeekday: String // 一..日
    let headerTitle: String  // 今日精听 or 周六 · 12/26
    let shortDate: String    // 12/26
    let sentences: Int
    let blindSentences: Int
    let listeningSeconds: Double
    let isToday: Bool
    let isFuture: Bool
}

@MainActor
final class MacLibraryStore: ObservableObject {
    @Published private(set) var pools: [PoolManifest] = []
    @Published var state: AppLearningState = AppLearningState()
    @Published private(set) var thumbnails: [String: NSImage] = [:]
    @Published var activeFeedClipIndex: Int? = nil
    @Published private(set) var mediaMap: [String: ResolvedEpisodeMedia] = [:]
    @Published private(set) var speakingNotes: [String: SpeakingCardNote] = [:]

    let projectRootURL: URL
    let libraryDirURL: URL
    let appDataDirURL: URL
    private let stateURL: URL
    private let thumbCacheURL: URL
    private let activeMPVRecordURL: URL
    private var activeMPVProcess: Process? = nil
    private var activeMPVPid: Int32? = nil
    private var activeMPVPoolId: String? = nil
    private var activeMPVEpisode: EpisodeManifest? = nil
    private var activeMPVEventsURL: URL? = nil
    private var activeMPVIPCSocketURL: URL? = nil
    private var activeMPVParsedLines: Int = 0
    private var mpvSyncTimer: Timer? = nil
    private var mpvRightShiftGlobalMonitor: Any? = nil
    private var mpvScrollGlobalMonitor: Any? = nil
    private var mpvFeedSwipeGlobalMonitor: Any? = nil
    private var mpvRightShiftPollTimer: Timer? = nil
    private final class ObservedMPVContext: @unchecked Sendable {
        private let lock = NSLock()
        private var _episode: EpisodeManifest
        private var _sentences: [SentenceSegment]

        init(episode: EpisodeManifest) {
            self._episode = episode
            self._sentences = episode.sentences
        }

        func update(episode: EpisodeManifest) {
            lock.lock()
            self._episode = episode
            self._sentences = episode.sentences
            lock.unlock()
        }

        func snapshot() -> (episode: EpisodeManifest, sentences: [SentenceSegment]) {
            lock.lock()
            let snap = (_episode, _sentences)
            lock.unlock()
            return snap
        }
    }

    private var activeFeedPoolId: String? = nil
    private var activeFeedClips: [FeedClip] = []
    private var activeFeedClipStartedAt: Date? = nil
    private var activeFeedClipHadStruggle: Bool = false
    private var mpvObservedContext: ObservedMPVContext? = nil
    private var mpvRightShiftDown: Bool = false
    private var mpvIPCObserverFd: Int32 = -1
    private var mpvIPCObserverGeneration: Int = 0
    private var mpvLivePos: Double = 0
    private var mpvLivePaused: Bool = false
    private var mpvLiveSlow: Bool = false
    private var mpvLiveLocked: Bool = false
    private var mpvLastCountedSentenceKey: String? = nil
    private var mpvLastCountedAt: TimeInterval = 0
    private var mpvLastPlayingTickAt: TimeInterval? = nil
    private var mpvLastActivitySaveAt: TimeInterval = 0
    private var dailySubViewedKeys: Set<String> = []
    private var libraryWatcherFD: Int32 = -1
    private var libraryWatcherSource: DispatchSourceFileSystemObject? = nil
    private var libraryRescanWorkItem: DispatchWorkItem? = nil
    private var willTerminateObserver: NSObjectProtocol? = nil
    private var lanSyncServer: MacLANSyncServer? = nil

    private struct ActiveMPVRecord: Codable {
        let pid: Int32
        let poolId: String
        let episodeId: String
        let eventsPath: String
        let ipcSocketPath: String?
    }

    init(projectRoot: String = "/Users/neil/english-player") {
        let fm = FileManager.default
        self.projectRootURL = URL(fileURLWithPath: projectRoot, isDirectory: true)
        self.libraryDirURL = projectRootURL.appendingPathComponent("library", isDirectory: true)
        self.appDataDirURL = fm.homeDirectoryForCurrentUser.appendingPathComponent(".english-player", isDirectory: true)
        self.stateURL = appDataDirURL.appendingPathComponent("mac-state.json")
        self.thumbCacheURL = appDataDirURL.appendingPathComponent("mac-thumbnails", isDirectory: true)
        self.activeMPVRecordURL = appDataDirURL.appendingPathComponent("active-mpv.json")

        try? fm.createDirectory(at: appDataDirURL, withIntermediateDirectories: true)
        try? fm.createDirectory(at: thumbCacheURL, withIntermediateDirectories: true)

        loadState()
        loadSpeakingNotes()
        scanLocalLibrary()
        startLibraryDirectoryWatcher()
        pruneStaleRuntimeFiles()
        startLANSyncServer()
        // Defer reattach until after SwiftUI finishes its initial @StateObject graph transaction
        // (creating the Notch NSPanel's NSHostingView re-entrantly inside StateObject.init crashes AttributeGraph!)
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) { [weak self] in
            Task { @MainActor in
                self?.reattachSurvivingMPVIfNeeded()
            }
        }

        willTerminateObserver = NotificationCenter.default.addObserver(
            forName: NSApplication.willTerminateNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            Task { @MainActor in
                self?.lanSyncServer?.stop()
                self?.stopActiveMPV()
            }
        }
    }

    private func startLANSyncServer() {
        let server = MacLANSyncServer { [weak self] remoteState in
            guard let self else { return remoteState }
            let merged = StateSyncMerger.merge(local: self.state, remote: remoteState)
            self.state = merged
            self.saveState()
            return merged
        }
        server.start()
        self.lanSyncServer = server
    }

    private var resolvedActiveMPVPid: Int32? {
        if let proc = activeMPVProcess, proc.isRunning {
            return proc.processIdentifier
        }
        if let pid = activeMPVPid, pid > 0, kill(pid, 0) == 0 {
            return pid
        }
        return nil
    }

    var hasTrackedMPV: Bool {
        if resolvedActiveMPVPid != nil { return true }
        return FileManager.default.fileExists(atPath: activeMPVRecordURL.path)
    }

    private func ipcSocketPath(forMPVPid pid: Int32) -> String? {
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: "/bin/ps")
        proc.arguments = ["-p", "\(pid)", "-o", "args="]
        let pipe = Pipe()
        proc.standardOutput = pipe
        proc.standardError = FileHandle.nullDevice
        do {
            try proc.run()
        } catch {
            return nil
        }
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        proc.waitUntilExit()
        guard let line = String(data: data, encoding: .utf8) else { return nil }
        let prefix = "--input-ipc-server="
        guard let range = line.range(of: prefix) else { return nil }
        let tail = line[range.upperBound...]
        let sock = String(tail.prefix(while: { !$0.isWhitespace }))
        return sock.isEmpty ? nil : sock
    }

    /// Seamlessly reattach the Notch progress bar, IME-proof keys, and live stats if mpv survived an app restart/upgrade.
    private func reattachSurvivingMPVIfNeeded() {
        guard activeMPVProcess == nil,
              let rec = readPersistedMPVRecord(),
              rec.pid > 0,
              kill(rec.pid, 0) == 0
        else { return }

        guard let pool = pools.first(where: { $0.id == rec.poolId }),
              let episode = pool.episodes.first(where: { $0.id == rec.episodeId })
        else { return }

        let sockPath = rec.ipcSocketPath ?? ipcSocketPath(forMPVPid: rec.pid)
        guard let sockPath, FileManager.default.fileExists(atPath: sockPath) else { return }

        self.activeMPVPid = rec.pid
        self.activeMPVPoolId = rec.poolId
        self.activeMPVEpisode = episode
        self.activeMPVEventsURL = URL(fileURLWithPath: rec.eventsPath)
        self.activeMPVIPCSocketURL = URL(fileURLWithPath: sockPath)
        // Skip already-written lines in eventsPath so reattaching never double-counts historical replays
        if let existing = try? String(contentsOfFile: rec.eventsPath, encoding: .utf8) {
            self.activeMPVParsedLines = existing.components(separatedBy: .newlines).filter { !$0.isEmpty }.count
        } else {
            self.activeMPVParsedLines = 0
        }
        self.startMPVRightShiftMonitor()
        self.startMPVIPCObserver(socketPath: sockPath, episode: episode)
        self.mpvSyncTimer?.invalidate()
        self.mpvSyncTimer = Timer.scheduledTimer(withTimeInterval: 3.0, repeats: true) { [weak self] _ in
            Task { @MainActor in
                self?.syncActiveMPVProgress()
            }
        }
    }

    /// Zero-CPU kernel watcher on `/Users/neil/english-player/library`: automatically reloads pools whenever a new show/movie JSON is added or edited!
    private func startLibraryDirectoryWatcher() {
        let fd = open(libraryDirURL.path, O_EVTONLY)
        guard fd >= 0 else { return }
        libraryWatcherFD = fd
        let source = DispatchSource.makeFileSystemObjectSource(
            fileDescriptor: fd,
            eventMask: [.write, .rename, .delete, .extend],
            queue: .main
        )
        source.setEventHandler { [weak self] in
            guard let self else { return }
            self.libraryRescanWorkItem?.cancel()
            let work = DispatchWorkItem { [weak self] in
                Task { @MainActor in
                    self?.scanLocalLibrary()
                }
            }
            self.libraryRescanWorkItem = work
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.35, execute: work)
        }
        source.setCancelHandler { [fd] in
            close(fd)
        }
        libraryWatcherSource = source
        source.resume()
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

    // MARK: - Local Library Scanning

    func scanLocalLibrary() {
        let fm = FileManager.default
        guard let entries = try? fm.contentsOfDirectory(
            at: libraryDirURL,
            includingPropertiesForKeys: nil,
            options: [.skipsHiddenFiles]
        ) else { return }

        let decoder = JSONDecoder()
        var loadedPools: [PoolManifest] = []
        var newMediaMap: [String: ResolvedEpisodeMedia] = [:]

        for fileURL in entries where fileURL.pathExtension.lowercased() == "json" {
            guard let data = try? Data(contentsOf: fileURL),
                  let raw = try? decoder.decode(LocalPoolFile.self, from: data)
            else { continue }

            let baseVideoDir = raw.videoDir.map { URL(fileURLWithPath: ($0 as NSString).expandingTildeInPath, isDirectory: true) } ?? projectRootURL
            let baseAssDir = raw.assDir.map { URL(fileURLWithPath: ($0 as NSString).expandingTildeInPath, isDirectory: true) } ?? baseVideoDir

            var episodes: [EpisodeManifest] = []
            var availableCount = 0

            for ep in raw.episodes {
                let epId = String(format: "%@-e%02d", raw.id, ep.num)
                let vidURL: URL = ep.video.hasPrefix("/")
                    ? URL(fileURLWithPath: ep.video)
                    : baseVideoDir.appendingPathComponent(ep.video)

                let assURL: URL? = ep.ass.map { a in
                    a.hasPrefix("/") ? URL(fileURLWithPath: a) : baseAssDir.appendingPathComponent(a)
                }
                let segURL: URL? = assURL.map { URL(fileURLWithPath: $0.path + ".segments.json") }
                let prepCandidate = libraryDirURL
                    .appendingPathComponent("prep", isDirectory: true)
                    .appendingPathComponent(raw.id, isDirectory: true)
                    .appendingPathComponent(String(format: "e%02d.html", ep.num))
                let prepURL = fm.fileExists(atPath: prepCandidate.path) ? prepCandidate : nil

                let fileExists = fm.fileExists(atPath: vidURL.path)
                if fileExists { availableCount += 1 }

                let ext = vidURL.pathExtension.lowercased()
                let isNative = ["mp4", "mov", "m4v"].contains(ext)

                // Check companion `.mp4` next to `.mkv` if user remuxed it
                var effectiveVidURL = vidURL
                var effectiveNative = isNative
                if !isNative {
                    let mp4Companion = vidURL.deletingPathExtension().appendingPathExtension("mp4")
                    if fm.fileExists(atPath: mp4Companion.path) {
                        effectiveVidURL = mp4Companion
                        effectiveNative = true
                    }
                }

                newMediaMap[epId] = ResolvedEpisodeMedia(
                    videoURL: effectiveVidURL,
                    assURL: assURL,
                    segmentsURL: segURL,
                    prepURL: prepURL,
                    isNativePlayable: effectiveNative
                )

                let sentences = fileExists ? ASSParser.loadSentences(assURL: assURL) : []
                let fileSize = (try? fm.attributesOfItem(atPath: effectiveVidURL.path)[.size] as? Int64)
                let estDur = max(sentences.last?.end ?? 0, 1.0)

                episodes.append(EpisodeManifest(
                    id: epId,
                    num: ep.num,
                    title: ep.title,
                    video: effectiveVidURL.lastPathComponent,
                    fileSize: fileSize,
                    durationSec: estDur,
                    lastPositionSec: nil,
                    sentenceCount: sentences.count,
                    sentences: sentences,
                    hasPrep: prepURL != nil,
                    prepFile: prepURL?.lastPathComponent
                ))
            }

            // Skip completely missing legacy pools (e.g. old machine paths like bcs-s04) so startup never breaks!
            guard availableCount > 0 else { continue }

            loadedPools.append(PoolManifest(
                version: 1,
                id: raw.id,
                title: raw.title,
                titleZh: raw.titleZh ?? raw.title,
                episodes: episodes
            ))
        }

        // Put pools with native `.mp4` first (e.g. shang-chi), then alphabetically
        loadedPools.sort { a, b in
            let aNative = a.episodes.first.flatMap { newMediaMap[$0.id]?.isNativePlayable } ?? false
            let bNative = b.episodes.first.flatMap { newMediaMap[$0.id]?.isNativePlayable } ?? false
            if aNative != bNative { return aNative && !bNative }
            return a.id < b.id
        }

        self.mediaMap = newMediaMap
        self.pools = loadedPools

        if !loadedPools.isEmpty && !loadedPools.contains(where: { $0.id == state.selectedPoolId }) {
            state.selectedPoolId = loadedPools.first!.id
            saveState()
        }

        if let pool = currentPool {
            prefetchThumbnails(for: pool)
            refineDurationsAsync(for: pool)
        }
    }

    func media(for episode: EpisodeManifest) -> ResolvedEpisodeMedia? {
        mediaMap[episode.id]
    }

    func videoURL(for episode: EpisodeManifest) -> URL? {
        mediaMap[episode.id]?.videoURL
    }

    func hasLocalVideo(for episode: EpisodeManifest) -> Bool {
        guard let url = videoURL(for: episode) else { return false }
        return FileManager.default.fileExists(atPath: url.path)
    }

    func isNativePlayable(for episode: EpisodeManifest) -> Bool {
        mediaMap[episode.id]?.isNativePlayable ?? false
    }

    func prepGuideURL(for episode: EpisodeManifest) -> URL? {
        mediaMap[episode.id]?.prepURL
    }

    func aspectRatio(for episode: EpisodeManifest) -> CGFloat {
        if let thumb = thumbnails[episode.id], thumb.size.height > 1 {
            let ratio = thumb.size.width / thumb.size.height
            if ratio.isFinite && ratio > 0.3 && ratio < 4.0 {
                return ratio
            }
        }
        return 16.0 / 9.0
    }

    // MARK: - Async Duration & Thumbnail Extraction

    private func refineDurationsAsync(for pool: PoolManifest) {
        let poolId = pool.id
        for ep in pool.episodes {
            guard let info = mediaMap[ep.id], info.isNativePlayable,
                  FileManager.default.fileExists(atPath: info.videoURL.path)
            else { continue }
            let epId = ep.id
            let url = info.videoURL
            Task { [weak self] in
                let asset = AVURLAsset(url: url)
                guard let cmDur = try? await asset.load(.duration) else { return }
                let sec = cmDur.seconds
                guard sec.isFinite && sec > 1 else { return }
                self?.updateEpisodeDuration(poolId: poolId, episodeId: epId, duration: sec)
            }
        }
    }

    private func updateEpisodeDuration(poolId: String, episodeId: String, duration: Double) {
        guard let pIdx = pools.firstIndex(where: { $0.id == poolId }),
              let eIdx = pools[pIdx].episodes.firstIndex(where: { $0.id == episodeId })
        else { return }
        let old = pools[pIdx].episodes[eIdx]
        if abs(old.durationSec - duration) < 1.0 { return }
        var eps = pools[pIdx].episodes
        eps[eIdx] = EpisodeManifest(
            id: old.id,
            num: old.num,
            title: old.title,
            video: old.video,
            fileSize: old.fileSize,
            durationSec: duration,
            lastPositionSec: old.lastPositionSec,
            sentenceCount: old.sentenceCount,
            sentences: old.sentences,
            hasPrep: old.hasPrep,
            prepFile: old.prepFile
        )
        pools[pIdx] = PoolManifest(
            version: pools[pIdx].version,
            id: pools[pIdx].id,
            title: pools[pIdx].title,
            titleZh: pools[pIdx].titleZh,
            episodes: eps
        )
        if var prog = state.episodeProgress[episodeId] {
            prog.durationSec = duration
            state.episodeProgress[episodeId] = prog
        }
    }

    func prefetchThumbnails(for pool: PoolManifest) {
        for ep in pool.episodes {
            if thumbnails[ep.id] != nil { continue }
            let cacheFile = thumbCacheURL.appendingPathComponent("\(ep.id).jpg")
            if let img = NSImage(contentsOf: cacheFile) {
                thumbnails[ep.id] = img
                continue
            }
            guard let info = mediaMap[ep.id],
                  FileManager.default.fileExists(atPath: info.videoURL.path)
            else { continue }

            let targetSec = min(max(8.0, ep.durationSec * 0.15), 45.0)
            let epId = ep.id
            let url = info.videoURL
            let native = info.isNativePlayable

            Task { [weak self] in
                if native {
                    let image: NSImage? = await Task.detached(priority: .utility) {
                        let asset = AVURLAsset(url: url)
                        let gen = AVAssetImageGenerator(asset: asset)
                        gen.appliesPreferredTrackTransform = true
                        gen.maximumSize = CGSize(width: 640, height: 360)
                        let cmTime = CMTime(seconds: targetSec, preferredTimescale: 600)
                        guard let cgImage = try? gen.copyCGImage(at: cmTime, actualTime: nil) else { return nil }
                        let rep = NSBitmapImageRep(cgImage: cgImage)
                        if let jpeg = rep.representation(using: .jpeg, properties: [.compressionFactor: 0.78]) {
                            try? jpeg.write(to: cacheFile, options: .atomic)
                        }
                        return NSImage(cgImage: cgImage, size: NSSize(width: cgImage.width, height: cgImage.height))
                    }.value
                    if let image {
                        self?.thumbnails[epId] = image
                    }
                } else {
                    let image: NSImage? = await Task.detached(priority: .utility) {
                        let ffmpegPaths = ["/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"]
                        guard let ffmpeg = ffmpegPaths.first(where: { FileManager.default.isExecutableFile(atPath: $0) }) else { return nil }
                        let proc = Process()
                        proc.executableURL = URL(fileURLWithPath: ffmpeg)
                        proc.arguments = [
                            "-y", "-loglevel", "quiet",
                            "-ss", String(format: "%.1f", targetSec),
                            "-i", url.path,
                            "-vframes", "1",
                            "-vf", "scale=640:-2",
                            cacheFile.path
                        ]
                        try? proc.run()
                        proc.waitUntilExit()
                        guard proc.terminationStatus == 0 else { return nil }
                        return NSImage(contentsOf: cacheFile)
                    }.value
                    if let image {
                        self?.thumbnails[epId] = image
                    }
                }
            }
        }
    }

    // MARK: - Persistence & Learning Events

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
           hasLocalVideo(for: ep) {
            return (ep, progress(for: ep, poolId: pool.id), true)
        }
        let watched = pool.episodes
            .filter { hasLocalVideo(for: $0) }
            .map { ($0, progress(for: $0, poolId: pool.id)) }
            .filter { $0.1.lastWatchedAt > .distantPast || $0.1.lastPositionSec > 1.0 }
            .sorted { $0.1.lastWatchedAt > $1.1.lastWatchedAt }
        if let best = watched.first {
            return (best.0, best.1, true)
        }
        if let first = pool.episodes.first(where: { hasLocalVideo(for: $0) }) {
            return (first, progress(for: first, poolId: pool.id), false)
        }
        return nil
    }

    private func pruneStaleRuntimeFiles() {
        let fm = FileManager.default
        let cutoff = Date().addingTimeInterval(-7 * 24 * 3600)
        let eventsDir = appDataDirURL.appendingPathComponent("mac-mpv-events", isDirectory: true)
        if let files = try? fm.contentsOfDirectory(
            at: eventsDir,
            includingPropertiesForKeys: [.contentModificationDateKey],
            options: [.skipsHiddenFiles]
        ) {
            for url in files {
                if let mtime = (try? url.resourceValues(forKeys: [.contentModificationDateKey]))?.contentModificationDate,
                   mtime < cutoff {
                    try? fm.removeItem(at: url)
                }
            }
        }
        // Remove orphaned mpv IPC sockets from prior sessions when no mpv is running
        if findAllEnglishPlayerMPVPids().isEmpty,
           let tmpFiles = try? fm.contentsOfDirectory(atPath: "/tmp") {
            for name in tmpFiles where name.hasPrefix("english-player-mpv-") && name.hasSuffix(".sock") {
                try? fm.removeItem(atPath: "/tmp/" + name)
            }
        }
    }

    func updatePlaybackPosition(poolId: String, episode: EpisodeManifest, positionSec: Double) {
        var prog = progress(for: episode, poolId: poolId)
        let prevPos = prog.lastPositionSec
        let prevEpisode = state.lastPlayedEpisodeIdByPool?[poolId]
        if prevEpisode == episode.id && abs(prevPos - positionSec) < 0.4 && prog.lastWatchedAt > .distantPast {
            return
        }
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

    // MARK: - Feed Resume Memory

    func savedFeedClipId(for poolId: String) -> String? {
        state.lastFeedClipIdByPool?[poolId]
    }

    func savedFeedPosition(for poolId: String) -> Double? {
        state.lastFeedPositionByPool?[poolId]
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
            guard let (pid, ep) = epLookup[s.episodeId] else { return nil }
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

    private func flushActiveFeedClipCleanPassIfEligible() {
        guard let idx = activeFeedClipIndex,
              activeFeedClips.indices.contains(idx),
              let startedAt = activeFeedClipStartedAt
        else { return }
        activeFeedClipStartedAt = nil
        if Date().timeIntervalSince(startedAt) >= 3.5 && !activeFeedClipHadStruggle {
            recordFeedClipExposure(clip: activeFeedClips[idx], completedCleanly: true)
        }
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

    func recordSubtitleViewed(poolId: String, episode: EpisodeManifest, sentenceIdx: Int) {
        guard sentenceIdx >= 0 else { return }
        if !activeFeedClips.isEmpty {
            activeFeedClipHadStruggle = true
        }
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

        // Record exact unique sentence key in today's DailyActivity (guarantees blind / total is always exact!)
        let today = Self.dayKey()
        let sentKey = "\(episode.id)#\(sentenceIdx)"
        var act = state.dailyActivity[today] ?? DailyActivity(
            dayKey: today,
            sentencesTouched: 0,
            replays: 0,
            marks: 0,
            trainingCompleted: 0,
            listeningSeconds: 0,
            subtitleViewedSentences: 0,
            listenedSentenceKeys: [],
            subtitleViewedSentenceKeys: []
        )
        var listenedSet = Set(act.listenedSentenceKeys ?? [])
        var viewedSet = Set(act.subtitleViewedSentenceKeys ?? [])
        let insertedListened = listenedSet.insert(sentKey).inserted
        let insertedViewed = viewedSet.insert(sentKey).inserted
        if insertedListened || insertedViewed {
            act.listenedSentenceKeys = Array(listenedSet)
            act.subtitleViewedSentenceKeys = Array(viewedSet)
            act.sentencesTouched = listenedSet.union(viewedSet).count
            act.subtitleViewedSentences = viewedSet.count
            state.dailyActivity[today] = act
            dirty = true
        }

        if dirty {
            saveState()
        }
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
        if !activeFeedClips.isEmpty {
            activeFeedClipHadStruggle = true
        }

        if !sentence.autoShow {
            touchDailyActivity(replays: 1, marks: 0, sentenceKey: key)
        }
        saveState()
    }

    @discardableResult
    func setSentenceMarked(poolId: String, episode: EpisodeManifest, sentence: SentenceSegment, marked: Bool) -> Bool {
        let key = "\(episode.id)#\(sentence.idx)"
        let alreadyMarked = state.sentenceMemory[key]?.isMarked ?? false
        if alreadyMarked == marked { return marked }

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
        rec.isMarked = marked
        rec.lastReviewedAt = Date()
        if marked {
            rec.feedCleanPasses = 0
            rec.stabilityDays = min(rec.stabilityDays, 1.0)
            if !activeFeedClips.isEmpty {
                activeFeedClipHadStruggle = true
            }
        }
        state.sentenceMemory[key] = rec

        var prog = progress(for: episode, poolId: poolId)
        prog.markCount = state.sentenceMemory.values.filter { $0.episodeId == episode.id && $0.isMarked }.count
        state.episodeProgress[episode.id] = prog

        if marked {
            touchDailyActivity(replays: 0, marks: 1, sentences: 0)
        }
        saveState()
        return rec.isMarked
    }

    @discardableResult
    func toggleMark(poolId: String, episode: EpisodeManifest, sentence: SentenceSegment) -> Bool {
        let currentlyMarked = isSentenceMarked(episodeId: episode.id, sentenceIdx: sentence.idx)
        return setSentenceMarked(poolId: poolId, episode: episode, sentence: sentence, marked: !currentlyMarked)
    }

    func isSentenceMarked(episodeId: String, sentenceIdx: Int) -> Bool {
        state.sentenceMemory["\(episodeId)#\(sentenceIdx)"]?.isMarked ?? false
    }

    func recordTrainingResult(item: TrainingItem, correct: Bool) {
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
        if correct {
            rec.trainingCorrect += 1
            rec.stabilityDays = min(60.0, rec.stabilityDays * 1.8)
            state.trainingStats.xp += 15
        } else {
            rec.stabilityDays = max(0.5, rec.stabilityDays * 0.6)
        }
        rec.lastReviewedAt = Date()
        state.sentenceMemory[key] = rec
        if !item.sentence.autoShow {
            touchDailyActivity(replays: 0, marks: 0, sentenceKey: key)
        }
        saveState()
    }

    func finishTrainingSession(earnedXP: Int) {
        let today = Self.dayKey()
        state.trainingStats.xp += earnedXP
        state.trainingStats.totalSessions += 1
        if state.trainingStats.lastDayKey != today {
            let yesterday = Self.dayKey(for: Calendar.current.date(byAdding: .day, value: -1, to: Date()) ?? Date())
            if state.trainingStats.lastDayKey == yesterday {
                state.trainingStats.streak += 1
            } else {
                state.trainingStats.streak = 1
            }
            state.trainingStats.lastDayKey = today
        }
        var act = state.dailyActivity[today] ?? DailyActivity(dayKey: today, sentencesTouched: 0, replays: 0, marks: 0, trainingCompleted: 0)
        act.trainingCompleted += 1
        state.dailyActivity[today] = act
        saveState()
    }

    func loadSpeakingNotes() {
        let notesURL = appDataDirURL.appendingPathComponent("speaking-notes.json")
        guard let data = try? Data(contentsOf: notesURL),
              let decoded = try? JSONDecoder().decode([String: SpeakingCardNote].self, from: data)
        else { return }
        speakingNotes = decoded
    }

    func todaySpeakingCount() -> Int {
        state.dailyActivity[Self.dayKey()]?.trainingCompleted ?? 0
    }

    /// Record completion of a Daily Speaking card (今日开口) and advance its forgetting-curve stability.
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

        // Streak & daily speaking count
        state.trainingStats.xp += 15
        if state.trainingStats.lastDayKey != today {
            let yesterday = Self.dayKey(for: Calendar.current.date(byAdding: .day, value: -1, to: now) ?? now)
            state.trainingStats.streak = (state.trainingStats.lastDayKey == yesterday) ? (state.trainingStats.streak + 1) : 1
            state.trainingStats.lastDayKey = today
        }
        var act = state.dailyActivity[today] ?? DailyActivity(dayKey: today, sentencesTouched: 0, replays: 0, marks: 0, trainingCompleted: 0)
        act.trainingCompleted += 1
        state.dailyActivity[today] = act
        if !sentence.autoShow {
            touchDailyActivity(replays: 0, marks: 0, sentenceKey: key)
        }
        saveState()
    }

    func todaySentencesCount() -> Int {
        state.dailyActivity[Self.dayKey()]?.totalUniqueSentences ?? 0
    }

    func todayBlindSentencesCount() -> Int {
        state.dailyActivity[Self.dayKey()]?.blindSentencesCount ?? 0
    }

    /// Monday ("一") through Sunday ("日") of the current calendar week for the sidebar card.
    func currentWeekActivity(now: Date = Date()) -> [WeekDayActivity] {
        var cal = Calendar(identifier: .gregorian)
        cal.firstWeekday = 2 // Monday
        let todayStart = cal.startOfDay(for: now)
        let weekdayComp = cal.component(.weekday, from: todayStart) // 1=Sun, 2=Mon .. 7=Sat
        let daysSinceMonday = (weekdayComp + 5) % 7
        guard let monday = cal.date(byAdding: .day, value: -daysSinceMonday, to: todayStart) else {
            return []
        }

        let shortNames = ["一", "二", "三", "四", "五", "六", "日"]
        let fullNames = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
        let mdFmt = DateFormatter()
        mdFmt.locale = Locale(identifier: "en_US_POSIX")
        mdFmt.dateFormat = "M/d"

        let todayKey = Self.dayKey(for: todayStart)
        return (0..<7).compactMap { offset in
            guard let day = cal.date(byAdding: .day, value: offset, to: monday) else { return nil }
            let key = Self.dayKey(for: day)
            let isToday = (key == todayKey)
            let isFuture = day > todayStart
            let md = mdFmt.string(from: day)
            let act = state.dailyActivity[key]
            let count = act?.totalUniqueSentences ?? 0
            let blindCount = act?.blindSentencesCount ?? 0
            let listenSec = act?.totalListeningSeconds ?? 0
            return WeekDayActivity(
                id: key,
                shortWeekday: shortNames[offset],
                headerTitle: isToday ? "今日精听" : "\(fullNames[offset]) · \(md)",
                shortDate: md,
                sentences: count,
                blindSentences: blindCount,
                listeningSeconds: listenSec,
                isToday: isToday,
                isFuture: isFuture
            )
        }
    }

    func todayListeningSeconds() -> Double {
        state.dailyActivity[Self.dayKey()]?.totalListeningSeconds ?? 0
    }

    /// Accumulates real wall-clock audio listening duration strictly while audio is playing (never while paused/idle).
    /// Stored per-device ("mac") so Mac <-> iOS CRDT syncs never double-count.
    private func recordLiveAudioTick() {
        let now = ProcessInfo.processInfo.systemUptime
        defer { mpvLastPlayingTickAt = now }
        guard let prev = mpvLastPlayingTickAt else { return }
        let dt = now - prev
        // Only count contiguous active playback ticks (ignore pause/sleep/seek jumps > 1.5s)
        guard dt > 0 && dt <= 1.5 else { return }

        let key = Self.dayKey()
        var act = state.dailyActivity[key] ?? DailyActivity(
            dayKey: key,
            sentencesTouched: 0,
            replays: 0,
            marks: 0,
            trainingCompleted: 0,
            listeningSeconds: 0
        )
        var byDev = act.listeningSecondsByDevice ?? [:]
        if byDev["mac"] == nil && byDev.isEmpty, let legacy = act.listeningSeconds, legacy > 0 {
            byDev["mac"] = legacy
        }
        byDev["mac"] = (byDev["mac"] ?? 0) + dt
        act.listeningSecondsByDevice = byDev
        act.listeningSeconds = byDev.values.reduce(0, +)
        state.dailyActivity[key] = act

        if (now - mpvLastActivitySaveAt) >= 5.0 {
            mpvLastActivitySaveAt = now
            saveState()
        }
    }

    /// Real-time deduplicated sentence counter driven directly by live mpv IPC ticks (Board + Today Feed).
    /// Counts each unique non-autoShow sentence at most ONCE per day (replaying the same sentence never inflates the sentence count!).
    private func recordLiveSentenceListened(episodeId: String, sentenceIdx: Int, pos: Double, segStart: Double) {
        let now = ProcessInfo.processInfo.systemUptime
        let key = "\(episodeId)#\(sentenceIdx)"
        let isNewSentence = (mpvLastCountedSentenceKey != key)
        let isFreshLoopPass = !isNewSentence && (now - mpvLastCountedAt) >= 2.2 && (pos - segStart) <= 0.45
        guard isNewSentence || isFreshLoopPass else { return }

        mpvLastCountedSentenceKey = key
        mpvLastCountedAt = now

        let today = Self.dayKey()
        var act = state.dailyActivity[today] ?? DailyActivity(
            dayKey: today,
            sentencesTouched: 0,
            replays: 0,
            marks: 0,
            trainingCompleted: 0,
            listeningSeconds: 0,
            subtitleViewedSentences: 0,
            listenedSentenceKeys: [],
            subtitleViewedSentenceKeys: []
        )
        var listenedSet = Set(act.listenedSentenceKeys ?? [])
        let inserted = listenedSet.insert(key).inserted
        if inserted {
            act.listenedSentenceKeys = Array(listenedSet)
            let viewedSet = Set(act.subtitleViewedSentenceKeys ?? [])
            act.sentencesTouched = listenedSet.union(viewedSet).count
        }
        if isFreshLoopPass {
            act.replays += 1
        }
        state.dailyActivity[today] = act

        // Throttle disk persistence to once every 5s so live counting costs ~0% I/O
        if (now - mpvLastActivitySaveAt) >= 5.0 {
            mpvLastActivitySaveAt = now
            saveState()
        }
    }

    func recent7DaysActivity() -> [DailyActivity] {
        let cal = Calendar.current
        return (0..<7).reversed().map { offset in
            let date = cal.date(byAdding: .day, value: -offset, to: Date()) ?? Date()
            let key = Self.dayKey(for: date)
            return state.dailyActivity[key] ?? DailyActivity(dayKey: key, sentencesTouched: 0, replays: 0, marks: 0, trainingCompleted: 0)
        }
    }

    private func touchDailyActivity(replays: Int, marks: Int, sentences: Int = 0, sentenceKey: String? = nil) {
        let key = Self.dayKey()
        var act = state.dailyActivity[key] ?? DailyActivity(
            dayKey: key,
            sentencesTouched: 0,
            replays: 0,
            marks: 0,
            trainingCompleted: 0,
            listeningSeconds: 0,
            subtitleViewedSentences: 0,
            listenedSentenceKeys: [],
            subtitleViewedSentenceKeys: []
        )
        act.replays += replays
        act.marks += marks
        if let sKey = sentenceKey {
            var listenedSet = Set(act.listenedSentenceKeys ?? [])
            if listenedSet.insert(sKey).inserted {
                act.listenedSentenceKeys = Array(listenedSet)
            }
            let viewedSet = Set(act.subtitleViewedSentenceKeys ?? [])
            act.sentencesTouched = listenedSet.union(viewedSet).count
        } else if sentences > 0 {
            act.sentencesTouched += sentences
        }
        state.dailyActivity[key] = act
    }

    // MARK: - Single-Instance Direct mpv Launch with Full Resume Sync (Zero Python / Zero Local HTTP Server)

    private func findAllEnglishPlayerMPVPids() -> [Int32] {
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: "/bin/ps")
        proc.arguments = ["-eo", "pid=,args="]
        let pipe = Pipe()
        proc.standardOutput = pipe
        proc.standardError = FileHandle.nullDevice
        do {
            try proc.run()
        } catch {
            return []
        }
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        proc.waitUntilExit()
        guard let output = String(data: data, encoding: .utf8) else { return [] }

        var pids: [Int32] = []
        let myPid = getpid()
        for line in output.components(separatedBy: .newlines) {
            let trimmed = line.trimmingCharacters(in: .whitespaces)
            guard !trimmed.isEmpty else { continue }
            guard let firstSpace = trimmed.firstIndex(where: { $0 == " " || $0 == "\t" }) else { continue }
            let pidStr = String(trimmed[..<firstSpace])
            let cmd = String(trimmed[firstSpace...])
            guard let pid = Int32(pidStr), pid != myPid else { continue }
            if cmd.contains("/mpv ") || cmd.hasPrefix("mpv ") {
                if cmd.contains("tools/player.lua") || cmd.contains("mac-mpv-events") {
                    pids.append(pid)
                }
            }
        }
        return pids
    }

    private func isProcessAlive(_ pid: Int32) -> Bool {
        guard pid > 1 else { return false }
        if kill(pid, 0) == 0 { return true }
        return errno == EPERM
    }

    private func readPersistedMPVRecord() -> ActiveMPVRecord? {
        guard let data = try? Data(contentsOf: activeMPVRecordURL) else { return nil }
        return try? JSONDecoder().decode(ActiveMPVRecord.self, from: data)
    }

    private func writePersistedMPVRecord(_ record: ActiveMPVRecord) {
        if let data = try? JSONEncoder().encode(record) {
            try? data.write(to: activeMPVRecordURL, options: .atomic)
        }
    }

    private func clearPersistedMPVRecord() {
        try? FileManager.default.removeItem(at: activeMPVRecordURL)
    }

    private func flushPersistedMPVProgress(_ record: ActiveMPVRecord) {
        guard activeMPVEventsURL?.path != record.eventsPath else { return }
        guard let pool = pools.first(where: { $0.id == record.poolId }),
              let ep = pool.episodes.first(where: { $0.id == record.episodeId }),
              let content = try? String(contentsOfFile: record.eventsPath, encoding: .utf8)
        else { return }

        struct MPVEvent: Decodable {
            let timePos: Double?
            let pos: Double?
            enum CodingKeys: String, CodingKey {
                case timePos = "time_pos"
                case pos
            }
        }
        let decoder = JSONDecoder()
        var latestPos: Double? = nil
        for line in content.components(separatedBy: .newlines) where !line.isEmpty {
            if let data = line.data(using: .utf8),
               let ev = try? decoder.decode(MPVEvent.self, from: data),
               let p = ev.timePos ?? ev.pos, p.isFinite, p > 0.5 {
                latestPos = p
            }
        }
        if let pos = latestPos {
            updatePlaybackPosition(poolId: record.poolId, episode: ep, positionSec: pos)
        }
    }

    func stopActiveMPV() {
        stopMPVIPCObserver()
        stopMPVRightShiftMonitor()
        MacNotchIslandController.shared.deactivate(source: .mpv)
        syncActiveMPVProgress()
        mpvSyncTimer?.invalidate()
        mpvSyncTimer = nil

        let persisted = readPersistedMPVRecord()
        var pidsToKill = Set<Int32>()

        if let proc = activeMPVProcess, proc.isRunning {
            pidsToKill.insert(proc.processIdentifier)
        }
        if let rec = persisted, isProcessAlive(rec.pid) {
            pidsToKill.insert(rec.pid)
        }
        for orphanPid in findAllEnglishPlayerMPVPids() {
            pidsToKill.insert(orphanPid)
        }

        if !pidsToKill.isEmpty {
            // 1. Send SIGTERM so mpv cleanly runs its shutdown hook & saves exact position
            for pid in pidsToKill {
                kill(pid, SIGTERM)
            }
            let gracefulDeadline = Date().addingTimeInterval(0.65)
            while Date() < gracefulDeadline {
                let remaining = pidsToKill.filter { isProcessAlive($0) }
                if remaining.isEmpty { break }
                Thread.sleep(forTimeInterval: 0.025)
            }

            // 2. Force SIGKILL any stubborn process so strictly ZERO old players survive
            let stubborn = pidsToKill.filter { isProcessAlive($0) }
            if !stubborn.isEmpty {
                for pid in stubborn {
                    kill(pid, SIGKILL)
                }
                let killDeadline = Date().addingTimeInterval(0.25)
                while Date() < killDeadline {
                    if stubborn.allSatisfy({ !isProcessAlive($0) }) { break }
                    Thread.sleep(forTimeInterval: 0.02)
                }
            }
        }

        // Flush final progress written on SIGTERM shutdown
        syncActiveMPVProgress()
        flushActiveFeedClipCleanPassIfEligible()
        if let rec = persisted {
            flushPersistedMPVProgress(rec)
        }

        if let sock = activeMPVIPCSocketURL {
            try? FileManager.default.removeItem(at: sock)
        }
        clearPersistedMPVRecord()
        activeMPVProcess = nil
        activeMPVPid = nil
        activeMPVPoolId = nil
        activeMPVEpisode = nil
        activeMPVEventsURL = nil
        activeMPVIPCSocketURL = nil
    }

    // MARK: - Native Right Shift (0x3C) -> mpv IPC Single-Sentence Lock

    private func sendMPVScriptMessage(_ args: [String]) {
        guard let ipcPath = activeMPVIPCSocketURL?.path else { return }
        let command = ["script-message"] + args
        guard var payload = try? JSONSerialization.data(withJSONObject: ["command": command]) else { return }
        payload.append(0x0A)

        let fd = socket(AF_UNIX, SOCK_STREAM, 0)
        guard fd >= 0 else { return }
        defer { close(fd) }

        var addr = sockaddr_un()
        addr.sun_family = sa_family_t(AF_UNIX)
        let pathBytes = ipcPath.utf8CString
        guard pathBytes.count <= MemoryLayout.size(ofValue: addr.sun_path) else { return }
        withUnsafeMutablePointer(to: &addr.sun_path) { ptr in
            pathBytes.withUnsafeBufferPointer { src in
                ptr.withMemoryRebound(to: CChar.self, capacity: pathBytes.count) { dst in
                    for i in 0..<(pathBytes.count - 1) {
                        dst[i] = src[i]
                    }
                    dst[pathBytes.count - 1] = 0
                }
            }
        }

        let connected = withUnsafePointer(to: &addr) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sa in
                connect(fd, sa, socklen_t(MemoryLayout<sockaddr_un>.size)) == 0
            }
        }
        guard connected else { return }
        payload.withUnsafeBytes { buf in
            if let base = buf.baseAddress {
                _ = write(fd, base, buf.count)
            }
        }
    }

    private func handleMPVRightShiftState(isDown: Bool) {
        guard let mpvPid = resolvedActiveMPVPid else {
            mpvRightShiftDown = false
            return
        }
        let isMPVFrontmost = NSWorkspace.shared.frontmostApplication?.processIdentifier == mpvPid
        if !isMPVFrontmost {
            mpvRightShiftDown = false
            return
        }
        if isDown && !mpvRightShiftDown {
            mpvRightShiftDown = true
            sendMPVScriptMessage(["toggle-sentence-lock"])
        } else if !isDown && mpvRightShiftDown {
            mpvRightShiftDown = false
        }
    }

    private func handleMPVPhysicalKeyDown(_ scriptMessage: String) {
        guard let mpvPid = resolvedActiveMPVPid else {
            return
        }
        guard NSWorkspace.shared.frontmostApplication?.processIdentifier == mpvPid else {
            return
        }
        sendMPVScriptMessage([scriptMessage])
    }

    private func mpvWindowRectInAppKit(forPID pid: Int32) -> NSRect? {
        guard let primaryScreen = NSScreen.screens.first else { return nil }
        let primaryMaxY = primaryScreen.frame.maxY
        guard let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] else {
            return nil
        }
        var bestRect: NSRect? = nil
        var bestArea: CGFloat = 0
        for item in list {
            guard let ownerPid = item[kCGWindowOwnerPID as String] as? Int32, ownerPid == pid else { continue }
            let layer = (item[kCGWindowLayer as String] as? Int) ?? -1
            guard layer == 0, let boundsDict = item[kCGWindowBounds as String] as? NSDictionary else { continue }
            var cgRect = CGRect.zero
            guard CGRectMakeWithDictionaryRepresentation(boundsDict, &cgRect) else { continue }
            let area = cgRect.width * cgRect.height
            guard cgRect.width >= 160, cgRect.height >= 120, area > bestArea else { continue }
            bestArea = area
            bestRect = NSRect(
                x: cgRect.origin.x,
                y: primaryMaxY - cgRect.origin.y - cgRect.size.height,
                width: cgRect.size.width,
                height: cgRect.size.height
            )
        }
        return bestRect
    }

    private func resolveSegmentsFilePath(for episode: EpisodeManifest, info: ResolvedEpisodeMedia) -> String? {
        if let seg = info.segmentsURL, FileManager.default.fileExists(atPath: seg.path) {
            return seg.path
        }
        guard !episode.sentences.isEmpty else { return nil }
        let segDir = appDataDirURL.appendingPathComponent("mac-segments", isDirectory: true)
        try? FileManager.default.createDirectory(at: segDir, withIntermediateDirectories: true)
        let outURL = segDir.appendingPathComponent("\(episode.id).segments.json")
        struct SegDump: Encodable { let sentences: [SentenceSegment] }
        if let data = try? JSONEncoder().encode(SegDump(sentences: episode.sentences)) {
            try? data.write(to: outURL, options: .atomic)
            return outURL.path
        }
        return nil
    }

    /// Seamlessly switch Today Feed clip inside the ALREADY-OPEN mpv window (zero window close, zero fullscreen exit!).
    private func switchFeedClipInPlace(poolId: String, clip: FeedClip, index: Int) -> Bool {
        guard resolvedActiveMPVPid != nil,
              activeMPVIPCSocketURL != nil,
              let info = mediaMap[clip.episode.id],
              FileManager.default.fileExists(atPath: info.videoURL.path)
        else {
            return false
        }
        let segPath = resolveSegmentsFilePath(for: clip.episode, info: info) ?? ""
        let payloadObj: [String: Any] = [
            "video": info.videoURL.path,
            "segments_file": segPath,
            "clip_start": clip.startSec,
            "clip_end": clip.endSec,
            "clip_loop": true,
        ]
        guard let jsonData = try? JSONSerialization.data(withJSONObject: payloadObj),
              let jsonStr = String(data: jsonData, encoding: .utf8)
        else {
            return false
        }

        flushActiveFeedClipCleanPassIfEligible()
        self.activeFeedPoolId = poolId
        self.activeFeedClipIndex = index
        self.activeFeedClipStartedAt = Date()
        self.activeFeedClipHadStruggle = false
        self.activeMPVPoolId = poolId
        self.activeMPVEpisode = clip.episode
        self.mpvObservedContext?.update(episode: clip.episode)
        self.mpvLiveLocked = false
        self.mpvLastCountedSentenceKey = nil
        recordFeedClipExposure(clip: clip, completedCleanly: false)
        saveFeedCheckpoint(poolId: Self.globalFeedKey, clipId: clip.id, positionSec: clip.startSec)
        if let pid = resolvedActiveMPVPid,
           let eventsPath = activeMPVEventsURL?.path,
           let sockPath = activeMPVIPCSocketURL?.path {
            writePersistedMPVRecord(ActiveMPVRecord(
                pid: pid,
                poolId: poolId,
                episodeId: clip.episode.id,
                eventsPath: eventsPath,
                ipcSocketPath: sockPath
            ))
        }
        sendMPVScriptMessage(["switch-feed-clip", jsonStr])
        return true
    }

    /// Launch a Today Feed clip in mpv (or switch smoothly in-place across ANY show if mpv is already open in Feed mode!).
    @discardableResult
    func launchFeedInMPV(poolId: String, clips: [FeedClip], index: Int) -> Bool {
        guard clips.indices.contains(index) else { return false }
        let clip = clips[index]
        let targetPoolId = clip.poolId.isEmpty ? poolId : clip.poolId
        let wasAlreadyInFeed = !self.activeFeedClips.isEmpty && self.resolvedActiveMPVPid != nil
        self.activeFeedPoolId = targetPoolId
        self.activeFeedClips = clips
        self.activeFeedClipIndex = index
        if wasAlreadyInFeed, switchFeedClipInPlace(poolId: targetPoolId, clip: clip, index: index) {
            return true
        }
        flushActiveFeedClipCleanPassIfEligible()
        saveFeedCheckpoint(poolId: Self.globalFeedKey, clipId: clip.id, positionSec: clip.startSec)
        let ok = launchInMPV(
            poolId: targetPoolId,
            episode: clip.episode,
            startAt: clip.startSec,
            clipEnd: clip.endSec,
            loopClip: true,
            isFeedMode: true
        )
        if ok {
            self.activeFeedClipStartedAt = Date()
            self.activeFeedClipHadStruggle = false
            recordFeedClipExposure(clip: clip, completedCleanly: false)
        }
        return ok
    }

    func stepActiveFeedClip(delta: Int) {
        guard let cur = activeFeedClipIndex,
              !activeFeedClips.isEmpty
        else { return }
        let next = cur + delta
        guard activeFeedClips.indices.contains(next) else { return }
        let nextClip = activeFeedClips[next]
        if switchFeedClipInPlace(poolId: nextClip.poolId, clip: nextClip, index: next) {
            return
        }
        _ = launchFeedInMPV(poolId: nextClip.poolId, clips: activeFeedClips, index: next)
    }

    private func startMPVRightShiftMonitor() {
        stopMPVRightShiftMonitor()
        mpvRightShiftDown = false

        // 1. Event-driven global flagsChanged monitor (0ms latency for Right Shift)
        mpvRightShiftGlobalMonitor = NSEvent.addGlobalMonitorForEvents(matching: .flagsChanged) { [weak self] event in
            guard event.keyCode == 60 else { return } // 0x3C = kVK_RightShift
            let isDown = event.modifierFlags.contains(.shift)
            Task { @MainActor in
                self?.handleMPVRightShiftState(isDown: isDown)
            }
        }

        // 1b. Trackpad 4-way two-finger swipe monitor (strictly 1 action per physical touch, zero inertia!)
        //   RIGHT => next sentence
        //   LEFT  => previous sentence
        //   UP    => toggle single-sentence loop lock
        //   DOWN  => toggle unlocked subtitles
        var swipeAccumX: CGFloat = 0
        var swipeAccumY: CGFloat = 0
        var swipeTriggered = false
        var lastSwipeFiredAt: TimeInterval = 0

        mpvScrollGlobalMonitor = NSEvent.addGlobalMonitorForEvents(matching: .scrollWheel) { [weak self] event in
            // Only respond to physical MacBook trackpad touches (strictly ignore ALL momentum/inertia events!)
            guard event.hasPreciseScrollingDeltas else { return }
            guard event.momentumPhase.isEmpty else { return }

            if event.phase == .began {
                swipeAccumX = 0
                swipeAccumY = 0
                swipeTriggered = false
                return
            }

            if event.phase == .ended || event.phase == .cancelled {
                swipeAccumX = 0
                swipeAccumY = 0
                swipeTriggered = false
                return
            }

            // Strictly ONE action per physical touch regardless of swipe length or duration until fingers lift!
            guard !swipeTriggered else { return }

            // Normalize to physical finger movement direction regardless of macOS Natural Scrolling setting:
            //   fingerDeltaX > 0 => fingers moved RIGHT (next sentence)
            //   fingerDeltaX < 0 => fingers moved LEFT  (previous sentence)
            //   fingerDeltaY > 0 => fingers moved UP    (toggle loop lock)
            //   fingerDeltaY < 0 => fingers moved DOWN  (toggle unlocked subtitles)
            let fingerDeltaX = event.isDirectionInvertedFromDevice ? event.scrollingDeltaX : -event.scrollingDeltaX
            let fingerDeltaY = event.isDirectionInvertedFromDevice ? -event.scrollingDeltaY : event.scrollingDeltaY
            swipeAccumX += fingerDeltaX
            swipeAccumY += fingerDeltaY

            var actionMsg: String? = nil
            if abs(swipeAccumX) >= 38 && abs(swipeAccumX) > abs(swipeAccumY) * 1.5 {
                actionMsg = swipeAccumX > 0 ? "next-sentence" : "prev-sentence"
            } else if abs(swipeAccumY) >= 42 && abs(swipeAccumY) > abs(swipeAccumX) * 1.5 {
                actionMsg = swipeAccumY > 0 ? "toggle-sentence-lock" : "toggle-unlocked-subtitles"
            }

            if let msg = actionMsg {
                let now = ProcessInfo.processInfo.systemUptime
                guard (now - lastSwipeFiredAt) >= 0.30 else { return }
                swipeTriggered = true
                lastSwipeFiredAt = now
                Task { @MainActor in
                    self?.handleMPVPhysicalKeyDown(msg)
                }
            }
        }

        // 1c. Today Feed 3-finger vertical swipe (UP => next clip, DOWN => previous clip; zero inertia!)
        // Supports BOTH native macOS `.swipe` AND macOS Three-Finger Drag (`.leftMouseDown/.Dragged/.Up` on video canvas).
        var feedDragTracking = false
        var feedDragTriggered = false
        var feedDragStart = NSPoint.zero
        var lastFeedSwipeAt: TimeInterval = 0

        mpvFeedSwipeGlobalMonitor = NSEvent.addGlobalMonitorForEvents(
            matching: [.swipe, .leftMouseDown, .leftMouseDragged, .leftMouseUp]
        ) { [weak self] event in
            guard let self else { return }
            let now = ProcessInfo.processInfo.systemUptime

            if event.type == .swipe {
                guard abs(event.deltaY) > 0, (now - lastFeedSwipeAt) >= 0.35 else { return }
                let delta = event.deltaY > 0 ? 1 : -1 // UP => next clip, DOWN => previous clip
                Task { @MainActor in
                    guard let mpvPid = self.resolvedActiveMPVPid,
                          NSWorkspace.shared.frontmostApplication?.processIdentifier == mpvPid,
                          !self.activeFeedClips.isEmpty
                    else { return }
                    lastFeedSwipeAt = now
                    self.stepActiveFeedClip(delta: delta)
                }
                return
            }

            if event.type == .leftMouseDown {
                let loc = NSEvent.mouseLocation
                Task { @MainActor in
                    guard let mpvPid = self.resolvedActiveMPVPid,
                          NSWorkspace.shared.frontmostApplication?.processIdentifier == mpvPid,
                          !self.activeFeedClips.isEmpty,
                          let winRect = self.mpvWindowRectInAppKit(forPID: mpvPid),
                          winRect.contains(loc),
                          loc.y <= winRect.maxY - 44,   // keep top titlebar draggable
                          loc.y >= winRect.minY + 90    // keep bottom seekbar draggable
                    else {
                        feedDragTracking = false
                        return
                    }
                    feedDragTracking = true
                    feedDragTriggered = false
                    feedDragStart = loc
                }
                return
            }

            if event.type == .leftMouseDragged {
                guard feedDragTracking && !feedDragTriggered else { return }
                let loc = NSEvent.mouseLocation
                let dx = loc.x - feedDragStart.x
                let dy = loc.y - feedDragStart.y // AppKit screen coords: +Y is UP!
                if abs(dy) >= 65 && abs(dy) > abs(dx) * 1.5 {
                    guard (now - lastFeedSwipeAt) >= 0.35 else { return }
                    feedDragTriggered = true
                    lastFeedSwipeAt = now
                    let delta = dy > 0 ? 1 : -1 // UP => next clip, DOWN => previous clip
                    Task { @MainActor in
                        guard let mpvPid = self.resolvedActiveMPVPid,
                              NSWorkspace.shared.frontmostApplication?.processIdentifier == mpvPid,
                              !self.activeFeedClips.isEmpty
                        else { return }
                        self.stepActiveFeedClip(delta: delta)
                    }
                }
                return
            }

            if event.type == .leftMouseUp {
                feedDragTracking = false
                feedDragTriggered = false
            }
        }

        // 2. Zero-permission HID hardware keycode polling (completely immune to Chinese/English IME state!)
        // Runs ONLY while mpv is active; dispatches ONLY on key-down edge when mpv is frontmost.
        var lastRShiftDown = false
        var lastSlashDown = false
        var lastMDown = false
        var lastKDown = false
        var lastQuoteDown = false

        mpvRightShiftPollTimer = Timer.scheduledTimer(withTimeInterval: 0.025, repeats: true) { [weak self] _ in
            let rShiftDown = CGEventSource.keyState(.hidSystemState, key: 0x3C) // Right Shift -> lock loop
            if rShiftDown != lastRShiftDown {
                lastRShiftDown = rShiftDown
                Task { @MainActor in
                    self?.handleMPVRightShiftState(isDown: rShiftDown)
                }
            }

            // Skip regular keys if Cmd / Ctrl / Option is held (avoid hijacking Cmd+M, Cmd+K, etc.)
            let modHeld =
                CGEventSource.keyState(.hidSystemState, key: 0x37) || // Left Cmd
                CGEventSource.keyState(.hidSystemState, key: 0x36) || // Right Cmd
                CGEventSource.keyState(.hidSystemState, key: 0x3B) || // Left Ctrl
                CGEventSource.keyState(.hidSystemState, key: 0x3E) || // Right Ctrl
                CGEventSource.keyState(.hidSystemState, key: 0x3A) || // Left Option
                CGEventSource.keyState(.hidSystemState, key: 0x3D)    // Right Option
            let shiftHeld =
                rShiftDown ||
                CGEventSource.keyState(.hidSystemState, key: 0x38)    // Left Shift

            let slashDown = CGEventSource.keyState(.hidSystemState, key: 0x2C) // '/' left of Right Shift -> show/hide subtitles
            if slashDown != lastSlashDown {
                lastSlashDown = slashDown
                if slashDown && !modHeld {
                    Task { @MainActor in
                        self?.handleMPVPhysicalKeyDown("toggle-unlocked-subtitles")
                    }
                }
            }

            let mDown = CGEventSource.keyState(.hidSystemState, key: 0x2E) // 'M' -> show/hide subtitles (unless Shift+M mark)
            if mDown != lastMDown {
                lastMDown = mDown
                if mDown && !modHeld && !shiftHeld {
                    Task { @MainActor in
                        self?.handleMPVPhysicalKeyDown("toggle-unlocked-subtitles")
                    }
                }
            }

            let kDown = CGEventSource.keyState(.hidSystemState, key: 0x28) // 'K' -> 0.75x slow toggle
            if kDown != lastKDown {
                lastKDown = kDown
                if kDown && !modHeld {
                    Task { @MainActor in
                        self?.handleMPVPhysicalKeyDown("toggle-slow-mode")
                    }
                }
            }

            let quoteDown = CGEventSource.keyState(.hidSystemState, key: 0x27) // "'" left of Enter -> 0.75x slow toggle
            if quoteDown != lastQuoteDown {
                lastQuoteDown = quoteDown
                if quoteDown && !modHeld {
                    Task { @MainActor in
                        self?.handleMPVPhysicalKeyDown("toggle-slow-mode")
                    }
                }
            }
        }
    }

    private func stopMPVRightShiftMonitor() {
        if let monitor = mpvRightShiftGlobalMonitor {
            NSEvent.removeMonitor(monitor)
            mpvRightShiftGlobalMonitor = nil
        }
        if let monitor = mpvScrollGlobalMonitor {
            NSEvent.removeMonitor(monitor)
            mpvScrollGlobalMonitor = nil
        }
        if let monitor = mpvFeedSwipeGlobalMonitor {
            NSEvent.removeMonitor(monitor)
            mpvFeedSwipeGlobalMonitor = nil
        }
        mpvRightShiftPollTimer?.invalidate()
        mpvRightShiftPollTimer = nil
        mpvRightShiftDown = false
    }

    // MARK: - Live mpv JSON IPC Observer (Drives MacBook Pro Dynamic Island at 30-60fps with Zero Disk I/O)

    private func startMPVIPCObserver(socketPath: String, episode: EpisodeManifest) {
        stopMPVIPCObserver()
        mpvIPCObserverGeneration += 1
        let gen = mpvIPCObserverGeneration
        let ctx = ObservedMPVContext(episode: episode)
        self.mpvObservedContext = ctx
        mpvLivePos = 0
        mpvLivePaused = false
        mpvLiveSlow = false
        mpvLiveLocked = false
        mpvLastCountedSentenceKey = nil
        mpvLastCountedAt = 0
        mpvLastPlayingTickAt = nil

        MacNotchIslandController.shared.update(
            source: .mpv,
            mpvPid: resolvedActiveMPVPid,
            progress: 0,
            hasSentence: false,
            isLocked: false,
            isSlow: false,
            isPaused: false
        )

        DispatchQueue.global(qos: .userInteractive).async { [weak self] in
            // Wait up to 6.0s for mpv to bind its Unix IPC socket (heavy 10GB MKVs can take > 2s on cold open!)
            var fd: Int32 = -1
            for _ in 0..<120 {
                let candidate = socket(AF_UNIX, SOCK_STREAM, 0)
                if candidate < 0 { break }
                var addr = sockaddr_un()
                addr.sun_family = sa_family_t(AF_UNIX)
                let pathBytes = socketPath.utf8CString
                if pathBytes.count <= MemoryLayout.size(ofValue: addr.sun_path) {
                    withUnsafeMutablePointer(to: &addr.sun_path) { ptr in
                        pathBytes.withUnsafeBufferPointer { src in
                            ptr.withMemoryRebound(to: CChar.self, capacity: pathBytes.count) { dst in
                                for i in 0..<(pathBytes.count - 1) { dst[i] = src[i] }
                                dst[pathBytes.count - 1] = 0
                            }
                        }
                    }
                    let ok = withUnsafePointer(to: &addr) { ptr in
                        ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sa in
                            connect(candidate, sa, socklen_t(MemoryLayout<sockaddr_un>.size)) == 0
                        }
                    }
                    if ok {
                        fd = candidate
                        break
                    }
                }
                close(candidate)
                Thread.sleep(forTimeInterval: 0.05)
            }
            guard fd >= 0 else { return }

            let activeFd = fd
            DispatchQueue.main.async { [weak self] in
                guard let self else {
                    close(activeFd)
                    return
                }
                if self.mpvIPCObserverGeneration != gen {
                    close(activeFd)
                    return
                }
                self.mpvIPCObserverFd = activeFd
            }

            let subscribe =
                "{\"command\":[\"observe_property\",1,\"time-pos\"]}\n" +
                "{\"command\":[\"observe_property\",2,\"pause\"]}\n" +
                "{\"command\":[\"observe_property\",3,\"speed\"]}\n" +
                "{\"command\":[\"observe_property\",4,\"user-data/ep-locked\"]}\n" +
                "{\"command\":[\"observe_property\",5,\"user-data/ep-mark-event\"]}\n" +
                "{\"command\":[\"observe_property\",6,\"user-data/ep-sub-viewed\"]}\n"
            subscribe.withCString { cstr in
                _ = write(activeFd, cstr, strlen(cstr))
            }

            var buffer = Data()
            var chunk = [UInt8](repeating: 0, count: 4096)

            while true {
                let n = read(activeFd, &chunk, chunk.count)
                if n < 0 {
                    if errno == EINTR { continue }
                    break
                }
                if n == 0 { break }
                buffer.append(chunk, count: n)

                while let nlIdx = buffer.firstIndex(of: 0x0A) {
                    let lineData = buffer[buffer.startIndex..<nlIdx]
                    buffer.removeSubrange(buffer.startIndex...nlIdx)
                    guard !lineData.isEmpty,
                          let obj = try? JSONSerialization.jsonObject(with: Data(lineData)) as? [String: Any],
                          let ev = obj["event"] as? String,
                          ev == "property-change",
                          let name = obj["name"] as? String
                    else { continue }

                    let rawVal = obj["data"]
                    let snap = ctx.snapshot()
                    let curEpisode = snap.episode
                    let sentences = snap.sentences
                    if name == "time-pos", let pos = rawVal as? Double, pos.isFinite {
                        var computedRatio: Double = 0
                        var computedHasSeg = false
                        var computedInsideIdx: Int? = nil
                        var computedSegStart: Double = 0
                        var computedAutoShow = false
                        if !sentences.isEmpty,
                           let inside = SentenceEngine.context(at: pos, in: sentences).insideIndex,
                           sentences.indices.contains(inside) {
                            let seg = sentences[inside]
                            let dur = max(0.15, seg.end - seg.start)
                            computedRatio = max(0.0, min(1.0, (pos - seg.start) / dur))
                            computedHasSeg = true
                            computedInsideIdx = inside
                            computedSegStart = seg.start
                            computedAutoShow = seg.autoShow
                        }
                        let finalRatio = computedRatio
                        let finalHasSeg = computedHasSeg
                        let finalInside = computedInsideIdx
                        let finalSegStart = computedSegStart
                        let finalAutoShow = computedAutoShow
                        let epId = curEpisode.id
                        Task { @MainActor [weak self] in
                            guard let self, self.mpvIPCObserverGeneration == gen else { return }
                            self.mpvLivePos = pos
                            if !self.mpvLivePaused {
                                // Count all active audio playback time (whenever unpaused), regardless of subtitle state
                                self.recordLiveAudioTick()
                                // Exclude auto_show (non-English / jargon / slang) sentences from today's learned sentence count
                                if !finalAutoShow, let idx = finalInside {
                                    self.recordLiveSentenceListened(
                                        episodeId: epId,
                                        sentenceIdx: idx,
                                        pos: pos,
                                        segStart: finalSegStart
                                    )
                                }
                            } else {
                                self.mpvLastPlayingTickAt = nil
                            }
                            let markedNow: Bool = {
                                guard let idx = finalInside, sentences.indices.contains(idx) else { return false }
                                return self.isSentenceMarked(episodeId: epId, sentenceIdx: sentences[idx].idx)
                            }()
                            MacNotchIslandController.shared.update(
                                source: .mpv,
                                mpvPid: self.resolvedActiveMPVPid,
                                progress: finalRatio,
                                hasSentence: finalHasSeg,
                                isLocked: self.mpvLiveLocked,
                                isSlow: self.mpvLiveSlow,
                                isPaused: self.mpvLivePaused,
                                isMarked: markedNow
                            )
                        }
                    } else if name == "pause", let paused = rawVal as? Bool {
                        Task { @MainActor [weak self] in
                            guard let self, self.mpvIPCObserverGeneration == gen else { return }
                            self.mpvLivePaused = paused
                            if paused {
                                self.mpvLastPlayingTickAt = nil
                                self.saveState()
                            } else {
                                self.mpvLastPlayingTickAt = ProcessInfo.processInfo.systemUptime
                            }
                            self.pushLiveNotchState(sentences: sentences)
                        }
                    } else if name == "speed", let spd = rawVal as? Double {
                        let slow = spd < 0.95
                        Task { @MainActor [weak self] in
                            guard let self, self.mpvIPCObserverGeneration == gen else { return }
                            self.mpvLiveSlow = slow
                            self.pushLiveNotchState(sentences: sentences)
                        }
                    } else if name == "user-data/ep-locked", let locked = rawVal as? Bool {
                        Task { @MainActor [weak self] in
                            guard let self, self.mpvIPCObserverGeneration == gen else { return }
                            self.mpvLiveLocked = locked
                            self.pushLiveNotchState(sentences: sentences)
                        }
                    } else if name == "user-data/ep-mark-event", let rawStr = rawVal as? String {
                        let parts = rawStr.split(separator: ":")
                        if parts.count >= 2, let idx0 = Int(parts[1]) {
                            let shouldMark = (parts[0] == "mark")
                            Task { @MainActor [weak self] in
                                guard let self, self.mpvIPCObserverGeneration == gen,
                                      let poolId = self.activeMPVPoolId
                                else { return }
                                let targetIdx: Int? = {
                                    if sentences.indices.contains(idx0) { return idx0 }
                                    return SentenceEngine.replayTargetIndex(at: self.mpvLivePos, pendingTargetIndex: nil, in: sentences)
                                }()
                                if let tIdx = targetIdx, sentences.indices.contains(tIdx) {
                                    self.setSentenceMarked(
                                        poolId: poolId,
                                        episode: curEpisode,
                                        sentence: sentences[tIdx],
                                        marked: shouldMark
                                    )
                                    self.pushLiveNotchState(sentences: sentences)
                                }
                            }
                        }
                    } else if name == "user-data/ep-sub-viewed", let rawStr = rawVal as? String {
                        let parts = rawStr.split(separator: ":")
                        if let first = parts.first, let idx0 = Int(first), idx0 >= 0 {
                            Task { @MainActor [weak self] in
                                guard let self, self.mpvIPCObserverGeneration == gen,
                                      let poolId = self.activeMPVPoolId
                                else { return }
                                self.recordSubtitleViewed(poolId: poolId, episode: curEpisode, sentenceIdx: idx0)
                            }
                        }
                    }
                }
            }

            close(activeFd)
            Task { @MainActor [weak self] in
                guard let self, self.mpvIPCObserverGeneration == gen else { return }
                if self.mpvIPCObserverFd == activeFd {
                    self.mpvIPCObserverFd = -1
                }
                // If we were reattached to a surviving mpv PID (activeMPVProcess == nil) and it exited, clean up cleanly!
                if self.activeMPVProcess == nil,
                   let pid = self.activeMPVPid,
                   kill(pid, 0) != 0 {
                    self.stopMPVRightShiftMonitor()
                    MacNotchIslandController.shared.deactivate(source: .mpv)
                    self.syncActiveMPVProgress()
                    self.mpvSyncTimer?.invalidate()
                    self.mpvSyncTimer = nil
                    self.activeMPVPid = nil
                    if let sock = self.activeMPVIPCSocketURL {
                        try? FileManager.default.removeItem(at: sock)
                    }
                    self.activeMPVIPCSocketURL = nil
                    self.clearPersistedMPVRecord()
                }
            }
        }
    }

    private func pushLiveNotchState(sentences: [SentenceSegment]) {
        var ratio: Double = 0
        var hasSeg = false
        var markedNow = false
        if !sentences.isEmpty,
           let inside = SentenceEngine.context(at: mpvLivePos, in: sentences).insideIndex,
           sentences.indices.contains(inside) {
            let seg = sentences[inside]
            let dur = max(0.15, seg.end - seg.start)
            ratio = max(0.0, min(1.0, (mpvLivePos - seg.start) / dur))
            hasSeg = true
            if let epId = activeMPVEpisode?.id {
                markedNow = isSentenceMarked(episodeId: epId, sentenceIdx: seg.idx)
            }
        }
        MacNotchIslandController.shared.update(
            source: .mpv,
            mpvPid: resolvedActiveMPVPid,
            progress: ratio,
            hasSentence: hasSeg,
            isLocked: mpvLiveLocked,
            isSlow: mpvLiveSlow,
            isPaused: mpvLivePaused,
            isMarked: markedNow
        )
    }

    private func stopMPVIPCObserver() {
        mpvIPCObserverGeneration += 1
        mpvLastPlayingTickAt = nil
        if mpvIPCObserverFd >= 0 {
            let fd = mpvIPCObserverFd
            mpvIPCObserverFd = -1
            shutdown(fd, SHUT_RDWR)
            close(fd)
        }
    }

    private func syncActiveMPVProgress() {
        guard let poolId = activeMPVPoolId,
              let ep = activeMPVEpisode,
              let eventsURL = activeMPVEventsURL,
              let content = try? String(contentsOf: eventsURL, encoding: .utf8)
        else { return }

        struct MPVEvent: Decodable {
            let type: String?
            let timePos: Double?
            let pos: Double?
            let sentenceIdx: Int?

            enum CodingKeys: String, CodingKey {
                case type
                case timePos = "time_pos"
                case pos
                case sentenceIdx = "sentence_idx"
            }
        }

        let lines = content.components(separatedBy: .newlines).filter { !$0.isEmpty }
        guard lines.count > activeMPVParsedLines else { return }

        var latestPos: Double? = nil
        var unresolvedReplays = 0
        var replayedSentenceIndices: [Int] = []
        var newSubViewed: [Int] = []
        let decoder = JSONDecoder()

        for line in lines[activeMPVParsedLines...] {
            guard let data = line.data(using: .utf8),
                  let ev = try? decoder.decode(MPVEvent.self, from: data)
            else { continue }
            let eventPos = ev.timePos ?? ev.pos
            if let p = eventPos, p.isFinite, p > 0.5 {
                latestPos = p
            }
            if ev.type == "replay" || ev.type == "prev_sentence" {
                if let sIdx = ev.sentenceIdx, ep.sentences.indices.contains(sIdx) {
                    replayedSentenceIndices.append(sIdx)
                } else if let p = eventPos,
                          p.isFinite,
                          let resolvedIdx = SentenceEngine.replayTargetIndex(at: p, pendingTargetIndex: nil, in: ep.sentences),
                          ep.sentences.indices.contains(resolvedIdx) {
                    replayedSentenceIndices.append(resolvedIdx)
                } else {
                    unresolvedReplays += 1
                }
            } else if ev.type == "sub_viewed", let sIdx = ev.sentenceIdx, sIdx >= 0 {
                newSubViewed.append(sIdx)
            }
        }
        activeMPVParsedLines = lines.count

        if let pos = latestPos {
            updatePlaybackPosition(poolId: poolId, episode: ep, positionSec: pos)
        }
        for sIdx in newSubViewed {
            recordSubtitleViewed(poolId: poolId, episode: ep, sentenceIdx: sIdx)
        }
        for sIdx in replayedSentenceIndices {
            recordReplay(poolId: poolId, episode: ep, sentence: ep.sentences[sIdx])
        }
        if unresolvedReplays > 0 {
            var prog = progress(for: ep, poolId: poolId)
            prog.replayCount += unresolvedReplays
            prog.lastWatchedAt = Date()
            state.episodeProgress[ep.id] = prog
            saveState()
        }
    }

    func launchInMPV(
        poolId: String,
        episode: EpisodeManifest,
        startAt: Double? = nil,
        clipEnd: Double? = nil,
        loopClip: Bool = false,
        isFeedMode: Bool = false
    ) -> Bool {
        guard let info = mediaMap[episode.id], FileManager.default.fileExists(atPath: info.videoURL.path) else {
            return false
        }
        let mpvCandidates = ["/opt/homebrew/bin/mpv", "/usr/local/bin/mpv"]
        guard let mpvPath = mpvCandidates.first(where: { FileManager.default.isExecutableFile(atPath: $0) }) else {
            return false
        }

        if !isFeedMode {
            self.activeFeedPoolId = nil
            self.activeFeedClips = []
            self.activeFeedClipIndex = nil
        }

        // Single-player rule: stop any native AVPlayer AND cleanly close every previous mpv window (saving its progress first!)
        NotificationCenter.default.post(name: .macStopNativePlayers, object: nil)
        stopActiveMPV()

        // Resume from saved position automatically when startAt is nil!
        let savedPos = progress(for: episode, poolId: poolId).lastPositionSec
        let effectiveStart: Double
        if let explicit = startAt {
            effectiveStart = max(0, explicit)
        } else if savedPos > 1.0 && (episode.durationSec <= 5 || savedPos < episode.durationSec - 5.0) {
            effectiveStart = savedPos
        } else {
            effectiveStart = 0
        }

        markEpisodeVisited(poolId: poolId, episode: episode)

        let eventsDir = appDataDirURL.appendingPathComponent("mac-mpv-events", isDirectory: true)
        try? FileManager.default.createDirectory(at: eventsDir, withIntermediateDirectories: true)
        let eventsURL = eventsDir.appendingPathComponent("\(episode.id)-\(Int(Date().timeIntervalSince1970)).jsonl")
        try? "".write(to: eventsURL, atomically: true, encoding: .utf8)

        let ipcSocketURL = URL(fileURLWithPath: "/tmp/english-player-mpv-\(UUID().uuidString.prefix(8)).sock")
        try? FileManager.default.removeItem(at: ipcSocketURL)

        var args: [String] = [
            info.videoURL.path,
            "--force-window=yes",
            "--keep-open=yes",
            "--no-osc",
            "--input-ipc-server=\(ipcSocketURL.path)",
            "--hwdec=videotoolbox-copy",
            "--ao=coreaudio,avfoundation",
            "--audio-channels=stereo",
            "--audio-format=float",
            "--cache=yes",
            "--demuxer-seekable-cache=yes",
            "--demuxer-max-bytes=250MiB",
            "--demuxer-max-back-bytes=200MiB",
            "--hr-seek=yes",
            "--hr-seek-framedrop=yes",
            "--volume=100",
            "--sid=no",
            "--sub-auto=no",
            "--no-sub-visibility",
            "--osd-font=Hiragino Sans GB",
            "--sub-font=Hiragino Sans GB",
        ]
        if isFeedMode {
            // Prevent macOS Three-Finger Drag on video canvas from dragging the mpv window so 3-finger UP/DOWN switches feed clips cleanly
            args.append("--no-window-dragging")
        }
        if effectiveStart > 0.5 {
            args.append(String(format: "--start=%.2f", effectiveStart))
        }
        let luaScript = projectRootURL.appendingPathComponent("tools/player.lua")
        if FileManager.default.fileExists(atPath: luaScript.path) {
            args.append("--script=\(luaScript.path)")
        }
        var resolvedSegPath: String? = nil
        if let seg = info.segmentsURL, FileManager.default.fileExists(atPath: seg.path) {
            resolvedSegPath = seg.path
        } else if !episode.sentences.isEmpty {
            let segDir = appDataDirURL.appendingPathComponent("mac-segments", isDirectory: true)
            try? FileManager.default.createDirectory(at: segDir, withIntermediateDirectories: true)
            let outURL = segDir.appendingPathComponent("\(episode.id).segments.json")
            struct SegDump: Encodable { let sentences: [SentenceSegment] }
            if let data = try? JSONEncoder().encode(SegDump(sentences: episode.sentences)) {
                try? data.write(to: outURL, options: .atomic)
                resolvedSegPath = outURL.path
            }
        }
        var scriptOpts: [String] = [
            "player-events_file=\(eventsURL.path)",
            "player-hide_top_bar=yes",
            "player-minimal_osc=yes",
        ]
        if let segPath = resolvedSegPath {
            scriptOpts.append("player-segments_file=\(segPath)")
        }
        if loopClip, let cEnd = clipEnd, cEnd > effectiveStart + 0.5 {
            scriptOpts.append(String(format: "player-clip_start=%.2f", effectiveStart))
            scriptOpts.append(String(format: "player-clip_end=%.2f", cEnd))
            scriptOpts.append("player-clip_loop=yes")
        }
        args.append("--script-opts=\(scriptOpts.joined(separator: ","))")

        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: mpvPath)
        proc.arguments = args
        proc.terminationHandler = { [weak self] finishedProc in
            Task { @MainActor in
                guard let self, self.activeMPVProcess === finishedProc else { return }
                self.stopMPVIPCObserver()
                self.stopMPVRightShiftMonitor()
                MacNotchIslandController.shared.deactivate(source: .mpv)
                self.syncActiveMPVProgress()
                self.flushActiveFeedClipCleanPassIfEligible()
                self.mpvSyncTimer?.invalidate()
                self.mpvSyncTimer = nil
                self.activeMPVProcess = nil
                self.activeMPVPid = nil
                if let sock = self.activeMPVIPCSocketURL {
                    try? FileManager.default.removeItem(at: sock)
                }
                self.activeMPVIPCSocketURL = nil
                self.clearPersistedMPVRecord()
            }
        }
        do {
            try proc.run()
            self.activeMPVProcess = proc
            self.activeMPVPid = proc.processIdentifier
            self.activeMPVPoolId = poolId
            self.activeMPVEpisode = episode
            self.activeMPVEventsURL = eventsURL
            self.activeMPVIPCSocketURL = ipcSocketURL
            self.activeMPVParsedLines = 0
            self.startMPVRightShiftMonitor()
            self.startMPVIPCObserver(socketPath: ipcSocketURL.path, episode: episode)
            self.writePersistedMPVRecord(ActiveMPVRecord(
                pid: proc.processIdentifier,
                poolId: poolId,
                episodeId: episode.id,
                eventsPath: eventsURL.path,
                ipcSocketPath: ipcSocketURL.path
            ))
            self.mpvSyncTimer?.invalidate()
            self.mpvSyncTimer = Timer.scheduledTimer(withTimeInterval: 3.0, repeats: true) { [weak self] _ in
                Task { @MainActor in
                    self?.syncActiveMPVProgress()
                }
            }
            return true
        } catch {
            return false
        }
    }
}
