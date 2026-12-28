import SwiftUI
import AppKit
import AVFoundation
import WebKit

// MARK: - Anthropic / Claude Official Palette (Warm Parchment #FAF9F5 + Oatmeal #F0EEE6 + Terracotta #D97757 + New York Serif)

enum MacTheme {
    static let canvas = Color(red: 0.980, green: 0.976, blue: 0.961)        // #FAF9F5 Anthropic warm parchment
    static let sidebar = Color(red: 0.941, green: 0.933, blue: 0.902)       // #F0EEE6 warm oatmeal sidebar
    static let card = Color.white                                           // #FFFFFF crisp paper card
    static let cardElevated = Color(red: 0.957, green: 0.953, blue: 0.933)  // #F4F3EE warm sand pill surface
    static let sidebarSelected = Color(red: 0.898, green: 0.886, blue: 0.847) // #E5E2D8 warm stone active pill
    static let border = Color(red: 0.078, green: 0.078, blue: 0.075).opacity(0.085)
    static let borderStrong = Color(red: 0.078, green: 0.078, blue: 0.075).opacity(0.15)

    // Signature Claude Terracotta Clay primary CTA + warm espresso charcoal ink
    static let primary = Color(red: 0.851, green: 0.467, blue: 0.341)       // #D97757 signature Claude terracotta
    static let primaryHover = Color(red: 0.788, green: 0.392, blue: 0.259)  // #C96442 deeper clay
    static let primaryInk = Color.white                                     // #FFFFFF on terracotta
    static let accent = Color(red: 0.788, green: 0.392, blue: 0.259)        // #C96442 terracotta accent
    static let green = Color(red: 0.290, green: 0.510, blue: 0.365)         // #4A825D muted botanical sage
    static let gold = Color(red: 0.750, green: 0.520, blue: 0.220)          // #BF8538 warm ochre
    static let subtitleEn = Color(red: 0.078, green: 0.078, blue: 0.075)    // #141413 warm espresso ink
    static let subtitleZh = Color(red: 0.620, green: 0.355, blue: 0.235)    // #9E5A3C warm clay brown
    static let textPrimary = Color(red: 0.078, green: 0.078, blue: 0.075)   // #141413 Anthropic ink
    static let textSecondary = Color(red: 0.369, green: 0.365, blue: 0.349) // #5E5D59 warm stone gray
    static let textTertiary = Color(red: 0.529, green: 0.525, blue: 0.498)  // #87867F muted sand gray

    // Cinema tokens for video-overlay pills
    static let cinemaBg = Color(red: 0.078, green: 0.078, blue: 0.075)
    static let cinemaGreen = Color(red: 0.420, green: 0.800, blue: 0.560)
    static let cinemaGold = Color(red: 0.920, green: 0.760, blue: 0.440)
}

enum MacTimeFmt {
    static func mmss(_ sec: Double) -> String {
        guard sec.isFinite && sec >= 0 else { return "00:00" }
        let total = Int(sec.rounded(.down))
        let h = total / 3600
        let m = (total % 3600) / 60
        let s = total % 60
        if h > 0 { return String(format: "%d:%02d:%02d", h, m, s) }
        return String(format: "%02d:%02d", m, s)
    }
}

struct MacPrepRequest: Identifiable, Hashable {
    let poolId: String
    let episode: EpisodeManifest
    let fileURL: URL
    var id: String { "\(poolId):\(episode.id)" }
}

// MARK: - Native AVPlayerLayer NSViewRepresentable

struct MacAVPlayerSurfaceView: NSViewRepresentable {
    let player: AVPlayer

    func makeNSView(context: Context) -> PlayerHostView {
        let view = PlayerHostView()
        view.playerLayer.player = player
        return view
    }

    func updateNSView(_ nsView: PlayerHostView, context: Context) {
        if nsView.playerLayer.player !== player {
            nsView.playerLayer.player = player
        }
    }

    final class PlayerHostView: NSView {
        let playerLayer = AVPlayerLayer()

        override init(frame frameRect: NSRect) {
            super.init(frame: frameRect)
            wantsLayer = true
            layer?.backgroundColor = NSColor.black.cgColor
            playerLayer.videoGravity = .resizeAspect
            layer?.addSublayer(playerLayer)
        }

        required init?(coder: NSCoder) {
            fatalError("init(coder:) has not been implemented")
        }

        override func layout() {
            super.layout()
            CATransaction.begin()
            CATransaction.setDisableActions(true)
            playerLayer.frame = bounds
            CATransaction.commit()
        }
    }
}

// MARK: - Native Offline HTML Prep Guide Sheet (Zero HTTP Server)

struct MacLocalHTMLView: NSViewRepresentable {
    let fileURL: URL

    final class Coordinator {
        var loadedPath: String?
    }

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeNSView(context: Context) -> WKWebView {
        let cfg = WKWebViewConfiguration()
        let wv = WKWebView(frame: .zero, configuration: cfg)
        wv.setValue(false, forKey: "drawsBackground")
        return wv
    }

    func updateNSView(_ webView: WKWebView, context: Context) {
        guard context.coordinator.loadedPath != fileURL.path else { return }
        context.coordinator.loadedPath = fileURL.path
        if let html = try? String(contentsOf: fileURL, encoding: .utf8) {
            webView.loadHTMLString(html, baseURL: fileURL.deletingLastPathComponent())
        } else {
            webView.loadFileURL(fileURL, allowingReadAccessTo: fileURL.deletingLastPathComponent())
        }
    }
}

struct MacPrepGuideSheetView: View {
    let request: MacPrepRequest
    let onStartListening: (() -> Void)?
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 12) {
                Button {
                    dismiss()
                } label: {
                    Image(systemName: "xmark")
                        .font(.system(size: 12, weight: .semibold))
                        .frame(width: 28, height: 28)
                        .background(Color.black.opacity(0.06), in: Circle())
                        .foregroundStyle(MacTheme.textSecondary)
                }
                .buttonStyle(.plain)

                Text("\(request.episode.code) · \(request.episode.title)")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(MacTheme.textPrimary)
                    .lineLimit(1)

                Spacer()

                if let onStartListening {
                    Button {
                        dismiss()
                        DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) {
                            onStartListening()
                        }
                    } label: {
                        HStack(spacing: 6) {
                            Image(systemName: "play.fill").font(.caption2)
                            Text("开始盲听").font(.subheadline.weight(.semibold))
                        }
                        .padding(.horizontal, 14)
                        .padding(.vertical, 7)
                        .background(MacTheme.primary, in: Capsule())
                        .foregroundStyle(MacTheme.primaryInk)
                    }
                    .buttonStyle(.plain)
                }
            }
            .padding(.horizontal, 18)
            .padding(.vertical, 12)
            .background(MacTheme.sidebar)

            Divider().overlay(MacTheme.border)

            MacLocalHTMLView(fileURL: request.fileURL)
        }
        .frame(minWidth: 860, minHeight: 680)
        .background(MacTheme.canvas)
    }
}

// MARK: - Root macOS Sidebar App Shell

enum MacRootTab: String, CaseIterable, Identifiable {
    case training = "今日开口"
    case feed = "今日精听"
    case board = "播放看板"
    case vault = "标记与数据"

    var id: String { rawValue }
    var icon: String {
        switch self {
        case .training: return "mic"
        case .feed: return "headphones"
        case .board: return "rectangle.grid.2x2"
        case .vault: return "bookmark"
        }
    }
}

struct MacRootView: View {
    @EnvironmentObject var store: MacLibraryStore
    @State private var selectedTab: MacRootTab = .training
    @State private var activeEpisodeLaunch: PlayerLaunchMode? = nil
    @State private var activePrep: MacPrepRequest? = nil

    var body: some View {
        NavigationSplitView {
            sidebarView
                .navigationSplitViewColumnWidth(min: 196, ideal: 212, max: 240)
        } detail: {
            ZStack {
                MacTheme.canvas.ignoresSafeArea()

                if let mode = activeEpisodeLaunch {
                    MacEpisodePlayerView(
                        launchMode: mode,
                        onClose: { activeEpisodeLaunch = nil },
                        onOpenPrep: { activePrep = $0 }
                    )
                } else {
                    switch selectedTab {
                    case .feed:
                        MacTodayFeedView(
                            onLaunchFullEpisode: { launch($0) },
                            onOpenPrep: { activePrep = $0 }
                        )
                    case .board:
                        MacBoardView(
                            onLaunch: { launch($0) },
                            onOpenPrep: { activePrep = $0 }
                        )
                    case .training:
                        MacSpeakingView()
                    case .vault:
                        MacVaultStatsView(onLaunch: { launch($0) })
                    }
                }
            }
        }
        .preferredColorScheme(.light)
        .sheet(item: $activePrep) { req in
            MacPrepGuideSheetView(request: req) {
                launch(.episode(poolId: req.poolId, episode: req.episode, startAt: nil))
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: .macSelectTab)) { note in
            if let tab = note.object as? MacRootTab {
                activeEpisodeLaunch = nil
                selectedTab = tab
            }
        }
    }

    private func launch(_ mode: PlayerLaunchMode) {
        activeEpisodeLaunch = nil
        switch mode {
        case .episode(let poolId, let ep, let startAt):
            _ = store.launchInMPV(poolId: poolId, episode: ep, startAt: startAt)
        case .feed(let poolId, let clips, let idx):
            if clips.indices.contains(idx) {
                _ = store.launchFeedInMPV(poolId: poolId, clips: clips, index: idx)
            }
        }
    }

    private var sidebarView: some View {
        VStack(alignment: .leading, spacing: 0) {
            // Minimal Global Brand Header (show picker now lives inside 播放看板 only)
            HStack(spacing: 8) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("English Player")
                        .font(.system(size: 16, weight: .medium, design: .serif))
                        .foregroundStyle(MacTheme.textPrimary)
                        .lineLimit(1)
                    Text("盲听精听 · \(store.pools.count) 部片库")
                        .font(.system(size: 11))
                        .foregroundStyle(MacTheme.textTertiary)
                        .lineLimit(1)
                }
                Spacer(minLength: 4)
            }
            .padding(.horizontal, 14)
            .padding(.top, 18)
            .padding(.bottom, 16)
            .contextMenu {
                Button("刷新片库") { store.scanLocalLibrary() }
                Button("打开项目目录") { NSWorkspace.shared.open(store.projectRootURL) }
            }

            // Claude-style Quiet Warm Navigation List
            VStack(spacing: 3) {
                ForEach(MacRootTab.allCases) { tab in
                    let isSelected = (selectedTab == tab && activeEpisodeLaunch == nil)
                    Button {
                        activeEpisodeLaunch = nil
                        selectedTab = tab
                    } label: {
                        HStack(spacing: 9) {
                            Image(systemName: tab.icon)
                                .font(.system(size: 13, weight: isSelected ? .medium : .regular))
                                .frame(width: 18)
                                .foregroundStyle(isSelected ? MacTheme.primary : MacTheme.textSecondary)
                            Text(tab.rawValue)
                                .font(.system(size: 13.5, weight: isSelected ? .medium : .regular))
                                .foregroundStyle(isSelected ? MacTheme.textPrimary : MacTheme.textSecondary)
                            Spacer()
                        }
                        .padding(.horizontal, 10)
                        .padding(.vertical, 8)
                        .background(
                            isSelected ? MacTheme.sidebarSelected : Color.clear,
                            in: RoundedRectangle(cornerRadius: 8, style: .continuous)
                        )
                    }
                    .buttonStyle(.plain)
                }
            }
            .padding(.horizontal, 10)

