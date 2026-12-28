import Foundation
import AppKit
import AVFoundation
import MediaPlayer

@MainActor
final class MacPlayerController: ObservableObject {
    let player = AVPlayer()

    @Published private(set) var currentTime: Double = 0
    @Published private(set) var duration: Double = 0
    @Published private(set) var isPlaying: Bool = false
    @Published private(set) var playbackRate: Float = 1.0
    @Published private(set) var isSlowReplaying: Bool = false
    @Published private(set) var videoAspectRatio: CGFloat = 16.0 / 9.0

    @Published private(set) var currentSentenceIndex: Int? = nil
    @Published private(set) var activeSentence: SentenceSegment? = nil
    @Published private(set) var englishUnlocked: Bool = false
    @Published private(set) var englishVisible: Bool = false
    @Published private(set) var chineseUnlocked: Bool = false
    @Published private(set) var chineseVisible: Bool = false
    @Published private(set) var blindListenCount: Int = 0
    @Published private(set) var isCurrentMarked: Bool = false
    @Published private(set) var lockedSentenceIndex: Int? = nil
    var isSentenceLocked: Bool { lockedSentenceIndex != nil }

    @Published private(set) var toastText: String? = nil
    @Published private(set) var errorText: String? = nil
    @Published private(set) var episode: EpisodeManifest? = nil
    @Published private(set) var poolId: String = ""

    // Optional single-clip loop boundaries (used by TodayFeed mode)
    @Published private(set) var activeClip: FeedClip? = nil
    @Published private(set) var clipLoopCount: Int = 0

    private var sentences: [SentenceSegment] = []
    private let unlockEngine = ProgressiveUnlockEngine(autoRevealOnUnlock: true)
    private var slowReplayEndSec: Double? = nil
    private var lastLockLoopAt: TimeInterval = 0
    private var lastClipLoopAt: TimeInterval = 0
    private var baseSpeed: Float = 1.0
    private var timeObserverToken: Any? = nil
    private var endObserverToken: NSObjectProtocol? = nil
    private var toastTask: Task<Void, Never>? = nil
    private var lastSavedAt: TimeInterval = 0
    private var loadedFilePath: String? = nil
    private var seekGeneration: Int = 0
    private var isSeeking: Bool = false
    private weak var store: MacLibraryStore?
    private let instanceId = UUID()
    private var stopNativeObserver: NSObjectProtocol? = nil

    init() {
        player.automaticallyWaitsToMinimizeStalling = false
        configureRemoteCommands()
        stopNativeObserver = NotificationCenter.default.addObserver(
            forName: .macStopNativePlayers,
            object: nil,
            queue: .main
        ) { [weak self] note in
            Task { @MainActor in
                guard let self else { return }
                if let senderId = note.object as? UUID, senderId == self.instanceId {
                    return
                }
                if self.isPlaying || self.player.rate > 0 {
                    self.pause()
                }
            }
        }
    }

    deinit {
        if let obs = stopNativeObserver {
            NotificationCenter.default.removeObserver(obs)
        }
        if let endObs = endObserverToken {
            NotificationCenter.default.removeObserver(endObs)
        }
    }

    func tearDown() {
        MacNotchIslandController.shared.deactivate(source: .native)
        savePositionNow()
        if let obs = stopNativeObserver {
            NotificationCenter.default.removeObserver(obs)
            stopNativeObserver = nil
        }
        if let token = timeObserverToken {
            player.removeTimeObserver(token)
            timeObserverToken = nil
        }
        if let endObs = endObserverToken {
            NotificationCenter.default.removeObserver(endObs)
            endObserverToken = nil
        }
        player.pause()
        player.replaceCurrentItem(with: nil)
        loadedFilePath = nil
        isPlaying = false
        MPNowPlayingInfoCenter.default().nowPlayingInfo = nil
    }

    private func configureRemoteCommands() {
        let center = MPRemoteCommandCenter.shared()
        center.playCommand.removeTarget(nil)
        center.pauseCommand.removeTarget(nil)
        center.togglePlayPauseCommand.removeTarget(nil)
        center.previousTrackCommand.removeTarget(nil)
        center.nextTrackCommand.removeTarget(nil)

        center.playCommand.addTarget { [weak self] _ in
            Task { @MainActor in self?.play() }
            return .success
        }
        center.pauseCommand.addTarget { [weak self] _ in
            Task { @MainActor in self?.pause() }
            return .success
        }
        center.togglePlayPauseCommand.addTarget { [weak self] _ in
            Task { @MainActor in self?.togglePlayPause() }
            return .success
        }
        center.previousTrackCommand.addTarget { [weak self] _ in
            Task { @MainActor in self?.replayCurrentSentence() }
            return .success
        }
        center.nextTrackCommand.addTarget { [weak self] _ in
            Task { @MainActor in self?.nextSentence() }
            return .success
        }
    }

