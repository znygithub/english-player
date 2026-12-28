import SwiftUI

struct VaultStatsView: View {
    @EnvironmentObject var store: LibraryStore
    let isTabActive: Bool
    @Binding var activeLaunch: PlayerLaunchMode?

    @State private var section: Section = .marks
    @State private var filterPoolId: String? = nil
    enum Section: String, CaseIterable {
        case marks = "重要标记"
        case stats = "学习数据"
    }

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
        NavigationStack {
            ScrollView {
                VStack(spacing: 16) {
                    Picker("视图", selection: $section) {
                        ForEach(Section.allCases, id: \.self) { sec in
                            Text(sec.rawValue).tag(sec)
                        }
                    }
                    .pickerStyle(.segmented)

                    if section == .marks {
                        marksContent
                    } else {
                        statsContent
                    }
                }
                .padding(.horizontal, 16)
                .padding(.top, 8)
                .padding(.bottom, 28)
            }
            .background(EPTheme.canvas.ignoresSafeArea())
            .navigationTitle("标记与数据")
            .navigationBarTitleDisplayMode(.large)
            .navigationDestination(item: $activeLaunch) { mode in
                PlayerView(
                    launchMode: mode,
                    isTabActive: isTabActive,
                    onClose: { activeLaunch = nil }
                )
                .environmentObject(store)
            }
        }
    }

    @ViewBuilder
    private var marksContent: some View {
        if markedRecords.isEmpty {
            VStack(spacing: 12) {
                Image(systemName: "bookmark")
                    .font(.system(size: 38))
                    .foregroundStyle(EPTheme.gold)
                Text("还没有标记重要句")
                    .font(.headline)
                    .foregroundStyle(EPTheme.textPrimary)
                Text("看剧精听时点击底部「标记重要句」，精彩表达和没听懂的句子会自动汇总到这里，并提高今日复习优先级。")
                    .font(.subheadline)
                    .foregroundStyle(EPTheme.textSecondary)
                    .multilineTextAlignment(.center)
            }
            .padding(28)
            .frame(maxWidth: .infinity)
            .background(EPTheme.card, in: RoundedRectangle(cornerRadius: 16))
        } else {
            let poolsWithMarks = store.pools.filter { p in allMarkedRecords.contains(where: { $0.poolId == p.id }) }
            if poolsWithMarks.count > 1 {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 8) {
                        Button {
                            filterPoolId = nil
                        } label: {
                            Text("全部 (\(allMarkedRecords.count))")
                                .font(.caption.weight(.semibold))
                                .padding(.horizontal, 12)
                                .padding(.vertical, 6)
                                .background(filterPoolId == nil ? EPTheme.primary : EPTheme.card, in: Capsule())
                                .foregroundStyle(filterPoolId == nil ? .white : EPTheme.textSecondary)
                        }
                        .buttonStyle(.plain)
                        ForEach(poolsWithMarks) { p in
                            let cnt = allMarkedRecords.filter { $0.poolId == p.id }.count
                            Button {
                                filterPoolId = p.id
                            } label: {
                                Text("\(p.titleZh) (\(cnt))")
                                    .font(.caption.weight(.semibold))
                                    .padding(.horizontal, 12)
                                    .padding(.vertical, 6)
                                    .background(filterPoolId == p.id ? EPTheme.primary : EPTheme.card, in: Capsule())
                                    .foregroundStyle(filterPoolId == p.id ? .white : EPTheme.textSecondary)
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
            }
            LazyVStack(spacing: 12) {
                ForEach(markedRecords) { rec in
                    Button {
                        if let ep = store.findEpisode(poolId: rec.poolId, episodeId: rec.episodeId) {
                            activeLaunch = .episode(poolId: rec.poolId, episode: ep, startAt: max(0, rec.startSec - 0.1))
                        }
                    } label: {
                        VStack(alignment: .leading, spacing: 6) {
                            HStack {
                                Text(String(format: "%@ · E%02d · %@", store.poolTitle(for: rec.poolId), rec.episodeNum, TimeFmt.mmss(rec.startSec)))
                                    .font(.caption.bold().monospacedDigit())
                                    .foregroundStyle(EPTheme.gold)
                                Spacer()
                                Label("重听 \(rec.replayCount)次", systemImage: "arrow.counterclockwise")
                                    .font(.caption2)
                                    .foregroundStyle(EPTheme.textSecondary)
                                Image(systemName: "play.circle.fill")
                                    .foregroundStyle(EPTheme.primary)
                            }
                            Text(rec.textEn)
                                .font(.subheadline.weight(.semibold))
                                .foregroundStyle(EPTheme.textPrimary)
                                .multilineTextAlignment(.leading)
                            Text(rec.textZh)
                                .font(.caption)
                                .foregroundStyle(EPTheme.subtitleZh.opacity(0.9))
                                .multilineTextAlignment(.leading)
                        }
                        .padding(14)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(EPTheme.card, in: RoundedRectangle(cornerRadius: 14))
                        .overlay(RoundedRectangle(cornerRadius: 14).stroke(EPTheme.gold.opacity(0.25), lineWidth: 1))
                    }
                    .buttonStyle(.plain)
                }
            }
        }
    }

    private var statsContent: some View {
        let days = store.recent7DaysActivity()
        let maxVal = max(1, days.map(\.totalUniqueSentences).max() ?? 1)
        let todayMins = max(0, Int((store.todayListeningSeconds() / 60.0).rounded(.down)))
        let todayBlind = store.todayBlindSentencesCount()
        let todayTotal = store.todaySentencesCount()
        let todayBlindPct = todayTotal > 0 ? Int((Double(todayBlind) / Double(todayTotal) * 100.0).rounded()) : 0
        let totalMarks = store.state.sentenceMemory.values.filter(\.isMarked).count

        return VStack(spacing: 16) {
            LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 10) {
                statCard("今日精听时长", "\(todayMins) min", EPTheme.primary)
                statCard("今日纯盲听", "\(todayBlind) 句 · \(todayBlindPct)%", EPTheme.green)
                statCard("重点标记句", "\(totalMarks)", EPTheme.gold)
                statCard("训练连续天数", "\(store.state.trainingStats.streak) 天", EPTheme.textPrimary)
            }

            VStack(alignment: .leading, spacing: 14) {
                Text("近 7 天精听（未看字幕 / 总听句数）")
                    .font(.headline)
                    .foregroundStyle(EPTheme.textPrimary)

                HStack(alignment: .bottom, spacing: 10) {
                    ForEach(days, id: \.dayKey) { day in
                        let tot = day.totalUniqueSentences
                        let blind = day.blindSentencesCount
                        VStack(spacing: 6) {
                            Text("\(blind)/\(tot)")
                                .font(.system(size: 10).monospacedDigit())
                                .foregroundStyle(tot > 0 ? EPTheme.textPrimary : EPTheme.textSecondary.opacity(0.5))
                                .lineLimit(1)
                                .minimumScaleFactor(0.75)
                            RoundedRectangle(cornerRadius: 6, style: .continuous)
                                .fill(tot > 0 ? EPTheme.primary : EPTheme.cardElevated)
                                .frame(height: max(8, CGFloat(tot) / CGFloat(maxVal) * 110))
                            Text(String(day.dayKey.suffix(5)))
                                .font(.caption2.monospacedDigit())
                                .foregroundStyle(EPTheme.textSecondary)
                        }
                        .frame(maxWidth: .infinity)
                    }
                }
                .frame(height: 150, alignment: .bottom)
            }
            .padding(16)
            .background(EPTheme.card, in: RoundedRectangle(cornerRadius: 16))
            .overlay(RoundedRectangle(cornerRadius: 16).stroke(EPTheme.border, lineWidth: 1))
        }
    }

    private func statCard(_ title: String, _ value: String, _ accent: Color) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title)
                .font(.caption)
                .foregroundStyle(EPTheme.textSecondary)
            Text(value)
                .font(.title2.bold().monospacedDigit())
                .foregroundStyle(accent)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(14)
        .background(EPTheme.card, in: RoundedRectangle(cornerRadius: 14))
        .overlay(RoundedRectangle(cornerRadius: 14).stroke(EPTheme.border, lineWidth: 1))
    }
}
