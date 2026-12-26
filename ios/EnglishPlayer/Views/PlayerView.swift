import SwiftUI
import AVFoundation

struct AVPlayerSurfaceView: UIViewRepresentable {
    let player: AVPlayer

    func makeUIView(context: Context) -> PlayerLayerView {
        let view = PlayerLayerView()
        view.attach(player: player)
        return view
    }

    func updateUIView(_ uiView: PlayerLayerView, context: Context) {
        uiView.attach(player: player)
    }

    final class PlayerLayerView: UIView {
        override class var layerClass: AnyClass { AVPlayerLayer.self }
        var playerLayer: AVPlayerLayer { layer as! AVPlayerLayer }
        private weak var retainedPlayer: AVPlayer?
        private var observers: [NSObjectProtocol] = []

        override init(frame: CGRect) {
            super.init(frame: frame)
            backgroundColor = .black
            playerLayer.videoGravity = .resizeAspect
            installLifecycleObservers()
        }

        required init?(coder: NSCoder) {
            fatalError("init(coder:) has not been implemented")
        }

        deinit {
            for obs in observers {
                NotificationCenter.default.removeObserver(obs)
            }
        }

        func attach(player: AVPlayer) {
            retainedPlayer = player
            if UIApplication.shared.applicationState != .background {
                if playerLayer.player !== player {
                    playerLayer.player = player
                }
            }
        }

        private func installLifecycleObservers() {
            let nc = NotificationCenter.default
            observers.append(
                nc.addObserver(forName: UIApplication.didEnterBackgroundNotification, object: nil, queue: .main) { [weak self] _ in
                    // Detach AVPlayerLayer so iOS continues audio playback in background instead of auto-pausing!
                    self?.playerLayer.player = nil
                }
            )
            observers.append(
                nc.addObserver(forName: UIApplication.willEnterForegroundNotification, object: nil, queue: .main) { [weak self] _ in
                    guard let self, let player = self.retainedPlayer else { return }
                    self.playerLayer.player = player
                }
            )
        }
    }
}

struct PlayerView: View {
    let launchMode: PlayerLaunchMode
    var isTabActive: Bool = true

    @EnvironmentObject var store: LibraryStore
    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var scenePhase
    @StateObject private var controller = VideoPlayerController()

    @State private var showLandscapeChrome: Bool = true
    @State private var hideChromeTask: Task<Void, Never>? = nil
    @State private var isScrubbing: Bool = false
    @State private var scrubValue: Double = 0
    @State private var activePrep: PrepGuideRequest? = nil
    @State private var replayPulse: Bool = false

    // Vertical Douyin-style episode paging state (Board / Full Episode mode)
    @State private var scrolledEpisodeId: String?
    @State private var isRestoringScroll: Bool
    @State private var scrollTargetToRestore: String?
    @State private var isLandscapeMode: Bool = false

    init(launchMode: PlayerLaunchMode, isTabActive: Bool = true) {
        self.launchMode = launchMode
        self.isTabActive = isTabActive
        if case .episode(_, let ep, _) = launchMode {
            _scrolledEpisodeId = State(initialValue: ep.id)
            _isRestoringScroll = State(initialValue: true)
            _scrollTargetToRestore = State(initialValue: ep.id)
        } else {
            _scrolledEpisodeId = State(initialValue: nil)
            _isRestoringScroll = State(initialValue: false)
            _scrollTargetToRestore = State(initialValue: nil)
        }
    }

    private var activePoolId: String {
        switch launchMode {
        case .episode(let poolId, _, _): return poolId
        case .feed(let poolId, _, _): return poolId
        }
    }

    private var episodeList: [EpisodeManifest] {
        switch launchMode {
        case .episode(let poolId, let ep, _):
            if let pool = store.pools.first(where: { $0.id == poolId }), !pool.episodes.isEmpty {
                return pool.episodes
            }
            return [ep]
        case .feed:
            return []
        }
    }

    private var shouldHideTabBar: Bool {
        isLandscapeMode || (isTabActive && controller.isPlaying && !isScrubbing)
    }