    private func updateNowPlaying() {
        guard let ep = episode else { return }
        var info: [String: Any] = [
            MPMediaItemPropertyTitle: "\(ep.code) · \(ep.title)",
            MPMediaItemPropertyArtist: activeClip != nil ? "English Player · 今日精听" : "English Player · 纯英精听",
            MPMediaItemPropertyPlaybackDuration: activeClip?.duration ?? duration,
            MPNowPlayingInfoPropertyElapsedPlaybackTime: activeClip.map { max(0, currentTime - $0.startSec) } ?? currentTime,
            MPNowPlayingInfoPropertyPlaybackRate: isPlaying ? Double(playbackRate) : 0.0
        ]
        if let thumb = store?.thumbnails[ep.id] {
            info[MPMediaItemPropertyArtwork] = MPMediaItemArtwork(boundsSize: thumb.size) { _ in thumb }
        }
        MPNowPlayingInfoCenter.default().nowPlayingInfo = info
    }

    // MARK: - Loading Episodes & Feed Clips

    func loadEpisode(poolId: String, episode: EpisodeManifest, startAt: Double? = nil, store: MacLibraryStore) {
        self.store = store
        if self.activeClip == nil && self.episode?.id == episode.id && self.poolId == poolId && self.player.currentItem != nil && startAt == nil {
            if !isPlaying { play() }
            return
        }
        savePositionNow()
        self.activeClip = nil
        self.clipLoopCount = 0

        let resumePos = startAt ?? store.progress(for: episode, poolId: poolId).lastPositionSec
        let safeStart = (episode.durationSec > 5 && resumePos >= episode.durationSec - 3) ? 0 : resumePos
        loadMedia(poolId: poolId, episode: episode, startAt: safeStart, store: store, autoPlay: true)
    }

    func loadClip(_ clip: FeedClip, startAt: Double? = nil, store: MacLibraryStore, autoPlay: Bool = true) {
        self.store = store
        if self.activeClip?.id == clip.id && self.loadedFilePath != nil {
            if autoPlay && !isPlaying { play() }
            return
        }
        savePositionNow()
        self.activeClip = clip
        self.clipLoopCount = 0

        let targetStart: Double
        if let resume = startAt, resume >= clip.startSec && resume < clip.endSec - 0.6 {
            targetStart = resume
        } else {
            targetStart = max(0, clip.startSec)
        }
        store.saveFeedCheckpoint(poolId: clip.poolId, clipId: clip.id, positionSec: targetStart)
        loadMedia(poolId: clip.poolId, episode: clip.episode, startAt: targetStart, store: store, autoPlay: autoPlay)
    }

    private func loadMedia(poolId: String, episode: EpisodeManifest, startAt: Double, store: MacLibraryStore, autoPlay: Bool) {
        self.poolId = poolId
        self.episode = episode
        self.sentences = episode.sentences
        self.duration = episode.durationSec
        self.videoAspectRatio = store.aspectRatio(for: episode)
        self.isSlowReplaying = false
        self.slowReplayEndSec = nil
        self.lockedSentenceIndex = nil
        self.lastLockLoopAt = 0
        self.unlockEngine.reset()

        guard let info = store.media(for: episode),
              FileManager.default.fileExists(atPath: info.videoURL.path) else {
            player.pause()
            isPlaying = false
            errorText = "本地未找到视频文件：\(episode.video)"
            return
        }

        if !info.isNativePlayable {
            player.pause()
            isPlaying = false
            errorText = "MKV_USE_MPV"
            return
        }
        errorText = nil

        // Single-player rule: close any running mpv and pause other native players
        store.stopActiveMPV()
        NotificationCenter.default.post(name: .macStopNativePlayers, object: instanceId)

        if activeClip == nil {
            store.markEpisodeVisited(poolId: poolId, episode: episode)
        }

        let needReplace = (loadedFilePath != info.videoURL.path) || (player.currentItem == nil)
        if needReplace {
            if let token = timeObserverToken {
                player.removeTimeObserver(token)
                timeObserverToken = nil
            }
            if let endObs = endObserverToken {
                NotificationCenter.default.removeObserver(endObs)
                endObserverToken = nil
            }
            let item = AVPlayerItem(url: info.videoURL)
            player.replaceCurrentItem(with: item)
            loadedFilePath = info.videoURL.path
            installTimeObserver()
            installEndObserver(for: item)
            detectAspectRatio(for: info.videoURL, expectedEpisodeId: episode.id)
        }

        let cmStart = CMTime(seconds: max(0, startAt), preferredTimescale: 600)
        player.seek(to: cmStart, toleranceBefore: .zero, toleranceAfter: .zero) { [weak self] finished in
            guard finished else { return }
            Task { @MainActor in
                guard let self else { return }
                self.currentTime = max(0, startAt)
                self.syncState(now: ProcessInfo.processInfo.systemUptime)
                if autoPlay {
                    self.play()
                }
            }
        }
    }