            Spacer()

            // Live Weekly Activity Card (Today's real-time sentence count + Mon-Sun check-in tiles)
            MacSidebarActivityCard(store: store)
                .padding(.horizontal, 12)
                .padding(.bottom, 14)
        }
        .background(MacTheme.sidebar)
    }
}

/// Bottom-left sidebar real-time learning card (pure hover preview, zero buttons, Claude warm paper style).
private struct MacSidebarActivityCard: View {
    @ObservedObject var store: MacLibraryStore
    @State private var hoveredDayId: String? = nil

    private var weekDays: [WeekDayActivity] {
        store.currentWeekActivity()
    }

    private var displayedDay: WeekDayActivity? {
        if let hid = hoveredDayId, let match = weekDays.first(where: { $0.id == hid }) {
            return match
        }
        return weekDays.first(where: { $0.isToday }) ?? weekDays.last
    }

    private func tileFill(for day: WeekDayActivity) -> Color {
        if day.sentences <= 0 && day.listeningSeconds < 1 {
            return day.isFuture ? MacTheme.cardElevated.opacity(0.65) : MacTheme.sidebarSelected.opacity(0.75)
        }
        if day.sentences >= 100 || day.listeningSeconds >= 1800 {
            return MacTheme.primary
        }
        if day.sentences >= 30 || day.listeningSeconds >= 600 {
            return MacTheme.primary.opacity(0.84)
        }
        return MacTheme.primary.opacity(0.66)
    }

    private func listeningMinutes(_ sec: Double) -> Int {
        max(0, Int((sec / 60.0).rounded(.down)))
    }

    var body: some View {
        let active = displayedDay
        let title = active?.headerTitle ?? "今日精听"
        let totalCount = active?.sentences ?? store.todaySentencesCount()
        let blindCount = active?.blindSentences ?? store.todayBlindSentencesCount()
        let listenMins = listeningMinutes(active?.listeningSeconds ?? store.todayListeningSeconds())

        VStack(alignment: .leading, spacing: 11) {
            Text(title)
                .font(.system(size: 11.5, weight: .medium))
                .foregroundStyle(MacTheme.textSecondary)
                .lineLimit(1)

            HStack(alignment: .firstTextBaseline, spacing: 4) {
                Text("\(listenMins)")
                    .font(.system(size: 26, weight: .bold, design: .rounded).monospacedDigit())
                    .foregroundStyle(MacTheme.textPrimary)
                    .contentTransition(.numericText())
                    .animation(.easeOut(duration: 0.16), value: listenMins)
                Text("min")
                    .font(.system(size: 12.5, weight: .medium))
                    .foregroundStyle(MacTheme.textSecondary)

                Spacer(minLength: 6)

                let blindPct = totalCount > 0 ? Int((Double(blindCount) / Double(totalCount) * 100.0).rounded()) : 0
                HStack(spacing: 3) {
                    Text("\(blindCount) 句")
                        .foregroundStyle(MacTheme.textSecondary)
                    Text("·")
                        .foregroundStyle(MacTheme.textTertiary)
                    Text("\(blindPct)%")
                        .foregroundStyle(totalCount > 0 ? MacTheme.primary : MacTheme.textTertiary)
                }
                .font(.system(size: 11.5, weight: .medium).monospacedDigit())
                .lineLimit(1)
                .help("未看字幕 \(blindCount) 句 / 共听 \(totalCount) 句（盲听占比 \(blindPct)%）")
            }

            HStack(spacing: 4) {
                ForEach(weekDays) { day in
                    let isHovered = (hoveredDayId == day.id)
                    let studied = day.sentences > 0 || day.listeningSeconds >= 1
                    Text(day.shortWeekday)
                        .font(.system(size: 10.5, weight: studied || day.isToday ? .semibold : .regular))
                        .foregroundStyle(
                            studied
                                ? Color.white
                                : (day.isFuture ? MacTheme.textTertiary.opacity(0.6) : MacTheme.textSecondary)
                        )
                        .frame(maxWidth: .infinity)
                        .frame(height: 24)
                        .background(
                            tileFill(for: day),
                            in: RoundedRectangle(cornerRadius: 6, style: .continuous)
                        )
                        .overlay(
                            RoundedRectangle(cornerRadius: 6, style: .continuous)
                                .stroke(
                                    isHovered
                                        ? MacTheme.textPrimary.opacity(studied ? 0.55 : 0.35)
                                        : (day.isToday ? MacTheme.primary.opacity(0.55) : Color.clear),
                                    lineWidth: isHovered ? 1.2 : 1.0
                                )
                        )
                        .contentShape(Rectangle())
                        .onHover { hovering in
                            if hovering {
                                hoveredDayId = day.id
                            } else if hoveredDayId == day.id {
                                hoveredDayId = nil
                            }
                        }
                }
            }
            .onHover { hovering in
                if !hovering {
                    hoveredDayId = nil
                }
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 12)
        .background(MacTheme.card, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .stroke(MacTheme.border, lineWidth: 0.8)
        )
        .shadow(color: MacTheme.textPrimary.opacity(0.035), radius: 5, x: 0, y: 2)
    }
}

extension Notification.Name {
    static let macSelectTab = Notification.Name("EnglishPlayerMacSelectTab")
    static let macStopNativePlayers = Notification.Name("EnglishPlayerMacStopNativePlayers")
}

// MARK: - Editorial Cinema Board View (播放看板 — Apple TV / Infuse aesthetic)

struct MacBoardView: View {
    @EnvironmentObject var store: MacLibraryStore
    let onLaunch: (PlayerLaunchMode) -> Void
    let onOpenPrep: (MacPrepRequest) -> Void

    private var pool: PoolManifest? { store.currentPool }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 26) {
                // Show Switcher lives strictly inside 播放看板 (does not affect 今日推荐 / 精听训练 / 标记与数据)
                if store.pools.count > 1 {
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 8) {
                            ForEach(store.pools) { p in
                                let isSelected = (p.id == pool?.id)
                                Button {
                                    store.selectPool(p.id)
                                } label: {
                                    Text(p.titleZh)
                                        .font(.system(size: 12.5, weight: isSelected ? .semibold : .medium))
                                        .padding(.horizontal, 13)
                                        .padding(.vertical, 6.5)
                                        .background(
                                            isSelected ? MacTheme.primary : MacTheme.card,
                                            in: Capsule()
                                        )
                                        .overlay(
                                            Capsule().stroke(isSelected ? Color.clear : MacTheme.border, lineWidth: 0.8)
                                        )
                                        .foregroundStyle(isSelected ? MacTheme.primaryInk : MacTheme.textSecondary)
                                }
                                .buttonStyle(.plain)
                            }
                        }
                        .padding(.vertical, 2)
                    }
                }

                if let pool {
                    let progresses = pool.episodes.map { store.progress(for: $0, poolId: pool.id) }
                    let startedCount = progresses.filter { $0.status != .unwatched }.count
                    let totalReplays = progresses.reduce(0) { $0 + $1.replayCount }
                    let totalSentences = pool.episodes.reduce(0) { $0 + $1.sentenceCount }

                    // Claude-Style Editorial Serif Header
                    VStack(alignment: .leading, spacing: 7) {
                        Text(pool.titleZh)
                            .font(.system(size: 30, weight: .regular, design: .serif))
                            .foregroundStyle(MacTheme.textPrimary)

                        HStack(spacing: 8) {
                            Text(pool.title)
                            Text("·")
                            Text("\(pool.episodes.count) 集")
                            if startedCount > 0 {
                                Text("·")
                                Text("已看 \(startedCount) 集")
                            }
                            if totalReplays > 0 {
                                Text("·")
                                Text("重听 \(totalReplays) 次")
                            }
                            Text("·")
                            Text("\(totalSentences) 句")
                        }
                        .font(.system(size: 13))
                        .foregroundStyle(MacTheme.textSecondary)
                    }

                    // Editorial "Continue Watching" Hero Row
                    if let resume = store.lastPlayedEpisode(in: pool) {
                        continueHeroRow(pool: pool, episode: resume.episode, progress: resume.progress, hasHistory: resume.hasHistory)
                    }

                    // Frameless Artwork-First Episode Grid
                    VStack(alignment: .leading, spacing: 14) {
                        Text("全部章节")
                            .font(.system(size: 13, weight: .medium))
                            .foregroundStyle(MacTheme.textSecondary)

                        LazyVGrid(
                            columns: [GridItem(.adaptive(minimum: 270, maximum: 360), spacing: 20)],
                            spacing: 26
                        ) {
                            ForEach(pool.episodes) { ep in
                                MacEpisodeShelfItem(
                                    pool: pool,
                                    episode: ep,
                                    progress: store.progress(for: ep, poolId: pool.id),
                                    thumbnail: store.thumbnails[ep.id],
                                    aspect: min(max(store.aspectRatio(for: ep), 16.0 / 9.0), 2.42),
                                    hasFile: store.hasLocalVideo(for: ep),
                                    prepURL: store.prepGuideURL(for: ep),
                                    onPlay: { onLaunch(.episode(poolId: pool.id, episode: ep, startAt: nil)) },
                                    onPrep: { url in onOpenPrep(MacPrepRequest(poolId: pool.id, episode: ep, fileURL: url)) }
                                )
                            }
                        }
                    }
                } else {
                    VStack(spacing: 12) {
                        Image(systemName: "film")
                            .font(.system(size: 36, weight: .light))
                            .foregroundStyle(MacTheme.textTertiary)
                        Text("未检测到本地剧集")
                            .font(.subheadline)
                            .foregroundStyle(MacTheme.textSecondary)
                        Button("重新扫描") { store.scanLocalLibrary() }
                            .buttonStyle(.bordered)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.top, 140)
                }
            }
            .padding(.horizontal, 32)
            .padding(.vertical, 28)
        }
        .background(MacTheme.canvas)
    }

    private func continueHeroRow(pool: PoolManifest, episode: EpisodeManifest, progress: EpisodeProgress, hasHistory: Bool) -> some View {
        let aspect = min(max(store.aspectRatio(for: episode), 16.0 / 9.0), 2.39)
        let thumbW: CGFloat = 236
        let thumbH: CGFloat = thumbW / aspect

        return HStack(spacing: 22) {
            Button {
                onLaunch(.episode(poolId: pool.id, episode: episode, startAt: nil))
            } label: {
                ZStack(alignment: .bottomLeading) {
                    if let thumb = store.thumbnails[episode.id] {
                        Image(nsImage: thumb)
                            .resizable()
                            .aspectRatio(contentMode: .fill)
                    } else {
                        Rectangle().fill(MacTheme.cardElevated)
                    }
                    // Whisper progress line along bottom edge of thumbnail
                    if progress.progressRatio > 0.005 {
                        GeometryReader { g in
                            VStack {
                                Spacer()
                                ZStack(alignment: .leading) {
                                    Rectangle().fill(Color.black.opacity(0.40))
                                    Rectangle()
                                        .fill(MacTheme.primary)
                                        .frame(width: g.size.width * progress.progressRatio)
                                }
                                .frame(height: 3)
                            }
                        }
                    }
                }
                .frame(width: thumbW, height: thumbH)
                .clipShape(RoundedRectangle(cornerRadius: 11, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 11, style: .continuous).stroke(MacTheme.border, lineWidth: 0.8))
            }
            .buttonStyle(.plain)

            VStack(alignment: .leading, spacing: 8) {
                Text(hasHistory ? "继续播放 · \(episode.code)" : "下一集 · \(episode.code)")
                    .font(.system(size: 11.5, weight: .medium))
                    .foregroundStyle(MacTheme.primary)

                Text(episode.title)
                    .font(.system(size: 22, weight: .regular, design: .serif))
                    .foregroundStyle(MacTheme.textPrimary)
                    .lineLimit(1)

                let subPct = progress.subtitleViewedPercent(for: episode)
                Text(
                    hasHistory
                    ? "\(MacTimeFmt.mmss(progress.lastPositionSec)) / \(MacTimeFmt.mmss(episode.durationSec)) · \(Int((progress.progressRatio * 100).rounded()))% · 看字幕 \(subPct)%"
                    : "\(MacTimeFmt.mmss(episode.durationSec)) · \(episode.sentenceCount) 句 · 看字幕 \(subPct)%"
                )
                .font(.system(size: 12.5).monospacedDigit())
                .foregroundStyle(MacTheme.textSecondary)

                HStack(spacing: 10) {
                    Button {
                        onLaunch(.episode(poolId: pool.id, episode: episode, startAt: nil))
                    } label: {
                        HStack(spacing: 6) {
                            Image(systemName: "play.fill").font(.system(size: 10.5))
                            Text(hasHistory ? "继续播放" : "开始播放")
                                .font(.system(size: 13, weight: .medium))
                        }
                        .padding(.horizontal, 18)
                        .padding(.vertical, 8.5)
                        .background(MacTheme.primary, in: RoundedRectangle(cornerRadius: 9, style: .continuous))
                        .foregroundStyle(MacTheme.primaryInk)
                    }
                    .buttonStyle(.plain)

                    if let prepURL = store.prepGuideURL(for: episode) {
                        Button {
                            onOpenPrep(MacPrepRequest(poolId: pool.id, episode: episode, fileURL: prepURL))
                        } label: {
                            Text("听前预习")
                                .font(.system(size: 13, weight: .medium))
                                .padding(.horizontal, 14)
                                .padding(.vertical, 8.5)
                                .background(MacTheme.cardElevated, in: RoundedRectangle(cornerRadius: 9, style: .continuous))
                                .overlay(RoundedRectangle(cornerRadius: 9, style: .continuous).stroke(MacTheme.border, lineWidth: 0.8))
                                .foregroundStyle(MacTheme.textPrimary)
                        }
                        .buttonStyle(.plain)
                    }
                }
                .padding(.top, 4)
            }

            Spacer()
        }
        .padding(18)
        .background(MacTheme.card, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).stroke(MacTheme.border, lineWidth: 0.9))
        .shadow(color: MacTheme.textPrimary.opacity(0.035), radius: 10, x: 0, y: 3)
    }
}

