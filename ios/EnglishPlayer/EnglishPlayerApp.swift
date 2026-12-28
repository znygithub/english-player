import SwiftUI
import UIKit

final class AppDelegate: NSObject, UIApplicationDelegate {
    static var orientationLock: UIInterfaceOrientationMask = .portrait

    func application(
        _ application: UIApplication,
        supportedInterfaceOrientationsFor window: UIWindow?
    ) -> UIInterfaceOrientationMask {
        Self.orientationLock
    }

    @MainActor
    static func setOrientation(_ mask: UIInterfaceOrientationMask, preferred: UIInterfaceOrientationMask? = nil) {
        orientationLock = mask
        let targetMask = preferred ?? mask
        let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
        let activeScene = scenes.first(where: { $0.activationState == .foregroundActive }) ?? scenes.first
        guard let scene = activeScene else { return }

        for window in scene.windows {
            window.rootViewController?.setNeedsUpdateOfSupportedInterfaceOrientations()
            var top = window.rootViewController?.presentedViewController
            while let vc = top {
                vc.setNeedsUpdateOfSupportedInterfaceOrientations()
                top = vc.presentedViewController
            }
        }
        scene.requestGeometryUpdate(.iOS(interfaceOrientations: targetMask)) { error in
            print("[Orientation] requestGeometryUpdate error:", error.localizedDescription)
        }
    }
}

@main
struct EnglishPlayerApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate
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
