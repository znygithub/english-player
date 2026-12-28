import Foundation
import AVFoundation
import MediaPlayer
import UIKit

@MainActor
final class VideoPlayerController: ObservableObject {
    let player = AVPlayer()

    @Published private(set) var currentTime: Double = 0
    @Published private(set) var duration: Double = 0
    @Published private(set) var isPlaying: Bool = false
    @Published private(set) var playbackRate: Float = 1.0
    @Published private(set) var isSlowReplaying: Bool = false

    @Published private(set) var currentSentenceIndex: Int? = nil
    @Published private(set) var activeSentence: SentenceSegment? = nil
    @Published private(set) var liveSentenceProgress: Double = 0
    @Published private(set) var hasLiveSentence: Bool = false
    @Published private(set) var englishUnlocked: Bool = false
    @Published private(set) var englishVisible: Bool = false
    @Published private(set) var chineseUnlocked: Bool = false
    @Published private(set) var chineseVisible: Bool = false
    @Published private(set) var blindListenCount: Int = 0
    @Published private(set) var isCurrentMarked: Bool = false
    @Published private(set) var lockedSentenceIndex: Int? = nil
    var isSentenceLocked: Bool { lockedSentenceIndex != nil }

    @Published private(set) var toastText: String? = nil
    @Published private(set) var missingFileError: String? = nil

    // Continuous feed mode state
    @Published private(set) var feedClips: [FeedClip] = []
    @Published private(set) var feedClipIndex: Int = 0
    @Published private(set) var feedFinished: Bool = false
    var isFeedMode: Bool { !feedClips.isEmpty }

    private(set) var poolId: String = ""
    @Published private(set) var episode: EpisodeManifest? = nil
    @Published private(set) var videoAspectRatio: CGFloat? = nil
    private var sentences: [SentenceSegment] = []
    private let unlockEngine = ProgressiveUnlockEngine()
    private var lastLockLoopAt: TimeInterval = 0
    private var activeFeedClipEndSec: Double? = nil
    private var baseSpeed: Float = 1.0
    private var timeObserverToken: Any? = nil
    private var endObserverToken: NSObjectProtocol? = nil
    private var toastTask: Task<Void, Never>? = nil
    private var lastSavedPosAt: TimeInterval = 0
    private var lastAudioTickUptime: TimeInterval? = nil
    private var seekGeneration: Int = 0
    private var isSeeking: Bool = false
    private weak var store: LibraryStore?

    private let lightHaptic = UIImpactFeedbackGenerator(style: .light)
    private let mediumHaptic = UIImpactFeedbackGenerator(style: .medium)

    init() {
        player.automaticallyWaitsToMinimizeStalling = false
        player.audiovisualBackgroundPlaybackPolicy = .continuesIfPossible
        configureAudioSession()
        configureRemoteCommands()
        lightHaptic.prepare()
        mediumHaptic.prepare()
    }

    func tearDown() {
        savePositionNow()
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
        MPNowPlayingInfoCenter.default().nowPlayingInfo = nil
    }