private struct MacEpisodeShelfItem: View {
    let pool: PoolManifest
    let episode: EpisodeManifest
    let progress: EpisodeProgress
    let thumbnail: NSImage?
    let aspect: CGFloat
    let hasFile: Bool
    let prepURL: URL?
    let onPlay: () -> Void
    let onPrep: (URL) -> Void

    @State private var isHovered: Bool = false

    var body: some View {
        VStack(alignment: .leading, spacing: 9) {
            // Artwork Thumbnail (click anywhere on the thumbnail to play — no loud blue button!)
            Button(action: onPlay) {
                ZStack {
                    if let thumbnail {
                        Image(nsImage: thumbnail)
                            .resizable()
                            .aspectRatio(aspect, contentMode: .fill)
                    } else {
                        Rectangle()
                            .fill(MacTheme.card)
                            .aspectRatio(aspect, contentMode: .fit)
                            .overlay {
                                Image(systemName: "film")
                                    .font(.title3)
                                    .foregroundStyle(MacTheme.textTertiary)
                            }
                    }

                    // Subtle hover play scrim
                    Color.black.opacity(isHovered ? 0.28 : 0.0)
                        .animation(.easeOut(duration: 0.16), value: isHovered)

                    if isHovered && hasFile {
                        Image(systemName: "play.fill")
                            .font(.system(size: 18, weight: .semibold))
                            .foregroundStyle(Color(red: 0.11, green: 0.11, blue: 0.12))
                            .frame(width: 44, height: 44)
                            .background(Color.white.opacity(0.94), in: Circle())
                            .shadow(color: .black.opacity(0.28), radius: 10, x: 0, y: 4)
                            .transition(.scale(scale: 0.92).combined(with: .opacity))
                    }

                    // Bottom-right duration chip
                    VStack {
                        Spacer()
                        HStack {
                            Spacer()
                            Text(MacTimeFmt.mmss(episode.durationSec))
                                .font(.system(size: 10.5, weight: .medium).monospacedDigit())
                                .padding(.horizontal, 6)
                                .padding(.vertical, 2.5)
                                .background(.black.opacity(0.68), in: RoundedRectangle(cornerRadius: 4, style: .continuous))
                                .foregroundStyle(.white.opacity(0.90))
                        }
                        .padding(8)
                    }

                    // Hairline progress bar integrated cleanly at bottom edge of artwork
                    if progress.progressRatio > 0.005 {
                        GeometryReader { g in
                            VStack {
                                Spacer()
                                ZStack(alignment: .leading) {
                                    Rectangle().fill(Color.black.opacity(0.45))
                                    Rectangle()
                                        .fill(progress.status == .completed ? MacTheme.green : MacTheme.primary)
                                        .frame(width: g.size.width * progress.progressRatio)
                                }
                                .frame(height: 3)
                            }
                        }
                    }
                }
                .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .stroke(isHovered ? MacTheme.primary.opacity(0.45) : MacTheme.border, lineWidth: 0.9)
                )
                .shadow(color: MacTheme.textPrimary.opacity(isHovered ? 0.10 : 0.04), radius: isHovered ? 12 : 5, x: 0, y: isHovered ? 5 : 2)
            }
            .buttonStyle(.plain)
            .disabled(!hasFile)

            // Quiet 2-Line Editorial Caption
            VStack(alignment: .leading, spacing: 3) {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(episode.code)
                        .font(.system(size: 12, weight: .medium).monospacedDigit())
                        .foregroundStyle(MacTheme.textTertiary)
                    Text(episode.title)
                        .font(.system(size: 13.5, weight: .semibold))
                        .foregroundStyle(MacTheme.textPrimary)
                        .lineLimit(1)
                    Spacer(minLength: 4)
                    if let prepURL {
                        Button("预习") { onPrep(prepURL) }
                            .font(.system(size: 11.5, weight: .medium))
                            .foregroundStyle(MacTheme.textSecondary)
                            .padding(.horizontal, 8)
                            .padding(.vertical, 2.5)
                            .background(Color.black.opacity(0.06), in: Capsule())
                            .buttonStyle(.plain)
                    }
                }

                let subPct = progress.subtitleViewedPercent(for: episode)
                let blindTotal = max(1, episode.sentences.filter { !$0.autoShow }.count)
                HStack(spacing: 6) {
                    if progress.status == .completed {
                        Image(systemName: "checkmark")
                            .font(.system(size: 9.5, weight: .bold))
                            .foregroundStyle(MacTheme.green)
                        Text("已看完")
                            .foregroundStyle(MacTheme.green.opacity(0.9))
                    } else if progress.lastPositionSec > 1 {
                        Text("上次 \(MacTimeFmt.mmss(progress.lastPositionSec))")
                            .foregroundStyle(MacTheme.textSecondary)
                    } else {
                        Text("\(episode.sentenceCount) 句")
                            .foregroundStyle(MacTheme.textTertiary)
                    }

                    Text("·")
                        .foregroundStyle(MacTheme.textTertiary)
                    Text("看字幕 \(subPct)%")
                        .foregroundStyle(subPct > 0 ? MacTheme.primary : MacTheme.textTertiary)
                        .help("本集已查看字幕 \(progress.subtitleViewedCount) / \(blindTotal) 句")

                    if progress.replayCount > 0 {
                        Text("·")
                            .foregroundStyle(MacTheme.textTertiary)
                        Text("重听 \(progress.replayCount)")
                            .foregroundStyle(MacTheme.textTertiary)
                    }
                }
                .font(.system(size: 11.5).monospacedDigit())
            }
            .padding(.horizontal, 2)
        }
        .onHover { hovering in
            withAnimation(.easeOut(duration: 0.15)) {
                isHovered = hovering
            }
        }
    }
}

// MARK: - Unified Cinema Player Stage (Shared by Episode Player & Today Feed!)

struct MacCinemaStageView: View {
    @ObservedObject var controller: MacPlayerController
    let store: MacLibraryStore
    let topLeftAction: (() -> Void)?
    let topLeftIcon: String
    let subtitleBadgeText: String?
    let onPrevMedia: (() -> Void)?
    let onNextMedia: (() -> Void)?
    let onOpenPrep: ((MacPrepRequest) -> Void)?
    let onJumpFullEpisode: (() -> Void)?
    let onShuffleFeed: (() -> Void)?

    @State private var isHovering: Bool = false
    @State private var isScrubbing: Bool = false
    @State private var scrubValue: Double = 0
    @State private var keyMonitor: Any? = nil

    private var showBottomChrome: Bool {
        !controller.isPlaying || isHovering || isScrubbing
    }

