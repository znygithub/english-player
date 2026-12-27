import SwiftUI

@main
struct EnglishPlayerApp: App {
    @StateObject private var store = LibraryStore()
    @Environment(\.scenePhase) private var scenePhase

    init() {
        LibraryStore.registerNightlyBackgroundSync()
    }

    var body: some Scene {
        WindowGroup {
            AppRootView()
                .environmentObject(store)
                .preferredColorScheme(.dark)
                .onAppear {
                    LibraryStore.sharedForBackgroundSync = store
                    store.scheduleNextNightlySync()
                    store.startNightlyInAppTimer()
                    Task { await store.syncIfNeededOnForeground() }
                }
                .onChange(of: scenePhase) { _, phase in
                    switch phase {
                    case .active:
                        LibraryStore.sharedForBackgroundSync = store
                        Task { await store.syncIfNeededOnForeground() }
                    case .background:
                        store.saveState()
                        store.scheduleNextNightlySync()
                    default:
                        break
                    }
                }
        }
    }
}
