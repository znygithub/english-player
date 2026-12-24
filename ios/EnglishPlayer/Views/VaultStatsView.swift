import SwiftUI

struct VaultStatsView: View {
    @EnvironmentObject var store: LibraryStore
    let isTabActive: Bool
    @Binding var activeLaunch: PlayerLaunchMode?

    @State private var section: Section = .marks
    enum Section: String, CaseIterable {
        case marks = "重要标记"
        case stats = "学习数据"
    }

    private var pool: PoolManifest? { store.currentPool }

    private var markedRecords: [SentenceMemoryRecord] {
        guard let pool else { return [] }
        return store.state.sentenceMemory.values
            .filter { $0.poolId == pool.id && $0.isMarked }
            .sorted { $0.lastReviewedAt > $1.lastReviewedAt }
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
                PlayerView(launchMode: mode, isTabActive: isTabActive)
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
            LazyVStack(spacing: 12) {
                ForEach(markedRecords) { rec in
                    Button {
                        if let pool, let ep = pool.episodes.first(where: { $0.id == rec.episodeId }) {
                            activeLaunch = .episode(poolId: pool.id, episode: ep, startAt: max(0, rec.startSec - 0.1))
                        }
                    } label: {
                        VStack(alignment: .leading, spacing: 6) {
                            HStack {
                                Text(String(format: "E%02d · %@", rec.episodeNum, TimeFmt.mmss(rec.startSec)))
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
        let maxVal = max(1, days.map(\.sentencesTouched).max() ?? 1)
        let totalReplays = store.state.episodeProgress.values.reduce(0) { $0 + $1.replayCount }
        let totalMarks = store.state.sentenceMemory.values.filter(\.isMarked).count
        let totalTouched = store.state.sentenceMemory.count

        return VStack(spacing: 16) {
            LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 10) {
                statCard("累计接触句数", "\(totalTouched)", EPTheme.primary)
                statCard("累计重听次数", "\(totalReplays)", EPTheme.green)
                statCard("重点标记句", "\(totalMarks)", EPTheme.gold)
                statCard("训练连续天数", "\(store.state.trainingStats.streak) 天", EPTheme.textPrimary)
            }

            VStack(alignment: .leading, spacing: 14) {
                Text("近 7 天精听句数")
                    .font(.headline)
                    .foregroundStyle(EPTheme.textPrimary)

                HStack(alignment: .bottom, spacing: 10) {
                    ForEach(days, id: \.dayKey) { day in
                        VStack(spacing: 6) {
                            Text("\(day.sentencesTouched)")
                                .font(.caption2.monospacedDigit())
                                .foregroundStyle(day.sentencesTouched > 0 ? EPTheme.textPrimary : EPTheme.textSecondary.opacity(0.5))
                            RoundedRectangle(cornerRadius: 6, style: .continuous)
                                .fill(day.sentencesTouched > 0 ? EPTheme.primary : EPTheme.cardElevated)
                                .frame(height: max(8, CGFloat(day.sentencesTouched) / CGFloat(maxVal) * 110))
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