    var body: some View {
        GeometryReader { geo in
            let w = geo.size.width
            let h = geo.size.height
            let aspect = min(max(controller.videoAspectRatio, 0.75), 2.55)
            let maxVideoW = max(320, w - 168)
            let maxVideoH = max(200, h - 250)
            let videoW = min(maxVideoW, maxVideoH * aspect)
            let videoH = videoW / aspect

            ZStack {
                MacTheme.canvas

                VStack(spacing: 0) {
                    // Top Single-Line Title Bar (harmonious warm light gallery!)
                    HStack(spacing: 12) {
                        if let topLeftAction {
                            Button(action: topLeftAction) {
                                Image(systemName: topLeftIcon)
                                    .font(.system(size: 13, weight: .semibold))
                                    .frame(width: 28, height: 28)
                                    .background(Color.black.opacity(0.06), in: Circle())
                                    .foregroundStyle(MacTheme.textPrimary)
                            }
                            .buttonStyle(.plain)
                        }

                        if let ep = controller.episode {
                            Text("\(ep.code) · \(ep.title)")
                                .font(.system(size: 16, weight: .regular, design: .serif))
                                .foregroundStyle(MacTheme.textPrimary)
                                .lineLimit(1)
                        }

                        if let badge = subtitleBadgeText {
                            Text(badge)
                                .font(.system(size: 12).monospacedDigit())
                                .foregroundStyle(MacTheme.textTertiary)
                        }

                        Spacer()

                        if let onPrevMedia, let onNextMedia {
                            HStack(spacing: 6) {
                                Button(action: onPrevMedia) {
                                    Image(systemName: "chevron.up")
                                        .font(.system(size: 11, weight: .semibold))
                                        .frame(width: 28, height: 28)
                                        .background(Color.black.opacity(0.06), in: Circle())
                                        .foregroundStyle(MacTheme.textSecondary)
                                }
                                .buttonStyle(.plain)
                                .help("上一个视频 (↑)")

                                Button(action: onNextMedia) {
                                    Image(systemName: "chevron.down")
                                        .font(.system(size: 11, weight: .semibold))
                                        .frame(width: 28, height: 28)
                                        .background(Color.black.opacity(0.06), in: Circle())
                                        .foregroundStyle(MacTheme.textSecondary)
                                }
                                .buttonStyle(.plain)
                                .help("下一个视频 (↓)")
                            }
                        }
                    }
                    .padding(.horizontal, 28)
                    .padding(.top, 16)

                    Spacer(minLength: 10)

                    // Center Cinema Video Frame + Short Top Current-Sentence Bar + Fixed Right 4-Button Column
                    HStack(alignment: .center, spacing: 20) {
                        Spacer(minLength: 20)

                        VStack(spacing: 8) {
                            ZStack {
                                if controller.errorText == "MKV_USE_MPV", let ep = controller.episode {
                                    ZStack {
                                        if let thumb = store.thumbnails[ep.id] {
                                            Image(nsImage: thumb)
                                                .resizable()
                                                .aspectRatio(contentMode: .fill)
                                                .frame(width: videoW, height: videoH)
                                                .clipped()
                                        } else {
                                            Rectangle().fill(MacTheme.cinemaBg)
                                        }
                                        Color.black.opacity(0.42)
                                        VStack(spacing: 12) {
                                            Button {
                                                _ = store.launchInMPV(poolId: controller.poolId, episode: ep, startAt: controller.activeClip?.startSec)
                                            } label: {
                                                Label("在 mpv 中播放", systemImage: "play.fill")
                                                    .font(.subheadline.weight(.semibold))
                                                    .padding(.horizontal, 20)
                                                    .padding(.vertical, 10)
                                                    .background(Color.white.opacity(0.94), in: Capsule())
                                                    .foregroundStyle(MacTheme.primary)
                                                    .shadow(color: .black.opacity(0.25), radius: 10, x: 0, y: 4)
                                            }
                                            .buttonStyle(.plain)
                                            Text("MKV 视频将自动调用 mpv 播放并同步进度")
                                                .font(.caption)
                                                .foregroundStyle(.white.opacity(0.82))
                                        }
                                    }
                                    .frame(width: videoW, height: videoH)
                                    .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
                                    .shadow(color: .black.opacity(0.16), radius: 18, x: 0, y: 8)
                                } else {
                                    MacAVPlayerSurfaceView(player: controller.player)
                                        .frame(width: videoW, height: videoH)
                                        .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
                                        .shadow(color: .black.opacity(0.18), radius: 20, x: 0, y: 8)
                                        .contentShape(Rectangle())
                                        .onTapGesture(count: 2) {
                                            controller.replayCurrentSentence()
                                        }
                                        .onTapGesture(count: 1) {
                                            controller.togglePlayPause()
                                        }

                                    if !controller.isPlaying {
                                        Image(systemName: "play.fill")
                                            .font(.system(size: 28))
                                            .foregroundStyle(MacTheme.primary)
                                            .frame(width: 58, height: 58)
                                            .background(Color.white.opacity(0.92), in: Circle())
                                            .shadow(color: .black.opacity(0.25), radius: 10, x: 0, y: 4)
                                            .allowsHitTesting(false)
                                    }
                                }
                            }
                        }

                        // Fixed 4-button column beside video (Subtitle M / Lock L / Slow K / Mark B)
                        VStack(spacing: 14) {
                            subtitleCircleButton
                            lockCircleButton
                            slowCircleButton
                            markCircleButton
                        }
                        .frame(width: 56)

                        Spacer(minLength: 16)
                    }

                    // Fixed-Slot Subtitles directly below video (crisp dark ink on warm gallery paper!)
                    fixedSubtitleCanvas
                        .frame(maxWidth: min(videoW, 880))
                        .padding(.top, 14)

                    Spacer(minLength: 10)

                    // Bottom Controls Bar
                    VStack(spacing: 10) {
                        HStack(spacing: 8) {
                            dockButton(icon: "backward.end.fill", label: "上一句 ←", active: false, tint: MacTheme.primary) {
                                controller.previousSentence()
                            }

                            dockButton(icon: "arrow.counterclockwise", label: "重听 ↵", active: true, tint: MacTheme.primary) {
                                controller.replayCurrentSentence()
                            }

                            dockButton(
                                icon: controller.isPlaying ? "pause.fill" : "play.fill",
                                label: controller.isPlaying ? "暂停" : "播放",
                                active: false,
                                tint: MacTheme.primary
                            ) {
                                controller.togglePlayPause()
                            }

                            dockButton(icon: "forward.end.fill", label: "下一句 →", active: false, tint: MacTheme.primary) {
                                controller.nextSentence()
                            }

                            Spacer(minLength: 8)

                            dockButton(
                                icon: "gauge.with.needle",
                                label: String(format: "%.2gx", controller.playbackRate),
                                active: abs(controller.playbackRate - 1.0) > 0.02 && !controller.isSlowReplaying,
                                tint: MacTheme.accent
                            ) {
                                controller.cycleBaseSpeed()
                            }

                            if let ep = controller.episode,
                               let prepURL = store.prepGuideURL(for: ep),
                               let onOpenPrep {
                                dockButton(icon: "book.pages", label: "预习", active: false, tint: MacTheme.primary) {
                                    controller.pause()
                                    onOpenPrep(MacPrepRequest(poolId: controller.poolId, episode: ep, fileURL: prepURL))
                                }
                            }

                            if let onJumpFullEpisode {
                                dockButton(icon: "play.rectangle", label: "看全集", active: false, tint: MacTheme.primary) {
                                    controller.pause()
                                    onJumpFullEpisode()
                                }
                            }

                            if let onShuffleFeed {
                                dockButton(icon: "shuffle", label: "换一批", active: false, tint: MacTheme.primary) {
                                    onShuffleFeed()
                                }
                            }

                            dockButton(icon: "arrow.up.left.and.arrow.down.right", label: "全屏", active: false, tint: MacTheme.primary) {
                                NSApp.keyWindow?.toggleFullScreen(nil)
                            }
                        }

                        if controller.activeClip == nil {
                            HStack(spacing: 10) {
                                Text(MacTimeFmt.mmss(isScrubbing ? scrubValue : controller.currentTime))
                                    .font(.caption.monospacedDigit())
                                    .foregroundStyle(MacTheme.textSecondary)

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
                                .tint(MacTheme.primary)

                                Text(MacTimeFmt.mmss(controller.duration))
                                    .font(.caption.monospacedDigit())
                                    .foregroundStyle(MacTheme.textSecondary)
                            }
                        } else if let clip = controller.activeClip {
                            HStack(spacing: 10) {
                                Text(MacTimeFmt.mmss(max(0, (isScrubbing ? scrubValue : controller.currentTime) - clip.startSec)))
                                    .font(.caption.monospacedDigit())
                                    .foregroundStyle(MacTheme.textSecondary)

                                Slider(
                                    value: Binding(
                                        get: {
                                            let cur = isScrubbing ? scrubValue : controller.currentTime
                                            return min(clip.endSec, max(clip.startSec, cur))
                                        },
                                        set: { val in
                                            scrubValue = val
                                            isScrubbing = true
                                        }
                                    ),
                                    in: clip.startSec...max(clip.startSec + 1, clip.endSec),
                                    onEditingChanged: { editing in
                                        if !editing {
                                            controller.seek(to: scrubValue)
                                            isScrubbing = false
                                        }
                                    }
                                )
                                .tint(MacTheme.primary)

                                Text(MacTimeFmt.mmss(clip.duration))
                                    .font(.caption.monospacedDigit())
                                    .foregroundStyle(MacTheme.textSecondary)
                            }
                        }
                    }
                    .padding(.horizontal, 28)
                    .padding(.bottom, 18)
                    .opacity(showBottomChrome ? 1.0 : 0.0)
                    .animation(.easeOut(duration: 0.2), value: showBottomChrome)
                }

                if let toast = controller.toastText {
                    VStack {
                        Text(toast)
                            .font(.subheadline.weight(.medium))
                            .foregroundStyle(.white)
                            .padding(.horizontal, 16)
                            .padding(.vertical, 8)
                            .background(MacTheme.primary.opacity(0.92), in: Capsule())
                            .padding(.top, 54)
                        Spacer()
                    }
                    .allowsHitTesting(false)
                    .transition(.opacity)
                    .animation(.easeOut(duration: 0.2), value: controller.toastText)
                }
            }
            .onHover { hovering in
                isHovering = hovering
            }
        }
        .onAppear { installKeyboardMonitor() }
        .onDisappear { removeKeyboardMonitor() }
    }

    // MARK: - Subviews

    private var sentenceBeatBar: some View {
        let seg = controller.activeSentence
        let dur = max(0.15, seg?.duration ?? 1.0)
        let elapsed = seg.map { min(dur, max(0, controller.currentTime - $0.start)) } ?? 0
        let ratio = seg == nil ? 0.0 : min(1.0, max(0.0, elapsed / dur))
        let color: Color = {
            if controller.isSentenceLocked { return MacTheme.green }
            if controller.isSlowReplaying { return MacTheme.gold }
            return MacTheme.primary.opacity(0.65)
        }()

        return GeometryReader { geo in
            ZStack(alignment: .leading) {
                Capsule().fill(Color.black.opacity(0.08))
                Capsule()
                    .fill(color)
                    .frame(width: seg == nil ? 0 : max(3, geo.size.width * ratio))
            }
        }
        .frame(height: 3)
        .allowsHitTesting(false)
    }

    private var fixedSubtitleCanvas: some View {
        VStack(spacing: 6) {
            ZStack {
                if controller.englishUnlocked, let en = controller.activeSentence?.textEn, !en.isEmpty {
                    Text(en)
                        .font(.custom("Helvetica Neue", size: 22).weight(.semibold))
                        .foregroundStyle(MacTheme.textPrimary)
                        .multilineTextAlignment(.center)
                        .lineLimit(2)
                        .blur(radius: controller.englishVisible ? 0 : 12)
                        .opacity(controller.englishVisible ? 1.0 : 0.72)
                        .animation(.easeOut(duration: 0.18), value: controller.englishVisible)
                } else {
                    Text(" ").font(.custom("Helvetica Neue", size: 22)).opacity(0)
                }
            }
            .frame(minHeight: 34, alignment: .bottom)

            ZStack {
                if controller.chineseUnlocked, let zh = controller.activeSentence?.textZh, !zh.isEmpty {
                    Text(zh)
                        .font(.system(size: 17, weight: .medium))
                        .foregroundStyle(MacTheme.accent)
                        .multilineTextAlignment(.center)
                        .lineLimit(2)
                        .blur(radius: controller.chineseVisible ? 0 : 11)
                        .opacity(controller.chineseVisible ? 1.0 : 0.72)
                        .animation(.easeOut(duration: 0.18), value: controller.chineseVisible)
                } else {
                    Text(" ").font(.system(size: 17)).opacity(0)
                }
            }
            .frame(minHeight: 26, alignment: .top)
        }
        .contentShape(Rectangle())
        .onTapGesture {
            if controller.englishUnlocked {
                controller.toggleAllUnlockedSubtitles()
            }
        }
    }

    private var subtitleCircleButton: some View {
        let enUnlocked = controller.englishUnlocked
        let zhUnlocked = controller.chineseUnlocked
        let isShowing = zhUnlocked ? (controller.englishVisible && controller.chineseVisible) : (enUnlocked && controller.englishVisible)
        let activeTint: Color = zhUnlocked ? MacTheme.accent : MacTheme.primary

        return Button {
            controller.toggleAllUnlockedSubtitles()
        } label: {
            VStack(spacing: 2) {
                if zhUnlocked {
                    Text("英中").font(.system(size: 13.5, weight: .semibold))
                } else if enUnlocked {
                    Text("英").font(.system(size: 15.5, weight: .semibold))
                } else {
                    Image(systemName: "captions.bubble").font(.system(size: 16, weight: .regular))
                }
                Text("M")
                    .font(.system(size: 9, weight: .medium).monospaced())
                    .opacity(0.6)
            }
            .frame(width: 50, height: 50)
            .background(isShowing ? activeTint.opacity(0.12) : MacTheme.card, in: Circle())
            .overlay(Circle().stroke(isShowing ? activeTint.opacity(0.55) : MacTheme.border, lineWidth: 0.9))
            .foregroundStyle(isShowing ? activeTint : (enUnlocked ? MacTheme.textPrimary : MacTheme.textTertiary))
            .shadow(color: .black.opacity(0.04), radius: 4, x: 0, y: 2)
        }
        .buttonStyle(.plain)
        .help("显示/隐藏已解锁字幕 (M)")
    }