    var body: some View {
        GeometryReader { geo in
            let isLandscape = geo.size.width > geo.size.height

            ZStack {
                Color(red: 0.027, green: 0.035, blue: 0.055).ignoresSafeArea()

                if controller.feedFinished {
                    feedFinishedView
                } else if isLandscape {
                    landscapeLayout(size: geo.size)
                } else if !episodeList.isEmpty {
                    portraitEpisodePager(size: geo.size)
                } else if let error = controller.missingFileError {
                    missingFileView(error)
                } else {
                    portraitSingleLayout(size: geo.size)
                }

                // Subtle non-blocking toast near top center
                if let toast = controller.toastText {
                    VStack {
                        Text(toast)
                            .font(.caption.weight(.medium))
                            .foregroundStyle(.white.opacity(0.92))
                            .padding(.horizontal, 14)
                            .padding(.vertical, 7)
                            .background(.black.opacity(0.72), in: Capsule())
                            .overlay(Capsule().stroke(Color.white.opacity(0.12), lineWidth: 0.8))
                            .padding(.top, isLandscape ? 16 : 56)
                        Spacer()
                    }
                    .allowsHitTesting(false)
                    .transition(.opacity.combined(with: .move(edge: .top)))
                    .animation(.easeOut(duration: 0.2), value: controller.toastText)
                }
            }
            .onChange(of: isLandscape) { _, landscape in
                isLandscapeMode = landscape
            }
            .onAppear {
                isLandscapeMode = isLandscape
            }
        }
        .ignoresSafeArea(edges: .bottom)
        .statusBarHidden(isLandscapeMode)
        .navigationBarBackButtonHidden(true)
        .toolbar(.hidden, for: .navigationBar)
        .toolbar(shouldHideTabBar ? .hidden : .visible, for: .tabBar)
        .animation(.easeInOut(duration: 0.2), value: shouldHideTabBar)
        .onChange(of: isTabActive) { _, active in
            if !active {
                controller.pause()
            }
        }
        .onChange(of: launchMode) { _, newMode in
            if case .episode(_, let ep, _) = newMode {
                isRestoringScroll = true
                scrollTargetToRestore = ep.id
                scrolledEpisodeId = ep.id
            }
            controller.load(mode: newMode, store: store)
        }
        .onAppear {
            UIApplication.shared.isIdleTimerDisabled = true
            if case .episode(_, let ep, _) = launchMode {
                isRestoringScroll = true
                scrollTargetToRestore = ep.id
                scrolledEpisodeId = ep.id
            }
            controller.load(mode: launchMode, store: store)
            scheduleChromeAutoHide()
        }
        .onChange(of: scrolledEpisodeId) { _, newId in
            guard let newId else { return }
            if isRestoringScroll {
                if let target = scrollTargetToRestore, newId != target {
                    return
                }
            }
            if let ep = episodeList.first(where: { $0.id == newId }),
               controller.episode?.id != ep.id {
                isScrubbing = false
                controller.switchToEpisode(poolId: activePoolId, episode: ep, startAt: nil, store: store)
            }
        }
        .onChange(of: controller.episode?.id) { _, newEpId in
            guard let newEpId, scrolledEpisodeId != newEpId else { return }
            isScrubbing = false
            scrollTargetToRestore = newEpId
            scrolledEpisodeId = newEpId
        }
        .onChange(of: scenePhase) { _, newPhase in
            if newPhase == .inactive || newPhase == .background {
                controller.savePositionNow()
            }
        }
        .onDisappear {
            UIApplication.shared.isIdleTimerDisabled = false
            hideChromeTask?.cancel()
            controller.tearDown()
            requestOrientation(.portrait)
        }
        .sheet(item: $activePrep, onDismiss: {
            controller.play()
        }) { req in
            PrepGuideSheetView(request: req, onStartListening: nil)
        }
    }

    private func requestOrientation(_ mask: UIInterfaceOrientationMask) {
        guard let scene = UIApplication.shared.connectedScenes.first as? UIWindowScene else { return }
        scene.requestGeometryUpdate(.iOS(interfaceOrientations: mask)) { _ in }
    }

