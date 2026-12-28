import SwiftUI
import AVFoundation
import CoreMedia
import UIKit

// MARK: - Highlight Helper (New York Serif + Soft Highlight)

private func speakingHighlightedText(
    _ sentence: String,
    phrase: String,
    highlightColor: Color,
    underline: Bool = false
) -> AttributedString {
    var attr = AttributedString(sentence)
    let needle = phrase.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !needle.isEmpty else { return attr }

    let escaped = NSRegularExpression.escapedPattern(for: needle)
    if let regex = try? NSRegularExpression(pattern: "\\b\(escaped)\\w*\\b", options: [.caseInsensitive]) {
        let nsRange = NSRange(sentence.startIndex..<sentence.endIndex, in: sentence)
        let matches = regex.matches(in: sentence, options: [], range: nsRange)
        for m in matches {
            if let sRange = Range(m.range, in: sentence),
               let aStart = AttributedString.Index(sRange.lowerBound, within: attr),
               let aEnd = AttributedString.Index(sRange.upperBound, within: attr) {
                attr[aStart..<aEnd].foregroundColor = highlightColor
                if underline {
                    attr[aStart..<aEnd].underlineStyle = .single
                } else {
                    attr[aStart..<aEnd].backgroundColor = highlightColor.opacity(0.18)
                }
            }
        }
    }
    return attr
}

// MARK: - iOS Voice Recorder & Mirror Player

@MainActor
final class IOSSpeakingVoiceMirror: NSObject, ObservableObject, AVAudioPlayerDelegate {
    @Published var isRecording: Bool = false
    @Published var isPlayingUser: Bool = false
    @Published var recordedURLs: [String: URL] = [:]
    @Published var statusNote: String = ""

    private var recorder: AVAudioRecorder?
    private var audioPlayer: AVAudioPlayer?
    private var activeCardId: String?
    private var onUserFinished: (() -> Void)?

    func hasRecording(for cardId: String) -> Bool {
        guard let url = recordedURLs[cardId] else { return false }
        return FileManager.default.fileExists(atPath: url.path)
    }

    func toggleRecord(for cardId: String, onCompleted: @escaping () -> Void) {
        if isRecording {
            stopRecording(triggerCompleted: onCompleted)
            return
        }
        stopPlayback()

        let startRec: () -> Void = { [weak self] in
            guard let self else { return }
            let session = AVAudioSession.sharedInstance()
            do {
                try session.setCategory(.playAndRecord, mode: .default, options: [.defaultToSpeaker, .allowBluetooth])
                try session.setActive(true)
            } catch {
                self.statusNote = "音频会话切换失败：\(error.localizedDescription)"
                return
            }

            let safe = cardId.replacingOccurrences(of: "#", with: "_").replacingOccurrences(of: "/", with: "_")
            let url = FileManager.default.temporaryDirectory.appendingPathComponent("ep_speak_\(safe).m4a")
            try? FileManager.default.removeItem(at: url)
            let settings: [String: Any] = [
                AVFormatIDKey: Int(kAudioFormatMPEG4AAC),
                AVSampleRateKey: 44_100,
                AVNumberOfChannelsKey: 1,
                AVEncoderAudioQualityKey: AVAudioQuality.high.rawValue
            ]
            do {
                let rec = try AVAudioRecorder(url: url, settings: settings)
                rec.prepareToRecord()
                if rec.record() {
                    self.recorder = rec
                    self.activeCardId = cardId
                    self.isRecording = true
                    self.statusNote = "正在录音… 按原片节奏说一遍，说完再点一次"
                } else {
                    self.statusNote = "无法启动麦克风录音"
                }
            } catch {
                self.statusNote = "麦克风启动失败：\(error.localizedDescription)"
            }
        }

        let session = AVAudioSession.sharedInstance()
        switch session.recordPermission {
        case .granted:
            startRec()
        case .undetermined:
            session.requestRecordPermission { granted in
                Task { @MainActor in
                    if granted {
                        startRec()
                    } else {
                        self.statusNote = "请在系统设置 → 隐私与安全性 → 麦克风中允许 English Player"
                    }
                }
            }
        default:
            statusNote = "请在系统设置 → 隐私与安全性 → 麦克风中允许 English Player"
        }
    }

    func stopRecording(triggerCompleted: (() -> Void)? = nil) {
        guard isRecording, let rec = recorder else { return }
        let url = rec.url
        let cid = activeCardId
        rec.stop()
        recorder = nil
        isRecording = false
        restorePlaybackSession()
        if let cid, FileManager.default.fileExists(atPath: url.path) {
            let normalizedURL = VoiceRecordingNormalizer.normalize(inputURL: url)
            recordedURLs[cid] = normalizedURL
            triggerCompleted?()
        }
    }

    func playUserRecording(for cardId: String, onFinished: @escaping () -> Void) {
        guard let url = recordedURLs[cardId], FileManager.default.fileExists(atPath: url.path) else {
            onFinished()
            return
        }
        stopPlayback()
        restorePlaybackSession()
        do {
            let player = try AVAudioPlayer(contentsOf: url)
            player.delegate = self
            player.prepareToPlay()
            audioPlayer = player
            onUserFinished = onFinished
            isPlayingUser = true
            player.play()
        } catch {
            isPlayingUser = false
            onFinished()
        }
    }