    private var lockCircleButton: some View {
        let locked = controller.isSentenceLocked
        return Button {
            controller.toggleSentenceLock()
        } label: {
            VStack(spacing: 2) {
                Image(systemName: locked ? "repeat.1.circle.fill" : "repeat.1")
                    .font(.system(size: 17, weight: .medium))
                Text("右⇧")
                    .font(.system(size: 9, weight: .medium).monospaced())
                    .opacity(0.6)
            }
            .frame(width: 50, height: 50)
            .background(locked ? MacTheme.green.opacity(0.14) : MacTheme.card, in: Circle())
            .overlay(Circle().stroke(locked ? MacTheme.green.opacity(0.60) : MacTheme.border, lineWidth: 0.9))
            .foregroundStyle(locked ? MacTheme.green : MacTheme.textSecondary)
            .shadow(color: .black.opacity(0.04), radius: 4, x: 0, y: 2)
        }
        .buttonStyle(.plain)
        .help("锁定/解除单句循环 (右 Shift)")
    }

    private var slowCircleButton: some View {
        let slow = controller.isSlowReplaying
        return Button {
            controller.toggleSlowMode()
        } label: {
            VStack(spacing: 2) {
                Image(systemName: "tortoise")
                    .font(.system(size: 15, weight: .medium))
                Text("K")
                    .font(.system(size: 9, weight: .medium).monospaced())
                    .opacity(0.6)
            }
            .frame(width: 50, height: 50)
            .background(slow ? MacTheme.gold.opacity(0.16) : MacTheme.card, in: Circle())
            .overlay(Circle().stroke(slow ? MacTheme.gold.opacity(0.60) : MacTheme.border, lineWidth: 0.9))
            .foregroundStyle(slow ? MacTheme.gold : MacTheme.textSecondary)
            .shadow(color: .black.opacity(0.04), radius: 4, x: 0, y: 2)
        }
        .buttonStyle(.plain)
        .help("开启/取消 0.75x 慢速 (K)")
    }

    private var markCircleButton: some View {
        let marked = controller.isCurrentMarked
        return Button {
            controller.toggleMarkCurrentSentence()
        } label: {
            VStack(spacing: 2) {
                Image(systemName: marked ? "bookmark.fill" : "bookmark")
                    .font(.system(size: 16, weight: .medium))
                Text("B")
                    .font(.system(size: 9, weight: .medium).monospaced())
                    .opacity(0.6)
            }
            .frame(width: 50, height: 50)
            .background(marked ? MacTheme.accent.opacity(0.15) : MacTheme.card, in: Circle())
            .overlay(Circle().stroke(marked ? MacTheme.accent.opacity(0.58) : MacTheme.border, lineWidth: 0.9))
            .foregroundStyle(marked ? MacTheme.accent : MacTheme.textSecondary)
            .shadow(color: .black.opacity(0.04), radius: 4, x: 0, y: 2)
        }
        .buttonStyle(.plain)
        .help("标记重要句 (B)")
    }

    private func dockButton(icon: String, label: String, active: Bool, tint: Color, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 5) {
                Image(systemName: icon).font(.system(size: 11.5, weight: .medium))
                Text(label).font(.system(size: 12, weight: active ? .semibold : .regular))
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 7)
            .background(active ? MacTheme.primary : MacTheme.card, in: Capsule())
            .overlay(Capsule().stroke(active ? Color.clear : MacTheme.border, lineWidth: 0.8))
            .foregroundStyle(active ? MacTheme.primaryInk : MacTheme.textPrimary)
            .shadow(color: .black.opacity(0.03), radius: 3, x: 0, y: 1)
        }
        .buttonStyle(.plain)
    }

    // MARK: - Native macOS Keyboard Shortcuts

    private func installKeyboardMonitor() {
        removeKeyboardMonitor()
        var rightShiftDown = false
        keyMonitor = NSEvent.addLocalMonitorForEvents(matching: [.keyDown, .flagsChanged]) { event in
            if event.type == .flagsChanged {
                if event.keyCode == 60 { // 0x3C = kVK_RightShift
                    let isDown = event.modifierFlags.contains(.shift)
                    if isDown && !rightShiftDown {
                        rightShiftDown = true
                        controller.toggleSentenceLock()
                    } else if !isDown {
                        rightShiftDown = false
                    }
                }
                return event
            }
            if let first = NSApp.keyWindow?.firstResponder, first is NSTextView {
                return event
            }
            let mods = event.modifierFlags.intersection([.command, .control, .option])
            guard mods.isEmpty else { return event }

            switch event.keyCode {
            case 49: // Space
                controller.togglePlayPause()
                return nil
            case 36, 76: // Return / Enter
                controller.replayCurrentSentence()
                return nil
            case 123: // Left Arrow
                controller.previousSentence()
                return nil
            case 124: // Right Arrow
                controller.nextSentence()
                return nil
            case 126: // Up Arrow
                if let onPrevMedia { onPrevMedia() } else { controller.previousSentence() }
                return nil
            case 125: // Down Arrow
                if let onNextMedia { onNextMedia() } else { controller.nextSentence() }
                return nil
            case 53: // Esc
                if let topLeftAction {
                    topLeftAction()
                    return nil
                }
                return event
            default:
                break
            }

            switch event.charactersIgnoringModifiers?.lowercased() {
            case "k":
                controller.toggleSlowMode()
                return nil
            case "m":
                controller.toggleAllUnlockedSubtitles()
                return nil
            case "b":
                controller.toggleMarkCurrentSentence()
                return nil
            default:
                return event
            }
        }
    }

    private func removeKeyboardMonitor() {
        if let monitor = keyMonitor {
            NSEvent.removeMonitor(monitor)
            keyMonitor = nil
        }
    }
}

// MARK: - Episode Player Wrapper

struct MacEpisodePlayerView: View {
    let launchMode: PlayerLaunchMode
    let onClose: () -> Void
    let onOpenPrep: (MacPrepRequest) -> Void

    @EnvironmentObject var store: MacLibraryStore
    @StateObject private var controller = MacPlayerController()

    var body: some View {
        MacCinemaStageView(
            controller: controller,
            store: store,
            topLeftAction: {
                controller.tearDown()
                onClose()
            },
            topLeftIcon: "chevron.left",
            subtitleBadgeText: controller.currentSentenceIndex.flatMap { idx in
                controller.episode.map { "\(idx + 1)/\($0.sentences.count)" }
            },
            onPrevMedia: { controller.switchEpisode(delta: -1) },
            onNextMedia: { controller.switchEpisode(delta: 1) },
            onOpenPrep: onOpenPrep,
            onJumpFullEpisode: nil,
            onShuffleFeed: nil
        )
        .onAppear { loadMode(launchMode) }
        .onChange(of: launchMode) { _, newMode in loadMode(newMode) }
        .onDisappear { controller.tearDown() }
    }

    private func loadMode(_ mode: PlayerLaunchMode) {
        switch mode {
        case .episode(let poolId, let ep, let startAt):
            controller.loadEpisode(poolId: poolId, episode: ep, startAt: startAt, store: store)
        case .feed(_, let clips, let idx):
            if clips.indices.contains(idx) {
                controller.loadClip(clips[idx], store: store)
            }
        }
    }
}

// MARK: - Today Feed View (今日推荐)

struct MacTodayFeedView: View {
    @EnvironmentObject var store: MacLibraryStore
    let onLaunchFullEpisode: (PlayerLaunchMode) -> Void
    let onOpenPrep: (MacPrepRequest) -> Void

    @StateObject private var controller = MacPlayerController()
    @State private var clips: [FeedClip] = []
    @State private var currentIdx: Int = 0

    var body: some View {
        Group {
            if !clips.isEmpty, clips.indices.contains(currentIdx) {
                mkvFeedGalleryView
            } else {
                VStack(spacing: 12) {
                    Image(systemName: "play.square.stack")
                        .font(.system(size: 36, weight: .light))
                        .foregroundStyle(MacTheme.textTertiary)
                    Text("当前片库暂无可复习的精听切片")
                        .font(.subheadline)
                        .foregroundStyle(MacTheme.textSecondary)
                }
            }
        }
        .onAppear {
            if clips.isEmpty || !store.isGlobalFeedFreshForToday() {
                rebuildFeed(shuffle: false, restoreSaved: true)
            }
        }
        .onDisappear {
            controller.tearDown()
        }
        .onChange(of: store.pools.count) { _, _ in
            if clips.isEmpty { rebuildFeed(shuffle: false, restoreSaved: true) }
        }
        .onChange(of: store.activeFeedClipIndex) { _, newIdx in
            if let newIdx, clips.indices.contains(newIdx), newIdx != currentIdx {
                currentIdx = newIdx
            }
        }
    }