    private func triggerReplayWithPulse() {
        controller.replayCurrentSentence()
        replayPulse = true
        Task {
            try? await Task.sleep(nanoseconds: 420_000_000)
            replayPulse = false
        }
    }

    private func performGuardedScrollRestore(to targetId: String, proxy: ScrollViewProxy) {
        isRestoringScroll = true
        scrolledEpisodeId = targetId
        let jump = {
            var tx = Transaction()
            tx.disablesAnimations = true
            withTransaction(tx) {
                proxy.scrollTo(targetId, anchor: .top)
                scrolledEpisodeId = targetId
            }
        }
        jump()
        DispatchQueue.main.async { jump() }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.08) { jump() }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) {
            isRestoringScroll = false
            scrollTargetToRestore = nil
        }
    }

    private func switchEpisodeByDelta(_ delta: Int) {
        guard !episodeList.isEmpty else { return }
        let currentId = controller.episode?.id ?? scrolledEpisodeId
        guard let idx = episodeList.firstIndex(where: { $0.id == currentId }) else { return }
        let nextIdx = idx + delta
        guard episodeList.indices.contains(nextIdx) else {
            controller.showToast(delta > 0 ? "已是最后一集" : "已是第一集", duration: 1.2)
            return
        }
        let targetEp = episodeList[nextIdx]
        isScrubbing = false
        scrolledEpisodeId = targetEp.id
        controller.switchToEpisode(poolId: activePoolId, episode: targetEp, startAt: nil, store: store)
    }

    // MARK: - Ultra-Minimal Cinema Vertical Episode Pager

    private func portraitEpisodePager(size: CGSize) -> some View {
        let w = size.width
        let h = size.height
        let episodes = episodeList

        return ZStack {
            ScrollViewReader { scrollProxy in
                ScrollView(.vertical) {
                    // Use eager VStack (10-15 lightweight episode slots) instead of LazyVStack so
                    // scrollTo("E10") & paging offsets are 100% pixel-exact from Frame 1!
                    VStack(spacing: 0) {
                        ForEach(episodes) { ep in
                            episodeCard(episode: ep, w: w, h: h)
                                .frame(width: w, height: h)
                                .id(ep.id)
                        }
                    }
                    .scrollTargetLayout()
                }
                .scrollIndicators(.hidden)
                .scrollTargetBehavior(.paging)
                .scrollPosition(id: $scrolledEpisodeId)
                .scrollClipDisabled(false)
                .contentMargins(.all, 0, for: .scrollContent)
                .onChange(of: scrollTargetToRestore) { _, targetId in
                    guard let targetId else { return }
                    performGuardedScrollRestore(to: targetId, proxy: scrollProxy)
                }
                .onChange(of: h) { _, _ in
                    if let currentId = controller.episode?.id ?? scrolledEpisodeId {
                        var tx = Transaction()
                        tx.disablesAnimations = true
                        withTransaction(tx) {
                            scrollProxy.scrollTo(currentId, anchor: .top)
                        }
                    }
                }
                .onAppear {
                    if let targetId = scrollTargetToRestore ?? controller.episode?.id ?? scrolledEpisodeId {
                        performGuardedScrollRestore(to: targetId, proxy: scrollProxy)
                    }
                }
            }
            .frame(width: w, height: h)
            .clipShape(Rectangle())

            // Fixed outer HUD overlays (NEVER scroll or drift with pages!)
            portraitTopHUD(w: w, h: h)
            portraitFixedOverlays(w: w, h: h)
        }
    }

    private func portraitSingleLayout(size: CGSize) -> some View {
        let w = size.width
        let h = size.height
        return ZStack {
            if let ep = controller.episode {
                episodeCard(episode: ep, w: w, h: h)
                    .frame(width: w, height: h)
            }
            portraitTopHUD(w: w, h: h)
            portraitFixedOverlays(w: w, h: h)
        }
    }

    /// Minimal Top Bar: 2.5pt current-sentence hairline + single-line title only.
    private func portraitTopHUD(w: CGFloat, h: CGFloat) -> some View {
        VStack(spacing: 8) {
            sentenceBeatBar
                .padding(.horizontal, 16)
                .padding(.top, 6)
                .allowsHitTesting(false)

            HStack(spacing: 10) {
                Button {
                    dismiss()
                } label: {
                    Image(systemName: "chevron.left")
                        .font(.system(size: 15, weight: .semibold))
                        .frame(width: 30, height: 30)
                        .foregroundStyle(.white.opacity(0.78))
                }
                .buttonStyle(.plain)

                if let ep = controller.episode {
                    Text("\(ep.code) · \(ep.title)")
                        .font(.subheadline.weight(.medium))
                        .foregroundStyle(.white.opacity(0.86))
                        .lineLimit(1)
                }

                Spacer(minLength: 8)
            }
            .padding(.horizontal, 14)

            Spacer()
        }
        .frame(width: w, height: h)
    }

    private func episodeCard(episode ep: EpisodeManifest, w: CGFloat, h: CGFloat) -> some View {
        let isActive = (controller.episode?.id == ep.id)
        let hasFile = store.hasLocalVideo(for: ep, in: activePoolId)
        let rawAspect = (isActive ? controller.videoAspectRatio : nil) ?? store.aspectRatio(for: ep)
        let aspect = min(max(rawAspect, 0.75), 2.55)
        let videoH = min(w / aspect, h * 0.56)

        return ZStack {
            // Clean subtle ambient cinema backdrop
            Color(red: 0.027, green: 0.035, blue: 0.055)
            if let thumb = store.thumbnails[ep.id] {
                Image(uiImage: thumb)
                    .resizable()
                    .scaledToFill()
                    .frame(width: w, height: h)
                    .blur(radius: 52)
                    .opacity(0.20)
                    .clipped()
                    .allowsHitTesting(false)
            }
            LinearGradient(
                colors: [
                    Color.black.opacity(0.74),
                    Color.black.opacity(0.28),
                    Color.black.opacity(0.86)
                ],
                startPoint: .top,
                endPoint: .bottom
            )
            .frame(width: w, height: h)
            .allowsHitTesting(false)

            // Full-Screen Gesture Hotzone:
            // Double-tap -> Replay current sentence
            // Single-tap -> Play/Pause (pausing reveals secondary controls & scrubber)
            // Swipe Right -> Next sentence | Swipe Left -> Previous sentence
            // Swipe Up/Down -> Next/Previous episode (handled natively by ScrollView paging)
            Color.clear
                .frame(width: w, height: h)
                .contentShape(Rectangle())
                .onTapGesture(count: 2) {
                    if isActive { triggerReplayWithPulse() }
                }
                .onTapGesture(count: 1) {
                    if isActive { controller.togglePlayPause() }
                }
                .simultaneousGesture(
                    DragGesture(minimumDistance: 28, coordinateSpace: .local).onEnded { val in
                        guard isActive else { return }
                        let dx = val.translation.width
                        let dy = val.translation.height
                        guard abs(dx) > 36 && abs(dx) > abs(dy) * 1.5 else { return }
                        if dx > 36 {
                            controller.nextSentence()
                        } else if dx < -36 {
                            controller.previousSentence()
                        }
                    }
                )

            // Vertically Centered Cinema Stage (adapts to each video's natural aspect ratio, 16:9 / 2.39:1 / etc.)
            VStack(spacing: 0) {
                Spacer().frame(height: max(54, (h - videoH) * 0.30))

                ZStack(alignment: .topLeading) {
                    if isActive && hasFile {
                        AVPlayerSurfaceView(player: controller.player)
                            .frame(width: w, height: videoH)
                            .background(Color.black)
                            .allowsHitTesting(false)
                    } else if let thumb = store.thumbnails[ep.id] {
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

                    if isActive && !hasFile {
                        VStack(spacing: 8) {
                            Image(systemName: "icloud.and.arrow.down")
                                .font(.title2)
                                .foregroundStyle(EPTheme.gold)
                            Text("本地未找到本集视频，请在「连接电脑」同步")
                                .font(.caption)
                                .foregroundStyle(.white.opacity(0.88))
                        }
                        .padding(14)
                        .background(.black.opacity(0.65), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                        .frame(width: w, height: videoH)
                        .allowsHitTesting(false)
                    }

                    if isActive && hasFile && !controller.isPlaying {
                        Image(systemName: "play.fill")
                            .font(.system(size: 34))
                            .foregroundStyle(.white.opacity(0.86))
                            .padding(18)
                            .background(.black.opacity(0.42), in: Circle())
                            .frame(width: w, height: videoH)
                            .allowsHitTesting(false)
                    }

                    if isActive && replayPulse {
                        Image(systemName: "arrow.counterclockwise")
                            .font(.system(size: 26, weight: .bold))
                            .foregroundStyle(.white.opacity(0.92))
                            .padding(16)
                            .background(EPTheme.primary.opacity(0.50), in: Circle())
                            .frame(width: w, height: videoH)
                            .transition(.scale.combined(with: .opacity))
                            .allowsHitTesting(false)
                    }
                }
                .frame(width: w, height: videoH)
                .shadow(color: .black.opacity(0.65), radius: 18, x: 0, y: 8)

                // Full-width symmetrically centered cinema subtitles directly below the video frame
                if isActive {
                    fixedSubtitleCanvas(isLandscape: false)
                        .frame(width: w - 32)
                        .padding(.top, 12)
                        .allowsHitTesting(false)
                } else {
                    Color.clear
                        .frame(height: 98)
                        .allowsHitTesting(false)
                }

                Spacer()
            }
            .frame(width: w, height: h)
        }
        .frame(width: w, height: h)
        .clipped()
    }

    /// Fixed outer overlays (always aligned to viewport, completely decoupled from ScrollView paging!)
    private func portraitFixedOverlays(w: CGFloat, h: CGFloat) -> some View {
        let showPausedControls = (!controller.isPlaying || isScrubbing)
        let activeEp = controller.episode

        return ZStack {
            // Fixed-Position Right-Side 3-Button Column (Subtitle / Lock / 0.75x Slow) — below video & subtitles, never shifts!
            VStack {
                Spacer()
                HStack {
                    Spacer()
                    VStack(spacing: 10) {
                        subtitleCircleButton(isActive: true, size: 46)
                        lockCircleButton(isActive: true, size: 46)
                        slowCircleButton(isActive: true, size: 46)
                    }
                }
                .padding(.horizontal, 14)
                .padding(.bottom, 168)
            }
            .frame(width: w, height: h)

            // Bottom Paused Controls Overlay (Mark / Speed / Prep / Landscape + Scrubber; fades in ONLY when paused)
            VStack {
                Spacer()
                if showPausedControls {
                    VStack(spacing: 12) {
                        HStack(spacing: 8) {
                            pausedDockButton(
                                icon: controller.isCurrentMarked ? "bookmark.fill" : "bookmark",
                                label: controller.isCurrentMarked ? "已标记" : "标记",
                                active: controller.isCurrentMarked,
                                tint: EPTheme.gold
                            ) {
                                controller.toggleMarkCurrentSentence()
                            }

                            pausedDockButton(
                                icon: "gauge.with.needle",
                                label: String(format: "%.2gx", controller.playbackRate),
                                active: abs(controller.playbackRate - 1.0) > 0.02 && !controller.isSlowReplaying,
                                tint: EPTheme.primary
                            ) {
                                controller.cycleBaseSpeed()
                            }

                            if let ep = activeEp, let prepURL = store.prepGuideURL(for: ep, in: activePoolId) {
                                pausedDockButton(
                                    icon: "book.pages",
                                    label: "预习",
                                    active: false,
                                    tint: EPTheme.primary
                                ) {
                                    controller.pause()
                                    activePrep = PrepGuideRequest(poolId: activePoolId, episode: ep, fileURL: prepURL)
                                }
                            }

                            pausedDockButton(
                                icon: "arrow.up.left.and.arrow.down.right",
                                label: "横屏",
                                active: false,
                                tint: .white
                            ) {
                                requestOrientation(.landscapeRight)
                            }
                        }

                        // Episode Scrubber (only visible when paused!)
                        HStack(spacing: 8) {
                            Text(TimeFmt.mmss(isScrubbing ? scrubValue : controller.currentTime))
                                .font(.system(size: 11).monospacedDigit())
                                .foregroundStyle(.white.opacity(0.62))

                            Slider(
                                value: Binding(
                                    get: { isScrubbing ? scrubValue : controller.currentTime },
                                    set: { val in
                                        scrubValue = val
                                        isScrubbing = true
                                    }
                                ),
                                in: 0...max(1, controller.duration),
                                onEditingChanged: { editing in
                                    if !editing {
                                        controller.seek(to: scrubValue)
                                        isScrubbing = false
                                    }
                                }
                            )
                            .tint(EPTheme.primary)

                            Text(TimeFmt.mmss(controller.duration))
                                .font(.system(size: 11).monospacedDigit())
                                .foregroundStyle(.white.opacity(0.62))
                        }
                    }
                    .padding(.horizontal, 16)
                    .padding(.bottom, 96)
                    .transition(.opacity.combined(with: .move(edge: .bottom)))
                }
            }
            .frame(width: w, height: h)
            .animation(.easeOut(duration: 0.2), value: showPausedControls)
        }
    }

    private func subtitleCircleButton(isActive: Bool, size: CGFloat = 46) -> some View {
        let enUnlocked = isActive && controller.englishUnlocked
        let zhUnlocked = isActive && controller.chineseUnlocked
        let isShowing = zhUnlocked ? (controller.englishVisible && controller.chineseVisible) : (enUnlocked && controller.englishVisible)
        let activeTint: Color = zhUnlocked ? EPTheme.subtitleZh : EPTheme.primary
        let isLarge = size >= 45

        return Button {
            if isActive { controller.toggleAllUnlockedSubtitles() }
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
        let locked = isActive && controller.isSentenceLocked
        let isLarge = size >= 45
        return Button {
            if isActive { controller.toggleSentenceLock() }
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
        let slowOn = isActive && controller.isSlowReplaying
        let isLarge = size >= 45
        return Button {
            if isActive { controller.toggleSlowMode() }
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

    // MARK: - Landscape Full-Screen Cinema Mode

    private func landscapeLayout(size: CGSize) -> some View {
        let showControls = !controller.isPlaying || showLandscapeChrome

        return ZStack {
            AVPlayerSurfaceView(player: controller.player)
                .ignoresSafeArea()

            videoGestureOverlay
                .simultaneousGesture(
                    TapGesture(count: 1).onEnded {
                        controller.togglePlayPause()
                        withAnimation(.easeInOut(duration: 0.2)) {
                            showLandscapeChrome = !controller.isPlaying
                        }
                    }
                )

            // Pure top hairline sentence progress bar
            VStack {
                sentenceBeatBar
                    .padding(.horizontal, 24)
                    .padding(.top, 6)
                    .allowsHitTesting(false)
                Spacer()
            }

            // Always-accessible fixed-position 3-button cluster at right edge (Subtitle / Lock / 0.75x Slow)
            VStack {
                Spacer()
                HStack {
                    Spacer()
                    VStack(spacing: 12) {
                        subtitleCircleButton(isActive: true, size: 44)
                        lockCircleButton(isActive: true, size: 44)
                        slowCircleButton(isActive: true, size: 44)
                    }
                }
                .padding(.trailing, 22)
                Spacer()
            }

            // Fixed-slot Netflix-style floating subtitles at bottom of frame
            VStack {
                Spacer()
                fixedSubtitleCanvas(isLandscape: true)
                    .padding(.horizontal, 74)
                    .padding(.bottom, showControls ? 74 : 20)
            }
            .allowsHitTesting(false)

            // Minimal controls revealed on pause
            if showControls {
                VStack {
                    HStack {
                        Button {
                            dismiss()
                        } label: {
                            Image(systemName: "xmark")
                                .font(.subheadline.bold())
                                .frame(width: 32, height: 32)
                                .background(.black.opacity(0.5), in: Circle())
                                .foregroundStyle(.white)
                        }
                        Text("\(controller.episode?.code ?? "") · \(controller.episode?.title ?? "")")
                            .font(.subheadline.weight(.medium))
                            .foregroundStyle(.white.opacity(0.9))
                            .shadow(radius: 4)
                        Spacer()
                        Button {
                            requestOrientation(.portrait)
                        } label: {
                            Image(systemName: "arrow.down.right.and.arrow.up.left")
                                .font(.caption.bold())
                                .frame(width: 32, height: 32)
                                .background(.black.opacity(0.5), in: Circle())
                                .foregroundStyle(.white)
                        }
                    }
                    .padding(.horizontal, 24)
                    .padding(.top, 16)

                    Spacer()

                    HStack(spacing: 12) {
                        pausedDockButton(
                            icon: controller.isCurrentMarked ? "bookmark.fill" : "bookmark",
                            label: controller.isCurrentMarked ? "已标记" : "标记",
                            active: controller.isCurrentMarked,
                            tint: EPTheme.gold
                        ) {
                            controller.toggleMarkCurrentSentence()
                        }

                        pausedDockButton(
                            icon: "gauge.with.needle",
                            label: String(format: "%.2gx", controller.playbackRate),
                            active: abs(controller.playbackRate - 1.0) > 0.02 && !controller.isSlowReplaying,
                            tint: EPTheme.primary
                        ) {
                            controller.cycleBaseSpeed()
                        }
                    }
                    .padding(.horizontal, 16)
                    .padding(.vertical, 8)
                    .background(.black.opacity(0.55), in: Capsule())
                    .padding(.bottom, 16)
                }
                .transition(.opacity)
            }
        }
    }

    // MARK: - Shared Cinema Components

    /// Whisper-minimal single hairline bar at the very top showing only the current sentence's progress (zero text/numbers).
    private var sentenceBeatBar: some View {
        let seg = controller.activeSentence
        let dur = max(0.15, seg?.duration ?? 1.0)
        let elapsed = seg.map { min(dur, max(0, controller.currentTime - $0.start)) } ?? 0
        let ratio = seg == nil ? 0.0 : min(1.0, max(0.0, elapsed / dur))
        let color: Color = {
            if controller.isSentenceLocked { return EPTheme.green.opacity(0.85) }
            if controller.isSlowReplaying { return EPTheme.gold.opacity(0.85) }
            return Color.white.opacity(0.62)
        }()

        return GeometryReader { geo in
            ZStack(alignment: .leading) {
                Capsule().fill(Color.white.opacity(0.10))
                Capsule()
                    .fill(color)
                    .frame(width: geo.size.width * ratio)
            }
        }
        .frame(height: 2.5)
    }

    /// Fixed-slot subtitle layout: English NEVER shifts vertically when Chinese appears below it!
    private func fixedSubtitleCanvas(isLandscape: Bool) -> some View {
        VStack(spacing: isLandscape ? 5 : 6) {
            ZStack {
                if controller.englishVisible, let en = controller.activeSentence?.textEn, !en.isEmpty {
                    Text(en)
                        .font(.custom("Helvetica Neue", size: isLandscape ? 22 : 19).weight(.semibold))
                        .foregroundStyle(EPTheme.subtitleEn)
                        .multilineTextAlignment(.center)
                        .lineLimit(2)
                        .minimumScaleFactor(0.8)
                        .shadow(color: .black.opacity(0.95), radius: 2, x: 0, y: 1.5)
                        .shadow(color: .black.opacity(0.7), radius: 6, x: 0, y: 2)
                } else {
                    Text(" ")
                        .font(.custom("Helvetica Neue", size: isLandscape ? 22 : 19).weight(.semibold))
                        .opacity(0)
                }
            }
            .frame(minHeight: isLandscape ? 32 : 46, alignment: .bottom)

            ZStack {
                if controller.chineseVisible, let zh = controller.activeSentence?.textZh, !zh.isEmpty {
                    Text(zh)
                        .font(.system(size: isLandscape ? 17 : 15, weight: .medium))
                        .foregroundStyle(EPTheme.subtitleZh)
                        .multilineTextAlignment(.center)
                        .lineLimit(2)
                        .minimumScaleFactor(0.85)
                        .shadow(color: .black.opacity(0.95), radius: 2, x: 0, y: 1.5)
                        .shadow(color: .black.opacity(0.65), radius: 5, x: 0, y: 2)
                } else {
                    Text(" ")
                        .font(.system(size: isLandscape ? 17 : 15, weight: .medium))
                        .opacity(0)
                }
            }
            .frame(minHeight: isLandscape ? 24 : 34, alignment: .top)
        }
        .frame(maxWidth: .infinity)
    }

    /// Whisper-subtle top-left unlocked hint (`英` / `英 · 中`), directly tappable!
    @ViewBuilder
    private var unlockedCornerIndicator: some View {
        if controller.englishUnlocked {
            HStack(spacing: 8) {
                Button {
                    controller.toggleEnglishSubtitle()
                } label: {
                    Text("英")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(controller.englishVisible ? Color.white.opacity(0.82) : Color.white.opacity(0.36))
                }
                .buttonStyle(.plain)

                if controller.chineseUnlocked {
                    Button {
                        controller.toggleChineseSubtitle()
                    } label: {
                        Text("中")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(controller.chineseVisible ? EPTheme.subtitleZh.opacity(0.88) : Color.white.opacity(0.36))
                    }
                    .buttonStyle(.plain)
                }
            }
            .padding(.horizontal, 8)
            .padding(.vertical, 3)
            .shadow(color: .black.opacity(0.9), radius: 2, x: 0, y: 1)
        }
    }

    private var videoGestureOverlay: some View {
        Color.clear
            .contentShape(Rectangle())
            .highPriorityGesture(
                TapGesture(count: 2).onEnded {
                    triggerReplayWithPulse()
                }
            )
            .gesture(
                DragGesture(minimumDistance: 36, coordinateSpace: .local).onEnded { val in
                    let dx = val.translation.width
                    let dy = val.translation.height
                    if abs(dx) > abs(dy) * 1.4 {
                        if dx > 36 {
                            controller.nextSentence()
                        } else if dx < -36 {
                            controller.previousSentence()
                        }
                    } else if abs(dy) > 48 && abs(dy) > abs(dx) * 1.4 {
                        if controller.isFeedMode {
                            if dy < -48 { controller.advanceFeedClip() }
                            else if dy > 48 { controller.previousFeedClip() }
                        } else {
                            if dy < -48 { switchEpisodeByDelta(1) }
                            else if dy > 48 { switchEpisodeByDelta(-1) }
                        }
                    }
                }
            )
    }

    private func scheduleChromeAutoHide() {
        hideChromeTask?.cancel()
        hideChromeTask = Task {
            try? await Task.sleep(nanoseconds: 2_000_000_000)
            if !Task.isCancelled && controller.isPlaying {
                await MainActor.run {
                    withAnimation(.easeInOut(duration: 0.25)) {
                        showLandscapeChrome = false
                    }
                }
            }
        }
    }

    private func missingFileView(_ msg: String) -> some View {
        VStack(spacing: 16) {
            Image(systemName: "exclamationmark.triangle.fill")
                .font(.largeTitle)
                .foregroundStyle(EPTheme.gold)
            Text(msg)
                .font(.subheadline)
                .foregroundStyle(.white)
                .multilineTextAlignment(.center)
            Button("返回") { dismiss() }
                .padding(.horizontal, 24)
                .padding(.vertical, 10)
                .background(EPTheme.primary, in: Capsule())
                .foregroundStyle(.white)
        }
        .padding(32)
    }

    private var feedFinishedView: some View {
        VStack(spacing: 18) {
            Image(systemName: "checkmark.seal.fill")
                .font(.system(size: 56))
                .foregroundStyle(EPTheme.green)
            Text("本批复习已完成")
                .font(.title2.bold())
                .foregroundStyle(.white)
            Text("你刚刚完成了 \(controller.feedClips.count) 段真实语境精听，重复输入正在让听感变得更自然。")
                .font(.subheadline)
                .foregroundStyle(EPTheme.textSecondary)
                .multilineTextAlignment(.center)
                .padding(.horizontal, 24)
            Button {
                dismiss()
            } label: {
                Text("返回今日推荐")
                    .font(.headline)
                    .padding(.horizontal, 28)
                    .padding(.vertical, 13)
                    .background(EPTheme.green, in: Capsule())
                    .foregroundStyle(.white)
            }
        }
        .padding(28)
    }
}
