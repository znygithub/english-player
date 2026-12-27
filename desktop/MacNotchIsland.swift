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
    @Published var isMarked: Bool = false

    @Published var hasNotch: Bool = true
    @Published var notchWidth: CGFloat = 185
    @Published var notchHeight: CGFloat = 32
    @Published var topOffset: CGFloat = 33.5
}

private struct MacNotchIslandView: View {
    @ObservedObject var model: NotchIslandModel

    private static let lockGreen = Color(red: 0.22, green: 0.86, blue: 0.54)
    private static let slowGold = Color(red: 0.98, green: 0.74, blue: 0.24)
    private static let markCoral = Color(red: 0.92, green: 0.45, blue: 0.30)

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

    var body: some View {
        VStack(spacing: 0) {
            Spacer()
                .frame(height: model.topOffset)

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
            .overlay(alignment: .trailing) {
                if model.isMarked {
                    Circle()
                        .fill(Self.markCoral)
                        .frame(width: 5, height: 5)
                        .offset(x: 11)
                        .transition(.scale.combined(with: .opacity))
                }
            }
            .opacity(model.isVisible ? 1 : 0)
            .animation(.easeOut(duration: 0.20), value: model.isVisible)
            .animation(.easeOut(duration: 0.16), value: model.isLocked)
            .animation(.easeOut(duration: 0.16), value: model.isSlow)
            .animation(.easeOut(duration: 0.16), value: model.isMarked)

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
    private var trackedMPVPid: Int32? = nil
    private var lastResolvedTarget: (screen: NSScreen, isFullscreen: Bool)? = nil
    private var lastAnchorFrame: NSRect = .zero
    private var lastScreenTrackCheck: TimeInterval = 0
    private var hideWorkItem: DispatchWorkItem? = nil
    private var screenFollowTimer: Timer? = nil
    private var screenObserver: NSObjectProtocol? = nil
    private var windowScreenObserver: NSObjectProtocol? = nil
    private var spaceObserver: NSObjectProtocol? = nil

    private init() {
        screenObserver = NotificationCenter.default.addObserver(
            forName: NSApplication.didChangeScreenParametersNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            Task { @MainActor in
                self?.lastResolvedTarget = nil
                self?.repositionPanel(force: true)
            }
        }
        windowScreenObserver = NotificationCenter.default.addObserver(
            forName: NSWindow.didChangeScreenNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            Task { @MainActor in
                guard let self, self.activeSource == .native else { return }
                self.repositionPanel(force: true)
            }
        }
        // Re-assert panel z-order & screen after macOS Fullscreen / Space transitions!
        spaceObserver = NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.activeSpaceDidChangeNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            Task { @MainActor in
                guard let self, self.activeSource != nil else { return }
                self.repositionPanel(force: true)
                self.panel?.orderFrontRegardless()
            }
        }
    }

    /// Find the largest visible on-screen window (AppKit coordinates) belonging to `pid`.
    private func primaryWindowRect(forPID pid: Int32) -> NSRect? {
        guard let primaryScreen = NSScreen.screens.first else { return nil }
        let primaryMaxY = primaryScreen.frame.maxY
        guard let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] else {
            return nil
        }

        var bestRect: NSRect? = nil
        var bestArea: CGFloat = 0

        for item in list {
            guard let ownerPid = item[kCGWindowOwnerPID as String] as? Int32, ownerPid == pid else { continue }
            let layer = (item[kCGWindowLayer as String] as? Int) ?? -1
            guard layer == 0 else { continue }
            guard let boundsDict = item[kCGWindowBounds as String] as? NSDictionary else { continue }
            var cgRect = CGRect.zero
            guard CGRectMakeWithDictionaryRepresentation(boundsDict, &cgRect) else { continue }
            let area = cgRect.width * cgRect.height
            guard cgRect.width >= 120, cgRect.height >= 80, area > bestArea else { continue }
            bestArea = area
            bestRect = NSRect(
                x: cgRect.origin.x,
                y: primaryMaxY - cgRect.origin.y - cgRect.size.height,
                width: cgRect.size.width,
                height: cgRect.size.height
            )
        }
        return bestRect
    }

    private func screenContaining(rect: NSRect) -> NSScreen? {
        var bestScreen: NSScreen? = nil
        var bestOverlap: CGFloat = 0
        for s in NSScreen.screens {
            let inter = s.frame.intersection(rect)
            if !inter.isNull {
                let area = inter.width * inter.height
                if area > bestOverlap {
                    bestOverlap = area
                    bestScreen = s
                }
            }
        }
        return bestScreen
    }