    /// Global cross-show Today Feed queue (completely independent of which show is selected in 播放看板!)
    private var mkvFeedGalleryView: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 26) {
                HStack(alignment: .firstTextBaseline) {
                    VStack(alignment: .leading, spacing: 5) {
                        Text("今日精听")
                            .font(.system(size: 30, weight: .regular, design: .serif))
                            .foregroundStyle(MacTheme.textPrimary)
                        Text("跨全部 \(store.pools.count) 部片库综合推荐 · 精选 \(clips.count) 段 · 三指上下滑无缝切段")
                            .font(.system(size: 13))
                            .foregroundStyle(MacTheme.textSecondary)
                    }
                    Spacer()
                    Button {
                        rebuildFeed(shuffle: true)
                    } label: {
                        Label("换一批", systemImage: "shuffle")
                            .font(.system(size: 12.5, weight: .medium))
                            .padding(.horizontal, 14)
                            .padding(.vertical, 8)
                            .background(MacTheme.card, in: RoundedRectangle(cornerRadius: 9, style: .continuous))
                            .overlay(RoundedRectangle(cornerRadius: 9, style: .continuous).stroke(MacTheme.border, lineWidth: 0.8))
                            .foregroundStyle(MacTheme.textPrimary)
                    }
                    .buttonStyle(.plain)
                }

                // Hero "Continue Current Clip" Row (aligned with Board's Continue Hero Row!)
                if clips.indices.contains(currentIdx) {
                    let activeClip = clips[currentIdx]
                    let aspect = min(max(store.aspectRatio(for: activeClip.episode), 16.0 / 9.0), 2.39)
                    let thumbW: CGFloat = 236
                    let thumbH: CGFloat = thumbW / aspect

                    HStack(spacing: 22) {
                        Button {
                            playMKVClip(at: currentIdx)
                        } label: {
                            ZStack(alignment: .bottomTrailing) {
                                if let thumb = store.thumbnails[activeClip.episode.id] {
                                    Image(nsImage: thumb)
                                        .resizable()
                                        .aspectRatio(contentMode: .fill)
                                } else {
                                    Rectangle().fill(MacTheme.cardElevated)
                                }
                                Text("\(MacTimeFmt.mmss(activeClip.startSec)) – \(MacTimeFmt.mmss(activeClip.endSec))")
                                    .font(.system(size: 10.5, weight: .medium).monospacedDigit())
                                    .padding(.horizontal, 7)
                                    .padding(.vertical, 3)
                                    .background(.black.opacity(0.68), in: RoundedRectangle(cornerRadius: 4, style: .continuous))
                                    .foregroundStyle(.white.opacity(0.92))
                                    .padding(8)
                            }
                            .frame(width: thumbW, height: thumbH)
                            .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                            .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).stroke(MacTheme.border, lineWidth: 0.8))
                        }
                        .buttonStyle(.plain)

                        VStack(alignment: .leading, spacing: 8) {
                            Text("\(store.poolTitle(for: activeClip.poolId)) · 第 \(currentIdx + 1) / \(clips.count) 段 · \(activeClip.reasonLabel)")
                                .font(.system(size: 11.5, weight: .medium))
                                .foregroundStyle(MacTheme.primary)

                            Text("\(activeClip.episode.code) · \(activeClip.episode.title)")
                                .font(.system(size: 22, weight: .regular, design: .serif))
                                .foregroundStyle(MacTheme.textPrimary)
                                .lineLimit(1)

                            Text("片段 \(MacTimeFmt.mmss(activeClip.startSec)) – \(MacTimeFmt.mmss(activeClip.endSec))（\(Int(activeClip.duration)) 秒 · 自动循环精听）")
                                .font(.system(size: 12.5).monospacedDigit())
                                .foregroundStyle(MacTheme.textSecondary)

                            HStack(spacing: 10) {
                                Button {
                                    playMKVClip(at: currentIdx)
                                } label: {
                                    HStack(spacing: 6) {
                                        Image(systemName: "play.fill").font(.system(size: 10.5))
                                        Text("播放本段")
                                            .font(.system(size: 13, weight: .medium))
                                    }
                                    .padding(.horizontal, 18)
                                    .padding(.vertical, 8.5)
                                    .background(MacTheme.primary, in: RoundedRectangle(cornerRadius: 9, style: .continuous))
                                    .foregroundStyle(MacTheme.primaryInk)
                                }
                                .buttonStyle(.plain)

                                if currentIdx > 0 {
                                    Button("上一段") {
                                        playMKVClip(at: currentIdx - 1)
                                    }
                                    .font(.system(size: 13, weight: .medium))
                                    .padding(.horizontal, 14)
                                    .padding(.vertical, 8.5)
                                    .background(MacTheme.cardElevated, in: RoundedRectangle(cornerRadius: 9, style: .continuous))
                                    .overlay(RoundedRectangle(cornerRadius: 9, style: .continuous).stroke(MacTheme.border, lineWidth: 0.8))
                                    .foregroundStyle(MacTheme.textPrimary)
                                    .buttonStyle(.plain)
                                }

                                if currentIdx + 1 < clips.count {
                                    Button("下一段") {
                                        playMKVClip(at: currentIdx + 1)
                                    }
                                    .font(.system(size: 13, weight: .medium))
                                    .padding(.horizontal, 14)
                                    .padding(.vertical, 8.5)
                                    .background(MacTheme.cardElevated, in: RoundedRectangle(cornerRadius: 9, style: .continuous))
                                    .overlay(RoundedRectangle(cornerRadius: 9, style: .continuous).stroke(MacTheme.border, lineWidth: 0.8))
                                    .foregroundStyle(MacTheme.textPrimary)
                                    .buttonStyle(.plain)
                                }

                                Button("看全集") {
                                    onLaunchFullEpisode(.episode(poolId: activeClip.poolId, episode: activeClip.episode, startAt: activeClip.startSec))
                                }
                                .font(.system(size: 13, weight: .medium))
                                .padding(.horizontal, 14)
                                .padding(.vertical, 8.5)
                                .background(MacTheme.cardElevated, in: RoundedRectangle(cornerRadius: 9, style: .continuous))
                                .overlay(RoundedRectangle(cornerRadius: 9, style: .continuous).stroke(MacTheme.border, lineWidth: 0.8))
                                .foregroundStyle(MacTheme.textPrimary)
                                .buttonStyle(.plain)
                            }
                            .padding(.top, 4)
                        }

                        Spacer()
                    }
                    .padding(18)
                    .background(MacTheme.card, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).stroke(MacTheme.border, lineWidth: 0.9))
                    .shadow(color: MacTheme.textPrimary.opacity(0.035), radius: 10, x: 0, y: 3)
                }

                LazyVGrid(
                    columns: [GridItem(.adaptive(minimum: 255, maximum: 340), spacing: 18)],
                    spacing: 22
                ) {
                    ForEach(Array(clips.enumerated()), id: \.element.id) { idx, clip in
                        let aspect = min(max(store.aspectRatio(for: clip.episode), 16.0 / 9.0), 2.39)
                        let isSelected = (idx == currentIdx)
                        Button {
                            playMKVClip(at: idx)
                        } label: {
                            VStack(alignment: .leading, spacing: 8) {
                                ZStack(alignment: .bottomTrailing) {
                                    if let thumb = store.thumbnails[clip.episode.id] {
                                        Image(nsImage: thumb)
                                            .resizable()
                                            .aspectRatio(aspect, contentMode: .fill)
                                    } else {
                                        Rectangle()
                                            .fill(MacTheme.cardElevated)
                                            .aspectRatio(aspect, contentMode: .fit)
                                    }
                                    Text("\(MacTimeFmt.mmss(clip.startSec)) – \(MacTimeFmt.mmss(clip.endSec))")
                                        .font(.system(size: 10.5, weight: .medium).monospacedDigit())
                                        .padding(.horizontal, 7)
                                        .padding(.vertical, 3)
                                        .background(.black.opacity(0.68), in: RoundedRectangle(cornerRadius: 4, style: .continuous))
                                        .foregroundStyle(.white.opacity(0.92))
                                        .padding(8)
                                }
                                .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                                .overlay(
                                    RoundedRectangle(cornerRadius: 10, style: .continuous)
                                        .stroke(isSelected ? MacTheme.primary : MacTheme.border, lineWidth: isSelected ? 1.8 : 0.8)
                                )
                                .shadow(color: .black.opacity(0.06), radius: 6, x: 0, y: 2)

                                HStack(spacing: 6) {
                                    Text("#\(idx + 1)")
                                        .font(.system(size: 11.5, weight: .medium).monospacedDigit())
                                        .foregroundStyle(isSelected ? MacTheme.textPrimary : MacTheme.textTertiary)
                                    Text("\(store.poolTitle(for: clip.poolId)) · \(clip.episode.code)")
                                        .font(.system(size: 13, weight: .semibold))
                                        .foregroundStyle(MacTheme.textPrimary)
                                        .lineLimit(1)
                                    Spacer()
                                    Text(clip.reasonLabel)
                                        .font(.system(size: 11, weight: .medium))
                                        .foregroundStyle(clip.isColdStart ? MacTheme.textSecondary : MacTheme.accent)
                                }
                            }
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
            .padding(.horizontal, 32)
            .padding(.vertical, 28)
        }
        .background(MacTheme.canvas)
    }

    private func playMKVClip(at idx: Int) {
        guard clips.indices.contains(idx) else { return }
        currentIdx = idx
        let clip = clips[idx]
        _ = store.launchFeedInMPV(poolId: clip.poolId, clips: clips, index: idx)
    }

    private func stepClip(_ delta: Int) {
        let next = currentIdx + delta
        guard clips.indices.contains(next) else { return }
        currentIdx = next
        controller.loadClip(clips[next], store: store)
    }

    private func rebuildFeed(shuffle: Bool, restoreSaved: Bool = false) {
        guard !store.pools.isEmpty else {
            clips = []
            return
        }
        if shuffle {
            let excludeIds = Set(clips.map(\.id))
            let excludeKeys = Set(clips.map { "\($0.episode.id)#\($0.focusSentenceIdx)" })
            let built = RecommenderEngine.buildGlobalDailyFeed(
                pools: store.pools,
                state: store.state,
                maxClips: 24,
                excludeClipIds: excludeIds,
                excludeSentenceKeys: excludeKeys,
                shuffleJitter: 0.35
            )
            store.saveGlobalFeedClips(built)
            clips = built
            currentIdx = 0
            return
        }

        let resolved: [FeedClip]
        if restoreSaved, let saved = store.savedGlobalFeedClips(), !saved.isEmpty {
            resolved = saved
        } else {
            let built = RecommenderEngine.buildGlobalDailyFeed(pools: store.pools, state: store.state, maxClips: 24)
            store.saveGlobalFeedClips(built)
            resolved = built
        }
        clips = resolved
        if restoreSaved,
           let savedId = store.savedFeedClipId(for: MacLibraryStore.globalFeedKey),
           let idx = resolved.firstIndex(where: { $0.id == savedId }) {
            currentIdx = idx
        } else {
            currentIdx = 0
        }
    }
}

// MARK: - Native Training View (精听训练)

struct MacTrainingView: View {
    @EnvironmentObject var store: MacLibraryStore

    @State private var session: [TrainingItem] = []
    @State private var currentIdx: Int = 0
    @State private var hearts: Int = 3
    @State private var sessionXP: Int = 0
    @State private var correctCount: Int = 0
    @State private var answered: Bool = false
    @State private var isCorrect: Bool = false
    @State private var selectedOption: String? = nil
    @State private var options: [String] = []
    @State private var clozeTargetWord: String = ""
    @State private var clozePrompt: String = ""
    @State private var orderBank: [String] = []
    @State private var orderChosen: [String] = []
    @State private var useContextClip: Bool = false
    @State private var slowMode: Bool = false
    @State private var listenCount: Int = 0
    @State private var showUnlockedSub: Bool = false
    @State private var finished: Bool = false

