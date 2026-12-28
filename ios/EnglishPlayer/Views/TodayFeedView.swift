import SwiftUI
import AVFoundation
import MediaPlayer

/// Dedicated lightweight loop controller for the Douyin-style vertical swipe feed.
/// Auto-loops the active clip `[clip.startSec, clip.endSec]` until the user swipes up/down,
/// while supporting exact sentence-level Replay / 0.75x Slow / Prev / Next / Mark / 60s Progressive Subtitles.
@MainActor
final class FeedClipPlayerController: ObservableObject {
    let player = AVPlayer()

    @Published private(set) var activeClipId: String? = nil
    @Published private(set) var videoAspectRatio: CGFloat? = nil
    @Published private(set) var currentTime: Double = 0
    @Published private(set) var isPlaying: Bool = false
    @Published private(set) var isSlowReplaying: Bool = false
    @Published private(set) var loopCount: Int = 0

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
    @Published private(set) var replayPulse: Bool = false

    private(set) var currentClip: FeedClip? = nil
    private var sentences: [SentenceSegment] = []
    private let unlockEngine = ProgressiveUnlockEngine()
    private var lastLockLoopAt: TimeInterval = 0
    private var lastClipLoopAt: TimeInterval = 0
    private var lastSavedAt: TimeInterval = 0
    private var timeObserverToken: Any? = nil
    private var loadedVideoPath: String? = nil
    private var toastTask: Task<Void, Never>? = nil
    private weak var store: LibraryStore?

    private let lightHaptic = UIImpactFeedbackGenerator(style: .light)
    private let mediumHaptic = UIImpactFeedbackGenerator(style: .medium)
    private var lastAudioTickUptime: TimeInterval? = nil
    private var clipActivatedAt: TimeInterval = 0
    private var hadStruggleInClip: Bool = false
    private var reportedExposureInClip: Bool = false
    private var seekGeneration: Int = 0
    private var isSeeking: Bool = false

    private func flushExposureIfNeeded(forceCompletedCleanly: Bool? = nil) {
        guard let clip = currentClip, let store, !reportedExposureInClip else { return }
        let elapsed = ProcessInfo.processInfo.systemUptime - clipActivatedAt
        if forceCompletedCleanly == nil && elapsed < 3.5 {
            return
        }
        reportedExposureInClip = true
        let clean = forceCompletedCleanly ?? !hadStruggleInClip
        store.recordFeedClipExposure(clip: clip, completedCleanly: clean)
    }

    init() {
        player.automaticallyWaitsToMinimizeStalling = false
        player.audiovisualBackgroundPlaybackPolicy = .continuesIfPossible
        configureAudioSession()
    }

    private func configureAudioSession() {
        do {
            let session = AVAudioSession.sharedInstance()
            try session.setCategory(.playback, mode: .default)
            try session.setActive(true)
        } catch {}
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
        guard let clip = currentClip else { return }
        var info: [String: Any] = [
            MPMediaItemPropertyTitle: "\(clip.episode.code) · \(clip.episode.title)",
            MPMediaItemPropertyArtist: "English Player · 今日精听",
            MPMediaItemPropertyPlaybackDuration: clip.duration,
            MPNowPlayingInfoPropertyElapsedPlaybackTime: max(0, currentTime - clip.startSec),
            MPNowPlayingInfoPropertyPlaybackRate: isPlaying ? (isSlowReplaying ? 0.75 : 1.0) : 0.0
        ]
        if let thumb = store?.thumbnails[clip.episode.id] {
            info[MPMediaItemPropertyArtwork] = MPMediaItemArtwork(boundsSize: thumb.size) { _ in thumb }
        }
        MPNowPlayingInfoCenter.default().nowPlayingInfo = info
    }

    func tearDown() {
        flushExposureIfNeeded()
        if let token = timeObserverToken {
            player.removeTimeObserver(token)
            timeObserverToken = nil
        }
        player.pause()
        isPlaying = false
    }

    func activate(clip: FeedClip, store: LibraryStore, startAt: Double? = nil, autoPlay: Bool = true) {
        self.store = store
        if activeClipId == clip.id && loadedVideoPath != nil {
            if autoPlay && !isPlaying { play() }
            return
        }

        flushExposureIfNeeded()
        self.currentClip = clip
        self.activeClipId = clip.id
        self.clipActivatedAt = ProcessInfo.processInfo.systemUptime
        self.hadStruggleInClip = false
        self.reportedExposureInClip = false
        self.videoAspectRatio = store.aspectRatio(for: clip.episode)
        self.sentences = clip.episode.sentences
        self.loopCount = 0
        self.lockedSentenceIndex = nil
        self.lastLockLoopAt = 0
        self.unlockEngine.reset()

        let url = store.videoURL(for: clip.episode, in: clip.poolId)
        guard FileManager.default.fileExists(atPath: url.path) else {
            player.pause()
            isPlaying = false
            return
        }

        if loadedVideoPath != url.path {
            if let token = timeObserverToken {
                player.removeTimeObserver(token)
                timeObserverToken = nil
            }
            let item = AVPlayerItem(url: url)
            DialogueAudioBooster.apply(to: item, gain: 2.8)
            player.replaceCurrentItem(with: item)
            loadedVideoPath = url.path
            installTimeObserver()
        } else if timeObserverToken == nil {
            installTimeObserver()
        }
        detectAspectRatio(for: url, expectedEpisodeId: clip.episode.id)

        let startSec: Double
        if let resume = startAt, resume >= clip.startSec && resume < clip.endSec - 0.6 {
            startSec = resume
        } else {
            startSec = max(0, clip.startSec)
        }
        store.saveFeedCheckpoint(poolId: clip.poolId, clipId: clip.id, positionSec: startSec)

        let cmStart = CMTime(seconds: startSec, preferredTimescale: 600)
        player.seek(to: cmStart, toleranceBefore: .zero, toleranceAfter: .zero) { [weak self] _ in
            Task { @MainActor in
                guard let self, self.activeClipId == clip.id else { return }
                self.currentTime = startSec
                self.syncState(now: ProcessInfo.processInfo.systemUptime)
                if autoPlay {
                    self.play()
                }
            }
        }
    }

