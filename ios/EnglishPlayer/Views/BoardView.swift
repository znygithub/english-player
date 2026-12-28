import SwiftUI

struct BoardView: View {
    @EnvironmentObject var store: LibraryStore
    let isTabActive: Bool
    @Binding var activeLaunch: PlayerLaunchMode?
    @State private var activePrep: PrepGuideRequest? = nil

    private var pool: PoolManifest? { store.currentPool }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 16) {
                    if let pool {
                        HStack {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(pool.titleZh)
                                    .font(.subheadline.weight(.semibold))
                                    .foregroundStyle(EPTheme.textPrimary)
                                Text(pool.title)
                                    .font(.caption)
                                    .foregroundStyle(EPTheme.textSecondary)
                            }
                            Spacer()
                            if store.pools.count > 1 {
                                Menu {
                                    ForEach(store.pools) { p in
                                        Button(p.titleZh) { store.selectPool(p.id) }
                                    }
                                } label: {
                                    Label("切换", systemImage: "chevron.up.chevron.down")
                                        .font(.caption.weight(.semibold))
                                        .padding(.horizontal, 10)
                                        .padding(.vertical, 6)
                                        .background(EPTheme.cardElevated, in: Capsule())
                                        .foregroundStyle(EPTheme.textPrimary)
                                }
                            }
                        }
                        .padding(.horizontal, 14)
                        .padding(.vertical, 11)
                        .background(EPTheme.card, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                        .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).stroke(EPTheme.border, lineWidth: 1))

                        if let resume = store.lastPlayedEpisode(in: pool) {
                            resumeBanner(pool: pool, episode: resume.episode, progress: resume.progress, hasHistory: resume.hasHistory)
                        }

                        summaryGrid(for: pool)
                        LazyVStack(spacing: 14) {
                            ForEach(pool.episodes) { ep in
                                episodeCard(pool: pool, episode: ep)
                            }
                        }
                    } else {
                        Text("暂无可播放剧集，请前往「连接电脑」同步。")
                            .foregroundStyle(EPTheme.textSecondary)
                            .padding(.top, 60)
                    }
                }
                .padding(.horizontal, 16)
                .padding(.top, 8)
                .padding(.bottom, 28)
            }
            .background(EPTheme.canvas.ignoresSafeArea())
            .navigationTitle("播放看板")
            .navigationBarTitleDisplayMode(.large)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        store.scanLocalLibrary()
                    } label: {
                        Image(systemName: "arrow.clockwise")
                            .foregroundStyle(EPTheme.textPrimary)
                    }
                }
            }
            .sheet(item: $activePrep) { req in
                PrepGuideSheetView(request: req) {
                    activeLaunch = .episode(poolId: req.poolId, episode: req.episode, startAt: nil)
                }
            }
            .navigationDestination(item: $activeLaunch) { mode in
                PlayerView(
                    launchMode: mode,
                    isTabActive: isTabActive,
                    onClose: { activeLaunch = nil }
                )
                .environmentObject(store)
            }
            .onAppear {
                let args = ProcessInfo.processInfo.arguments
                if let idx = args.firstIndex(of: "--open-prep"),
                   idx + 1 < args.count,
                   let epNum = Int(args[idx + 1]),
                   let pool = store.currentPool,
                   let ep = pool.episodes.first(where: { $0.num == epNum }),
                   let url = store.prepGuideURL(for: ep, in: pool.id) {
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) {
                        activePrep = PrepGuideRequest(poolId: pool.id, episode: ep, fileURL: url)
                    }
                }
            }
        }
    }

    private func resumeBanner(pool: PoolManifest, episode: EpisodeManifest, progress: EpisodeProgress, hasHistory: Bool) -> some View {
        Button {
            activeLaunch = .episode(poolId: pool.id, episode: episode, startAt: nil)
        } label: {
            HStack(spacing: 12) {
                ZStack {
                    if let thumb = store.thumbnails[episode.id] {
                        Image(uiImage: thumb)
                            .resizable()
                            .aspectRatio(contentMode: .fill)
                    } else {
                        Color(red: 0.08, green: 0.11, blue: 0.17)
                    }
                    Color.black.opacity(0.28)
                    Image(systemName: "play.fill")
                        .font(.system(size: 16, weight: .bold))
                        .foregroundStyle(.white)
                        .padding(8)
                        .background(EPTheme.primary.opacity(0.92), in: Circle())
                }
                .frame(width: 92, height: 54)
                .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))

                VStack(alignment: .leading, spacing: 4) {
                    HStack(spacing: 6) {
                        Text(hasHistory ? "继续上次播放" : "开始精听")
                            .font(.caption.bold())
                            .foregroundStyle(Color(red: 0.576, green: 0.773, blue: 0.992))
                        Text(episode.code)
                            .font(.caption2.bold().monospacedDigit())
                            .padding(.horizontal, 6)
                            .padding(.vertical, 2)
                            .background(EPTheme.primary.opacity(0.24), in: Capsule())
                            .foregroundStyle(.white.opacity(0.92))
                    }

                    Text(episode.title)
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(EPTheme.textPrimary)
                        .lineLimit(1)

                    HStack(spacing: 8) {
                        GeometryReader { geo in
                            ZStack(alignment: .leading) {
                                Capsule().fill(Color.white.opacity(0.10))
                                Capsule()
                                    .fill(progress.status == .completed ? EPTheme.green : EPTheme.primary)
                                    .frame(width: max(0, geo.size.width * progress.progressRatio))
                            }
                        }
                        .frame(height: 4)

                        let subPct = progress.subtitleViewedPercent(for: episode)
                        Text("\(progress.lastPositionSec > 1 ? TimeFmt.mmss(progress.lastPositionSec) : "00:00") / \(TimeFmt.mmss(episode.durationSec)) · 看字幕 \(subPct)%")
                            .font(.system(size: 11).monospacedDigit())
                            .foregroundStyle(EPTheme.textSecondary)
                            .fixedSize()
                    }
                }

                Image(systemName: "chevron.right")
                    .font(.caption.bold())
                    .foregroundStyle(EPTheme.textSecondary)
            }
            .padding(12)
            .background(
                LinearGradient(
                    colors: [
                        EPTheme.primary.opacity(0.18),
                        EPTheme.card
                    ],
                    startPoint: .leading,
                    endPoint: .trailing
                ),
                in: RoundedRectangle(cornerRadius: 16, style: .continuous)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 16, style: .continuous)
                    .stroke(EPTheme.primary.opacity(0.48), lineWidth: 1.2)
            )
        }
        .buttonStyle(.plain)
    }

    private func summaryGrid(for pool: PoolManifest) -> some View {
        let progresses = pool.episodes.map { store.progress(for: $0, poolId: pool.id) }
        let startedCount = progresses.filter { $0.status != .unwatched }.count
        let totalReplays = progresses.reduce(0) { $0 + $1.replayCount }
        let totalSentences = pool.episodes.reduce(0) { $0 + $1.sentenceCount }

        return LazyVGrid(columns: [GridItem(.flexible(), spacing: 10), GridItem(.flexible(), spacing: 10)], spacing: 10) {
            metricTile(title: "总集数", value: "\(pool.episodes.count) 集", accent: EPTheme.textPrimary)
            metricTile(title: "已开看", value: "\(startedCount) 集", accent: EPTheme.primary)
            metricTile(title: "累计重听", value: "\(totalReplays) 次", accent: EPTheme.green)
            metricTile(title: "纯英句数", value: "\(totalSentences) 句", accent: EPTheme.gold)
        }
    }

    private func metricTile(title: String, value: String, accent: Color) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title)
                .font(.caption)
                .foregroundStyle(EPTheme.textSecondary)
            Text(value)
                .font(.title3.bold().monospacedDigit())
                .foregroundStyle(accent)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(13)
        .background(EPTheme.card, in: RoundedRectangle(cornerRadius: 13, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 13, style: .continuous).stroke(EPTheme.border, lineWidth: 1))
    }

    private func episodeCard(pool: PoolManifest, episode: EpisodeManifest) -> some View {
        let prog = store.progress(for: episode, poolId: pool.id)
        let hasFile = store.hasLocalVideo(for: episode, in: pool.id)
        let borderColor: Color = {
            switch prog.status {
            case .completed: return EPTheme.green.opacity(0.55)
            case .inProgress: return EPTheme.primary.opacity(0.6)
            case .unwatched: return EPTheme.border
            }
        }()
        let badgeColor: Color = {
            switch prog.status {
            case .completed: return EPTheme.green
            case .inProgress: return EPTheme.primary
            case .unwatched: return EPTheme.textSecondary
            }
        }()

        return VStack(alignment: .leading, spacing: 12) {
            // Top cinema thumbnail + overlay status (adapts cleanly to 16:9 TV shows and 2.39:1 movies)
            let cardAspect = min(max(store.aspectRatio(for: episode), 16.0 / 9.0), 2.42)
            ZStack(alignment: .bottomLeading) {
                if let thumb = store.thumbnails[episode.id] {
                    Image(uiImage: thumb)
                        .resizable()
                        .aspectRatio(cardAspect, contentMode: .fill)
                } else {
                    Rectangle()
                        .fill(EPTheme.cardElevated)
                        .aspectRatio(cardAspect, contentMode: .fit)
                        .overlay {
                            Image(systemName: hasFile ? "film" : "icloud.and.arrow.down")
                                .font(.title2)
                                .foregroundStyle(EPTheme.textSecondary)
                        }
                }

                LinearGradient(
                    colors: [.clear, .black.opacity(0.75)],
                    startPoint: .center,
                    endPoint: .bottom
                )

                HStack {
                    Text(episode.code)
                        .font(.caption.bold().monospacedDigit())
                        .padding(.horizontal, 8)
                        .padding(.vertical, 3)
                        .background(.black.opacity(0.65), in: Capsule())
                        .foregroundStyle(.white)

                    Spacer()

                    Text(prog.status.rawValue)
                        .font(.caption2.bold())
                        .padding(.horizontal, 8)
                        .padding(.vertical, 3)
                        .background(badgeColor.opacity(0.22), in: Capsule())
                        .foregroundStyle(badgeColor)
                }
                .padding(10)
            }
            .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))

            VStack(alignment: .leading, spacing: 6) {
                Text(episode.title)
                    .font(.headline)
                    .foregroundStyle(EPTheme.textPrimary)

                // Progress bar
                GeometryReader { geo in
                    ZStack(alignment: .leading) {
                        Capsule().fill(Color.white.opacity(0.08))
                        Capsule()
                            .fill(prog.status == .completed ? EPTheme.green : EPTheme.primary)
                            .frame(width: max(0, geo.size.width * prog.progressRatio))
                    }
                }
                .frame(height: 5)

                HStack(spacing: 12) {
                    Text("\(Int((prog.progressRatio * 100).rounded()))%")
                        .font(.caption.bold().monospacedDigit())
                        .foregroundStyle(EPTheme.textPrimary)
                    Text("上次 \(prog.lastPositionSec > 1 ? TimeFmt.mmss(prog.lastPositionSec) : "--:--") / \(TimeFmt.mmss(episode.durationSec))")
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(EPTheme.textSecondary)
                    Spacer()
                    Text("\(episode.sentenceCount) 句")
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(EPTheme.textSecondary)
                }

                let subPct = prog.subtitleViewedPercent(for: episode)
                HStack(spacing: 14) {
                    Label("看字幕 \(subPct)%", systemImage: "captions.bubble")
                        .foregroundStyle(subPct > 0 ? EPTheme.primary : EPTheme.textSecondary)
                    Label("\(prog.replayCount) 重听", systemImage: "arrow.counterclockwise")
                    Label("\(prog.markCount) 标记", systemImage: "bookmark")
                    Spacer()
                    if !hasFile {
                        Text("未下载")
                            .foregroundStyle(EPTheme.gold)
                    }
                }
                .font(.caption2.monospacedDigit())
                .foregroundStyle(EPTheme.textSecondary)
            }

            HStack(spacing: 10) {
                if let prepURL = store.prepGuideURL(for: episode, in: pool.id) {
                    Button {
                        activePrep = PrepGuideRequest(poolId: pool.id, episode: episode, fileURL: prepURL)
                    } label: {
                        HStack(spacing: 5) {
                            Image(systemName: "book.pages")
                            Text("听前预习")
                                .font(.subheadline.weight(.semibold))
                        }
                        .padding(.horizontal, 14)
                        .padding(.vertical, 11)
                        .background(EPTheme.primary.opacity(0.16), in: RoundedRectangle(cornerRadius: 11, style: .continuous))
                        .overlay(
                            RoundedRectangle(cornerRadius: 11, style: .continuous)
                                .stroke(EPTheme.primary.opacity(0.4), lineWidth: 1)
                        )
                        .foregroundStyle(Color(red: 0.576, green: 0.773, blue: 0.992))
                    }
                    .buttonStyle(.plain)
                }

                Button {
                    activeLaunch = .episode(poolId: pool.id, episode: episode, startAt: nil)
                } label: {
                    HStack(spacing: 6) {
                        Image(systemName: "play.fill")
                        Text(prog.status == .inProgress ? "继续精听" : "播放本集")
                            .font(.subheadline.weight(.semibold))
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 11)
                    .background(hasFile ? EPTheme.primary : EPTheme.cardElevated, in: RoundedRectangle(cornerRadius: 11, style: .continuous))
                    .foregroundStyle(hasFile ? .white : EPTheme.textSecondary)
                }
                .buttonStyle(.plain)
                .disabled(!hasFile)
            }
        }
        .padding(14)
        .background(EPTheme.card, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).stroke(borderColor, lineWidth: 1.2))
    }
}