    private func detectAspectRatio(for url: URL, expectedEpisodeId: String) {
        let asset = AVURLAsset(url: url)
        Task { [weak self] in
            guard let tracks = try? await asset.loadTracks(withMediaType: .video),
                  let track = tracks.first,
                  let natural = try? await track.load(.naturalSize),
                  let transform = try? await track.load(.preferredTransform)
            else { return }
            let transformed = natural.applying(transform)
            let w = abs(transformed.width)
            let h = abs(transformed.height)
            guard h > 1, w > 1 else { return }
            let ratio = CGFloat(w / h)
            guard ratio.isFinite, ratio > 0.3, ratio < 4.0 else { return }
            guard let self, self.episode?.id == expectedEpisodeId else { return }
            self.videoAspectRatio = ratio
        }
    }

    private func installTimeObserver() {
        let interval = CMTime(seconds: 1.0 / 30.0, preferredTimescale: 600)
        timeObserverToken = player.addPeriodicTimeObserver(forInterval: interval, queue: .main) { [weak self] time in
            Task { @MainActor in
                self?.handleTick(time: time)
            }
        }
    }

    private func installEndObserver(for item: AVPlayerItem) {
        endObserverToken = NotificationCenter.default.addObserver(
            forName: .AVPlayerItemDidPlayToEndTime,
            object: item,
            queue: .main
        ) { [weak self] _ in
            Task { @MainActor in
                self?.handleEpisodeEnded()
            }
        }
    }

    private var effectiveRate: Float {
        isSlowReplaying ? 0.75 : baseSpeed
    }

    private func handleEpisodeEnded() {
        let now = ProcessInfo.processInfo.systemUptime
        if let lockIdx = lockedSentenceIndex, sentences.indices.contains(lockIdx) {
            lastLockLoopAt = now
            let lseg = sentences[lockIdx]
            _ = unlockEngine.handleExplicitSeek(to: lockIdx, isReplay: true, isPreviousJump: false, now: now)
            if let ep = episode { store?.recordReplay(poolId: poolId, episode: ep, sentence: lseg) }
            seekToSentence(lockIdx, rate: effectiveRate)
            syncState(now: now)
            return
        }

        if let clip = activeClip {
            clipLoopCount += 1
            let cm = CMTime(seconds: max(0, clip.startSec), preferredTimescale: 600)
            player.seek(to: cm, toleranceBefore: .zero, toleranceAfter: .zero) { [weak self] _ in
                Task { @MainActor in self?.play() }
            }
            return
        }

        guard let store, let currentEp = episode else {
            isPlaying = false
            return
        }
        store.updatePlaybackPosition(poolId: poolId, episode: currentEp, positionSec: max(duration, currentEp.durationSec))

        guard let pool = store.pools.first(where: { $0.id == poolId }),
              let idx = pool.episodes.firstIndex(where: { $0.id == currentEp.id })
        else {
            isPlaying = false
            return
        }
        let nextEpisodes = pool.episodes.dropFirst(idx + 1)
        if let nextEp = nextEpisodes.first(where: { store.hasLocalVideo(for: $0) && store.isNativePlayable(for: $0) }) {
            loadEpisode(poolId: poolId, episode: nextEp, startAt: 0, store: store)
            showToast("自动播放下一集 · \(nextEp.code)", duration: 2.2)
        } else {
            isPlaying = false
            updateNowPlaying()
            showToast("本季全部章节已播完", duration: 2.4)
        }
    }