    func stopPlayback() {
        audioPlayer?.stop()
        audioPlayer = nil
        isPlayingUser = false
        onUserFinished = nil
    }

    private func restorePlaybackSession() {
        let session = AVAudioSession.sharedInstance()
        try? session.setCategory(.playback, mode: .default)
        try? session.setActive(true)
    }

    nonisolated func audioPlayerDidFinishPlaying(_ player: AVAudioPlayer, successfully flag: Bool) {
        Task { @MainActor in
            self.isPlayingUser = false
            let cb = self.onUserFinished
            self.onUserFinished = nil
            cb?()
        }
    }
}

// MARK: - Cross-Show Echo Video Card (iOS Native AVPlayer)

private struct IOSSpeakingEchoCardView: View {
    @EnvironmentObject var store: LibraryStore
    let echo: SpeakingEchoItem
    let slowMode: Bool
    let activePlayToken: String?
    let onWillPlay: (String) -> Void

    @State private var player = AVPlayer()
    @State private var isPlaying: Bool = false
    @State private var progress: Double = 0
    @State private var showZh: Bool = false
    @State private var timeObserver: Any? = nil

    private var hasVideo: Bool {
        store.hasLocalVideo(for: echo.episode, in: echo.poolId)
    }

    private var startSec: Double { max(0.0, echo.sentence.start - 0.20) }
    private var endSec: Double { max(startSec + 0.8, echo.sentence.end + 0.30) }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if hasVideo {
                ZStack {
                    AVPlayerSurfaceView(player: player)
                        .aspectRatio(store.aspectRatio(for: echo.episode), contentMode: .fit)

                    VStack {
                        HStack {
                            Text("\(echo.poolTitleZh) \(echo.episode.code)")
                                .font(.system(size: 11, weight: .semibold))
                                .foregroundStyle(.white.opacity(0.92))
                                .padding(.horizontal, 8)
                                .padding(.vertical, 3)
                                .background(.black.opacity(0.58), in: Capsule())
                            Spacer()
                        }
                        .padding(8)
                        Spacer()
                    }
                    .allowsHitTesting(false)

                    if !isPlaying {
                        Circle()
                            .fill(Color.white.opacity(0.92))
                            .frame(width: 40, height: 40)
                            .shadow(color: .black.opacity(0.32), radius: 8, y: 3)
                            .overlay {
                                Image(systemName: "play.fill")
                                    .font(.system(size: 14))
                                    .foregroundStyle(Color.black)
                                    .offset(x: 1.5)
                            }
                            .allowsHitTesting(false)
                    }

                    VStack {
                        Spacer()
                        GeometryReader { geo in
                            ZStack(alignment: .leading) {
                                Rectangle().fill(.white.opacity(0.18))
                                Rectangle()
                                    .fill(slowMode ? EPTheme.gold : .white.opacity(0.9))
                                    .frame(width: geo.size.width * min(max(progress, 0), 1))
                            }
                        }
                        .frame(height: 2.5)
                    }
                    .allowsHitTesting(false)
                }
                .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                .contentShape(Rectangle())
                .onTapGesture { togglePlay() }
            } else {
                HStack {
                    Text("\(echo.poolTitleZh) \(echo.episode.code)")
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(EPTheme.textSecondary)
                    Spacer()
                }
            }

            VStack(alignment: .leading, spacing: 5) {
                Text(speakingHighlightedText(echo.sentence.textEn, phrase: echo.matchedPhrase, highlightColor: EPTheme.green))
                    .font(.system(size: 16, weight: .regular, design: .serif))
                    .foregroundStyle(EPTheme.textPrimary)
                    .fixedSize(horizontal: false, vertical: true)

                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    if let simple = echo.simpleEn, !simple.isEmpty {
                        Text(simple)
                            .font(.system(size: 12.5))
                            .foregroundStyle(EPTheme.textSecondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if !echo.zh.isEmpty {
                        Button {
                            withAnimation(.easeOut(duration: 0.14)) { showZh.toggle() }
                        } label: {
                            Text("中")
                                .font(.system(size: 11, weight: .semibold))
                                .foregroundStyle(showZh ? EPTheme.gold : EPTheme.textSecondary)
                                .padding(.horizontal, 7)
                                .padding(.vertical, 2)
                                .background(EPTheme.cardElevated, in: RoundedRectangle(cornerRadius: 5, style: .continuous))
                                .overlay(RoundedRectangle(cornerRadius: 5, style: .continuous).stroke(EPTheme.border, lineWidth: 0.8))
                        }
                        .buttonStyle(.plain)
                    }
                }

                if showZh && !echo.zh.isEmpty {
                    Text(echo.zh)
                        .font(.system(size: 13))
                        .foregroundStyle(EPTheme.subtitleZh)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(.horizontal, 3)
        }
        .padding(10)
        .background(EPTheme.card, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).stroke(EPTheme.border, lineWidth: 1))
        .onAppear { loadPreviewIfNeeded() }
        .onDisappear { stop() }
        .onChange(of: activePlayToken) { _, newVal in
            if newVal != echo.id && isPlaying {
                pause()
            }
        }
        .onChange(of: slowMode) { _, newSlow in
            if isPlaying {
                player.rate = newSlow ? 0.75 : 1.0
            }
        }
    }

