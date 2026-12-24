import SwiftUI

enum RootTab: Hashable {
    case feed
    case board
    case training
    case vault
    case sync
}

struct AppRootView: View {
    @EnvironmentObject var store: LibraryStore
    @State private var selectedTab: RootTab = .feed
    @State private var boardPlayerLaunch: PlayerLaunchMode? = nil
    @State private var vaultPlayerLaunch: PlayerLaunchMode? = nil

    var body: some View {
        TabView(selection: $selectedTab) {
            TodayFeedView(
                isTabActive: selectedTab == .feed,
                onLaunchFullEpisode: { mode in
                    boardPlayerLaunch = mode
                    selectedTab = .board
                }
            )
            .tabItem {
                Label("今日推荐", systemImage: "sparkles")
            }
            .tag(RootTab.feed)

            BoardView(
                isTabActive: selectedTab == .board,
                activeLaunch: $boardPlayerLaunch
            )
            .tabItem {
                Label("播放看板", systemImage: "play.rectangle.on.rectangle")
            }
            .tag(RootTab.board)

            TrainingView()
                .tabItem {
                    Label("训练", systemImage: "bolt.fill")
                }
                .tag(RootTab.training)

            VaultStatsView(
                isTabActive: selectedTab == .vault,
                activeLaunch: $vaultPlayerLaunch
            )
            .tabItem {
                Label("标记与数据", systemImage: "bookmark.fill")
            }
            .tag(RootTab.vault)

            MacSyncView()
                .tabItem {
                    Label("连接电脑", systemImage: "laptopcomputer.and.iphone")
                }
                .tag(RootTab.sync)
        }
        .tint(EPTheme.primary)
        .onAppear {
            let args = ProcessInfo.processInfo.arguments
            if let tabIdx = args.firstIndex(of: "--tab"), tabIdx + 1 < args.count {
                switch args[tabIdx + 1] {
                case "feed": selectedTab = .feed
                case "board": selectedTab = .board
                case "training": selectedTab = .training
                case "vault": selectedTab = .vault
                case "sync": selectedTab = .sync
                default: break
                }
            }
            if let epIdx = args.firstIndex(of: "--open-ep"),
               epIdx + 1 < args.count,
               let epNum = Int(args[epIdx + 1]),
               let pool = store.currentPool,
               let ep = pool.episodes.first(where: { $0.num == epNum }) {
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) {
                    boardPlayerLaunch = .episode(poolId: pool.id, episode: ep, startAt: 20.0)
                    selectedTab = .board
                }
            }
        }
    }
}