    func saveCheckpointNow() {
        guard let clip = currentClip, currentTime > 0 else { return }
        store?.saveFeedCheckpoint(poolId: LibraryStore.globalFeedKey, clipId: clip.id, positionSec: currentTime)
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
            guard let self, self.currentClip?.episode.id == expectedEpisodeId else { return }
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

    private func handleTick(time: CMTime) {
        if isSeeking { return }
        guard let clip = currentClip else { return }
        let sec = time.seconds
        guard sec.isFinite else { return }
        currentTime = sec
        isPlaying = player.rate > 0.01

        let now = ProcessInfo.processInfo.systemUptime

        // Single-sentence AB loop lock (trigger tightly at sentence end with zero overshoot)
        if let lockIdx = lockedSentenceIndex,
           sentences.indices.contains(lockIdx),
           isPlaying {
            let lseg = sentences[lockIdx]
            if sec >= lseg.end - 0.01 && (now - lastLockLoopAt) >= 0.20 {
                lastLockLoopAt = now
                let rate: Float = isSlowReplaying ? 0.75 : 1.0
                seekToSentence(lockIdx, rate: rate)
                _ = unlockEngine.handleExplicitSeek(to: lockIdx, isReplay: true, isPreviousJump: false, now: now)
                store?.recordReplay(poolId: clip.poolId, episode: clip.episode, sentence: lseg)
                syncState(now: now)
                return
            }
        }

        // Seamless Douyin-style auto-loop inside `[clip.startSec, clip.endSec]` (debounced so seek never self-cancels)
        if sec >= clip.endSec && isPlaying && (now - lastClipLoopAt) >= 0.4 {
            lastClipLoopAt = now
            loopCount += 1
            flushExposureIfNeeded(forceCompletedCleanly: !hadStruggleInClip)
            let rate: Float = isSlowReplaying ? 0.75 : 1.0
            let cm = CMTime(seconds: max(0, clip.startSec), preferredTimescale: 600)
            player.seek(to: cm, toleranceBefore: .zero, toleranceAfter: .zero) { [weak self] finished in
                guard finished else { return }
                Task { @MainActor in
                    guard let self else { return }
                    self.currentTime = max(0, clip.startSec)
                    self.syncState(now: ProcessInfo.processInfo.systemUptime)
                    self.player.playImmediately(atRate: rate)
                }
            }
            return
        }

        if let result = unlockEngine.handlePlaybackTick(
            timePos: sec,
            isPaused: !isPlaying,
            sentences: sentences,
            now: now
        ) {
            if let msg = result.toastMessage {
                mediumHaptic.impactOccurred()
                showToast(msg, duration: 2.3)
            }
        }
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
        syncState(now: now)

        if (now - lastSavedAt) >= 3.0 {
            lastSavedAt = now
            saveCheckpointNow()
        }
    }

    private func syncState(now: TimeInterval) {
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
            if let clip = currentClip {
                let ep = clip.episode
                isCurrentMarked = store?.isSentenceMarked(episodeId: ep.id, sentenceIdx: seg.idx) ?? false
                if isPlaying && liveInsideIdx == idx {
                    store?.recordLiveSentenceListened(episodeId: ep.id, sentenceIdx: idx, autoShow: isAuto)
                }
                if !isAuto && (st.enVisible || st.zhVisible) {
                    store?.recordSubtitleViewed(poolId: clip.poolId, episode: ep, sentenceIdx: idx)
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

    func play() {
        configureAudioSession()
        configureRemoteCommands()
        player.playImmediately(atRate: isSlowReplaying ? 0.75 : 1.0)
        isPlaying = true
        updateNowPlaying()
    }

    func pause() {
        flushExposureIfNeeded()
        player.pause()
        isPlaying = false
        saveCheckpointNow()
        updateNowPlaying()
    }

    func togglePlayPause() {
        lightHaptic.impactOccurred()
        if isPlaying { pause() } else { play() }
    }

    func replayCurrentSentence() {
        guard let clip = currentClip else { return }
        let now = ProcessInfo.processInfo.systemUptime
        let pending = unlockEngine.activePendingSeekIndex(now: now)
        guard let idx = SentenceEngine.replayTargetIndex(at: currentTime, pendingTargetIndex: pending, in: sentences) else {
            return
        }
        lightHaptic.impactOccurred()
        hadStruggleInClip = true
        triggerReplayPulse()
        let rate: Float = isSlowReplaying ? 0.75 : 1.0

        let res = unlockEngine.handleExplicitSeek(to: idx, isReplay: true, isPreviousJump: false, now: now)
        store?.recordReplay(poolId: clip.poolId, episode: clip.episode, sentence: sentences[idx])
        seekToSentence(idx, rate: rate)
        syncState(now: now)
        if let msg = res.toastMessage {
            mediumHaptic.impactOccurred()
            showToast(msg, duration: 2.3)
        }
    }

    /// Toggle 0.75x slow speed ON / OFF cleanly (pure state via Dynamic Island gold bar + button highlight).
    func toggleSlowMode() {
        mediumHaptic.impactOccurred()
        if isSlowReplaying {
            isSlowReplaying = false
            if isPlaying { player.rate = 1.0 }
            updateNowPlaying()
        } else {
            isSlowReplaying = true
            if isPlaying {
                player.rate = 0.75
            } else {
                play()
            }
            updateNowPlaying()
        }
    }

    func slowReplayCurrentSentence() {
        toggleSlowMode()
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
        hadStruggleInClip = true
        lockedSentenceIndex = idx
        lastLockLoopAt = now
        let rate: Float = isSlowReplaying ? 0.75 : 1.0
        let res = unlockEngine.handleExplicitSeek(to: idx, isReplay: true, isPreviousJump: false, now: now)
        if let clip = currentClip {
            store?.recordReplay(poolId: clip.poolId, episode: clip.episode, sentence: sentences[idx])
        }
        seekToSentence(idx, rate: rate)
        syncState(now: now)
        if let msg = res.toastMessage {
            showToast(msg, duration: 2.3)
        }
    }

    func previousSentence() {
        let now = ProcessInfo.processInfo.systemUptime
        let pending = unlockEngine.activePendingSeekIndex(now: now)
        guard let idx = SentenceEngine.previousTargetIndex(at: currentTime, pendingTargetIndex: pending, in: sentences) else {
            return
        }
        lightHaptic.impactOccurred()
        if lockedSentenceIndex != nil {
            lockedSentenceIndex = idx
            lastLockLoopAt = now
        }
        let rate: Float = isSlowReplaying ? 0.75 : 1.0
        let res = unlockEngine.handleExplicitSeek(to: idx, isReplay: false, isPreviousJump: true, now: now)
        seekToSentence(idx, rate: rate)
        syncState(now: now)
        if let msg = res.toastMessage {
            mediumHaptic.impactOccurred()
            showToast(msg, duration: 2.3)
        } else {
            showToast(lockedSentenceIndex != nil ? "上一句 · 单句循环" : "上一句", duration: 1.0)
        }
    }

    func nextSentence() {
        let now = ProcessInfo.processInfo.systemUptime
        let pending = unlockEngine.activePendingSeekIndex(now: now)
        guard let idx = SentenceEngine.nextTargetIndex(at: currentTime, pendingTargetIndex: pending, in: sentences) else {
            return
        }
        lightHaptic.impactOccurred()
        if lockedSentenceIndex != nil {
            lockedSentenceIndex = idx
            lastLockLoopAt = now
        }
        let rate: Float = isSlowReplaying ? 0.75 : 1.0
        _ = unlockEngine.handleExplicitSeek(to: idx, isReplay: false, isPreviousJump: false, now: now)
        seekToSentence(idx, rate: rate)
        syncState(now: now)
        showToast(lockedSentenceIndex != nil ? "下一句 · 单句循环" : "下一句", duration: 1.0)
    }

    func toggleEnglish() {
        let now = ProcessInfo.processInfo.systemUptime
        let pending = unlockEngine.activePendingSeekIndex(now: now)
        guard let idx = SentenceEngine.replayTargetIndex(at: currentTime, pendingTargetIndex: pending, in: sentences) else { return }
        lightHaptic.impactOccurred()
        hadStruggleInClip = true
        if let hint = unlockEngine.toggleEnglish(for: idx, now: now) {
            showToast(hint, duration: 2.2)
        }
        syncState(now: now)

        if (now - lastSavedAt) >= 3.0 {
            lastSavedAt = now
            saveCheckpointNow()
        }
    }

    func toggleChinese() {
        let now = ProcessInfo.processInfo.systemUptime
        let pending = unlockEngine.activePendingSeekIndex(now: now)
        guard let idx = SentenceEngine.replayTargetIndex(at: currentTime, pendingTargetIndex: pending, in: sentences) else { return }
        lightHaptic.impactOccurred()
        hadStruggleInClip = true
        if let hint = unlockEngine.toggleChinese(for: idx, now: now) {
            showToast(hint, duration: 2.2)
        }
        syncState(now: now)

        if (now - lastSavedAt) >= 3.0 {
            lastSavedAt = now
            saveCheckpointNow()
        }
    }

    func toggleAllUnlockedSubtitles() {
        let now = ProcessInfo.processInfo.systemUptime
        let pending = unlockEngine.activePendingSeekIndex(now: now)
        guard let idx = SentenceEngine.replayTargetIndex(at: currentTime, pendingTargetIndex: pending, in: sentences) else { return }
        lightHaptic.impactOccurred()
        hadStruggleInClip = true
        if let hint = unlockEngine.toggleAllUnlocked(for: idx, now: now) {
            showToast(hint, duration: 2.2)
        }
        syncState(now: now)

        if (now - lastSavedAt) >= 3.0 {
            lastSavedAt = now
            saveCheckpointNow()
        }
    }

    func toggleMarkCurrentSentence() {
        guard let clip = currentClip, let store else { return }
        let now = ProcessInfo.processInfo.systemUptime
        let pending = unlockEngine.activePendingSeekIndex(now: now)
        guard let idx = SentenceEngine.replayTargetIndex(at: currentTime, pendingTargetIndex: pending, in: sentences),
              sentences.indices.contains(idx)
        else { return }
        mediumHaptic.impactOccurred()
        let marked = store.toggleMark(poolId: clip.poolId, episode: clip.episode, sentence: sentences[idx])
        if marked { hadStruggleInClip = true }
        isCurrentMarked = marked
        showToast(marked ? "已标记重要句 · 优先复习" : "已取消标记", duration: 1.7)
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
            }
        }
    }

    private func triggerReplayPulse() {
        replayPulse = true
        Task {
            try? await Task.sleep(nanoseconds: 450_000_000)
            replayPulse = false
        }
    }

    private func showToast(_ msg: String, duration: Double = 2.0) {
        toastTask?.cancel()
        toastText = msg
        toastTask = Task {
            try? await Task.sleep(nanoseconds: UInt64(duration * 1_000_000_000))
            if !Task.isCancelled { toastText = nil }
        }
    }
}

/// Douyin-style full-screen vertical-swipe English listening feed (Tab 1 default experience!).
struct TodayFeedView: View {
    @EnvironmentObject var store: LibraryStore
    @Environment(\.scenePhase) private var scenePhase
    let isTabActive: Bool
    let onLaunchFullEpisode: (PlayerLaunchMode) -> Void

    @StateObject private var feedPlayer = FeedClipPlayerController()
    @State private var clips: [FeedClip] = []
    @State private var scrolledClipId: String? = nil
    @State private var activePrep: PrepGuideRequest? = nil
    @State private var pendingResumePosition: Double? = nil
    @State private var isRestoringScroll: Bool = false
    @State private var scrollTargetToRestore: String? = nil

    private var currentClipPosition: Int {
        guard let id = scrolledClipId, let idx = clips.firstIndex(where: { $0.id == id }) else { return 0 }
        return idx
    }

    private var shouldHideTabBar: Bool {
        isTabActive && feedPlayer.isPlaying
    }

    var body: some View {
        ZStack {
            Color(red: 0.027, green: 0.035, blue: 0.055).ignoresSafeArea()

            if !clips.isEmpty {
                GeometryReader { viewportGeo in
                    let pageW = viewportGeo.size.width
                    let pageH = viewportGeo.size.height

                    ScrollViewReader { scrollProxy in
                        ScrollView(.vertical) {
                            // Eager VStack (<=24 lightweight clip slots) keeps paging & scrollTo 100% pixel-exact!
                            VStack(spacing: 0) {
                                ForEach(clips) { clip in
                                    feedCard(clip: clip, w: pageW, h: pageH)
                                        .frame(width: pageW, height: pageH)
                                        .id(clip.id)
                                }
                            }
                            .scrollTargetLayout()
                        }
                        .scrollIndicators(.hidden)
                        .scrollTargetBehavior(.paging)
                        .scrollPosition(id: $scrolledClipId)
                        .scrollClipDisabled(false)
                        .contentMargins(.all, 0, for: .scrollContent)
                        .onChange(of: scrollTargetToRestore) { _, targetId in
                            guard let targetId else { return }
                            performGuardedScrollRestore(to: targetId, proxy: scrollProxy)
                        }
                        .onChange(of: pageH) { _, _ in
                            if let currentId = scrolledClipId {
                                var tx = Transaction()
                                tx.disablesAnimations = true
                                withTransaction(tx) {
                                    scrollProxy.scrollTo(currentId, anchor: .top)
                                }
                            }
                        }
                        .onAppear {
                            if let targetId = scrollTargetToRestore {
                                performGuardedScrollRestore(to: targetId, proxy: scrollProxy)
                            }
                        }
                    }
                    .frame(width: pageW, height: pageH)
                    .clipShape(Rectangle())

                    // Fixed outer overlays (always aligned to viewport, never drift with scroll!)
                    feedFixedOverlays(w: pageW, h: pageH)
                }
                .ignoresSafeArea(edges: .bottom)

                // Dynamic Island flush sentence progress bar (zero backdrop, zero labels)
                currentSentenceTopBar

                // Top Floating Minimal HUD (Global Today Feed)
                VStack(spacing: 8) {
                    topHUD()
                        .padding(.top, 6)
                    if let toast = feedPlayer.toastText {
                        Text(toast)
                            .font(.caption.weight(.medium))
                            .foregroundStyle(.white.opacity(0.95))
                            .padding(.horizontal, 14)
                            .padding(.vertical, 7)
                            .background(.black.opacity(0.75), in: Capsule())
                            .overlay(Capsule().stroke(Color.white.opacity(0.14), lineWidth: 0.8))
                            .transition(.opacity.combined(with: .move(edge: .top)))
                            .padding(.top, 4)
                    }
                    Spacer()
                }
                .animation(.easeOut(duration: 0.2), value: feedPlayer.toastText)
            } else {
                emptyStateView
            }
        }
        .toolbar(shouldHideTabBar ? .hidden : .visible, for: .tabBar)
        .animation(.easeInOut(duration: 0.2), value: shouldHideTabBar)
        .onAppear {
            loadFeedIfNeeded()
            activateScrolledClipIfActive()
        }
        .onDisappear {
            feedPlayer.pause()
        }
        .onChange(of: isTabActive) { _, active in
            if active {
                loadFeedIfNeeded()
                activateScrolledClipIfActive()
            } else {
                feedPlayer.pause()
            }
        }
        .onChange(of: scrolledClipId) { _, newId in
            // Ignore initial layout's spurious `clips[0].id` emission while restoring saved clip!
            if isRestoringScroll {
                if let target = scrollTargetToRestore, newId != target {
                    return
                }
            }
            activateScrolledClipIfActive()
        }
        .onChange(of: scenePhase) { _, newPhase in
            if newPhase == .inactive || newPhase == .background {
                feedPlayer.saveCheckpointNow()
            } else if newPhase == .active && isTabActive && !store.isGlobalFeedFreshForToday() {
                rebuildFeed(shuffle: false, restoreSaved: true)
            }
        }
        .onChange(of: store.pools.count) { _, _ in
            if clips.isEmpty { rebuildFeed(shuffle: false, restoreSaved: true) }
        }
        .sheet(item: $activePrep, onDismiss: {
            if isTabActive { feedPlayer.play() }
        }) { req in
            PrepGuideSheetView(request: req) {
                feedPlayer.pause()
                onLaunchFullEpisode(.episode(poolId: req.poolId, episode: req.episode, startAt: nil))
            }
        }
    }

    // MARK: - Single Vertical Full-Screen Card (Douyin Layout)

    private func feedCard(clip: FeedClip, w: CGFloat, h: CGFloat) -> some View {
        let isActive = (scrolledClipId == clip.id)
        let rawAspect = (isActive ? feedPlayer.videoAspectRatio : nil) ?? store.aspectRatio(for: clip.episode)
        let aspect = min(max(rawAspect, 0.75), 2.55)
        let videoH = min(w / aspect, h * 0.56)

        return ZStack {
            // Subtle blurred ambient cinema background strictly bounded to (w, h)
            Color(red: 0.027, green: 0.035, blue: 0.055)
            if let thumb = store.thumbnails[clip.episode.id] {
                Image(uiImage: thumb)
                    .resizable()
                    .scaledToFill()
                    .frame(width: w, height: h)
                    .blur(radius: 48)
                    .opacity(0.24)
                    .clipped()
                    .allowsHitTesting(false)
            }
            LinearGradient(
                colors: [
                    Color.black.opacity(0.72),
                    Color.black.opacity(0.28),
                    Color.black.opacity(0.88)
                ],
                startPoint: .top,
                endPoint: .bottom
            )
            .frame(width: w, height: h)
            .allowsHitTesting(false)

            // Full-card hotzone:
            // - Double-tap anywhere -> Replay current sentence
            // - Single-tap anywhere -> Play/Pause
            // - Horizontal swipe left/right -> Next/Previous sentence (coexists cleanly with vertical ScrollView paging)
            Color.clear
                .frame(width: w, height: h)
                .contentShape(Rectangle())
                .onTapGesture(count: 2) {
                    if isActive { feedPlayer.replayCurrentSentence() }
                }
                .onTapGesture(count: 1) {
                    if isActive { feedPlayer.togglePlayPause() }
                }
                .simultaneousGesture(
                    DragGesture(minimumDistance: 28, coordinateSpace: .local).onEnded { val in
                        guard isActive else { return }
                        let dx = val.translation.width
                        let dy = val.translation.height
                        guard abs(dx) > 36 && abs(dx) > abs(dy) * 1.5 else { return }
                        if dx > 36 {
                            feedPlayer.nextSentence()
                        } else if dx < -36 {
                            feedPlayer.previousSentence()
                        }
                    }
                )

            // Vertically Centered Cinema Stage (adapts to each video's natural aspect ratio, 16:9 / 2.39:1 / etc.)
            VStack(spacing: 0) {
                Spacer().frame(height: max(54, (h - videoH) * 0.30))

                ZStack(alignment: .topLeading) {
                    if isActive && store.hasLocalVideo(for: clip.episode, in: clip.poolId) {
                        AVPlayerSurfaceView(player: feedPlayer.player)
                            .frame(width: w, height: videoH)
                            .background(Color.black)
                            .allowsHitTesting(false)
                    } else if let thumb = store.thumbnails[clip.episode.id] {
                        Image(uiImage: thumb)
                            .resizable()
                            .aspectRatio(contentMode: .fit)
                            .frame(width: w, height: videoH)
                            .allowsHitTesting(false)
                    } else {
                        Rectangle()
                            .fill(Color.black)
                            .frame(width: w, height: videoH)
                            .allowsHitTesting(false)
                    }

                    // Paused center icon
                    if isActive && !feedPlayer.isPlaying {
                        Image(systemName: "play.fill")
                            .font(.system(size: 36))
                            .foregroundStyle(.white.opacity(0.88))
                            .padding(18)
                            .background(.black.opacity(0.45), in: Circle())
                            .frame(width: w, height: videoH)
                            .allowsHitTesting(false)
                    }

                    // Subtle replay ripple feedback on double-tap
                    if isActive && feedPlayer.replayPulse {
                        Image(systemName: "arrow.counterclockwise")
                            .font(.system(size: 28, weight: .bold))
                            .foregroundStyle(.white.opacity(0.92))
                            .padding(16)
                            .background(EPTheme.primary.opacity(0.55), in: Circle())
                            .frame(width: w, height: videoH)
                            .transition(.scale.combined(with: .opacity))
                            .allowsHitTesting(false)
                    }
                }
                .frame(width: w, height: videoH)
                .shadow(color: .black.opacity(0.65), radius: 18, x: 0, y: 8)

                // Fixed-Slot Floating Cinema Subtitles (directly underneath the centered 2.39:1 frame)
                VStack(spacing: 6) {
                    ZStack {
                        if isActive && feedPlayer.englishVisible, let en = feedPlayer.activeSentence?.textEn, !en.isEmpty {
                            Text(en)
                                .font(.custom("Helvetica Neue", size: 19).weight(.semibold))
                                .foregroundStyle(EPTheme.subtitleEn)
                                .multilineTextAlignment(.center)
                                .lineLimit(2)
                                .minimumScaleFactor(0.8)
                                .shadow(color: .black.opacity(0.95), radius: 2, x: 0, y: 1.5)
                        } else {
                            Text(" ").font(.custom("Helvetica Neue", size: 19)).opacity(0)
                        }
                    }
                    .frame(minHeight: 46, alignment: .bottom)

                    ZStack {
                        if isActive && feedPlayer.chineseVisible, let zh = feedPlayer.activeSentence?.textZh, !zh.isEmpty {
                            Text(zh)
                                .font(.system(size: 15, weight: .medium))
                                .foregroundStyle(EPTheme.subtitleZh)
                                .multilineTextAlignment(.center)
                                .lineLimit(2)
                                .minimumScaleFactor(0.85)
                                .shadow(color: .black.opacity(0.95), radius: 2, x: 0, y: 1.5)
                        } else {
                            Text(" ").font(.system(size: 15)).opacity(0)
                        }
                    }
                    .frame(minHeight: 34, alignment: .top)
                }
                .frame(width: w - 32)
                .padding(.top, 12)
                .allowsHitTesting(false)

                Spacer()
            }
            .frame(width: w, height: h)
        }
        .frame(width: w, height: h)
        .clipped()
    }

    /// Fixed outer overlays for TodayFeedView (4 right-side buttons + compact paused controls, never drift on scroll!)
    private func feedFixedOverlays(w: CGFloat, h: CGFloat) -> some View {
        let activeClip = clips.first(where: { $0.id == scrolledClipId }) ?? clips.first
        let clipProgress: Double = {
            guard let clip = activeClip, clip.duration > 0 else { return 0 }
            return min(1.0, max(0.0, (feedPlayer.currentTime - clip.startSec) / clip.duration))
        }()
        let showPausedControls = !feedPlayer.isPlaying

        return ZStack {
            // Fixed-Position Right-Side 4-Button Column (Subtitle / Lock / 0.75x Slow / Mark) — sits comfortably low!
            VStack {
                Spacer()
                HStack {
                    Spacer()
                    VStack(spacing: 10) {
                        subtitleCircleButton(isActive: true, size: 46)
                        lockCircleButton(isActive: true, size: 46)
                        slowCircleButton(isActive: true, size: 46)
                        markCircleButton(isActive: true, size: 46)
                    }
                }
                .padding(.horizontal, 14)
                .padding(.bottom, 96)
            }
            .frame(width: w, height: h)

            // Bottom Paused Controls Overlay (Prep / Full Episode / Shuffle + Slim Clip Progress Bar, tucked left of right rail)
            VStack {
                Spacer()
                if showPausedControls {
                    VStack(alignment: .leading, spacing: 10) {
                        HStack(spacing: 8) {
                            if let clip = activeClip,
                               let prepURL = store.prepGuideURL(for: clip.episode, in: clip.poolId) {
                                pausedDockButton(
                                    icon: "book.pages",
                                    label: "预习",
                                    active: false,
                                    tint: EPTheme.primary
                                ) {
                                    feedPlayer.pause()
                                    activePrep = PrepGuideRequest(poolId: clip.poolId, episode: clip.episode, fileURL: prepURL)
                                }
                            }

                            if let clip = activeClip {
                                pausedDockButton(
                                    icon: "play.rectangle.fill",
                                    label: "看全集",
                                    active: false,
                                    tint: .white
                                ) {
                                    feedPlayer.pause()
                                    let start = max(0, feedPlayer.currentTime - 0.5)
                                    onLaunchFullEpisode(.episode(poolId: clip.poolId, episode: clip.episode, startAt: start))
                                }
                            }

                            pausedDockButton(
                                icon: "shuffle",
                                label: "换一批",
                                active: false,
                                tint: .white
                            ) {
                                rebuildFeed(shuffle: true)
                            }
                        }

                        // Slim clip progress bar (only visible when paused!)
                        ZStack(alignment: .leading) {
                            Capsule().fill(Color.white.opacity(0.14))
                            Capsule()
                                .fill(EPTheme.primary)
                                .frame(width: max(0, (w - 88) * clipProgress))
                        }
                        .frame(height: 3)
                    }
                    .padding(.leading, 16)
                    .padding(.trailing, 72)
                    .padding(.bottom, 96)
                    .transition(.opacity.combined(with: .move(edge: .bottom)))
                }
            }
            .frame(width: w, height: h)
            .animation(.easeOut(duration: 0.2), value: showPausedControls)
        }
    }

    /// Ultra-minimal current-sentence progress bar flush beneath the iPhone Dynamic Island.
    private var currentSentenceTopBar: some View {
        DynamicIslandSentenceBar(
            progress: feedPlayer.liveSentenceProgress,
            hasSentence: feedPlayer.hasLiveSentence,
            isLocked: feedPlayer.isSentenceLocked,
            isSlow: feedPlayer.isSlowReplaying,
            isPlaying: feedPlayer.isPlaying
        )
    }

    private func subtitleCircleButton(isActive: Bool, size: CGFloat = 46) -> some View {
        let enUnlocked = isActive && feedPlayer.englishUnlocked
        let zhUnlocked = isActive && feedPlayer.chineseUnlocked
        let isShowing = zhUnlocked ? (feedPlayer.englishVisible && feedPlayer.chineseVisible) : (enUnlocked && feedPlayer.englishVisible)
        let activeTint: Color = zhUnlocked ? EPTheme.subtitleZh : EPTheme.primary
        let isLarge = size >= 45

        return Button {
            if isActive { feedPlayer.toggleAllUnlockedSubtitles() }
        } label: {
            Group {
                if zhUnlocked {
                    Text("英中")
                        .font(.system(size: isLarge ? 13.5 : 12, weight: .bold))
                } else if enUnlocked {
                    Text("英")
                        .font(.system(size: isLarge ? 16 : 14, weight: .bold))
                } else {
                    Image(systemName: "captions.bubble")
                        .font(.system(size: isLarge ? 18 : 16, weight: .medium))
                }
            }
            .frame(width: size, height: size)
            .background(
                isShowing ? activeTint.opacity(0.28) : Color.black.opacity(enUnlocked ? 0.42 : 0.28),
                in: Circle()
            )
            .overlay(
                Circle().stroke(
                    isShowing ? activeTint.opacity(0.72) : Color.white.opacity(enUnlocked ? 0.26 : 0.12),
                    lineWidth: 1.0
                )
            )
            .foregroundStyle(
                isShowing ? activeTint : (enUnlocked ? .white.opacity(0.92) : .white.opacity(0.38))
            )
            .shadow(color: .black.opacity(0.45), radius: 8, x: 0, y: 3)
        }
        .buttonStyle(.plain)
    }

    private func lockCircleButton(isActive: Bool, size: CGFloat = 46) -> some View {
        let locked = isActive && feedPlayer.isSentenceLocked
        let isLarge = size >= 45
        return Button {
            if isActive { feedPlayer.toggleSentenceLock() }
        } label: {
            Image(systemName: locked ? "repeat.1.circle.fill" : "repeat.1")
                .font(.system(size: isLarge ? 19 : 17, weight: .semibold))
                .frame(width: size, height: size)
                .background(
                    locked ? EPTheme.green.opacity(0.28) : Color.black.opacity(0.36),
                    in: Circle()
                )
                .overlay(
                    Circle().stroke(
                        locked ? EPTheme.green.opacity(0.72) : Color.white.opacity(0.16),
                        lineWidth: 1.0
                    )
                )
                .foregroundStyle(locked ? EPTheme.green : .white.opacity(0.90))
                .shadow(color: .black.opacity(0.45), radius: 8, x: 0, y: 3)
        }
        .buttonStyle(.plain)
    }

    private func slowCircleButton(isActive: Bool, size: CGFloat = 46) -> some View {
        let slowOn = isActive && feedPlayer.isSlowReplaying
        let isLarge = size >= 45
        return Button {
            if isActive { feedPlayer.toggleSlowMode() }
        } label: {
            Image(systemName: "tortoise.fill")
                .font(.system(size: isLarge ? 18 : 16, weight: .semibold))
                .frame(width: size, height: size)
                .background(
                    slowOn ? EPTheme.gold.opacity(0.28) : Color.black.opacity(0.36),
                    in: Circle()
                )
                .overlay(
                    Circle().stroke(
                        slowOn ? EPTheme.gold.opacity(0.75) : Color.white.opacity(0.16),
                        lineWidth: 1.0
                    )
                )
                .foregroundStyle(slowOn ? EPTheme.gold : .white.opacity(0.90))
                .shadow(color: .black.opacity(0.45), radius: 8, x: 0, y: 3)
        }
        .buttonStyle(.plain)
    }

    private func markCircleButton(isActive: Bool, size: CGFloat = 46) -> some View {
        let marked = isActive && feedPlayer.isCurrentMarked
        let isLarge = size >= 45
        return Button {
            if isActive { feedPlayer.toggleMarkCurrentSentence() }
        } label: {
            Image(systemName: marked ? "bookmark.fill" : "bookmark")
                .font(.system(size: isLarge ? 17.5 : 15.5, weight: .semibold))
                .frame(width: size, height: size)
                .background(
                    marked ? EPTheme.gold.opacity(0.28) : Color.black.opacity(0.36),
                    in: Circle()
                )
                .overlay(
                    Circle().stroke(
                        marked ? EPTheme.gold.opacity(0.75) : Color.white.opacity(0.16),
                        lineWidth: 1.0
                    )
                )
                .foregroundStyle(marked ? EPTheme.gold : .white.opacity(0.90))
                .shadow(color: .black.opacity(0.45), radius: 8, x: 0, y: 3)
        }
        .buttonStyle(.plain)
    }

    private func pausedDockButton(
        icon: String,
        label: String,
        active: Bool,
        tint: Color,
        action: @escaping () -> Void
    ) -> some View {
        Button(action: action) {
            HStack(spacing: 4) {
                Image(systemName: icon)
                    .font(.system(size: 11.5, weight: .semibold))
                Text(label)
                    .font(.system(size: 11.5, weight: .medium))
                    .lineLimit(1)
                    .minimumScaleFactor(0.85)
            }
            .padding(.horizontal, 9.5)
            .padding(.vertical, 8)
            .background(active ? tint.opacity(0.24) : Color.white.opacity(0.11), in: Capsule())
            .overlay(
                Capsule().stroke(active ? tint.opacity(0.65) : Color.white.opacity(0.10), lineWidth: 0.8)
            )
            .foregroundStyle(active ? tint : .white.opacity(0.90))
        }
        .buttonStyle(.plain)
    }

    private func topHUD() -> some View {
        let activeClip = clips.indices.contains(currentClipPosition) ? clips[currentClipPosition] : clips.first
        let titleText = activeClip.map { "\(store.poolTitle(for: $0.poolId)) · \($0.episode.code)" } ?? "今日推荐"

        return HStack(spacing: 10) {
            Menu {
                Button("换一批推荐") {
                    rebuildFeed(shuffle: true)
                }
                Divider()
                ForEach([15, 30, 50, 80], id: \.self) { g in
                    Button("每日目标：\(g) 句") {
                        store.state.dailyGoal = g
                        store.saveState()
                    }
                }
            } label: {
                Text(titleText)
                    .font(.subheadline.weight(.medium))
                    .foregroundStyle(.white.opacity(0.86))
                    .lineLimit(1)
            }

            Spacer(minLength: 8)

            Text("\(currentClipPosition + 1)/\(clips.count)")
                .font(.caption.monospacedDigit())
                .foregroundStyle(.white.opacity(0.48))
        }
        .padding(.horizontal, 16)
        .padding(.top, 4)
    }

    private var emptyStateView: some View {
        VStack(spacing: 14) {
            Image(systemName: "film.stack")
                .font(.system(size: 44))
                .foregroundStyle(EPTheme.primary)
            Text("本地还没有可刷的精听切片")
                .font(.headline)
                .foregroundStyle(.white)
            Text("请前往「连接电脑」同步剧集，或通过文件 App 导入 Library 目录。")
                .font(.subheadline)
                .foregroundStyle(EPTheme.textSecondary)
                .multilineTextAlignment(.center)
                .padding(.horizontal, 32)
        }
    }

    // MARK: - Feed Lifecycle

    private func loadFeedIfNeeded() {
        if clips.isEmpty || !store.isGlobalFeedFreshForToday() {
            rebuildFeed(shuffle: false, restoreSaved: true)
        }
    }

    private func performGuardedScrollRestore(to targetId: String, proxy: ScrollViewProxy) {
        isRestoringScroll = true
        // Wait one layout tick so LazyVStack registers all IDs, then jump cleanly without animation
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.06) {
            var tx = Transaction()
            tx.disablesAnimations = true
            withTransaction(tx) {
                proxy.scrollTo(targetId, anchor: .top)
                scrolledClipId = targetId
            }
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.14) {
                if scrolledClipId != targetId {
                    withTransaction(tx) {
                        proxy.scrollTo(targetId, anchor: .top)
                        scrolledClipId = targetId
                    }
                }
                isRestoringScroll = false
                scrollTargetToRestore = nil
                activateScrolledClipIfActive()
            }
        }
    }

