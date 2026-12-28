import SwiftUI
import AppKit
import AVFoundation
import CoreMedia

// MARK: - On-Demand Native Clip Cache (Plays MP4 directly; caches 2-6s H.264/AAC clips for MKV via ffmpeg)

struct SpeakingPreparedClip: Equatable {
    let url: URL
    let startSec: Double
    let endSec: Double
    let aspectRatio: CGFloat
}

final class MacSpeakingClipCache {
    static let shared = MacSpeakingClipCache()

    private let cacheDir: URL
    private let queue = DispatchQueue(label: "com.englishplayer.speaking.clipcache", qos: .userInitiated, attributes: .concurrent)
    private let lock = NSLock()
    private var inFlight: [String: [(SpeakingPreparedClip?) -> Void]] = [:]
    private var aspectCache: [String: CGFloat] = [:]

    private init() {
        let home = FileManager.default.homeDirectoryForCurrentUser
        cacheDir = home.appendingPathComponent(".english-player/speaking-clips", isDirectory: true)
        try? FileManager.default.createDirectory(at: cacheDir, withIntermediateDirectories: true)
    }

    private func ffmpegPath() -> String? {
        let candidates = ["/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg", "/usr/bin/ffmpeg"]
        return candidates.first { FileManager.default.isExecutableFile(atPath: $0) }
    }

    private func naturalAspectRatio(for url: URL, fallback: CGFloat = 16.0 / 9.0) -> CGFloat {
        lock.lock()
        if let cached = aspectCache[url.path] {
            lock.unlock()
            return cached
        }
        lock.unlock()

        let asset = AVURLAsset(url: url)
        var ratio = fallback
        if let track = asset.tracks(withMediaType: .video).first {
            let transformed = track.naturalSize.applying(track.preferredTransform)
            let w = abs(transformed.width)
            let h = abs(transformed.height)
            if h > 1 && w > 1 {
                let r = w / h
                if r.isFinite && r > 0.5 && r < 3.2 {
                    ratio = r
                }
            }
        }
        lock.lock()
        aspectCache[url.path] = ratio
        lock.unlock()
        return ratio
    }

    func prepareClip(
        episode: EpisodeManifest,
        sentence: SentenceSegment,
        sourceURL: URL,
        isNativePlayable: Bool,
        fallbackAspect: CGFloat,
        completion: @escaping (SpeakingPreparedClip?) -> Void
    ) {
        let padBefore = 0.25
        let padAfter = 0.35
        let start = max(0.0, sentence.start - padBefore)
        let end = max(start + 0.8, sentence.end + padAfter)

        // Native MP4/MOV/M4V plays directly without transcoding
        if isNativePlayable {
            queue.async {
                let ratio = self.naturalAspectRatio(for: sourceURL, fallback: fallbackAspect)
                let prepared = SpeakingPreparedClip(url: sourceURL, startSec: start, endSec: end, aspectRatio: ratio)
                DispatchQueue.main.async { completion(prepared) }
            }
            return
        }

        // MKV / non-native containers: extract lightweight 540p H.264/AAC clip once and cache permanently
        let safeEp = episode.id.replacingOccurrences(of: "/", with: "_")
        let clipKey = "\(safeEp)_\(sentence.idx)"
        let outURL = cacheDir.appendingPathComponent("\(clipKey).mp4")

        if FileManager.default.fileExists(atPath: outURL.path),
           let attrs = try? FileManager.default.attributesOfItem(atPath: outURL.path),
           let size = attrs[.size] as? NSNumber, size.intValue > 6_000 {
            queue.async {
                let ratio = self.naturalAspectRatio(for: outURL, fallback: fallbackAspect)
                let dur = max(0.8, end - start)
                let prepared = SpeakingPreparedClip(url: outURL, startSec: 0, endSec: dur, aspectRatio: ratio)
                DispatchQueue.main.async { completion(prepared) }
            }
            return
        }

        // Deduplicate concurrent extractions for the same clip
        lock.lock()
        if inFlight[clipKey] != nil {
            inFlight[clipKey]?.append(completion)
            lock.unlock()
            return
        }
        inFlight[clipKey] = [completion]
        lock.unlock()

        queue.async {
            var result: SpeakingPreparedClip? = nil
            if let ffmpeg = self.ffmpegPath(), FileManager.default.fileExists(atPath: sourceURL.path) {
                let tmpURL = self.cacheDir.appendingPathComponent("\(clipKey).tmp.mp4")
                try? FileManager.default.removeItem(at: tmpURL)
                let dur = max(0.9, end - start)

                let proc = Process()
                proc.executableURL = URL(fileURLWithPath: ffmpeg)
                proc.arguments = [
                    "-y", "-v", "error",
                    "-ss", String(format: "%.3f", start),
                    "-t", String(format: "%.3f", dur),
                    "-i", sourceURL.path,
                    "-map", "0:v:0", "-map", "0:a:0",
                    "-vf", "scale=-2:540:flags=lanczos,format=yuv420p",
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23",
                    "-profile:v", "main", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-ac", "2", "-ar", "44100", "-b:a", "128k",
                    "-af", "dynaudnorm=f=150:g=15",
                    "-movflags", "+faststart",
                    tmpURL.path
                ]
                proc.standardOutput = Pipe()
                proc.standardError = Pipe()
                do {
                    try proc.run()
                    proc.waitUntilExit()
                    if proc.terminationStatus == 0, FileManager.default.fileExists(atPath: tmpURL.path) {
                        try? FileManager.default.removeItem(at: outURL)
                        try FileManager.default.moveItem(at: tmpURL, to: outURL)
                        let ratio = self.naturalAspectRatio(for: outURL, fallback: fallbackAspect)
                        result = SpeakingPreparedClip(url: outURL, startSec: 0, endSec: dur, aspectRatio: ratio)
                    } else {
                        try? FileManager.default.removeItem(at: tmpURL)
                    }
                } catch {
                    try? FileManager.default.removeItem(at: tmpURL)
                }
            }

            self.lock.lock()
            let callbacks = self.inFlight.removeValue(forKey: clipKey) ?? []
            self.lock.unlock()
            DispatchQueue.main.async {
                for cb in callbacks { cb(result) }
            }
        }
    }
}