    @State private var clipPlayer = AVPlayer()
    @State private var playerInstanceId = UUID()
    @State private var timeObserver: Any? = nil
    @State private var activeClipEnd: Double = 0
    @State private var filterPoolId: String? = nil

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 24) {
                HStack(alignment: .firstTextBaseline) {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("精听训练")
                            .font(.system(size: 30, weight: .regular, design: .serif))
                            .foregroundStyle(MacTheme.textPrimary)
                        Text("跨全片库盲听 5 题关卡 · 连续 \(store.state.trainingStats.streak) 天 · \(store.state.trainingStats.xp) XP")
                            .font(.system(size: 13))
                            .foregroundStyle(MacTheme.textSecondary)
                    }
                    Spacer()
                }

                // Optional per-show filter (defaults to All Shows)
                if store.pools.count > 1 {
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 8) {
                            filterChip(title: "全部剧集", poolId: nil)
                            ForEach(store.pools) { p in
                                filterChip(title: p.titleZh, poolId: p.id)
                            }
                        }
                    }
                }

                if finished {
                    summaryCard
                } else if session.indices.contains(currentIdx) {
                    questionCard(item: session[currentIdx])
                } else {
                    VStack(spacing: 16) {
                        Image(systemName: "waveform")
                            .font(.system(size: 36, weight: .light))
                            .foregroundStyle(MacTheme.textSecondary)
                        Text(filterPoolId == nil ? "从全部片库生成 5 道真实语境听力题" : "从《\(store.poolTitle(for: filterPoolId!))》生成 5 道听力题")
                            .font(.system(size: 15, weight: .medium))
                            .foregroundStyle(MacTheme.textPrimary)
                        Button {
                            startSession()
                        } label: {
                            Text("开始本轮训练")
                                .font(.system(size: 13.5, weight: .semibold))
                                .padding(.horizontal, 22)
                                .padding(.vertical, 9)
                                .background(MacTheme.primary, in: Capsule())
                                .foregroundStyle(MacTheme.primaryInk)
                        }
                        .buttonStyle(.plain)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(52)
                    .background(MacTheme.card, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).stroke(MacTheme.border, lineWidth: 0.8))
                }
            }
            .padding(32)
            .frame(maxWidth: 820)
            .frame(maxWidth: .infinity)
        }
        .background(MacTheme.canvas)
        .onDisappear { stopPlayer() }
        .onReceive(NotificationCenter.default.publisher(for: .macStopNativePlayers)) { note in
            if let senderId = note.object as? UUID, senderId == playerInstanceId { return }
            stopPlayer()
        }
    }

    private func questionCard(item: TrainingItem) -> some View {
        let isNative = store.isNativePlayable(for: item.episode)
        let aspect = min(max(store.aspectRatio(for: item.episode), 1.33), 2.45)

        return VStack(alignment: .leading, spacing: 18) {
            HStack {
                Text("第 \(currentIdx + 1) / \(session.count) 题 · \(item.questionType.rawValue)")
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(MacTheme.textSecondary)
                Spacer()
                HStack(spacing: 4) {
                    ForEach(0..<3, id: \.self) { i in
                        Circle()
                            .fill(i < hearts ? MacTheme.primary : Color.black.opacity(0.12))
                            .frame(width: 7, height: 7)
                    }
                }
            }

            if isNative {
                MacAVPlayerSurfaceView(player: clipPlayer)
                    .aspectRatio(aspect, contentMode: .fit)
                    .frame(maxHeight: 340)
                    .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                    .onTapGesture { playClip(item: item) }
            }

            HStack(spacing: 8) {
                Button {
                    if isNative { playClip(item: item) }
                    else { _ = store.launchInMPV(poolId: item.poolId, episode: item.episode, startAt: item.sentence.start) }
                } label: {
                    Label("重听原声", systemImage: "arrow.counterclockwise")
                        .font(.system(size: 12.5, weight: .semibold))
                        .padding(.horizontal, 14)
                        .padding(.vertical, 7)
                        .background(MacTheme.primary, in: Capsule())
                        .foregroundStyle(MacTheme.primaryInk)
                }
                .buttonStyle(.plain)

                if isNative {
                    Button {
                        slowMode.toggle()
                        playClip(item: item)
                    } label: {
                        Text(slowMode ? "0.75x 慢速中" : "0.75x 慢速")
                            .font(.system(size: 12.5, weight: .medium))
                            .padding(.horizontal, 12)
                            .padding(.vertical, 7)
                            .background(slowMode ? MacTheme.gold.opacity(0.18) : Color.black.opacity(0.05), in: Capsule())
                            .foregroundStyle(slowMode ? MacTheme.gold : MacTheme.textSecondary)
                    }
                    .buttonStyle(.plain)

                    Button {
                        useContextClip.toggle()
                        playClip(item: item)
                    } label: {
                        Text(useContextClip ? "含上下文" : "仅本句")
                            .font(.system(size: 12.5, weight: .medium))
                            .padding(.horizontal, 12)
                            .padding(.vertical, 7)
                            .background(Color.black.opacity(useContextClip ? 0.10 : 0.05), in: Capsule())
                            .foregroundStyle(useContextClip ? MacTheme.textPrimary : MacTheme.textSecondary)
                    }
                    .buttonStyle(.plain)

                    if listenCount >= 3 {
                        Button {
                            showUnlockedSub.toggle()
                        } label: {
                            Text(showUnlockedSub ? "隐藏提示" : "查看提示")
                                .font(.system(size: 12.5, weight: .medium))
                                .padding(.horizontal, 12)
                                .padding(.vertical, 7)
                                .background(MacTheme.accent.opacity(0.14), in: Capsule())
                                .foregroundStyle(MacTheme.accent)
                        }
                        .buttonStyle(.plain)
                    }
                }
            }

            if showUnlockedSub && !answered {
                Text(item.sentence.textZh.isEmpty ? item.sentence.textEn : item.sentence.textZh)
                    .font(.subheadline)
                    .foregroundStyle(MacTheme.accent)
                    .padding(12)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(MacTheme.cardElevated, in: RoundedRectangle(cornerRadius: 8))
            }

            if item.questionType == .cloze {
                Text(clozePrompt)
                    .font(.system(size: 18, weight: .medium))
                    .foregroundStyle(MacTheme.textPrimary)
                    .padding(14)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(MacTheme.cardElevated, in: RoundedRectangle(cornerRadius: 10))
            }

            if item.questionType == .order {
                VStack(alignment: .leading, spacing: 12) {
                    HStack {
                        Text(orderChosen.isEmpty ? "按顺序点击下方词块拼句…" : orderChosen.joined(separator: " "))
                            .font(.body.weight(.medium))
                            .foregroundStyle(orderChosen.isEmpty ? MacTheme.textTertiary : MacTheme.textPrimary)
                        Spacer()
                        if !orderChosen.isEmpty && !answered {
                            Button("清空") {
                                orderBank.append(contentsOf: orderChosen)
                                orderChosen.removeAll()
                            }
                            .buttonStyle(.bordered)
                        }
                    }
                    .padding(14)
                    .background(MacTheme.cardElevated, in: RoundedRectangle(cornerRadius: 10))

                    LazyVGrid(columns: [GridItem(.adaptive(minimum: 84), spacing: 8)], spacing: 8) {
                        ForEach(Array(orderBank.enumerated()), id: \.offset) { idx, chip in
                            Button {
                                guard !answered else { return }
                                orderChosen.append(chip)
                                orderBank.remove(at: idx)
                            } label: {
                                Text(chip)
                                    .font(.subheadline.weight(.medium))
                                    .padding(.horizontal, 12)
                                    .padding(.vertical, 8)
                                    .frame(maxWidth: .infinity)
                                    .background(Color.black.opacity(0.06), in: RoundedRectangle(cornerRadius: 8))
                                    .foregroundStyle(MacTheme.textPrimary)
                            }
                            .buttonStyle(.plain)
                        }
                    }

                    if !answered && !orderChosen.isEmpty {
                        Button {
                            let assembled = orderChosen.joined(separator: " ")
                            submit(choice: assembled, target: item.sentence.textEn, item: item)
                        } label: {
                            Text("提交")
                                .font(.subheadline.weight(.semibold))
                                .padding(.horizontal, 20)
                                .padding(.vertical, 8)
                                .background(MacTheme.primary, in: Capsule())
                                .foregroundStyle(MacTheme.primaryInk)
                        }
                        .buttonStyle(.plain)
                    }
                }
            } else {
                VStack(spacing: 8) {
                    ForEach(options, id: \.self) { opt in
                        let isTarget = (opt == (item.questionType == .cloze ? clozeTargetWord : item.sentence.textEn))
                        let bg: Color = {
                            guard answered else { return MacTheme.cardElevated }
                            if isTarget { return MacTheme.green.opacity(0.22) }
                            if selectedOption == opt { return Color.red.opacity(0.22) }
                            return MacTheme.cardElevated
                        }()
                        Button {
                            guard !answered else { return }
                            submit(choice: opt, target: item.questionType == .cloze ? clozeTargetWord : item.sentence.textEn, item: item)
                        } label: {
                            HStack {
                                Text(opt)
                                    .font(.system(size: 14.5, weight: .regular))
                                    .foregroundStyle(MacTheme.textPrimary)
                                    .multilineTextAlignment(.leading)
                                Spacer()
                            }
                            .padding(13)
                            .background(bg, in: RoundedRectangle(cornerRadius: 10))
                            .overlay(RoundedRectangle(cornerRadius: 10).stroke(MacTheme.border, lineWidth: 0.8))
                        }
                        .buttonStyle(.plain)
                    }
                }
            }

            if answered {
                VStack(alignment: .leading, spacing: 6) {
                    Text(isCorrect ? "正确 · +15 XP" : "原句对照")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(isCorrect ? MacTheme.green : MacTheme.gold)
                    Text(item.sentence.textEn)
                        .font(.body.weight(.medium))
                        .foregroundStyle(MacTheme.textPrimary)
                    if !item.sentence.textZh.isEmpty {
                        Text(item.sentence.textZh)
                            .font(.subheadline)
                            .foregroundStyle(MacTheme.textSecondary)
                    }
                    Button {
                        advanceQuestion()
                    } label: {
                        Text(currentIdx + 1 < session.count ? "下一题" : "完成本轮")
                            .font(.system(size: 13, weight: .semibold))
                            .padding(.horizontal, 18)
                            .padding(.vertical, 8)
                            .background(MacTheme.primary, in: Capsule())
                            .foregroundStyle(MacTheme.primaryInk)
                    }
                    .buttonStyle(.plain)
                    .padding(.top, 6)
                }
                .padding(14)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(MacTheme.cardElevated, in: RoundedRectangle(cornerRadius: 10))
            }
        }
        .padding(22)
        .background(MacTheme.card, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).stroke(MacTheme.border, lineWidth: 0.8))
    }

    private var summaryCard: some View {
        VStack(spacing: 16) {
            Text("本轮完成")
                .font(.title2.weight(.semibold))
                .foregroundStyle(MacTheme.textPrimary)
            Text("答对 \(correctCount) / \(session.count) 题 · +\(sessionXP) XP")
                .font(.subheadline)
                .foregroundStyle(MacTheme.textSecondary)
            Button {
                startSession()
            } label: {
                Text("再来一轮")
                    .font(.system(size: 13.5, weight: .semibold))
                    .padding(.horizontal, 22)
                    .padding(.vertical, 9)
                    .background(MacTheme.primary, in: Capsule())
                    .foregroundStyle(MacTheme.primaryInk)
            }
            .buttonStyle(.plain)
        }
        .frame(maxWidth: .infinity)
        .padding(48)
        .background(MacTheme.card, in: RoundedRectangle(cornerRadius: 14))
        .overlay(RoundedRectangle(cornerRadius: 14).stroke(MacTheme.border, lineWidth: 0.8))
    }

    private func filterChip(title: String, poolId: String?) -> some View {
        let selected = (filterPoolId == poolId)
        return Button {
            filterPoolId = poolId
            if !session.isEmpty { startSession() }
        } label: {
            Text(title)
                .font(.system(size: 12, weight: selected ? .semibold : .medium))
                .padding(.horizontal, 12)
                .padding(.vertical, 5.5)
                .background(selected ? MacTheme.primary : MacTheme.card, in: Capsule())
                .overlay(Capsule().stroke(selected ? Color.clear : MacTheme.border, lineWidth: 0.8))
                .foregroundStyle(selected ? MacTheme.primaryInk : MacTheme.textSecondary)
        }
        .buttonStyle(.plain)
    }

    private func startSession() {
        guard !store.pools.isEmpty else { return }
        session = RecommenderEngine.buildGlobalTrainingSession(
            pools: store.pools,
            state: store.state,
            filterPoolId: filterPoolId,
            count: 5
        )
        currentIdx = 0
        hearts = 3
        sessionXP = 0
        correctCount = 0
        finished = false
        if session.indices.contains(0) { prepareQuestion(session[0]) }
    }

    private func prepareQuestion(_ item: TrainingItem) {
        answered = false
        isCorrect = false
        selectedOption = nil
        listenCount = 0
        showUnlockedSub = false
        orderChosen = []
        orderBank = []

        let words = item.sentence.textEn.split(separator: " ").map(String.init)
        let itemPool = store.pools.first(where: { $0.id == item.poolId })
        let poolSentences = (itemPool?.episodes ?? store.pools.flatMap(\.episodes))
            .flatMap(\.sentences)
            .filter { !$0.autoShow && $0.textEn != item.sentence.textEn && $0.textEn.count >= 8 }
            .map(\.textEn)

        if item.questionType == .order {
            if words.count <= 6 {
                orderBank = words.shuffled()
            } else {
                var chunks: [String] = []
                var i = 0
                while i < words.count {
                    let end = min(words.count, i + 2)
                    chunks.append(words[i..<end].joined(separator: " "))
                    i = end
                }
                orderBank = chunks.shuffled()
            }
        } else if item.questionType == .cloze, let best = words.filter({ $0.count >= 4 }).max(by: { $0.count < $1.count }) {
            let clean = best.trimmingCharacters(in: .punctuationCharacters)
            clozeTargetWord = clean
            clozePrompt = item.sentence.textEn.replacingOccurrences(of: clean, with: "______")
            let distractors = ["actually", "believe", "someone", "problem", "thought", "waiting", "nothing", "tonight"]
                .filter { $0.lowercased() != clean.lowercased() }
                .shuffled()
                .prefix(3)
            options = ([clean] + distractors).shuffled()
        } else {
            let distractors = Array(poolSentences.shuffled().prefix(3))
            options = ([item.sentence.textEn] + distractors).shuffled()
        }

        if store.isNativePlayable(for: item.episode) {
            playClip(item: item)
        }
    }

    private func submit(choice: String, target: String, item: TrainingItem) {
        selectedOption = choice
        answered = true
        let normA = choice.lowercased().trimmingCharacters(in: .whitespacesAndNewlines)
        let normB = target.lowercased().trimmingCharacters(in: .whitespacesAndNewlines)
        isCorrect = (normA == normB)
        if isCorrect {
            correctCount += 1
            sessionXP += 15
        } else {
            hearts = max(0, hearts - 1)
        }
        store.recordTrainingResult(item: item, correct: isCorrect)
    }

    private func advanceQuestion() {
        if currentIdx + 1 < session.count {
            currentIdx += 1
            prepareQuestion(session[currentIdx])
        } else {
            stopPlayer()
            finished = true
            store.finishTrainingSession(earnedXP: 20)
        }
    }

    private func playClip(item: TrainingItem) {
        guard let url = store.videoURL(for: item.episode) else { return }
        store.stopActiveMPV()
        NotificationCenter.default.post(name: .macStopNativePlayers, object: playerInstanceId)
        stopPlayer()
        listenCount += 1
        clipPlayer.automaticallyWaitsToMinimizeStalling = false
        let avItem = AVPlayerItem(url: url)
        clipPlayer.replaceCurrentItem(with: avItem)
        let start = useContextClip ? max(0, item.contextStartSec) : max(0, item.sentence.start - 0.1)
        activeClipEnd = useContextClip ? item.contextEndSec : (item.sentence.end + 0.25)
        let rate: Float = slowMode ? 0.75 : 1.0
        let interval = CMTime(seconds: 0.05, preferredTimescale: 600)
        timeObserver = clipPlayer.addPeriodicTimeObserver(forInterval: interval, queue: .main) { time in
            if time.seconds >= activeClipEnd {
                clipPlayer.pause()
            }
        }
        clipPlayer.seek(to: CMTime(seconds: start, preferredTimescale: 600), toleranceBefore: .zero, toleranceAfter: .zero) { finished in
            guard finished else { return }
            clipPlayer.playImmediately(atRate: rate)
        }
    }

    private func stopPlayer() {
        if let obs = timeObserver {
            clipPlayer.removeTimeObserver(obs)
            timeObserver = nil
        }
        clipPlayer.pause()
    }
}