    private func rebuildFeed(shuffle: Bool = false, restoreSaved: Bool = false) {
        let playablePools = store.pools.filter { p in
            p.episodes.contains { store.hasLocalVideo(for: $0, in: p.id) }
        }
        guard !playablePools.isEmpty else {
            clips = []
            scrolledClipId = nil
            return
        }

        if shuffle {
            let excludeIds = Set(clips.map(\.id))
            let excludeKeys = Set(clips.map { "\($0.episode.id)#\($0.focusSentenceIdx)" })
            let built = RecommenderEngine.buildGlobalDailyFeed(
                pools: playablePools,
                state: store.state,
                maxClips: 24,
                excludeClipIds: excludeIds,
                excludeSentenceKeys: excludeKeys,
                shuffleJitter: 0.35
            )
            store.saveGlobalFeedClips(built)
            store.saveFeedOrder(built.map(\.id), for: LibraryStore.globalFeedKey)
            pendingResumePosition = nil
            isRestoringScroll = false
            scrollTargetToRestore = nil
            clips = built
            scrolledClipId = built.first?.id
            activateScrolledClipIfActive()
            return
        }

        let resolvedClips: [FeedClip]
        if restoreSaved, let savedBatch = store.savedGlobalFeedClips(), !savedBatch.isEmpty {
            resolvedClips = savedBatch
        } else {
            let built = RecommenderEngine.buildGlobalDailyFeed(pools: playablePools, state: store.state, maxClips: 24)
            store.saveGlobalFeedClips(built)
            store.saveFeedOrder(built.map(\.id), for: LibraryStore.globalFeedKey)
            resolvedClips = built
        }

        clips = resolvedClips
        if restoreSaved,
           let savedId = store.savedFeedClipId(for: LibraryStore.globalFeedKey),
           resolvedClips.contains(where: { $0.id == savedId }),
           savedId != resolvedClips.first?.id {
            isRestoringScroll = true
            pendingResumePosition = store.savedFeedPosition(for: LibraryStore.globalFeedKey)
            scrollTargetToRestore = savedId
            scrolledClipId = savedId
        } else {
            isRestoringScroll = false
            scrollTargetToRestore = nil
            pendingResumePosition = restoreSaved ? store.savedFeedPosition(for: LibraryStore.globalFeedKey) : nil
            scrolledClipId = resolvedClips.first?.id
            activateScrolledClipIfActive()
        }
    }

    private func activateScrolledClipIfActive() {
        guard isTabActive,
              !isRestoringScroll,
              let id = scrolledClipId,
              let clip = clips.first(where: { $0.id == id })
        else { return }
        let resume = pendingResumePosition
        pendingResumePosition = nil
        feedPlayer.activate(clip: clip, store: store, startAt: resume, autoPlay: true)
    }
}