// MARK: - Native Voice Recorder & Mirror Player

final class MacSpeakingVoiceMirror: NSObject, ObservableObject, AVAudioPlayerDelegate {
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

        let startRec = { [weak self] in
            guard let self else { return }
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

        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .authorized:
            startRec()
        case .notDetermined:
            AVCaptureDevice.requestAccess(for: .audio) { granted in
                DispatchQueue.main.async {
                    if granted {
                        startRec()
                    } else {
                        self.statusNote = "未授权麦克风，请在系统设置 → 隐私与安全性 → 麦克风中允许 English Player"
                    }
                }
            }
        default:
            statusNote = "未授权麦克风，请在系统设置 → 隐私与安全性 → 麦克风中允许 English Player"
        }
    }

    func stopRecording(triggerCompleted: (() -> Void)? = nil) {
        guard isRecording, let rec = recorder else { return }
        let url = rec.url
        let cid = activeCardId
        rec.stop()
        recorder = nil
        isRecording = false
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

    func audioPlayerDidFinishPlaying(_ player: AVAudioPlayer, successfully flag: Bool) {
        DispatchQueue.main.async {
            self.isPlayingUser = false
            let cb = self.onUserFinished
            self.onUserFinished = nil
            cb?()
        }
    }
}

// MARK: - Highlight Helper (New York Serif + Soft Wash Highlight)

private func highlightedSentenceText(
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
               let aRange = Range(sRange, in: attr) {
                attr[aRange].foregroundColor = highlightColor
                if underline {
                    attr[aRange].underlineStyle = .single
                } else {
                    attr[aRange].backgroundColor = highlightColor.opacity(0.14)
                }
            }
        }
    }
    return attr
}

// MARK: - Inline Cross-Show Echo Video Card

private struct MacSpeakingEchoCardView: View {
    @EnvironmentObject var store: MacLibraryStore
    let echo: SpeakingEchoItem
    let slowMode: Bool
    let activePlayToken: String?
    let onWillPlay: (String) -> Void