    private func handleTick(time: CMTime) {
        if isSeeking { return }
        let sec = time.seconds
        guard sec.isFinite else { return }
        currentTime = sec
        isPlaying = player.rate > 0.01

        if let itemDur = player.currentItem?.duration.seconds, itemDur.isFinite, itemDur > 0 {
            duration = itemDur
        }

        let now = ProcessInfo.processInfo.systemUptime

        // Single-sentence AB loop lock (trigger tightly at sentence end with zero overshoot)
        if let lockIdx = lockedSentenceIndex,
           sentences.indices.contains(lockIdx),
           isPlaying {
            let lseg = sentences[lockIdx]
            if sec >= lseg.end - 0.01 && (now - lastLockLoopAt) >= 0.20 {
                lastLockLoopAt = now
                seekToSentence(lockIdx, rate: effectiveRate)
                _ = unlockEngine.handleExplicitSeek(to: lockIdx, isReplay: true, isPreviousJump: false, now: now)
                if let ep = episode {
                    store?.recordReplay(poolId: poolId, episode: ep, sentence: lseg)
                }
                syncState(now: now)
                return
            }
        }

        // Seamless clip loop in TodayFeed mode (debounced so seek never self-cancels)
        if let clip = activeClip, sec >= clip.endSec && isPlaying && (now - lastClipLoopAt) >= 0.4 {
            lastClipLoopAt = now
            clipLoopCount += 1
            let cm = CMTime(seconds: max(0, clip.startSec), preferredTimescale: 600)
            player.seek(to: cm, toleranceBefore: .zero, toleranceAfter: .zero) { [weak self] finished in
                guard finished else { return }
                Task { @MainActor in
                    guard let self else { return }
                    self.currentTime = max(0, clip.startSec)
                    self.syncState(now: ProcessInfo.processInfo.systemUptime)
                    self.player.playImmediately(atRate: self.effectiveRate)
                }
            }
            return
        }

        _ = unlockEngine.handlePlaybackTick(
            timePos: sec,
            isPaused: !isPlaying,
            sentences: sentences,
            now: now
        )

        syncState(now: now)

        if (now - lastSavedAt) >= 3.0 {
            lastSavedAt = now
            savePositionNow()
        }
    }

    private func syncState(now: TimeInterval) {
        let liveInsideIdx = SentenceEngine.context(at: currentTime, in: sentences).insideIndex
        let pending = unlockEngine.activePendingSeekIndex(now: now)
        let activeIdx = pending ?? liveInsideIdx ?? unlockEngine.activeIndex

        currentSentenceIndex = activeIdx
        if let idx = activeIdx, sentences.indices.contains(idx) {
            let seg = sentences[idx]
            activeSentence = seg
            let st = unlockEngine.state(for: idx)
            let isAuto = seg.autoShow
            englishUnlocked = isAuto || st.enUnlocked
            englishVisible = isAuto || st.enVisible
            chineseUnlocked = isAuto || st.zhUnlocked
            chineseVisible = isAuto || st.zhVisible
            blindListenCount = unlockEngine.recentListenCount(for: idx, now: now)
            if let ep = episode {
                isCurrentMarked = store?.isSentenceMarked(episodeId: ep.id, sentenceIdx: seg.idx) ?? false
            }
        } else {
            activeSentence = nil
            englishUnlocked = false
            englishVisible = false
            chineseUnlocked = false
            chineseVisible = false
            blindListenCount = 0
            isCurrentMarked = false
        }

        if errorText == nil && loadedFilePath != nil {
            if let inside = liveInsideIdx, sentences.indices.contains(inside) {
                let seg = sentences[inside]
                let dur = max(0.15, seg.end - seg.start)
                let ratio = max(0.0, min(1.0, (currentTime - seg.start) / dur))
                MacNotchIslandController.shared.update(
                    source: .native,
                    progress: ratio,
                    hasSentence: true,
                    isLocked: isSentenceLocked,
                    isSlow: isSlowReplaying,
                    isPaused: !isPlaying
                )
            } else {
                MacNotchIslandController.shared.update(
                    source: .native,
                    progress: 0,
                    hasSentence: false,
                    isLocked: isSentenceLocked,
                    isSlow: isSlowReplaying,
                    isPaused: !isPlaying
                )
            }
        }
    }