    private func resolveTargetScreenAndFullscreen() -> (screen: NSScreen, isFullscreen: Bool)? {
        if activeSource == .mpv, let pid = trackedMPVPid {
            if let winRect = primaryWindowRect(forPID: pid),
               let s = screenContaining(rect: winRect) {
                let isFull = winRect.height >= s.frame.height - 6 && winRect.width >= s.frame.width - 6
                let resolved = (s, isFull)
                lastResolvedTarget = resolved
                return resolved
            }
            // Keep last known screen during transient fullscreen / Space animations instead of jumping to wrong screen
            if let cached = lastResolvedTarget, NSScreen.screens.contains(cached.screen) {
                return cached
            }
        }
        if activeSource == .native {
            let nativeWin = NSApp.mainWindow
                ?? NSApp.keyWindow
                ?? NSApp.windows.first(where: { !($0 is NonActivatingNotchPanel) && $0.isVisible })
            if let s = nativeWin?.screen {
                let isFull = nativeWin?.styleMask.contains(.fullScreen) == true
                let resolved = (s, isFull)
                lastResolvedTarget = resolved
                return resolved
            }
        }
        if let fallback = NSScreen.main ?? NSScreen.screens.first {
            return (fallback, false)
        }
        return nil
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
        // Stay strictly above menu bars AND macOS Fullscreen video Spaces
        p.level = .screenSaver
        p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        p.isOpaque = false
        p.backgroundColor = .clear
        p.hasShadow = false
        p.ignoresMouseEvents = true
        p.isMovable = false
        p.hidesOnDeactivate = false
        p.contentView = hosting
        self.panel = p
        repositionPanel(force: true)
    }

    private func repositionPanel(force: Bool = false) {
        guard let target = resolveTargetScreenAndFullscreen() else { return }
        let screen = target.screen
        let safeTop = screen.safeAreaInsets.top

        let newFrame: NSRect
        let hasNotch: Bool
        let notchW: CGFloat
        let notchH: CGFloat
        let topOffset: CGFloat

        if safeTop > 0,
           let leftRect = screen.auxiliaryTopLeftArea,
           let rightRect = screen.auxiliaryTopRightArea,
           rightRect.minX > leftRect.maxX + 40 {
            hasNotch = true
            notchW = rightRect.minX - leftRect.maxX
            notchH = safeTop
            topOffset = safeTop + 1.5
            let notchCenterX = (leftRect.maxX + rightRect.minX) * 0.5
            let canvasW = notchW + 34
            let canvasH = safeTop + 12
            newFrame = NSRect(
                x: round(notchCenterX - canvasW * 0.5),
                y: round(screen.frame.maxY - canvasH),
                width: round(canvasW),
                height: round(canvasH)
            )
        } else {
            hasNotch = false
            notchW = 184
            notchH = 0
            let menuBarH = max(0, screen.frame.maxY - screen.visibleFrame.maxY)
            // On external display: sit 8pt from top in fullscreen, or cleanly right beneath menu bar when windowed
            topOffset = target.isFullscreen ? 8 : max(8, menuBarH + 4)
            let canvasW: CGFloat = 224
            let canvasH: CGFloat = topOffset + 12
            newFrame = NSRect(
                x: round(screen.frame.midX - canvasW * 0.5),
                y: round(screen.frame.maxY - canvasH),
                width: canvasW,
                height: canvasH
            )
        }

        if force || newFrame != lastAnchorFrame || model.hasNotch != hasNotch || abs(model.topOffset - topOffset) > 0.5 {
            lastAnchorFrame = newFrame
            model.hasNotch = hasNotch
            model.notchWidth = notchW
            model.notchHeight = notchH
            model.topOffset = topOffset
            panel?.setFrame(newFrame, display: true)
            panel?.orderFrontRegardless()
        }
    }

    func update(
        source: NotchPlaybackSource,
        mpvPid: Int32? = nil,
        progress: Double,
        hasSentence: Bool,
        isLocked: Bool,
        isSlow: Bool,
        isPaused: Bool,
        isMarked: Bool = false
    ) {
        hideWorkItem?.cancel()
        hideWorkItem = nil
        let sourceChanged = (activeSource != source) || (source == .mpv && mpvPid != nil && trackedMPVPid != mpvPid)
        activeSource = source
        if source == .mpv, let mpvPid {
            trackedMPVPid = mpvPid
        } else if source == .native {
            trackedMPVPid = nil
        }

        ensurePanel()
        let now = ProcessInfo.processInfo.systemUptime
        if panel?.isVisible != true || sourceChanged {
            lastScreenTrackCheck = now
            repositionPanel(force: true)
            panel?.orderFrontRegardless()
        } else if (now - lastScreenTrackCheck) >= 0.35 {
            lastScreenTrackCheck = now
            repositionPanel(force: false)
        }
        if screenFollowTimer == nil {
            screenFollowTimer = Timer.scheduledTimer(withTimeInterval: 0.4, repeats: true) { [weak self] _ in
                Task { @MainActor in
                    guard let self, self.activeSource != nil else { return }
                    self.repositionPanel(force: false)
                }
            }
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
        if model.isMarked != isMarked {
            model.isMarked = isMarked
        }
    }

    func deactivate(source: NotchPlaybackSource) {
        guard activeSource == nil || activeSource == source else { return }
        activeSource = nil
        trackedMPVPid = nil
        lastResolvedTarget = nil
        lastAnchorFrame = .zero
        screenFollowTimer?.invalidate()
        screenFollowTimer = nil
        model.isVisible = false
        model.isLocked = false
        model.isSlow = false
        model.isMarked = false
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