    @State private var player = AVPlayer()
    @State private var clip: SpeakingPreparedClip? = nil
    @State private var isLoading: Bool = false
    @State private var isPlaying: Bool = false
    @State private var progress: Double = 0
    @State private var showZh: Bool = false
    @State private var timeObserver: Any? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            ZStack {
                if let clip {
                    MacAVPlayerSurfaceView(player: player)
                        .aspectRatio(clip.aspectRatio, contentMode: .fit)
                } else {
                    Rectangle()
                        .fill(Color(red: 0.08, green: 0.08, blue: 0.075))
                        .aspectRatio(store.aspectRatio(for: echo.episode), contentMode: .fit)
                        .overlay {
                            if isLoading {
                                ProgressView()
                                    .controlSize(.small)
                                    .tint(.white)
                            }
                        }
                }

                // Top-left show badge
                VStack {
                    HStack {
                        Text("\(echo.poolTitleZh) \(echo.episode.code)")
                            .font(.system(size: 10.5, weight: .semibold))
                            .foregroundStyle(.white.opacity(0.92))
                            .padding(.horizontal, 8)
                            .padding(.vertical, 3)
                            .background(.black.opacity(0.55), in: Capsule())
                        Spacer()
                    }
                    .padding(8)
                    Spacer()
                }
                .allowsHitTesting(false)

                // Center play circle when paused
                if !isPlaying && !isLoading {
                    Circle()
                        .fill(Color(red: 0.98, green: 0.976, blue: 0.961).opacity(0.92))
                        .frame(width: 38, height: 38)
                        .shadow(color: .black.opacity(0.26), radius: 8, y: 3)
                        .overlay {
                            Image(systemName: "play.fill")
                                .font(.system(size: 13))
                                .foregroundStyle(MacTheme.textPrimary)
                                .offset(x: 1)
                        }
                        .allowsHitTesting(false)
                }

                // Hairline bottom progress bar
                VStack {
                    Spacer()
                    GeometryReader { geo in
                        ZStack(alignment: .leading) {
                            Rectangle().fill(.white.opacity(0.16))
                            Rectangle()
                                .fill(slowMode ? MacTheme.cinemaGold : .white.opacity(0.9))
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

            VStack(alignment: .leading, spacing: 4) {
                Text(highlightedSentenceText(echo.sentence.textEn, phrase: echo.matchedPhrase, highlightColor: MacTheme.green))
                    .font(.system(size: 15, weight: .regular, design: .serif))
                    .foregroundStyle(MacTheme.textPrimary)
                    .fixedSize(horizontal: false, vertical: true)

                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    if let simple = echo.simpleEn, !simple.isEmpty {
                        Text(simple)
                            .font(.system(size: 12.5))
                            .foregroundStyle(MacTheme.textSecondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if !echo.zh.isEmpty {
                        Button {
                            withAnimation(.easeOut(duration: 0.14)) { showZh.toggle() }
                        } label: {
                            Text("中")
                                .font(.system(size: 10.5, weight: .semibold))
                                .foregroundStyle(showZh ? MacTheme.accent : MacTheme.textTertiary)
                                .padding(.horizontal, 6)
                                .padding(.vertical, 1)
                                .background(MacTheme.cardElevated, in: RoundedRectangle(cornerRadius: 5, style: .continuous))
                                .overlay(RoundedRectangle(cornerRadius: 5, style: .continuous).stroke(MacTheme.border, lineWidth: 0.7))
                        }
                        .buttonStyle(.plain)
                    }
                }

                if showZh && !echo.zh.isEmpty {
                    Text(echo.zh)
                        .font(.system(size: 12.5))
                        .foregroundStyle(MacTheme.subtitleZh)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(.horizontal, 3)
        }
        .padding(8)
        .background(MacTheme.card, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).stroke(MacTheme.border, lineWidth: 0.8))
        .onAppear { prepareIfNeeded(autoPlay: false) }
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

    private func prepareIfNeeded(autoPlay: Bool) {
        if let clip {
            if autoPlay { startPlayback(clip) }
            return
        }
        guard let src = store.videoURL(for: echo.episode) else { return }
        isLoading = true
        MacSpeakingClipCache.shared.prepareClip(
            episode: echo.episode,
            sentence: echo.sentence,
            sourceURL: src,
            isNativePlayable: store.isNativePlayable(for: echo.episode),
            fallbackAspect: store.aspectRatio(for: echo.episode)
        ) { prepared in
            isLoading = false
            clip = prepared
            if let prepared {
                loadItem(prepared)
                if autoPlay { startPlayback(prepared) }
            }
        }
    }

    private func loadItem(_ prepared: SpeakingPreparedClip) {
        let item = AVPlayerItem(url: prepared.url)
        if prepared.startSec > 0.01 {
            // Native un-transcoded MP4: boost dialogue cleanly to match dynaudnorm MKV clips
            DialogueAudioBooster.apply(to: item, gain: 2.0)
        }
        player.replaceCurrentItem(with: item)
        let previewTime = min(prepared.endSec, prepared.startSec + 0.35)
        let seekT = CMTime(seconds: previewTime, preferredTimescale: 600)
        player.seek(to: seekT, toleranceBefore: .zero, toleranceAfter: .zero)
    }

    private func togglePlay() {
        if isPlaying {
            pause()
            return
        }
        onWillPlay(echo.id)
        if let clip {
            startPlayback(clip)
        } else {
            prepareIfNeeded(autoPlay: true)
        }
    }

    private func startPlayback(_ prepared: SpeakingPreparedClip) {
        removeObserver()
        if (player.currentItem?.asset as? AVURLAsset)?.url != prepared.url {
            loadItem(prepared)
        }
        let start = prepared.startSec
        let end = prepared.endSec
        let dur = max(0.3, end - start)
        let seekT = CMTime(seconds: start, preferredTimescale: 600)
        player.seek(to: seekT, toleranceBefore: .zero, toleranceAfter: .zero) { _ in
            self.isPlaying = true
            self.progress = 0
            self.player.play()
            self.player.rate = self.slowMode ? 0.75 : 1.0
            self.timeObserver = self.player.addPeriodicTimeObserver(
                forInterval: CMTime(seconds: 0.04, preferredTimescale: 600),
                queue: .main
            ) { t in
                let sec = t.seconds
                guard sec.isFinite else { return }
                self.progress = min(1.0, max(0.0, (sec - start) / dur))
                if sec >= end - 0.03 {
                    self.player.pause()
                    self.isPlaying = false
                    self.progress = 1.0
                    self.removeObserver()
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

// MARK: - Main Daily Speaking View (今日开口 · 最高优先级核心模块)

struct MacSpeakingView: View {
    @EnvironmentObject var store: MacLibraryStore

    @AppStorage("macSpeakingDailyCount") private var dailyCount: Int = 15

    @State private var deck: [SpeakingCardItem] = []
    @State private var currentIdx: Int = 0
    @State private var completedIds: Set<String> = []
    @State private var finished: Bool = false

    @State private var mainPlayer = AVPlayer()
    @State private var mainClip: SpeakingPreparedClip? = nil
    @State private var isLoadingClip: Bool = false
    @State private var isMainPlaying: Bool = false
    @State private var mainProgress: Double = 0
    @State private var timeObserver: Any? = nil
    @State private var playerInstanceId = UUID()
    @State private var activePlayToken: String? = nil

    @State private var slowMode: Bool = false
    @State private var blindMode: Bool = false
    @State private var revealedInBlind: Bool = false
    @State private var showZh: Bool = false
    @State private var currentCardReplays: Int = 0
    @State private var currentCardUsedSlow: Bool = false
    @State private var isComparing: Bool = false

    @State private var cardTransitionOffset: CGFloat = 0
    @State private var cardTransitionOpacity: Double = 1.0
    @State private var keyMonitor: Any? = nil

    @StateObject private var voiceMirror = MacSpeakingVoiceMirror()

    private var currentCard: SpeakingCardItem? {
        deck.indices.contains(currentIdx) ? deck[currentIdx] : nil
    }

    var body: some View {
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
                .padding(.horizontal, 24)
                .padding(.top, 14)
                .padding(.bottom, 34)
                .frame(maxWidth: 680)
                .frame(maxWidth: .infinity)
            }
            .background(MacTheme.canvas)
            .onAppear {
                if deck.isEmpty {
                    loadDailyDeck(autoPlayFirst: false)
                }
                installKeyboardShortcuts(scrollProxy: proxy)
            }
            .onDisappear {
                stopAllMedia()
                removeKeyboardShortcuts()
            }
            .onReceive(NotificationCenter.default.publisher(for: .macStopNativePlayers)) { note in
                if let senderId = note.object as? UUID, senderId == playerInstanceId { return }
                stopAllMedia()
            }
        }
    }

    // MARK: - Top Minimal Progress Bar

    private var topProgressBar: some View {
        HStack(spacing: 12) {
            let total = max(1, deck.count)
            let displayNum = finished ? total : min(currentIdx + 1, total)
            Text("\(displayNum) / \(total)")
                .font(.system(size: 12.5, weight: .semibold).monospacedDigit())
                .foregroundStyle(MacTheme.textSecondary)

            GeometryReader { geo in
                ZStack(alignment: .leading) {
                    Capsule().fill(Color.black.opacity(0.08))
                    let ratio = finished ? 1.0 : Double(displayNum) / Double(total)
                    Capsule()
                        .fill(MacTheme.primary)
                        .frame(width: geo.size.width * min(max(ratio, 0), 1))
                        .animation(.easeOut(duration: 0.25), value: ratio)
                }
            }
            .frame(height: 3.5)

            Button {
                blindMode.toggle()
                revealedInBlind = false
            } label: {
                HStack(spacing: 4) {
                    Image(systemName: blindMode ? "eye.slash.fill" : "eye.slash")
                        .font(.system(size: 11))
                    Text("盲听")
                        .font(.system(size: 11.5, weight: .medium))
                }
                .foregroundStyle(blindMode ? MacTheme.accent : MacTheme.textSecondary)
                .padding(.horizontal, 10)
                .padding(.vertical, 4)
                .background(
                    blindMode ? MacTheme.primary.opacity(0.13) : MacTheme.cardElevated,
                    in: Capsule()
                )
                .overlay(Capsule().stroke(blindMode ? MacTheme.primary.opacity(0.35) : MacTheme.border, lineWidth: 0.7))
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
                Text("\(dailyCount) 句")
                    .font(.system(size: 11.5, weight: .medium).monospacedDigit())
                    .foregroundStyle(MacTheme.textSecondary)
                    .padding(.horizontal, 9)
                    .padding(.vertical, 4)
                    .background(MacTheme.cardElevated, in: Capsule())
                    .overlay(Capsule().stroke(MacTheme.border, lineWidth: 0.7))
            }
            .menuStyle(.borderlessButton)
            .fixedSize()
            .help("调整每轮开口句数")

            Button {
                loadDailyDeck(count: dailyCount, excludeCurrent: true, autoPlayFirst: true)
            } label: {
                Image(systemName: "arrow.triangle.2.circlepath")
                    .font(.system(size: 11.5, weight: .medium))
                    .foregroundStyle(MacTheme.textTertiary)
                    .padding(5)
                    .background(MacTheme.cardElevated, in: Circle())
                    .overlay(Circle().stroke(MacTheme.border, lineWidth: 0.7))
            }
            .buttonStyle(.plain)
            .help("换一组 \(dailyCount) 句")
        }
    }

    // MARK: - Main Card Content

    private func cardContent(card: SpeakingCardItem, scrollProxy: ScrollViewProxy) -> some View {
        VStack(alignment: .leading, spacing: 14) {
            // ① Hero Paper Card (Video + Quote + Simple EN + Controls)
            VStack(alignment: .leading, spacing: 0) {
                heroVideoSurface(card: card)

                VStack(alignment: .leading, spacing: 0) {
                    // Quote (New York Serif + soft terracotta wash)
                    let isBlurred = blindMode && !revealedInBlind
                    Text(highlightedSentenceText(card.sentence.textEn, phrase: card.targetPhrase, highlightColor: MacTheme.accent))
                        .font(.system(size: 22, weight: .regular, design: .serif))
                        .foregroundStyle(MacTheme.textPrimary)
                        .lineSpacing(3)
                        .fixedSize(horizontal: false, vertical: true)
                        .blur(radius: isBlurred ? 7 : 0)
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
                                .foregroundStyle(MacTheme.textSecondary)
                                .fixedSize(horizontal: false, vertical: true)
                        } else {
                            Text("Key expression: \(card.targetPhrase)")
                                .font(.system(size: 13))
                                .foregroundStyle(MacTheme.textTertiary)
                        }

                        if !card.zh.isEmpty {
                            Button {
                                withAnimation(.easeOut(duration: 0.14)) { showZh.toggle() }
                            } label: {
                                Text("中")
                                    .font(.system(size: 10.5, weight: .semibold))
                                    .foregroundStyle(showZh ? MacTheme.accent : MacTheme.textTertiary)
                                    .padding(.horizontal, 6)
                                    .padding(.vertical, 1)
                                    .background(MacTheme.cardElevated, in: RoundedRectangle(cornerRadius: 5, style: .continuous))
                                    .overlay(RoundedRectangle(cornerRadius: 5, style: .continuous).stroke(MacTheme.border, lineWidth: 0.7))
                            }
                            .buttonStyle(.plain)
                        }
                    }
                    .padding(.top, 6)

                    if showZh && !card.zh.isEmpty {
                        Text(card.zh)
                            .font(.system(size: 12.5))
                            .foregroundStyle(MacTheme.subtitleZh)
                            .fixedSize(horizontal: false, vertical: true)
                            .padding(.top, 4)
                    }

                    // Minimal tactile controls
                    HStack(spacing: 7) {
                        Button {
                            playMainClip(countAsReplay: true)
                        } label: {
                            HStack(spacing: 5) {
                                Image(systemName: "arrow.counterclockwise")
                                    .font(.system(size: 11, weight: .medium))
                                Text("重播")
                                    .font(.system(size: 12.5, weight: .medium))
                            }
                            .foregroundStyle(MacTheme.textPrimary)
                            .padding(.horizontal, 12)
                            .padding(.vertical, 6)
                            .background(MacTheme.cardElevated, in: RoundedRectangle(cornerRadius: 9, style: .continuous))
                            .overlay(RoundedRectangle(cornerRadius: 9, style: .continuous).stroke(MacTheme.border, lineWidth: 0.7))
                        }
                        .buttonStyle(.plain)

                        Button {
                            slowMode.toggle()
                            if slowMode { currentCardUsedSlow = true }
                            if isMainPlaying { mainPlayer.rate = slowMode ? 0.75 : 1.0 }
                        } label: {
                            Text("0.75x")
                                .font(.system(size: 12.5, weight: .medium))
                                .foregroundStyle(slowMode ? Color(red: 0.55, green: 0.37, blue: 0.11) : MacTheme.textPrimary)
                                .padding(.horizontal, 11)
                                .padding(.vertical, 6)
                                .background(
                                    slowMode ? MacTheme.gold.opacity(0.15) : MacTheme.cardElevated,
                                    in: RoundedRectangle(cornerRadius: 9, style: .continuous)
                                )
                                .overlay(
                                    RoundedRectangle(cornerRadius: 9, style: .continuous)
                                        .stroke(slowMode ? MacTheme.gold.opacity(0.38) : MacTheme.border, lineWidth: 0.7)
                                )
                        }
                        .buttonStyle(.plain)

                        Button {
                            toggleRecord(for: card)
                        } label: {
                            HStack(spacing: 5) {
                                Image(systemName: voiceMirror.isRecording ? "stop.fill" : "mic")
                                    .font(.system(size: 11.5))
                                Text(voiceMirror.isRecording ? "说完点我" : (voiceMirror.hasRecording(for: card.id) ? "重录" : "跟读录音"))
                                    .font(.system(size: 12.5, weight: .medium))
                            }
                            .foregroundStyle(voiceMirror.isRecording ? .white : MacTheme.textPrimary)
                            .padding(.horizontal, 12)
                            .padding(.vertical, 6)
                            .background(
                                voiceMirror.isRecording ? Color(red: 0.78, green: 0.27, blue: 0.23) : MacTheme.cardElevated,
                                in: RoundedRectangle(cornerRadius: 9, style: .continuous)
                            )
                            .overlay(
                                RoundedRectangle(cornerRadius: 9, style: .continuous)
                                    .stroke(voiceMirror.isRecording ? Color.clear : MacTheme.border, lineWidth: 0.7)
                            )
                        }
                        .buttonStyle(.plain)

                        if voiceMirror.hasRecording(for: card.id) {
                            Button {
                                playUserVoiceOnly(for: card)
                            } label: {
                                HStack(spacing: 5) {
                                    Image(systemName: voiceMirror.isPlayingUser ? "stop.fill" : "speaker.wave.2")
                                        .font(.system(size: 11.5))
                                    Text(voiceMirror.isPlayingUser ? "停止播放" : "我的录音")
                                        .font(.system(size: 12.5, weight: .medium))
                                }
                                .foregroundStyle(MacTheme.green)
                                .padding(.horizontal, 11)
                                .padding(.vertical, 6)
                                .background(MacTheme.green.opacity(0.12), in: RoundedRectangle(cornerRadius: 9, style: .continuous))
                                .overlay(RoundedRectangle(cornerRadius: 9, style: .continuous).stroke(MacTheme.green.opacity(0.32), lineWidth: 0.7))
                            }
                            .buttonStyle(.plain)
                        }

                        Spacer()
                    }
                    .padding(.top, 12)

                    if !voiceMirror.statusNote.isEmpty {
                        Text(voiceMirror.statusNote)
                            .font(.system(size: 12))
                            .foregroundStyle(MacTheme.accent)
                            .padding(.top, 6)
                    }
                }
                .padding(.horizontal, 6)
                .padding(.top, 12)
            }
            .padding(10)
            .padding(.bottom, 4)
            .background(MacTheme.card, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 18, style: .continuous).stroke(MacTheme.border, lineWidth: 0.8))
            .shadow(color: .black.opacity(0.05), radius: 14, y: 6)

            // ② Cross-show Real Video Echoes (Always stacked vertically for crisp full-width video)
            if !card.echoes.isEmpty {
                VStack(alignment: .leading, spacing: 7) {
                    Text("其他剧里也这样用")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(MacTheme.textTertiary)
                        .padding(.leading, 2)

                    VStack(spacing: 12) {
                        ForEach(card.echoes) { echo in
                            MacSpeakingEchoCardView(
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

            // ③ System-crafted Variations (Editorial Warm Sand Note)
            if !card.variations.isEmpty {
                VStack(alignment: .leading, spacing: 7) {
                    Text("换个场景 · 顺嘴跟读")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(MacTheme.textTertiary)
                        .padding(.leading, 2)

                    VStack(alignment: .leading, spacing: 10) {
                        ForEach(card.variations) { v in
                            HStack(alignment: .top, spacing: 10) {
                                RoundedRectangle(cornerRadius: 1)
                                    .fill(MacTheme.primary.opacity(0.45))
                                    .frame(width: 2)
                                VStack(alignment: .leading, spacing: 1) {
                                    Text(v.scene)
                                        .font(.system(size: 11, weight: .semibold))
                                        .foregroundStyle(MacTheme.textTertiary)
                                    Text(highlightedSentenceText(v.textEn, phrase: v.highlight ?? card.targetPhrase, highlightColor: MacTheme.accent, underline: true))
                                        .font(.system(size: 15.5, weight: .regular, design: .serif))
                                        .foregroundStyle(MacTheme.textPrimary)
                                        .fixedSize(horizontal: false, vertical: true)
                                }
                            }
                            .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    .padding(.horizontal, 14)
                    .padding(.vertical, 12)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(MacTheme.cardElevated, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).stroke(MacTheme.border, lineWidth: 0.7))
                }
            }

            // Footer: Previous + Primary Next CTA
            HStack {
                if currentIdx > 0 {
                    Button {
                        switchToCard(currentIdx - 1, direction: -1, scrollProxy: scrollProxy)
                    } label: {
                        HStack(spacing: 4) {
                            Image(systemName: "chevron.left")
                                .font(.system(size: 11.5, weight: .semibold))
                            Text("上一句")
                                .font(.system(size: 13, weight: .medium))
                        }
                        .foregroundStyle(MacTheme.textSecondary)
                        .padding(.vertical, 6)
                    }
                    .buttonStyle(.plain)
                }

                Spacer()

                Button {
                    completeCurrentAndAdvance(card: card, scrollProxy: scrollProxy)
                } label: {
                    HStack(spacing: 6) {
                        Text(currentIdx == deck.count - 1 ? "完成今天这轮" : "读顺了，下一句")
                            .font(.system(size: 13, weight: .semibold))
                        Image(systemName: currentIdx == deck.count - 1 ? "checkmark" : "arrow.right")
                            .font(.system(size: 11.5, weight: .semibold))
                    }
                    .foregroundStyle(.white)
                    .padding(.horizontal, 16)
                    .padding(.vertical, 8)
                    .background(MacTheme.primary, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                    .shadow(color: MacTheme.primary.opacity(0.32), radius: 8, y: 4)
                }
                .buttonStyle(.plain)
            }
            .padding(.top, 2)
        }
    }

    // MARK: - Hero Native Video Surface (100% natural aspect ratio, zero black bars, zero cropping)

    private func heroVideoSurface(card: SpeakingCardItem) -> some View {
        let ratio = mainClip?.aspectRatio ?? store.aspectRatio(for: card.episode)
        return ZStack {
            if mainClip != nil {
                MacAVPlayerSurfaceView(player: mainPlayer)
                    .aspectRatio(ratio, contentMode: .fit)
            } else {
                Rectangle()
                    .fill(Color(red: 0.08, green: 0.08, blue: 0.075))
                    .aspectRatio(ratio, contentMode: .fit)
                    .overlay {
                        if isLoadingClip {
                            VStack(spacing: 6) {
                                ProgressView()
                                    .controlSize(.small)
                                    .tint(.white)
                                Text("正在切原片片段…")
                                    .font(.system(size: 11))
                                    .foregroundStyle(.white.opacity(0.72))
                            }
                        }
                    }
            }

            // Frosted top-left tag (Show + Episode + Source)
            VStack {
                HStack {
                    Text("\(card.poolTitleZh) \(card.episode.code) · \(card.reasonBadge)")
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(.white.opacity(0.92))
                        .padding(.horizontal, 10)
                        .padding(.vertical, 4)
                        .background(.black.opacity(0.55), in: Capsule())
                    Spacer()
                }
                .padding(10)
                Spacer()
            }
            .allowsHitTesting(false)

            // Center play pill when paused
            if !isMainPlaying && !isLoadingClip {
                Circle()
                    .fill(Color(red: 0.98, green: 0.976, blue: 0.961).opacity(0.93))
                    .frame(width: 50, height: 50)
                    .shadow(color: .black.opacity(0.28), radius: 10, y: 4)
                    .overlay {
                        Image(systemName: "play.fill")
                            .font(.system(size: 17))
                            .foregroundStyle(MacTheme.textPrimary)
                            .offset(x: 1.5)
                    }
                    .allowsHitTesting(false)
            }

            // Live hairline progress bar at bottom edge
            VStack {
                Spacer()
                GeometryReader { geo in
                    ZStack(alignment: .leading) {
                        Rectangle().fill(.white.opacity(0.18))
                        Rectangle()
                            .fill(slowMode ? MacTheme.cinemaGold : .white.opacity(0.9))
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
            if isMainPlaying { pauseMain() } else { playMainClip(countAsReplay: true) }
        }
    }

    // MARK: - Finish & Empty States

    private func finishCard(scrollProxy: ScrollViewProxy) -> some View {
        VStack(spacing: 12) {
            Circle()
                .fill(MacTheme.green.opacity(0.14))
                .frame(width: 48, height: 48)
                .overlay {
                    Image(systemName: "checkmark")
                        .font(.system(size: 20, weight: .semibold))
                        .foregroundStyle(MacTheme.green)
                }
            Text("今日 \(deck.count) 句开口已完成")
                .font(.system(size: 22, weight: .regular, design: .serif))
                .foregroundStyle(MacTheme.textPrimary)
            Text("遗忘曲线已自动更新（今日累计 \(store.todaySpeakingCount()) 句 · 连续 \(max(1, store.state.trainingStats.streak)) 天）")
                .font(.system(size: 13))
                .foregroundStyle(MacTheme.textSecondary)

            HStack(spacing: 10) {
                Button {
                    loadDailyDeck(count: 10, excludeCurrent: true, autoPlayFirst: true)
                    withAnimation { scrollProxy.scrollTo("speaking-top", anchor: .top) }
                } label: {
                    Text("再来 10 句")
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(.white)
                        .padding(.horizontal, 18)
                        .padding(.vertical, 8)
                        .background(MacTheme.primary, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                }
                .buttonStyle(.plain)

                Button {
                    finished = false
                    switchToCard(0, direction: 1, scrollProxy: scrollProxy)
                } label: {
                    Text("再刷一遍")
                        .font(.system(size: 13, weight: .medium))
                        .foregroundStyle(MacTheme.textPrimary)
                        .padding(.horizontal, 16)
                        .padding(.vertical, 8)
                        .background(MacTheme.cardElevated, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                        .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).stroke(MacTheme.border, lineWidth: 0.7))
                }
                .buttonStyle(.plain)
            }
            .padding(.top, 6)
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, 44)
        .padding(.horizontal, 24)
        .background(MacTheme.card, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 18, style: .continuous).stroke(MacTheme.border, lineWidth: 0.8))
    }

    private var emptyStateCard: some View {
        VStack(spacing: 12) {
            Image(systemName: "waveform")
                .font(.system(size: 28, weight: .light))
                .foregroundStyle(MacTheme.textTertiary)
            Text("先在播放看板看几分钟剧、标几句喜欢的表达")
                .font(.system(size: 15, weight: .medium))
                .foregroundStyle(MacTheme.textPrimary)
            Button {
                loadDailyDeck(autoPlayFirst: false)
            } label: {
                Text("刷新今日开口")
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(.white)
                    .padding(.horizontal, 16)
                    .padding(.vertical, 8)
                    .background(MacTheme.primary, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
            }
            .buttonStyle(.plain)
        }
        .frame(maxWidth: .infinity)
        .padding(48)
        .background(MacTheme.card, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 18, style: .continuous).stroke(MacTheme.border, lineWidth: 0.8))
    }

    // MARK: - Deck Loading, Transition & Forgetting Curve Update

    private func loadDailyDeck(count: Int? = nil, excludeCurrent: Bool = false, autoPlayFirst: Bool) {
        let targetCount = count ?? dailyCount
        stopAllMedia()
        let exclude = excludeCurrent ? Set(deck.map(\.id)).union(completedIds) : Set<String>()
        var built = RecommenderEngine.buildDailySpeakingDeck(
            pools: store.pools,
            state: store.state,
            notes: store.speakingNotes,
            count: targetCount,
            excludeIds: exclude
        )
        if built.isEmpty && !exclude.isEmpty {
            built = RecommenderEngine.buildDailySpeakingDeck(
                pools: store.pools,
                state: store.state,
                notes: store.speakingNotes,
                count: targetCount
            )
        }
        deck = built
        currentIdx = 0
        finished = false
        resetPerCardUI()
        prepareCurrentAndPrewarmNext(autoPlay: autoPlayFirst)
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
            prepareCurrentAndPrewarmNext(autoPlay: true)
        }
    }

    private func resetPerCardUI() {
        mainClip = nil
        mainProgress = 0
        revealedInBlind = false
        showZh = false
        currentCardReplays = 0
        currentCardUsedSlow = false
        voiceMirror.statusNote = ""
    }

    // MARK: - Playback & Background Pre-warming

    private func prepareCurrentAndPrewarmNext(autoPlay: Bool) {
        guard let card = currentCard, let src = store.videoURL(for: card.episode) else { return }
        let targetId = card.id
        isLoadingClip = true
        MacSpeakingClipCache.shared.prepareClip(
            episode: card.episode,
            sentence: card.sentence,
            sourceURL: src,
            isNativePlayable: store.isNativePlayable(for: card.episode),
            fallbackAspect: store.aspectRatio(for: card.episode)
        ) { prepared in
            guard self.currentCard?.id == targetId else { return }
            self.isLoadingClip = false
            self.mainClip = prepared
            if let prepared {
                let item = AVPlayerItem(url: prepared.url)
                if prepared.startSec > 0.01 {
                    DialogueAudioBooster.apply(to: item, gain: 2.0)
                }
                self.mainPlayer.replaceCurrentItem(with: item)
                let previewTime = autoPlay ? prepared.startSec : min(prepared.endSec, prepared.startSec + 0.35)
                let seekT = CMTime(seconds: previewTime, preferredTimescale: 600)
                self.mainPlayer.seek(to: seekT, toleranceBefore: .zero, toleranceAfter: .zero) { _ in
                    if autoPlay {
                        self.playMainClip(countAsReplay: false)
                    }
                }
            }
        }

        // Pre-warm next card's main clip silently in background so switching feels instant
        if deck.indices.contains(currentIdx + 1) {
            let nextCard = deck[currentIdx + 1]
            if let nextSrc = store.videoURL(for: nextCard.episode) {
                MacSpeakingClipCache.shared.prepareClip(
                    episode: nextCard.episode,
                    sentence: nextCard.sentence,
                    sourceURL: nextSrc,
                    isNativePlayable: store.isNativePlayable(for: nextCard.episode),
                    fallbackAspect: store.aspectRatio(for: nextCard.episode)
                ) { _ in }
            }
        }
    }

    private func playMainClip(countAsReplay: Bool, onEnded: (() -> Void)? = nil) {
        guard let clip = mainClip else {
            prepareCurrentAndPrewarmNext(autoPlay: true)
            return
        }
        NotificationCenter.default.post(name: .macStopNativePlayers, object: playerInstanceId)
        activePlayToken = "main"
        voiceMirror.stopPlayback()
        if countAsReplay { currentCardReplays += 1 }

        removeMainObserver()
        if (mainPlayer.currentItem?.asset as? AVURLAsset)?.url != clip.url {
            let item = AVPlayerItem(url: clip.url)
            if clip.startSec > 0.01 {
                DialogueAudioBooster.apply(to: item, gain: 2.0)
            }
            mainPlayer.replaceCurrentItem(with: item)
        }
        let start = clip.startSec
        let end = clip.endSec
        let dur = max(0.3, end - start)
        let seekT = CMTime(seconds: start, preferredTimescale: 600)

        mainPlayer.seek(to: seekT, toleranceBefore: .zero, toleranceAfter: .zero) { _ in
            self.isMainPlaying = true
            self.mainProgress = 0
            self.mainPlayer.play()
            self.mainPlayer.rate = self.slowMode ? 0.75 : 1.0
            self.timeObserver = self.mainPlayer.addPeriodicTimeObserver(
                forInterval: CMTime(seconds: 0.04, preferredTimescale: 600),
                queue: .main
            ) { t in
                let sec = t.seconds
                guard sec.isFinite else { return }
                self.mainProgress = min(1.0, max(0.0, (sec - start) / dur))
                if sec >= end - 0.03 {
                    self.mainPlayer.pause()
                    self.isMainPlaying = false
                    self.mainProgress = 1.0
                    self.removeMainObserver()
                    onEnded?()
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

    // MARK: - Keyboard Shortcuts (Space / Enter / S / R / Arrows)

    private func installKeyboardShortcuts(scrollProxy: ScrollViewProxy) {
        removeKeyboardShortcuts()
        keyMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
            // Ignore when typing in a text field or with Cmd/Ctrl modifiers
            if event.modifierFlags.contains(.command) || event.modifierFlags.contains(.control) {
                return event
            }
            if let first = NSApp.keyWindow?.firstResponder, first is NSTextView {
                return event
            }
            guard let card = self.currentCard, !self.finished else { return event }

            switch event.keyCode {
            case 49: // Space
                if self.isMainPlaying { self.pauseMain() } else { self.playMainClip(countAsReplay: true) }
                return nil
            case 36: // Return
                self.completeCurrentAndAdvance(card: card, scrollProxy: scrollProxy)
                return nil
            case 123: // Left arrow
                if self.currentIdx > 0 { self.switchToCard(self.currentIdx - 1, direction: -1, scrollProxy: scrollProxy) }
                return nil
            case 124: // Right arrow
                if self.currentIdx + 1 < self.deck.count { self.switchToCard(self.currentIdx + 1, direction: 1, scrollProxy: scrollProxy) }
                return nil
            default:
                let ch = event.charactersIgnoringModifiers?.lowercased() ?? ""
                if ch == "s" {
                    self.slowMode.toggle()
                    if self.slowMode { self.currentCardUsedSlow = true }
                    if self.isMainPlaying { self.mainPlayer.rate = self.slowMode ? 0.75 : 1.0 }
                    return nil
                } else if ch == "r" {
                    self.toggleRecord(for: card)
                    return nil
                }
                return event
            }
        }
    }

    private func removeKeyboardShortcuts() {
        if let mon = keyMonitor {
            NSEvent.removeMonitor(mon)
            keyMonitor = nil
        }
    }
}