    // MARK: - Playback & Sentence Controls

    func play() {
        if store?.hasTrackedMPV == true {
            store?.stopActiveMPV()
        }
        NotificationCenter.default.post(name: .macStopNativePlayers, object: instanceId)
        configureRemoteCommands()
        let rate = isSlowReplaying ? Float(0.75) : baseSpeed
        playbackRate = rate
        player.playImmediately(atRate: rate)
        isPlaying = true
        updateNowPlaying()
    }

    func pause() {
        player.pause()
        isPlaying = false
        savePositionNow()
        updateNowPlaying()
        syncState(now: ProcessInfo.processInfo.systemUptime)
    }

    func togglePlayPause() {
        if isPlaying { pause() } else { play() }
    }

    func cycleBaseSpeed() {
        let speeds: [Float] = [1.0, 0.9, 0.8, 1.15]
        let idx = speeds.firstIndex(where: { abs($0 - baseSpeed) < 0.02 }) ?? 0
        baseSpeed = speeds[(idx + 1) % speeds.count]
        isSlowReplaying = false
        slowReplayEndSec = nil
        playbackRate = baseSpeed
        if isPlaying { player.rate = baseSpeed }
        showToast(String(format: "播放速度 %.2gx", baseSpeed), duration: 1.4)
    }

    func seek(to seconds: Double) {
        lockedSentenceIndex = nil
        let clamped = max(0, min(duration > 0 ? duration : seconds, seconds))
        let cm = CMTime(seconds: clamped, preferredTimescale: 600)
        let tol = CMTime(seconds: 0.05, preferredTimescale: 600)
        player.seek(to: cm, toleranceBefore: tol, toleranceAfter: tol)
        currentTime = clamped
    }

    func replayCurrentSentence() {
        let now = ProcessInfo.processInfo.systemUptime
        let pending = unlockEngine.activePendingSeekIndex(now: now)
        guard let idx = SentenceEngine.replayTargetIndex(at: currentTime, pendingTargetIndex: pending, in: sentences) else { return }
        playbackRate = effectiveRate

        _ = unlockEngine.handleExplicitSeek(to: idx, isReplay: true, isPreviousJump: false, now: now)
        if let ep = episode { store?.recordReplay(poolId: poolId, episode: ep, sentence: sentences[idx]) }
        seekToSentence(idx, rate: effectiveRate)
        syncState(now: now)
    }

    /// Persistent 0.75x slow-speed toggle (K to enable, K again to cancel). Pure state indicator, no pop-up toasts!
    func toggleSlowMode() {
        if isSlowReplaying {
            isSlowReplaying = false
            slowReplayEndSec = nil
            playbackRate = baseSpeed
            if isPlaying {
                player.rate = baseSpeed
            }
            updateNowPlaying()
            syncState(now: ProcessInfo.processInfo.systemUptime)
        } else {
            isSlowReplaying = true
            slowReplayEndSec = nil
            playbackRate = 0.75
            if isPlaying {
                player.rate = 0.75
            } else {
                play()
            }
            updateNowPlaying()
            syncState(now: ProcessInfo.processInfo.systemUptime)
        }
    }

    func previousSentence() {
        let now = ProcessInfo.processInfo.systemUptime
        let pending = unlockEngine.activePendingSeekIndex(now: now)
        guard let idx = SentenceEngine.previousTargetIndex(at: currentTime, pendingTargetIndex: pending, in: sentences) else {
            return
        }
        if lockedSentenceIndex != nil {
            lockedSentenceIndex = idx
            lastLockLoopAt = now
        }
        playbackRate = effectiveRate

        _ = unlockEngine.handleExplicitSeek(to: idx, isReplay: false, isPreviousJump: true, now: now)
        seekToSentence(idx, rate: effectiveRate)
        syncState(now: now)
    }

    func nextSentence() {
        let now = ProcessInfo.processInfo.systemUptime
        let pending = unlockEngine.activePendingSeekIndex(now: now)
        guard let idx = SentenceEngine.nextTargetIndex(at: currentTime, pendingTargetIndex: pending, in: sentences) else {
            return
        }
        if lockedSentenceIndex != nil {
            lockedSentenceIndex = idx
            lastLockLoopAt = now
        }
        playbackRate = effectiveRate

        _ = unlockEngine.handleExplicitSeek(to: idx, isReplay: false, isPreviousJump: false, now: now)
        seekToSentence(idx, rate: effectiveRate)
        syncState(now: now)
    }