    private func loadPreviewIfNeeded() {
        guard hasVideo else { return }
        let url = store.videoURL(for: echo.episode, in: echo.poolId)
        if (player.currentItem?.asset as? AVURLAsset)?.url != url {
            player.automaticallyWaitsToMinimizeStalling = false
            let item = AVPlayerItem(url: url)
            DialogueAudioBooster.apply(to: item, gain: 2.8)
            player.replaceCurrentItem(with: item)
            let previewT = CMTime(seconds: min(endSec, startSec + 0.35), preferredTimescale: 600)
            player.seek(to: previewT, toleranceBefore: .zero, toleranceAfter: .zero)
        }
    }

    private func togglePlay() {
        if isPlaying {
            pause()
            return
        }
        guard hasVideo else { return }
        onWillPlay(echo.id)
        loadPreviewIfNeeded()
        removeObserver()
        let dur = max(0.3, endSec - startSec)
        let seekT = CMTime(seconds: startSec, preferredTimescale: 600)
        player.currentItem?.cancelPendingSeeks()
        player.seek(to: seekT, toleranceBefore: .zero, toleranceAfter: .zero) { finished in
            guard finished else { return }
            Task { @MainActor in
                self.isPlaying = true
                self.progress = 0
                self.player.playImmediately(atRate: self.slowMode ? 0.75 : 1.0)
                self.timeObserver = self.player.addPeriodicTimeObserver(
                    forInterval: CMTime(seconds: 0.04, preferredTimescale: 600),
                    queue: .main
                ) { t in
                    let sec = t.seconds
                    guard sec.isFinite else { return }
                    self.progress = min(1.0, max(0.0, (sec - self.startSec) / dur))
                    if sec >= self.endSec - 0.03 {
                        self.player.pause()
                        self.isPlaying = false
                        self.progress = 1.0
                        self.removeObserver()
                    }
                }
            }
        }
    }

    private func pause() {
        player.pause()
        isPlaying = false
        removeObserver()
    }

    private func stop() {
        pause()
        player.replaceCurrentItem(with: nil)
    }

    private func removeObserver() {
        if let obs = timeObserver {
            player.removeTimeObserver(obs)
            timeObserver = nil
        }
    }
}

// MARK: - Main Daily Speaking View (每日说 · 替代手机端今日推荐)

struct DailySpeakingView: View {
    @EnvironmentObject var store: LibraryStore
    let isTabActive: Bool

    @AppStorage("iosSpeakingDailyCount") private var dailyCount: Int = 15

    @State private var deck: [SpeakingCardItem] = []
    @State private var currentIdx: Int = 0
    @State private var completedIds: Set<String> = []
    @State private var finished: Bool = false

    @State private var mainPlayer = AVPlayer()
    @State private var isMainPlaying: Bool = false
    @State private var mainProgress: Double = 0
    @State private var timeObserver: Any? = nil
    @State private var activePlayToken: String? = nil
    @State private var seekGeneration: Int = 0

    @State private var slowMode: Bool = false
    @State private var blindMode: Bool = false
    @State private var revealedInBlind: Bool = false
    @State private var showZh: Bool = false
    @State private var currentCardReplays: Int = 0
    @State private var currentCardUsedSlow: Bool = false
    @State private var isComparing: Bool = false

    @State private var cardTransitionOffset: CGFloat = 0
    @State private var cardTransitionOpacity: Double = 1.0

    @StateObject private var voiceMirror = IOSSpeakingVoiceMirror()

    private let lightHaptic = UIImpactFeedbackGenerator(style: .light)
    private let mediumHaptic = UIImpactFeedbackGenerator(style: .medium)

    private var currentCard: SpeakingCardItem? {
        deck.indices.contains(currentIdx) ? deck[currentIdx] : nil
    }

    /// Filter pools to episodes whose video files exist locally on the iPhone so every card plays smoothly.
    private var localPlayablePools: [PoolManifest] {
        store.pools.compactMap { pool in
            let localEps = pool.episodes.filter { store.hasLocalVideo(for: $0, in: pool.id) }
            guard !localEps.isEmpty else { return nil }
            return PoolManifest(
                version: pool.version,
                id: pool.id,
                title: pool.title,
                titleZh: pool.titleZh,
                episodes: localEps
            )
        }
    }