// MARK: - Vault & Stats View (标记与数据)

struct MacVaultStatsView: View {
    @EnvironmentObject var store: MacLibraryStore
    let onLaunch: (PlayerLaunchMode) -> Void
    @State private var showStats: Bool = false
    @State private var filterPoolId: String? = nil

    private var allMarkedRecords: [SentenceMemoryRecord] {
        store.state.sentenceMemory.values
            .filter { $0.isMarked }
            .sorted { $0.lastReviewedAt > $1.lastReviewedAt }
    }

    private var markedRecords: [SentenceMemoryRecord] {
        guard let filterPoolId else { return allMarkedRecords }
        return allMarkedRecords.filter { $0.poolId == filterPoolId }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 24) {
                HStack {
                    Text("标记与数据")
                        .font(.system(size: 30, weight: .regular, design: .serif))
                        .foregroundStyle(MacTheme.textPrimary)
                    Spacer()
                    Picker("", selection: $showStats) {
                        Text("重要标记 (\(allMarkedRecords.count))").tag(false)
                        Text("学习数据").tag(true)
                    }
                    .pickerStyle(.segmented)
                    .frame(width: 240)
                }

                if !showStats {
                    let poolsWithMarks = store.pools.filter { p in allMarkedRecords.contains(where: { $0.poolId == p.id }) }
                    if poolsWithMarks.count > 1 {
                        ScrollView(.horizontal, showsIndicators: false) {
                            HStack(spacing: 8) {
                                vaultFilterChip(title: "全部 (\(allMarkedRecords.count))", poolId: nil)
                                ForEach(poolsWithMarks) { p in
                                    let cnt = allMarkedRecords.filter { $0.poolId == p.id }.count
                                    vaultFilterChip(title: "\(p.titleZh) (\(cnt))", poolId: p.id)
                                }
                            }
                        }
                    }

                    if markedRecords.isEmpty {
                        VStack(spacing: 10) {
                            Image(systemName: "bookmark")
                                .font(.system(size: 32, weight: .light))
                                .foregroundStyle(MacTheme.textTertiary)
                            Text("还没有标记重要句")
                                .font(.subheadline.weight(.medium))
                                .foregroundStyle(MacTheme.textPrimary)
                            Text("精听时按 ↓ 键，没听懂的句子会自动汇总到这里。")
                                .font(.caption)
                                .foregroundStyle(MacTheme.textSecondary)
                        }
                        .frame(maxWidth: .infinity)
                        .padding(52)
                        .background(MacTheme.card, in: RoundedRectangle(cornerRadius: 14))
                        .overlay(RoundedRectangle(cornerRadius: 14).stroke(MacTheme.border, lineWidth: 0.8))
                    } else {
                        LazyVStack(spacing: 10) {
                            ForEach(markedRecords) { rec in
                                Button {
                                    if let ep = store.findEpisode(poolId: rec.poolId, episodeId: rec.episodeId) {
                                        onLaunch(.episode(poolId: rec.poolId, episode: ep, startAt: max(0, rec.startSec - 0.1)))
                                    }
                                } label: {
                                    VStack(alignment: .leading, spacing: 5) {
                                        HStack {
                                            Text(String(format: "%@ · E%02d · %@", store.poolTitle(for: rec.poolId), rec.episodeNum, MacTimeFmt.mmss(rec.startSec)))
                                                .font(.caption.weight(.medium).monospacedDigit())
                                                .foregroundStyle(MacTheme.accent)
                                            Spacer()
                                            Text("重听 \(rec.replayCount) 次")
                                                .font(.caption2)
                                                .foregroundStyle(MacTheme.textTertiary)
                                        }
                                        Text(rec.textEn)
                                            .font(.system(size: 14.5, weight: .medium))
                                            .foregroundStyle(MacTheme.textPrimary)
                                        if !rec.textZh.isEmpty {
                                            Text(rec.textZh)
                                                .font(.system(size: 13))
                                                .foregroundStyle(MacTheme.textSecondary)
                                        }
                                    }
                                    .padding(14)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                                    .background(MacTheme.card, in: RoundedRectangle(cornerRadius: 12))
                                    .overlay(RoundedRectangle(cornerRadius: 12).stroke(MacTheme.border, lineWidth: 0.8))
                                }
                                .buttonStyle(.plain)
                            }
                        }
                    }
                } else {
                    statsSection
                }
            }
            .padding(32)
        }
        .background(MacTheme.canvas)
    }

    private var statsSection: some View {
        let days = store.recent7DaysActivity()
        let maxVal = max(1, days.map(\.sentencesTouched).max() ?? 1)
        let totalReplays = store.state.episodeProgress.values.reduce(0) { $0 + $1.replayCount }
        let totalMarks = store.state.sentenceMemory.values.filter(\.isMarked).count
        let totalTouched = store.state.sentenceMemory.count

        return VStack(alignment: .leading, spacing: 20) {
            HStack(spacing: 28) {
                minimalStat("累计接触", "\(totalTouched) 句")
                minimalStat("累计重听", "\(totalReplays) 次")
                minimalStat("重点标记", "\(totalMarks) 句")
                minimalStat("连续训练", "\(store.state.trainingStats.streak) 天")
                Spacer()
            }
            .padding(20)
            .background(MacTheme.card, in: RoundedRectangle(cornerRadius: 14))
            .overlay(RoundedRectangle(cornerRadius: 14).stroke(MacTheme.border, lineWidth: 0.8))

            VStack(alignment: .leading, spacing: 14) {
                Text("近 7 日活跃")
                    .font(.subheadline.weight(.medium))
                    .foregroundStyle(MacTheme.textSecondary)

                HStack(alignment: .bottom, spacing: 16) {
                    ForEach(days, id: \.dayKey) { day in
                        let tot = day.totalUniqueSentences
                        let blind = day.blindSentencesCount
                        VStack(spacing: 6) {
                            Text("\(blind)/\(tot)")
                                .font(.caption2.monospacedDigit())
                                .foregroundStyle(MacTheme.textTertiary)
                            RoundedRectangle(cornerRadius: 5, style: .continuous)
                                .fill(tot > 0 ? MacTheme.primary : Color.black.opacity(0.07))
                                .frame(height: max(6, CGFloat(tot) / CGFloat(maxVal) * 140))
                            Text(String(day.dayKey.suffix(5)))
                                .font(.caption2.monospacedDigit())
                                .foregroundStyle(MacTheme.textTertiary)
                        }
                        .frame(maxWidth: .infinity)
                    }
                }
                .frame(height: 180, alignment: .bottom)
            }
            .padding(20)
            .background(MacTheme.card, in: RoundedRectangle(cornerRadius: 14))
            .overlay(RoundedRectangle(cornerRadius: 14).stroke(MacTheme.border, lineWidth: 0.8))
        }
    }

    private func vaultFilterChip(title: String, poolId: String?) -> some View {
        let selected = (filterPoolId == poolId)
        return Button {
            filterPoolId = poolId
        } label: {
            Text(title)
                .font(.system(size: 12, weight: selected ? .semibold : .medium))
                .padding(.horizontal, 12)
                .padding(.vertical, 5.5)
                .background(selected ? MacTheme.primary : MacTheme.card, in: Capsule())
                .overlay(Capsule().stroke(selected ? Color.clear : MacTheme.border, lineWidth: 0.8))
                .foregroundStyle(selected ? MacTheme.primaryInk : MacTheme.textSecondary)
        }
        .buttonStyle(.plain)
    }

    private func minimalStat(_ title: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title)
                .font(.caption)
                .foregroundStyle(MacTheme.textTertiary)
            Text(value)
                .font(.system(size: 20, weight: .semibold).monospacedDigit())
                .foregroundStyle(MacTheme.textPrimary)
        }
    }
}
