import SwiftUI
import AppKit

// MARK: - Ultra-Minimal Transparent Notch Progress Bar (Flush Under MacBook Pro Notch)

enum NotchPlaybackSource: Equatable {
    case mpv
    case native
}

@MainActor
final class NotchIslandModel: ObservableObject {
    @Published var isVisible: Bool = false
    @Published var progress: Double = 0
    @Published var hasSentence: Bool = false
    @Published var isLocked: Bool = false
    @Published var isSlow: Bool = false
    @Published var isPaused: Bool = false

    @Published var hasNotch: Bool = true
    @Published var notchWidth: CGFloat = 185
    @Published var notchHeight: CGFloat = 32
}

private struct MacNotchIslandView: View {
    @ObservedObject var model: NotchIslandModel

    private static let lockGreen = Color(red: 0.22, green: 0.86, blue: 0.54)
    private static let slowGold = Color(red: 0.98, green: 0.74, blue: 0.24)

    private var barFillStyle: AnyShapeStyle {
        if model.isLocked && model.isSlow {
            return AnyShapeStyle(
                LinearGradient(
                    colors: [Self.lockGreen, Self.slowGold],
                    startPoint: .leading,
                    endPoint: .trailing
                )
            )
        }
        if model.isLocked {
            return AnyShapeStyle(Self.lockGreen)
        }
        if model.isSlow {
            return AnyShapeStyle(Self.slowGold)
        }
        return AnyShapeStyle(Color.white.opacity(model.isPaused ? 0.38 : 0.88))
    }

    private var barWidth: CGFloat {
        model.hasNotch ? max(120, model.notchWidth - 18) : 168
    }

    private var topOffset: CGFloat {
        // Sit right flush against the bottom edge of the hardware notch (zero black background)
        model.hasNotch ? (model.notchHeight + 1.5) : 5
    }

    var body: some View {
        VStack(spacing: 0) {
            Spacer()
                .frame(height: topOffset)

            GeometryReader { geo in
                let clamped = max(0.0, min(1.0, model.progress))
                ZStack(alignment: .leading) {
                    Capsule()
                        .fill(Color.white.opacity(0.18))
                    if model.hasSentence && clamped > 0.001 {
                        Capsule()
                            .fill(barFillStyle)
                            .frame(width: max(3, geo.size.width * clamped))
                    }
                }
            }
            .frame(width: barWidth, height: 2.5)
            .opacity(model.isVisible ? 1 : 0)
            .animation(.easeOut(duration: 0.20), value: model.isVisible)
            .animation(.easeOut(duration: 0.16), value: model.isLocked)
            .animation(.easeOut(duration: 0.16), value: model.isSlow)

            Spacer(minLength: 0)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .allowsHitTesting(false)
    }
}

private final class NonActivatingNotchPanel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

@MainActor
final class MacNotchIslandController {
    static let shared = MacNotchIslandController()

    private let model = NotchIslandModel()
    private var panel: NonActivatingNotchPanel? = nil
    private var activeSource: NotchPlaybackSource? = nil
    private var hideWorkItem: DispatchWorkItem? = nil
    private var screenObserver: NSObjectProtocol? = nil

    private init() {
        screenObserver = NotificationCenter.default.addObserver(
            forName: NSApplication.didChangeScreenParametersNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            Task { @MainActor in
                self?.repositionPanel()
            }
        }
    }

    private func targetScreen() -> NSScreen? {
        if let notched = NSScreen.screens.first(where: { $0.safeAreaInsets.top > 0 }) {
            return notched
        }
        return NSScreen.main ?? NSScreen.screens.first
    }

    private func ensurePanel() {
        if panel != nil { return }
        let hosting = NSHostingView(rootView: MacNotchIslandView(model: model))
        hosting.wantsLayer = true
        hosting.layer?.backgroundColor = NSColor.clear.cgColor

        let p = NonActivatingNotchPanel(
            contentRect: NSRect(x: 0, y: 0, width: 220, height: 42),
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )
        p.level = NSWindow.Level(rawValue: Int(CGWindowLevelForKey(.statusWindow)) + 1)
        p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        p.isOpaque = false
        p.backgroundColor = .clear
        p.hasShadow = false
        p.ignoresMouseEvents = true
        p.isMovable = false
        p.hidesOnDeactivate = false
        p.contentView = hosting
        self.panel = p
        repositionPanel()
    }

    private func repositionPanel() {
        guard let screen = targetScreen() else { return }
        let safeTop = screen.safeAreaInsets.top
        if safeTop > 0,
           let leftRect = screen.auxiliaryTopLeftArea,
           let rightRect = screen.auxiliaryTopRightArea,
           rightRect.minX > leftRect.maxX + 40 {
            let notchW = rightRect.minX - leftRect.maxX
            let notchCenterX = (leftRect.maxX + rightRect.minX) * 0.5
            model.hasNotch = true
            model.notchWidth = notchW
            model.notchHeight = safeTop

            let canvasW = notchW + 16
            let canvasH = safeTop + 10
            let frame = NSRect(
                x: round(notchCenterX - canvasW * 0.5),
                y: round(screen.frame.maxY - canvasH),
                width: round(canvasW),
                height: round(canvasH)
            )
            panel?.setFrame(frame, display: true)
        } else {
            model.hasNotch = false
            model.notchWidth = 184
            model.notchHeight = 0

            let canvasW: CGFloat = 200
            let canvasH: CGFloat = 14
            let frame = NSRect(
                x: round(screen.frame.midX - canvasW * 0.5),
                y: round(screen.frame.maxY - canvasH),
                width: canvasW,
                height: canvasH
            )
            panel?.setFrame(frame, display: true)
        }
    }

    func update(
        source: NotchPlaybackSource,
        progress: Double,
        hasSentence: Bool,
        isLocked: Bool,
        isSlow: Bool,
        isPaused: Bool
    ) {
        hideWorkItem?.cancel()
        hideWorkItem = nil
        activeSource = source

        ensurePanel()
        if panel?.isVisible != true {
            repositionPanel()
            panel?.orderFrontRegardless()
        }

        if !model.isVisible {
            model.isVisible = true
        }
        if abs(model.progress - progress) >= 0.002 || model.hasSentence != hasSentence {
            model.progress = progress
            model.hasSentence = hasSentence
        }
        if model.isLocked != isLocked {
            model.isLocked = isLocked
        }
        if model.isSlow != isSlow {
            model.isSlow = isSlow
        }
        if model.isPaused != isPaused {
            model.isPaused = isPaused
        }
    }

    func deactivate(source: NotchPlaybackSource) {
        guard activeSource == nil || activeSource == source else { return }
        activeSource = nil
        model.isVisible = false
        model.isLocked = false
        model.isSlow = false
        model.hasSentence = false
        model.progress = 0

        hideWorkItem?.cancel()
        let work = DispatchWorkItem { [weak self] in
            Task { @MainActor in
                guard let self, self.activeSource == nil else { return }
                self.panel?.orderOut(nil)
            }
        }
        hideWorkItem = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.28, execute: work)
    }
}