    private func configureAudioSession() {
        do {
            let session = AVAudioSession.sharedInstance()
            // Note: .playback natively supports background audio, Bluetooth A2DP, AirPods, and AirPlay.
            // Passing .allowBluetoothA2DP with .playback throws OSStatus -50 on iOS!
            try session.setCategory(.playback, mode: .default)
            try session.setActive(true)
        } catch {
            // Non-fatal in simulator
        }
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
        // On AirPods / Lock Screen: Previous Track replays the current sentence (highest-frequency learning action!)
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
            MPMediaItemPropertyArtist: isFeedMode ? "English Player · 今日复习 (\(feedClipIndex + 1)/\(feedClips.count))" : "English Player · 纯英精听",
            MPMediaItemPropertyPlaybackDuration: duration,
            MPNowPlayingInfoPropertyElapsedPlaybackTime: currentTime,
            MPNowPlayingInfoPropertyPlaybackRate: isPlaying ? Double(playbackRate) : 0.0
        ]
        if let thumb = store?.thumbnails[ep.id] {
            info[MPMediaItemPropertyArtwork] = MPMediaItemArtwork(boundsSize: thumb.size) { _ in thumb }
        }
        MPNowPlayingInfoCenter.default().nowPlayingInfo = info
    }

    // MARK: - Loading

    func load(mode: PlayerLaunchMode, store: LibraryStore) {
        self.store = store
        self.feedFinished = false

        switch mode {
        case .episode(let poolId, let ep, let startAt):
            self.feedClips = []
            self.feedClipIndex = 0
            self.activeFeedClipEndSec = nil
            let resumePos = startAt ?? store.progress(for: ep, poolId: poolId).lastPositionSec
            let safeStart = (ep.durationSec > 5 && resumePos >= ep.durationSec - 3) ? 0 : resumePos
            loadEpisode(poolId: poolId, episode: ep, startAt: safeStart, store: store)

        case .feed(_, let clips, let startIndex):
            self.feedClips = clips
            self.feedClipIndex = min(max(0, startIndex), max(0, clips.count - 1))
            loadCurrentFeedClip(store: store)
        }
    }

    func switchToEpisode(poolId: String, episode: EpisodeManifest, startAt: Double? = nil, store: LibraryStore) {
        self.store = store
        if self.episode?.id == episode.id && self.poolId == poolId && self.player.currentItem != nil {
            if !isPlaying { play() }
            return
        }
        savePositionNow()
        self.feedClips = []
        self.feedClipIndex = 0
        self.activeFeedClipEndSec = nil
        self.feedFinished = false
        let resumePos = startAt ?? store.progress(for: episode, poolId: poolId).lastPositionSec
        let safeStart = (episode.durationSec > 5 && resumePos >= episode.durationSec - 3) ? 0 : resumePos
        loadEpisode(poolId: poolId, episode: episode, startAt: safeStart, store: store)
    }

    private func loadCurrentFeedClip(store: LibraryStore) {
        guard feedClips.indices.contains(feedClipIndex) else {
            feedFinished = true
            pause()
            return
        }
        let clip = feedClips[feedClipIndex]
        activeFeedClipEndSec = clip.endSec
        loadEpisode(poolId: clip.poolId, episode: clip.episode, startAt: clip.startSec, store: store)
        showToast("今日复习 \(feedClipIndex + 1)/\(feedClips.count) · \(clip.episode.code) (\(clip.reasonLabel))", duration: 2.4)
    }

    private func loadEpisode(poolId: String, episode: EpisodeManifest, startAt: Double, store: LibraryStore) {
        self.poolId = poolId
        self.episode = episode
        self.videoAspectRatio = store.aspectRatio(for: episode)
        self.sentences = episode.sentences
        self.duration = episode.durationSec
        self.lockedSentenceIndex = nil
        self.lastLockLoopAt = 0
        self.unlockEngine.reset()

        let url = store.videoURL(for: episode, in: poolId)
        guard FileManager.default.fileExists(atPath: url.path) else {
            player.pause()
            isPlaying = false
            missingFileError = "本地未找到视频文件：\(episode.video)\n请在「连接电脑」页同步后重试。"
            return
        }
        missingFileError = nil
        if !isFeedMode {
            store.markEpisodeVisited(poolId: poolId, episode: episode)
        }

        if let token = timeObserverToken {
            player.removeTimeObserver(token)
            timeObserverToken = nil
        }
        if let endObs = endObserverToken {
            NotificationCenter.default.removeObserver(endObs)
            endObserverToken = nil
        }

        let item = AVPlayerItem(url: url)
        DialogueAudioBooster.apply(to: item, gain: 2.8)
        player.replaceCurrentItem(with: item)
        installTimeObserver()
        installEndObserver(for: item)
        detectAspectRatio(for: url, expectedEpisodeId: episode.id)

        let cmStart = CMTime(seconds: max(0, startAt), preferredTimescale: 600)
        player.seek(to: cmStart, toleranceBefore: .zero, toleranceAfter: .zero) { [weak self] _ in
            Task { @MainActor in
                self?.currentTime = max(0, startAt)
                self?.syncPublishedSentenceState(now: ProcessInfo.processInfo.systemUptime)
                self?.play()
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

    private func handleEpisodeEnded() {
        let now = ProcessInfo.processInfo.systemUptime
        // If user locked the last sentence, keep looping that sentence instead of jumping away
        if let lockIdx = lockedSentenceIndex, sentences.indices.contains(lockIdx) {
            lastLockLoopAt = now
            let lseg = sentences[lockIdx]
            let res = unlockEngine.handleExplicitSeek(to: lockIdx, isReplay: true, isPreviousJump: false, now: now)
            if let ep = episode {
                store?.recordReplay(poolId: poolId, episode: ep, sentence: lseg)
            }
            let rate: Float = isSlowReplaying ? 0.75 : baseSpeed
            seekToSentence(lockIdx, rate: rate)
            syncPublishedSentenceState(now: now)
            if let msg = res.toastMessage {
                mediumHaptic.impactOccurred()
                showToast(msg, duration: 2.4)
            }
            return
        }

        if isFeedMode {
            advanceFeedClip()
            return
        }

        guard let store, let currentEp = episode else {
            isPlaying = false
            return
        }

        // Save completed progress for current episode
        let finalPos = max(duration, currentEp.durationSec)
        store.updatePlaybackPosition(poolId: poolId, episode: currentEp, positionSec: finalPos)

        // Automatically advance to the next available episode in the pool (works in background too!)
        guard let pool = store.pools.first(where: { $0.id == poolId }),
              let idx = pool.episodes.firstIndex(where: { $0.id == currentEp.id })
        else {
            isPlaying = false
            return
        }

        let nextEpisodes = pool.episodes.dropFirst(idx + 1)
        if let nextEp = nextEpisodes.first(where: { store.hasLocalVideo(for: $0, in: poolId) }) {
            loadEpisode(poolId: poolId, episode: nextEp, startAt: 0, store: store)
            showToast("自动播放下一集 · \(nextEp.code)", duration: 2.2)
        } else {
            isPlaying = false
            updateNowPlaying()
            showToast("本季全部章节已播完", duration: 2.5)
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

        // Single-sentence lock loop (trigger tightly at sentence end with zero overshoot)
        if let lockIdx = lockedSentenceIndex,
           sentences.indices.contains(lockIdx),
           isPlaying {
            let lseg = sentences[lockIdx]
            if sec >= lseg.end - 0.01 && (now - lastLockLoopAt) >= 0.20 {
                lastLockLoopAt = now
                let rate: Float = isSlowReplaying ? 0.75 : baseSpeed
                seekToSentence(lockIdx, rate: rate)
                _ = unlockEngine.handleExplicitSeek(to: lockIdx, isReplay: true, isPreviousJump: false, now: now)
                if let ep = episode {
                    store?.recordReplay(poolId: poolId, episode: ep, sentence: lseg)
                }
                syncPublishedSentenceState(now: now)
                return
            }
        }

        // Continuous feed auto-advance at clip end
        if let clipEnd = activeFeedClipEndSec, sec >= clipEnd, isPlaying {
            advanceFeedClip()
            return
        }

        // Progressive subtitle unlock engine
        if let result = unlockEngine.handlePlaybackTick(
            timePos: sec,
            isPaused: !isPlaying,
            sentences: sentences,
            now: now
        ) {
            if let msg = result.toastMessage {
                showToast(msg, duration: 2.4)
                mediumHaptic.impactOccurred()
            }
        }

        // Accumulate active audio playback duration (all playing audio time, regardless of subtitles)
        if isPlaying {
            let uptime = ProcessInfo.processInfo.systemUptime
            if let prev = lastAudioTickUptime {
                let dt = uptime - prev
                if dt > 0 && dt <= 1.5 {
                    store?.recordLiveAudioTick(dt: dt)
                }
            }
            lastAudioTickUptime = uptime
        } else {
            lastAudioTickUptime = nil
        }

        syncPublishedSentenceState(now: now)

        // Persist playback position every 3 seconds (episode mode)
        if !isFeedMode && (now - lastSavedPosAt) >= 3.0 {
            lastSavedPosAt = now
            savePositionNow()
        }
    }

    private func syncPublishedSentenceState(now: TimeInterval) {
        let liveInsideIdx = SentenceEngine.context(at: currentTime, in: sentences).insideIndex
        if let inside = liveInsideIdx, sentences.indices.contains(inside) {
            let seg = sentences[inside]
            let dur = max(0.15, seg.duration)
            liveSentenceProgress = min(1.0, max(0.0, (currentTime - seg.start) / dur))
            hasLiveSentence = true
        } else {
            liveSentenceProgress = 0
            hasLiveSentence = false
        }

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
                if isPlaying && liveInsideIdx == idx {
                    store?.recordLiveSentenceListened(episodeId: ep.id, sentenceIdx: idx, autoShow: isAuto)
                }
                if !isAuto && (st.enVisible || st.zhVisible) {
                    store?.recordSubtitleViewed(poolId: poolId, episode: ep, sentenceIdx: idx)
                }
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
    }

    // MARK: - Playback Controls

    func play() {
        configureAudioSession()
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
    }

    func togglePlayPause() {
        lightHaptic.impactOccurred()
        if isPlaying { pause() } else { play() }
    }

    func cycleBaseSpeed() {
        lightHaptic.impactOccurred()
        let speeds: [Float] = [1.0, 0.9, 0.8, 1.15]
        let idx = speeds.firstIndex(where: { abs($0 - baseSpeed) < 0.02 }) ?? 0
        baseSpeed = speeds[(idx + 1) % speeds.count]
        isSlowReplaying = false
        playbackRate = baseSpeed
        if isPlaying {
            player.rate = baseSpeed
        }
        updateNowPlaying()
        showToast(String(format: "播放速度 %.2gx", baseSpeed), duration: 1.4)
    }

    /// Toggle 0.75x slow speed ON / OFF cleanly (pure state via Dynamic Island gold bar + button highlight).
    func toggleSlowMode() {
        mediumHaptic.impactOccurred()
        if isSlowReplaying {
            isSlowReplaying = false
            playbackRate = baseSpeed
            if isPlaying {
                player.rate = baseSpeed
            }
            updateNowPlaying()
        } else {
            isSlowReplaying = true
            playbackRate = 0.75
            if isPlaying {
                player.rate = 0.75
            } else {
                play()
            }
            updateNowPlaying()
        }
    }

    func seek(to seconds: Double) {
        lockedSentenceIndex = nil
        let clamped = max(0, min(duration > 0 ? duration : seconds, seconds))
        let cm = CMTime(seconds: clamped, preferredTimescale: 600)
        player.seek(to: cm, toleranceBefore: .zero, toleranceAfter: .zero)
        currentTime = clamped
    }

    func toggleSentenceLock() {
        let now = ProcessInfo.processInfo.systemUptime
        if lockedSentenceIndex != nil {
            lockedSentenceIndex = nil
            lightHaptic.impactOccurred()
            return
        }
        let pending = unlockEngine.activePendingSeekIndex(now: now)
        guard let idx = SentenceEngine.replayTargetIndex(at: currentTime, pendingTargetIndex: pending, in: sentences),
              sentences.indices.contains(idx)
        else { return }
        mediumHaptic.impactOccurred()
        lockedSentenceIndex = idx
        lastLockLoopAt = now
        let rate: Float = isSlowReplaying ? 0.75 : baseSpeed
        playbackRate = rate
        let res = unlockEngine.handleExplicitSeek(to: idx, isReplay: true, isPreviousJump: false, now: now)
        if let ep = episode {
            store?.recordReplay(poolId: poolId, episode: ep, sentence: sentences[idx])
        }
        seekToSentence(idx, rate: rate)
        syncPublishedSentenceState(now: now)
        if let msg = res.toastMessage {
            showToast(msg, duration: 2.4)
        }
    }

    // MARK: - Sentence-level Precision Controls (Mirroring desktop Enter / D / ← / → / F / G / Mark)

    func replayCurrentSentence() {
        let now = ProcessInfo.processInfo.systemUptime
        let pending = unlockEngine.activePendingSeekIndex(now: now)
        guard let idx = SentenceEngine.replayTargetIndex(at: currentTime, pendingTargetIndex: pending, in: sentences) else {
            return
        }
        lightHaptic.impactOccurred()
        let rate: Float = isSlowReplaying ? 0.75 : baseSpeed
        playbackRate = rate

        let res = unlockEngine.handleExplicitSeek(to: idx, isReplay: true, isPreviousJump: false, now: now)
        if let ep = episode {
            store?.recordReplay(poolId: poolId, episode: ep, sentence: sentences[idx])
        }
        seekToSentence(idx, rate: rate)
        syncPublishedSentenceState(now: now)
        if let msg = res.toastMessage {
            mediumHaptic.impactOccurred()
            showToast(msg, duration: 2.5)
        }
    }

    func slowReplayCurrentSentence() {
        toggleSlowMode()
    }

    func previousSentence() {
        let now = ProcessInfo.processInfo.systemUptime
        let pending = unlockEngine.activePendingSeekIndex(now: now)
        guard let idx = SentenceEngine.previousTargetIndex(at: currentTime, pendingTargetIndex: pending, in: sentences) else {
            showToast("已是第一句", duration: 1.2)
            return
        }
        lightHaptic.impactOccurred()
        if lockedSentenceIndex != nil {
            lockedSentenceIndex = idx
            lastLockLoopAt = now
        }
        let rate: Float = isSlowReplaying ? 0.75 : baseSpeed
        playbackRate = rate

        let res = unlockEngine.handleExplicitSeek(to: idx, isReplay: false, isPreviousJump: true, now: now)
        seekToSentence(idx, rate: rate)
        syncPublishedSentenceState(now: now)
        if let msg = res.toastMessage {
            mediumHaptic.impactOccurred()
            showToast(msg, duration: 2.5)
        } else if lockedSentenceIndex != nil {
            showToast("上一句 · 单句循环", duration: 1.1)
        }
    }

    func nextSentence() {
        let now = ProcessInfo.processInfo.systemUptime
        let pending = unlockEngine.activePendingSeekIndex(now: now)
        guard let idx = SentenceEngine.nextTargetIndex(at: currentTime, pendingTargetIndex: pending, in: sentences) else {
            showToast("已是最后一句", duration: 1.2)
            return
        }
        lightHaptic.impactOccurred()
        if lockedSentenceIndex != nil {
            lockedSentenceIndex = idx
            lastLockLoopAt = now
        }
        let rate: Float = isSlowReplaying ? 0.75 : baseSpeed
        playbackRate = rate

        _ = unlockEngine.handleExplicitSeek(to: idx, isReplay: false, isPreviousJump: false, now: now)
        seekToSentence(idx, rate: rate)
        syncPublishedSentenceState(now: now)
        if lockedSentenceIndex != nil {
            showToast("下一句 · 单句循环", duration: 1.1)
        }
    }

    func toggleEnglishSubtitle() {
        let now = ProcessInfo.processInfo.systemUptime
        let pending = unlockEngine.activePendingSeekIndex(now: now)
        guard let idx = SentenceEngine.replayTargetIndex(at: currentTime, pendingTargetIndex: pending, in: sentences) else {
            showToast("当前位置无字幕句", duration: 1.4)
            return
        }
        lightHaptic.impactOccurred()
        if let lockedHint = unlockEngine.toggleEnglish(for: idx, now: now) {
            showToast(lockedHint, duration: 2.4)
        }
        syncPublishedSentenceState(now: now)
    }

    func toggleChineseSubtitle() {
        let now = ProcessInfo.processInfo.systemUptime
        let pending = unlockEngine.activePendingSeekIndex(now: now)
        guard let idx = SentenceEngine.replayTargetIndex(at: currentTime, pendingTargetIndex: pending, in: sentences) else {
            showToast("当前位置无字幕句", duration: 1.4)
            return
        }
        lightHaptic.impactOccurred()
        if let lockedHint = unlockEngine.toggleChinese(for: idx, now: now) {
            showToast(lockedHint, duration: 2.4)
        }
        syncPublishedSentenceState(now: now)
    }

    func toggleAllUnlockedSubtitles() {
        let now = ProcessInfo.processInfo.systemUptime
        let pending = unlockEngine.activePendingSeekIndex(now: now)
        guard let idx = SentenceEngine.replayTargetIndex(at: currentTime, pendingTargetIndex: pending, in: sentences) else {
            showToast("当前位置无字幕句", duration: 1.4)
            return
        }
        lightHaptic.impactOccurred()
        if let lockedHint = unlockEngine.toggleAllUnlocked(for: idx, now: now) {
            showToast(lockedHint, duration: 2.4)
        }
        syncPublishedSentenceState(now: now)
    }

    func toggleMarkCurrentSentence() {
        let now = ProcessInfo.processInfo.systemUptime
        let pending = unlockEngine.activePendingSeekIndex(now: now)
        guard let ep = episode,
              let idx = SentenceEngine.replayTargetIndex(at: currentTime, pendingTargetIndex: pending, in: sentences),
              sentences.indices.contains(idx),
              let store = store
        else { return }
        mediumHaptic.impactOccurred()
        let marked = store.toggleMark(poolId: poolId, episode: ep, sentence: sentences[idx])
        isCurrentMarked = marked
        showToast(marked ? "已标记为重要句 · 加入优先复习" : "已取消标记", duration: 1.8)
    }

    func advanceFeedClip() {
        guard isFeedMode, let store = store else { return }
        if feedClipIndex + 1 < feedClips.count {
            feedClipIndex += 1
            loadCurrentFeedClip(store: store)
        } else {
            activeFeedClipEndSec = nil
            feedFinished = true
            pause()
            showToast("今日连播复习已完成！", duration: 2.6)
        }
    }

    func previousFeedClip() {
        guard isFeedMode, let store = store, feedClipIndex > 0 else { return }
        feedClipIndex -= 1
        loadCurrentFeedClip(store: store)
    }

    // MARK: - Helpers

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
        guard !isFeedMode, let ep = episode, currentTime > 0.5 else { return }
        store?.updatePlaybackPosition(poolId: poolId, episode: ep, positionSec: currentTime)
    }

    func showToast(_ message: String, duration: Double = 2.0) {
        toastTask?.cancel()
        toastText = message
        toastTask = Task {
            try? await Task.sleep(nanoseconds: UInt64(duration * 1_000_000_000))
            if !Task.isCancelled {
                toastText = nil
            }
        }
    }
}