    func toggleSentenceLock() {
        let now = ProcessInfo.processInfo.systemUptime
        if lockedSentenceIndex != nil {
            lockedSentenceIndex = nil
            syncState(now: now)
            return
        }
        let pending = unlockEngine.activePendingSeekIndex(now: now)
        guard let idx = SentenceEngine.replayTargetIndex(at: currentTime, pendingTargetIndex: pending, in: sentences),
              sentences.indices.contains(idx)
        else { return }
        lockedSentenceIndex = idx
        lastLockLoopAt = now
        playbackRate = effectiveRate
        _ = unlockEngine.handleExplicitSeek(to: idx, isReplay: true, isPreviousJump: false, now: now)
        if let ep = episode { store?.recordReplay(poolId: poolId, episode: ep, sentence: sentences[idx]) }
        seekToSentence(idx, rate: effectiveRate)
        syncState(now: now)
    }

    func toggleAllUnlockedSubtitles() {
        let now = ProcessInfo.processInfo.systemUptime
        let pending = unlockEngine.activePendingSeekIndex(now: now)
        guard let idx = SentenceEngine.replayTargetIndex(at: currentTime, pendingTargetIndex: pending, in: sentences) else {
            return
        }
        _ = unlockEngine.toggleAllUnlocked(for: idx, now: now)
        syncState(now: now)
    }

    func toggleMarkCurrentSentence() {
        let now = ProcessInfo.processInfo.systemUptime
        let pending = unlockEngine.activePendingSeekIndex(now: now)
        guard let ep = episode,
              let idx = SentenceEngine.replayTargetIndex(at: currentTime, pendingTargetIndex: pending, in: sentences),
              sentences.indices.contains(idx),
              let store
        else { return }
        let marked = store.toggleMark(poolId: poolId, episode: ep, sentence: sentences[idx])
        isCurrentMarked = marked
    }

    func switchEpisode(delta: Int) {
        guard let store, let currentEp = episode,
              let pool = store.pools.first(where: { $0.id == poolId }),
              let idx = pool.episodes.firstIndex(where: { $0.id == currentEp.id })
        else { return }
        let nextIdx = idx + delta
        guard pool.episodes.indices.contains(nextIdx) else {
            showToast(delta > 0 ? "已是最后一集" : "已是第一集", duration: 1.2)
            return
        }
        let target = pool.episodes[nextIdx]
        if store.isNativePlayable(for: target) {
            loadEpisode(poolId: poolId, episode: target, startAt: nil, store: store)
        } else {
            _ = store.launchInMPV(poolId: poolId, episode: target, startAt: nil)
        }
    }

    private func seekToSentence(_ idx: Int, rate: Float) {
        let targetSec = SentenceEngine.seekPosition(for: idx, in: sentences)
        let cm = CMTime(seconds: targetSec, preferredTimescale: 600)
        seekGeneration += 1
        let gen = seekGeneration
        isSeeking = true
        currentTime = targetSec
        player.currentItem?.cancelPendingSeeks()
        player.seek(to: cm, toleranceBefore: .zero, toleranceAfter: .zero) { [weak self] finished in
            Task { @MainActor in
                guard let self, self.seekGeneration == gen else { return }
                self.isSeeking = false
                guard finished else { return }
                self.currentTime = targetSec
                self.player.playImmediately(atRate: rate)
                self.isPlaying = true
                self.updateNowPlaying()
            }
        }
    }

    func savePositionNow() {
        if let clip = activeClip, currentTime > 0 {
            store?.saveFeedCheckpoint(poolId: clip.poolId, clipId: clip.id, positionSec: currentTime)
            return
        }
        guard let ep = episode, currentTime > 0.5 else { return }
        store?.updatePlaybackPosition(poolId: poolId, episode: ep, positionSec: currentTime)
    }

    func showToast(_ message: String, duration: Double = 2.0) {
        toastTask?.cancel()
        toastText = message
        toastTask = Task {
            try? await Task.sleep(nanoseconds: UInt64(duration * 1_000_000_000))
            if !Task.isCancelled { toastText = nil }
        }
    }
}
