import SwiftUI
import AppKit

@main
struct EnglishPlayerMacApp: App {
    @StateObject private var store = MacLibraryStore()

    var body: some Scene {
        Window("English Player", id: "main") {
            MacRootView()
                .environmentObject(store)
                .frame(minWidth: 980, minHeight: 660)
        }
        .windowStyle(.hiddenTitleBar)
        .defaultSize(width: 1240, height: 820)
        .commands {
            CommandGroup(replacing: .newItem) {}
            CommandMenu("前往") {
                Button("今日推荐") {
                    NotificationCenter.default.post(name: .macSelectTab, object: MacRootTab.feed)
                }
                .keyboardShortcut("1", modifiers: .command)

                Button("播放看板") {
                    NotificationCenter.default.post(name: .macSelectTab, object: MacRootTab.board)
                }
                .keyboardShortcut("2", modifiers: .command)

                Button("精听训练") {
                    NotificationCenter.default.post(name: .macSelectTab, object: MacRootTab.training)
                }
                .keyboardShortcut("3", modifiers: .command)

                Button("标记与数据") {
                    NotificationCenter.default.post(name: .macSelectTab, object: MacRootTab.vault)
                }
                .keyboardShortcut("4", modifiers: .command)

                Divider()

                Button("刷新片库") {
                    store.scanLocalLibrary()
                }
                .keyboardShortcut("r", modifiers: .command)
            }
        }
    }
}