    var body: some View {
        NavigationStack {
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        Color.clear.frame(height: 1).id("speaking-top")

                        topProgressBar

                        if finished {
                            finishCard(scrollProxy: proxy)
                        } else if let card = currentCard {
                            cardContent(card: card, scrollProxy: proxy)
                                .offset(x: cardTransitionOffset)
                                .opacity(cardTransitionOpacity)
                        } else {
                            emptyStateCard
                        }
                    }
                    .padding(.horizontal, 16)
                    .padding(.top, 8)
                    .padding(.bottom, 28)
                }
                .background(EPTheme.canvas.ignoresSafeArea())
                .navigationTitle("每日说")
                .navigationBarTitleDisplayMode(.inline)
                .onAppear {
                    configureAudioSession()
                    mainPlayer.automaticallyWaitsToMinimizeStalling = false
                    if deck.isEmpty {
                        loadDailyDeck(autoPlayFirst: false)
                    }
                }
                .onDisappear {
                    stopAllMedia()
                }
                .onChange(of: isTabActive) { _, active in
                    if !active {
                        stopAllMedia()
                    } else if deck.isEmpty {
                        loadDailyDeck(autoPlayFirst: false)
                    }
                }
                .onChange(of: store.pools.count) { _, _ in
                    if deck.isEmpty {
                        loadDailyDeck(autoPlayFirst: false)
                    }
                }
            }
        }
    }

    private func configureAudioSession() {
        let session = AVAudioSession.sharedInstance()
        try? session.setCategory(.playback, mode: .default)
        try? session.setActive(true)
    }

    // MARK: - Top Progress & Controls Bar

    private var topProgressBar: some View {
        HStack(spacing: 10) {
            let total = max(1, deck.count)
            let displayNum = finished ? total : min(currentIdx + 1, total)
            Text("\(displayNum) / \(total)")
                .font(.system(size: 12.5, weight: .semibold).monospacedDigit())
                .foregroundStyle(EPTheme.textSecondary)

            GeometryReader { geo in
                ZStack(alignment: .leading) {
                    Capsule().fill(Color.white.opacity(0.10))
                    let ratio = finished ? 1.0 : Double(displayNum) / Double(total)
                    Capsule()
                        .fill(EPTheme.primary)
                        .frame(width: geo.size.width * min(max(ratio, 0), 1))
                        .animation(.easeOut(duration: 0.25), value: ratio)
                }
            }
            .frame(height: 4)

            Button {
                lightHaptic.impactOccurred()
                blindMode.toggle()
                revealedInBlind = false
            } label: {
                HStack(spacing: 4) {
                    Image(systemName: blindMode ? "eye.slash.fill" : "eye.slash")
                        .font(.system(size: 11))
                    Text("盲听")
                        .font(.system(size: 11.5, weight: .medium))
                }
                .foregroundStyle(blindMode ? EPTheme.primary : EPTheme.textSecondary)
                .padding(.horizontal, 10)
                .padding(.vertical, 5)
                .background(
                    blindMode ? EPTheme.primary.opacity(0.18) : EPTheme.cardElevated,
                    in: Capsule()
                )
                .overlay(Capsule().stroke(blindMode ? EPTheme.primary.opacity(0.45) : EPTheme.border, lineWidth: 0.8))
            }
            .buttonStyle(.plain)

            Menu {
                ForEach([10, 15, 20], id: \.self) { n in
                    Button {
                        dailyCount = n
                        loadDailyDeck(count: n, excludeCurrent: false, autoPlayFirst: false)
                    } label: {
                        Text(n == dailyCount ? "✓ 每轮 \(n) 句" : "每轮 \(n) 句")
                    }
                }
            } label: {
                Text("\(dailyCount)句")
                    .font(.system(size: 11.5, weight: .medium).monospacedDigit())
                    .foregroundStyle(EPTheme.textSecondary)
                    .padding(.horizontal, 9)
                    .padding(.vertical, 5)
                    .background(EPTheme.cardElevated, in: Capsule())
                    .overlay(Capsule().stroke(EPTheme.border, lineWidth: 0.8))
            }

            Button {
                lightHaptic.impactOccurred()
                loadDailyDeck(count: dailyCount, excludeCurrent: true, autoPlayFirst: true)
            } label: {
                Image(systemName: "arrow.triangle.2.circlepath")
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(EPTheme.textSecondary)
                    .frame(width: 28, height: 28)
                    .background(EPTheme.cardElevated, in: Circle())
                    .overlay(Circle().stroke(EPTheme.border, lineWidth: 0.8))
            }
            .buttonStyle(.plain)
        }
    }

    // MARK: - Main Card Content

    private func cardContent(card: SpeakingCardItem, scrollProxy: ScrollViewProxy) -> some View {
        VStack(alignment: .leading, spacing: 14) {
            // ① Hero Card (Video + Quote + Simple EN + Controls)
            VStack(alignment: .leading, spacing: 0) {
                heroVideoSurface(card: card)

                VStack(alignment: .leading, spacing: 0) {
                    let isBlurred = blindMode && !revealedInBlind
                    Text(speakingHighlightedText(card.sentence.textEn, phrase: card.targetPhrase, highlightColor: EPTheme.gold))
                        .font(.system(size: 21, weight: .regular, design: .serif))
                        .foregroundStyle(EPTheme.textPrimary)
                        .lineSpacing(3)
                        .fixedSize(horizontal: false, vertical: true)
                        .blur(radius: isBlurred ? 8 : 0)
                        .contentShape(Rectangle())
                        .onTapGesture {
                            if isBlurred {
                                withAnimation(.easeOut(duration: 0.16)) { revealedInBlind = true }
                            }
                        }

                    // Simple EN + inline 中 pill
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        if let simple = card.simpleEn, !simple.isEmpty {
                            Text(simple)
                                .font(.system(size: 13.5))
                                .foregroundStyle(EPTheme.textSecondary)
                                .fixedSize(horizontal: false, vertical: true)
                        } else {
                            Text("Key expression: \(card.targetPhrase)")
                                .font(.system(size: 13))
                                .foregroundStyle(EPTheme.textSecondary.opacity(0.85))
                        }

                        if !card.zh.isEmpty {
                            Button {
                                withAnimation(.easeOut(duration: 0.14)) { showZh.toggle() }
                            } label: {
                                Text("中")
                                    .font(.system(size: 11, weight: .semibold))
                                    .foregroundStyle(showZh ? EPTheme.gold : EPTheme.textSecondary)
                                    .padding(.horizontal, 7)
                                    .padding(.vertical, 2)
                                    .background(EPTheme.cardElevated, in: RoundedRectangle(cornerRadius: 5, style: .continuous))
                                    .overlay(RoundedRectangle(cornerRadius: 5, style: .continuous).stroke(EPTheme.border, lineWidth: 0.8))
                            }
                            .buttonStyle(.plain)
                        }
                    }
                    .padding(.top, 8)

                    if showZh && !card.zh.isEmpty {
                        Text(card.zh)
                            .font(.system(size: 13.5))
                            .foregroundStyle(EPTheme.subtitleZh)
                            .fixedSize(horizontal: false, vertical: true)
                            .padding(.top, 5)
                    }

                    // Tactile action buttons
                    HStack(spacing: 8) {
                        Button {
                            lightHaptic.impactOccurred()
                            playMainClip(countAsReplay: true)
                        } label: {
                            HStack(spacing: 5) {
                                Image(systemName: "arrow.counterclockwise")
                                    .font(.system(size: 11.5, weight: .medium))
                                Text("重播")
                                    .font(.system(size: 13, weight: .medium))
                            }
                            .foregroundStyle(EPTheme.textPrimary)
                            .padding(.horizontal, 12)
                            .padding(.vertical, 8)
                            .background(EPTheme.cardElevated, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                            .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).stroke(EPTheme.border, lineWidth: 0.8))
                        }
                        .buttonStyle(.plain)

                        Button {
                            lightHaptic.impactOccurred()
                            slowMode.toggle()
                            if slowMode { currentCardUsedSlow = true }
                            if isMainPlaying { mainPlayer.rate = slowMode ? 0.75 : 1.0 }
                        } label: {
                            Text("0.75x")
                                .font(.system(size: 13, weight: .medium))
                                .foregroundStyle(slowMode ? EPTheme.gold : EPTheme.textPrimary)
                                .padding(.horizontal, 11)
                                .padding(.vertical, 8)
                                .background(
                                    slowMode ? EPTheme.gold.opacity(0.18) : EPTheme.cardElevated,
                                    in: RoundedRectangle(cornerRadius: 10, style: .continuous)
                                )
                                .overlay(
                                    RoundedRectangle(cornerRadius: 10, style: .continuous)
                                        .stroke(slowMode ? EPTheme.gold.opacity(0.45) : EPTheme.border, lineWidth: 0.8)
                                )
                        }
                        .buttonStyle(.plain)

                        Button {
                            mediumHaptic.impactOccurred()
                            toggleRecord(for: card)
                        } label: {
                            HStack(spacing: 5) {
                                Image(systemName: voiceMirror.isRecording ? "stop.fill" : "mic.fill")
                                    .font(.system(size: 11.5))
                                Text(voiceMirror.isRecording ? "说完点我" : (voiceMirror.hasRecording(for: card.id) ? "重录" : "跟读"))
                                    .font(.system(size: 13, weight: .medium))
                            }
                            .foregroundStyle(voiceMirror.isRecording ? .white : EPTheme.textPrimary)
                            .padding(.horizontal, 12)
                            .padding(.vertical, 8)
                            .background(
                                voiceMirror.isRecording ? EPTheme.red : EPTheme.cardElevated,
                                in: RoundedRectangle(cornerRadius: 10, style: .continuous)
                            )
                            .overlay(
                                RoundedRectangle(cornerRadius: 10, style: .continuous)
                                    .stroke(voiceMirror.isRecording ? Color.clear : EPTheme.border, lineWidth: 0.8)
                            )
                        }
                        .buttonStyle(.plain)

                        if voiceMirror.hasRecording(for: card.id) {
                            Button {
                                lightHaptic.impactOccurred()
                                playUserVoiceOnly(for: card)
                            } label: {
                                HStack(spacing: 4) {
                                    Image(systemName: voiceMirror.isPlayingUser ? "stop.fill" : "speaker.wave.2.fill")
                                        .font(.system(size: 11.5))
                                    Text(voiceMirror.isPlayingUser ? "停止" : "我的录音")
                                        .font(.system(size: 13, weight: .medium))
                                }
                                .foregroundStyle(EPTheme.green)
                                .padding(.horizontal, 11)
                                .padding(.vertical, 8)
                                .background(EPTheme.green.opacity(0.16), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                                .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).stroke(EPTheme.green.opacity(0.4), lineWidth: 0.8))
                            }
                            .buttonStyle(.plain)
                        }

                        Spacer(minLength: 0)
                    }
                    .padding(.top, 12)

                    if !voiceMirror.statusNote.isEmpty {
                        Text(voiceMirror.statusNote)
                            .font(.system(size: 12))
                            .foregroundStyle(EPTheme.gold)
                            .padding(.top, 7)
                    }
                }
                .padding(.horizontal, 6)
                .padding(.top, 12)
            }
            .padding(10)
            .padding(.bottom, 4)
            .background(EPTheme.card, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 18, style: .continuous).stroke(EPTheme.border, lineWidth: 1))

            // ② Cross-show Real Video Echoes
            if !card.echoes.isEmpty {
                VStack(alignment: .leading, spacing: 8) {
                    Text("其他剧里也这样用")
                        .font(.system(size: 12.5, weight: .semibold))
                        .foregroundStyle(EPTheme.textSecondary)
                        .padding(.leading, 2)

                    VStack(spacing: 12) {
                        ForEach(card.echoes) { echo in
                            IOSSpeakingEchoCardView(
                                echo: echo,
                                slowMode: slowMode,
                                activePlayToken: activePlayToken,
                                onWillPlay: { token in
                                    pauseMain()
                                    voiceMirror.stopPlayback()
                                    activePlayToken = token
                                }
                            )
                            .id(echo.id)
                        }
                    }
                }
            }

            // ③ Scenario Variations
            if !card.variations.isEmpty {
                VStack(alignment: .leading, spacing: 8) {
                    Text("换个场景 · 顺嘴跟读")
                        .font(.system(size: 12.5, weight: .semibold))
                        .foregroundStyle(EPTheme.textSecondary)
                        .padding(.leading, 2)

                    VStack(alignment: .leading, spacing: 11) {
                        ForEach(card.variations) { v in
                            HStack(alignment: .top, spacing: 10) {
                                RoundedRectangle(cornerRadius: 1)
                                    .fill(EPTheme.primary.opacity(0.65))
                                    .frame(width: 2.5)
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(v.scene)
                                        .font(.system(size: 11.5, weight: .semibold))
                                        .foregroundStyle(EPTheme.textSecondary)
                                    Text(speakingHighlightedText(v.textEn, phrase: v.highlight ?? card.targetPhrase, highlightColor: EPTheme.gold, underline: true))
                                        .font(.system(size: 16, weight: .regular, design: .serif))
                                        .foregroundStyle(EPTheme.textPrimary)
                                        .fixedSize(horizontal: false, vertical: true)
                                }
                            }
                            .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    .padding(.horizontal, 14)
                    .padding(.vertical, 12)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(EPTheme.card, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).stroke(EPTheme.border, lineWidth: 1))
                }
            }

            // Footer: Previous + Primary Next CTA
            HStack {
                if currentIdx > 0 {
                    Button {
                        lightHaptic.impactOccurred()
                        switchToCard(currentIdx - 1, direction: -1, scrollProxy: scrollProxy)
                    } label: {
                        HStack(spacing: 4) {
                            Image(systemName: "chevron.left")
                                .font(.system(size: 12, weight: .semibold))
                            Text("上一句")
                                .font(.system(size: 14, weight: .medium))
                        }
                        .foregroundStyle(EPTheme.textSecondary)
                        .padding(.vertical, 8)
                        .padding(.horizontal, 4)
                    }
                    .buttonStyle(.plain)
                }

                Spacer()

                Button {
                    mediumHaptic.impactOccurred()
                    completeCurrentAndAdvance(card: card, scrollProxy: scrollProxy)
                } label: {
                    HStack(spacing: 6) {
                        Text(currentIdx == deck.count - 1 ? "完成今天这轮" : "读顺了，下一句")
                            .font(.system(size: 14, weight: .semibold))
                        Image(systemName: currentIdx == deck.count - 1 ? "checkmark" : "arrow.right")
                            .font(.system(size: 12, weight: .semibold))
                    }
                    .foregroundStyle(.white)
                    .padding(.horizontal, 18)
                    .padding(.vertical, 10)
                    .background(EPTheme.primary, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                }
                .buttonStyle(.plain)
            }
            .padding(.top, 4)
        }
    }

    // MARK: - Hero Native Video Surface

    private func heroVideoSurface(card: SpeakingCardItem) -> some View {
        let ratio = store.aspectRatio(for: card.episode)
        return ZStack {
            AVPlayerSurfaceView(player: mainPlayer)
                .aspectRatio(ratio, contentMode: .fit)

            VStack {
                HStack {
                    Text("\(card.poolTitleZh) \(card.episode.code) · \(card.reasonBadge)")
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(.white.opacity(0.94))
                        .padding(.horizontal, 10)
                        .padding(.vertical, 4)
                        .background(.black.opacity(0.58), in: Capsule())
                    Spacer()
                }
                .padding(10)
                Spacer()
            }
            .allowsHitTesting(false)

            if !isMainPlaying {
                Circle()
                    .fill(Color.white.opacity(0.92))
                    .frame(width: 50, height: 50)
                    .shadow(color: .black.opacity(0.32), radius: 10, y: 4)
                    .overlay {
                        Image(systemName: "play.fill")
                            .font(.system(size: 17))
                            .foregroundStyle(Color.black)
                            .offset(x: 1.5)
                    }
                    .allowsHitTesting(false)
            }

            VStack {
                Spacer()
                GeometryReader { geo in
                    ZStack(alignment: .leading) {
                        Rectangle().fill(.white.opacity(0.18))
                        Rectangle()
                            .fill(slowMode ? EPTheme.gold : .white.opacity(0.92))
                            .frame(width: geo.size.width * min(max(mainProgress, 0), 1))
                    }
                }
                .frame(height: 3)
            }
            .allowsHitTesting(false)
        }
        .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
        .contentShape(Rectangle())
        .onTapGesture {
            lightHaptic.impactOccurred()
            if isMainPlaying { pauseMain() } else { playMainClip(countAsReplay: true) }
        }
    }

    // MARK: - Finish & Empty States

    private func finishCard(scrollProxy: ScrollViewProxy) -> some View {
        VStack(spacing: 14) {
            Circle()
                .fill(EPTheme.green.opacity(0.18))
                .frame(width: 52, height: 52)
                .overlay {
                    Image(systemName: "checkmark")
                        .font(.system(size: 22, weight: .semibold))
                        .foregroundStyle(EPTheme.green)
                }
            Text("今日 \(deck.count) 句开口已完成")
                .font(.system(size: 22, weight: .regular, design: .serif))
                .foregroundStyle(EPTheme.textPrimary)
            Text("遗忘曲线已自动更新（今日累计 \(store.todaySpeakingCount()) 句 · 连续 \(max(1, store.state.trainingStats.streak)) 天）")
                .font(.system(size: 13))
                .foregroundStyle(EPTheme.textSecondary)
                .multilineTextAlignment(.center)

            HStack(spacing: 10) {
                Button {
                    loadDailyDeck(count: 10, excludeCurrent: true, autoPlayFirst: true)
                    withAnimation { scrollProxy.scrollTo("speaking-top", anchor: .top) }
                } label: {
                    Text("再来 10 句")
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(.white)
                        .padding(.horizontal, 18)
                        .padding(.vertical, 10)
                        .background(EPTheme.primary, in: RoundedRectangle(cornerRadius: 11, style: .continuous))
                }
                .buttonStyle(.plain)

                Button {
                    finished = false
                    switchToCard(0, direction: 1, scrollProxy: scrollProxy)
                } label: {
                    Text("再刷一遍")
                        .font(.system(size: 14, weight: .medium))
                        .foregroundStyle(EPTheme.textPrimary)
                        .padding(.horizontal, 16)
                        .padding(.vertical, 10)
                        .background(EPTheme.cardElevated, in: RoundedRectangle(cornerRadius: 11, style: .continuous))
                        .overlay(RoundedRectangle(cornerRadius: 11, style: .continuous).stroke(EPTheme.border, lineWidth: 0.8))
                }
                .buttonStyle(.plain)
            }
            .padding(.top, 6)
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, 44)
        .padding(.horizontal, 20)
        .background(EPTheme.card, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 18, style: .continuous).stroke(EPTheme.border, lineWidth: 1))
    }

    private var emptyStateCard: some View {
        VStack(spacing: 14) {
            Image(systemName: "waveform")
                .font(.system(size: 32, weight: .light))
                .foregroundStyle(EPTheme.textSecondary)
            Text("本地还没有可开口练习的剧集")
                .font(.system(size: 15.5, weight: .medium))
                .foregroundStyle(EPTheme.textPrimary)
            Text("请先前往「连接电脑」同步至少一集视频，或刷新本地片库。")
                .font(.system(size: 13))
                .foregroundStyle(EPTheme.textSecondary)
                .multilineTextAlignment(.center)
            Button {
                store.scanLocalLibrary()
                loadDailyDeck(autoPlayFirst: false)
            } label: {
                Text("刷新每日说")
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(.white)
                    .padding(.horizontal, 18)
                    .padding(.vertical, 9)
                    .background(EPTheme.primary, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
            }
            .buttonStyle(.plain)
        }
        .frame(maxWidth: .infinity)
        .padding(36)
        .background(EPTheme.card, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 18, style: .continuous).stroke(EPTheme.border, lineWidth: 1))
    }

    // MARK: - Deck Loading & Forgetting Curve Update

    private func loadDailyDeck(count: Int? = nil, excludeCurrent: Bool = false, autoPlayFirst: Bool) {
        let targetCount = count ?? dailyCount
        stopAllMedia()
        let pools = localPlayablePools
        guard !pools.isEmpty else {
            deck = []
            currentIdx = 0
            finished = false
            return
        }
        let exclude = excludeCurrent ? Set(deck.map(\.id)).union(completedIds) : Set<String>()
        var built = RecommenderEngine.buildDailySpeakingDeck(
            pools: pools,
            state: store.state,
            notes: store.speakingNotes,
            count: targetCount,
            excludeIds: exclude
        )
        if built.isEmpty && !exclude.isEmpty {
            built = RecommenderEngine.buildDailySpeakingDeck(
                pools: pools,
                state: store.state,
                notes: store.speakingNotes,
                count: targetCount
            )
        }
        deck = built
        currentIdx = 0
        finished = false
        resetPerCardUI()
        loadCurrentVideo(autoPlay: autoPlayFirst)
    }

    private func completeCurrentAndAdvance(card: SpeakingCardItem, scrollProxy: ScrollViewProxy) {
        completedIds.insert(card.id)
        store.recordSpeakingComplete(
            poolId: card.poolId,
            episode: card.episode,
            sentence: card.sentence,
            usedSlow: currentCardUsedSlow,
            replayCount: currentCardReplays
        )

        if currentIdx + 1 >= deck.count {
            stopAllMedia()
            withAnimation(.easeOut(duration: 0.2)) {
                finished = true
            }
            withAnimation(.easeOut(duration: 0.25)) {
                scrollProxy.scrollTo("speaking-top", anchor: .top)
            }
        } else {
            switchToCard(currentIdx + 1, direction: 1, scrollProxy: scrollProxy)
        }
    }

    private func switchToCard(_ target: Int, direction: CGFloat, scrollProxy: ScrollViewProxy) {
        guard deck.indices.contains(target) else { return }
        stopAllMedia()
        withAnimation(.easeIn(duration: 0.14)) {
            cardTransitionOffset = direction >= 0 ? -16 : 16
            cardTransitionOpacity = 0
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.14) {
            currentIdx = target
            resetPerCardUI()
            cardTransitionOffset = direction >= 0 ? 16 : -16
            withAnimation(.easeOut(duration: 0.22)) {
                scrollProxy.scrollTo("speaking-top", anchor: .top)
                cardTransitionOffset = 0
                cardTransitionOpacity = 1
            }
            loadCurrentVideo(autoPlay: true)
        }
    }

    private func resetPerCardUI() {
        mainProgress = 0
        revealedInBlind = false
        showZh = false
        currentCardReplays = 0
        currentCardUsedSlow = false
        voiceMirror.statusNote = ""
    }

    // MARK: - Native AVPlayer Clip Playback

    private func clipBounds(for card: SpeakingCardItem) -> (start: Double, end: Double) {
        let start = max(0.0, card.sentence.start - 0.20)
        let end = max(start + 0.8, card.sentence.end + 0.30)
        return (start, end)
    }

    private func loadCurrentVideo(autoPlay: Bool) {
        guard let card = currentCard else { return }
        let url = store.videoURL(for: card.episode, in: card.poolId)
        guard FileManager.default.fileExists(atPath: url.path) else { return }

        removeMainObserver()
        if (mainPlayer.currentItem?.asset as? AVURLAsset)?.url != url {
            let item = AVPlayerItem(url: url)
            DialogueAudioBooster.apply(to: item, gain: 2.8)
            mainPlayer.replaceCurrentItem(with: item)
        }
        let bounds = clipBounds(for: card)
        let previewTime = autoPlay ? bounds.start : min(bounds.end, bounds.start + 0.35)
        let seekT = CMTime(seconds: previewTime, preferredTimescale: 600)
        seekGeneration += 1
        let gen = seekGeneration
        mainPlayer.currentItem?.cancelPendingSeeks()
        mainPlayer.seek(to: seekT, toleranceBefore: .zero, toleranceAfter: .zero) { finished in
            guard finished else { return }
            Task { @MainActor in
                guard self.seekGeneration == gen else { return }
                if autoPlay {
                    self.playMainClip(countAsReplay: false)
                }
            }
        }
    }

    private func playMainClip(countAsReplay: Bool, onEnded: (() -> Void)? = nil) {
        guard let card = currentCard else { return }
        let url = store.videoURL(for: card.episode, in: card.poolId)
        guard FileManager.default.fileExists(atPath: url.path) else { return }

        configureAudioSession()
        activePlayToken = "main"
        voiceMirror.stopPlayback()
        if countAsReplay { currentCardReplays += 1 }

        removeMainObserver()
        if (mainPlayer.currentItem?.asset as? AVURLAsset)?.url != url {
            let item = AVPlayerItem(url: url)
            DialogueAudioBooster.apply(to: item, gain: 2.8)
            mainPlayer.replaceCurrentItem(with: item)
        }

        let bounds = clipBounds(for: card)
        let dur = max(0.3, bounds.end - bounds.start)
        let seekT = CMTime(seconds: bounds.start, preferredTimescale: 600)
        seekGeneration += 1
        let gen = seekGeneration
        mainPlayer.currentItem?.cancelPendingSeeks()
        mainPlayer.seek(to: seekT, toleranceBefore: .zero, toleranceAfter: .zero) { finished in
            guard finished else { return }
            Task { @MainActor in
                guard self.seekGeneration == gen else { return }
                self.isMainPlaying = true
                self.mainProgress = 0
                self.mainPlayer.playImmediately(atRate: self.slowMode ? 0.75 : 1.0)
                self.timeObserver = self.mainPlayer.addPeriodicTimeObserver(
                    forInterval: CMTime(seconds: 0.04, preferredTimescale: 600),
                    queue: .main
                ) { t in
                    let sec = t.seconds
                    guard sec.isFinite else { return }
                    self.mainProgress = min(1.0, max(0.0, (sec - bounds.start) / dur))
                    if sec >= bounds.end - 0.03 {
                        self.mainPlayer.pause()
                        self.isMainPlaying = false
                        self.mainProgress = 1.0
                        self.removeMainObserver()
                        onEnded?()
                    }
                }
            }
        }
    }

    private func pauseMain() {
        mainPlayer.pause()
        isMainPlaying = false
        isComparing = false
        removeMainObserver()
    }

    private func stopAllMedia() {
        pauseMain()
        activePlayToken = nil
        voiceMirror.stopRecording()
        voiceMirror.stopPlayback()
    }

    private func removeMainObserver() {
        if let obs = timeObserver {
            mainPlayer.removeTimeObserver(obs)
            timeObserver = nil
        }
    }

    // MARK: - Recording & Mirror Compare

    private func toggleRecord(for card: SpeakingCardItem) {
        pauseMain()
        activePlayToken = nil
        voiceMirror.toggleRecord(for: card.id) {
            playUserVoiceOnly(for: card)
        }
    }

    private func playUserVoiceOnly(for card: SpeakingCardItem) {
        if voiceMirror.isPlayingUser {
            voiceMirror.stopPlayback()
            voiceMirror.statusNote = ""
            return
        }
        pauseMain()
        activePlayToken = nil
        isComparing = false
        voiceMirror.statusNote = "正在播放你的录音…"
        voiceMirror.playUserRecording(for: card.id) {
            self.voiceMirror.statusNote = ""
        }
    }
}
