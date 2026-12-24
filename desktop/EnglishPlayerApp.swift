import AppKit
import Foundation
import WebKit

private let kProjectRoot = "/Users/neil/english-player"
private let kDashboardPort = 8765
private let kBaseURL = URL(string: "http://127.0.0.1:\(kDashboardPort)/")!
private let kWindowBg = NSColor(red: 0.043, green: 0.055, blue: 0.067, alpha: 1.0)

final class BackendManager {
    private var process: Process?
    private var ownedByApp = false

    func ensureRunning(completion: @escaping (Bool) -> Void) {
        checkHealth { [weak self] alive in
            if alive {
                completion(true)
                return
            }
            guard let self = self else {
                completion(false)
                return
            }
            self.startBackend()
            self.waitForReady(attemptsLeft: 45, completion: completion)
        }
    }

    func restart(completion: @escaping (Bool) -> Void) {
        stopOwnedBackend()
        // If launchd manages com.english-player.dashboard, kickstart it cleanly; otherwise spawn directly.
        let uid = getuid()
        let kick = Process()
        kick.executableURL = URL(fileURLWithPath: "/bin/launchctl")
        kick.arguments = ["kickstart", "-k", "gui/\(uid)/com.english-player.dashboard"]
        try? kick.run()
        kick.waitUntilExit()

        if kick.terminationStatus == 0 {
            waitForReady(attemptsLeft: 30, completion: completion)
        } else {
            startBackend()
            waitForReady(attemptsLeft: 45, completion: completion)
        }
    }

    func stopOwnedBackend() {
        guard ownedByApp, let proc = process, proc.isRunning else { return }
        proc.terminate()
        process = nil
        ownedByApp = false
    }

    private func startBackend() {
        if let proc = process, proc.isRunning { return }

        let pythonCandidates = [
            "/opt/homebrew/bin/python3",
            "/usr/local/bin/python3",
            "/usr/bin/python3",
        ]
        let pythonPath = pythonCandidates.first { FileManager.default.isExecutableFile(atPath: $0) } ?? "/usr/bin/python3"

        let logsDir = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent(".english-player/logs", isDirectory: true)
        try? FileManager.default.createDirectory(at: logsDir, withIntermediateDirectories: true)
        let logFile = logsDir.appendingPathComponent("desktop-backend.log")
        if !FileManager.default.fileExists(atPath: logFile.path) {
            FileManager.default.createFile(atPath: logFile.path, contents: nil)
        }

        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: pythonPath)
        proc.currentDirectoryURL = URL(fileURLWithPath: kProjectRoot)
        proc.arguments = [
            "\(kProjectRoot)/tools/dashboard.py",
            "--port", "\(kDashboardPort)",
            "--no-open",
        ]

        var env = ProcessInfo.processInfo.environment
        let extraPaths = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
        if let existing = env["PATH"], !existing.isEmpty {
            env["PATH"] = "\(extraPaths):\(existing)"
        } else {
            env["PATH"] = extraPaths
        }
        env["PYTHONUNBUFFERED"] = "1"
        proc.environment = env

        if let handle = try? FileHandle(forWritingTo: logFile) {
            handle.seekToEndOfFile()
            proc.standardOutput = handle
            proc.standardError = handle
        }

        do {
            try proc.run()
            self.process = proc
            self.ownedByApp = true
        } catch {
            NSLog("English Player: failed to launch backend: \(error)")
        }
    }

    private func waitForReady(attemptsLeft: Int, completion: @escaping (Bool) -> Void) {
        checkHealth { [weak self] alive in
            if alive {
                completion(true)
                return
            }
            if attemptsLeft <= 0 {
                completion(false)
                return
            }
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.15) {
                self?.waitForReady(attemptsLeft: attemptsLeft - 1, completion: completion)
            }
        }
    }

    private func checkHealth(completion: @escaping (Bool) -> Void) {
        var req = URLRequest(url: kBaseURL, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 0.7)
        req.httpMethod = "GET"
        URLSession.shared.dataTask(with: req) { _, response, error in
            let ok = error == nil && (response as? HTTPURLResponse)?.statusCode == 200
            DispatchQueue.main.async {
                completion(ok)
            }
        }.resume()
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate {
    private var window: NSWindow!
    private var webView: WKWebView!
    private var splashView: NSView!
    private var splashLabel: NSTextField!
    private let backend = BackendManager()
    private var resignedAt: Date?
    private var isLoadedOnce = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        setupMenus()
        setupWindow()
        bootAndLoad()
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag {
            window.makeKeyAndOrderFront(nil)
        }
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        backend.stopOwnedBackend()
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        // Standard macOS desktop app behavior: closing the window hides it to Dock so reopening is instant.
        sender.orderOut(nil)
        return false
    }

    func windowDidResignKey(_ notification: Notification) {
        resignedAt = Date()
    }

    func windowDidBecomeKey(_ notification: Notification) {
        guard isLoadedOnce, let left = resignedAt else { return }
        resignedAt = nil
        // When returning from mpv after >= 3s, refresh stats/feed automatically unless user is mid-quiz.
        guard Date().timeIntervalSince(left) >= 3.0 else { return }
        let checkJS = """
        (() => {
          const q = document.getElementById('training-question');
          if (q && !q.hidden) return 'in_quiz';
          return 'ok';
        })()
        """
        webView.evaluateJavaScript(checkJS) { [weak self] result, _ in
            if (result as? String) == "ok" {
                self?.webView.reload()
            }
        }
    }

    private func setupWindow() {
        let contentRect = NSRect(x: 0, y: 0, width: 1220, height: 840)
        window = NSWindow(
            contentRect: contentRect,
            styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
            backing: .buffered,
            defer: false
        )
        window.title = "English Player"
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.isMovableByWindowBackground = true
        window.backgroundColor = kWindowBg
        window.appearance = NSAppearance(named: .darkAqua)
        window.minSize = NSSize(width: 900, height: 620)
        window.delegate = self
        window.center()
        window.setFrameAutosaveName("EnglishPlayerMainWindow")

        let container = NSView(frame: contentRect)
        container.autoresizingMask = [.width, .height]
        container.wantsLayer = true
        container.layer?.backgroundColor = kWindowBg.cgColor

        let config = WKWebViewConfiguration()
        config.mediaTypesRequiringUserActionForPlayback = []
        config.allowsAirPlayForMediaPlayback = true
        config.preferences.setValue(true, forKey: "developerExtrasEnabled")

        // Subtle top safe-area inset for the transparent macOS traffic-light titlebar & drag bar
        let desktopStyleScript = """
        window.__ENGLISH_PLAYER_APP__ = true;
        (function() {
          const style = document.createElement('style');
          style.textContent = `
            body { padding-top: 26px !important; -webkit-user-select: text; }
            .app-titlebar-drag {
              position: fixed;
              top: 0;
              left: 0;
              right: 0;
              height: 28px;
              z-index: 9999;
              background: linear-gradient(180deg, rgba(11,14,17,0.92) 0%, rgba(11,14,17,0) 100%);
              pointer-events: none;
            }
          `;
          document.addEventListener('DOMContentLoaded', () => {
            document.head.appendChild(style);
            const bar = document.createElement('div');
            bar.className = 'app-titlebar-drag';
            document.body.appendChild(bar);
          });
        })();
        """
        let userScript = WKUserScript(source: desktopStyleScript, injectionTime: .atDocumentStart, forMainFrameOnly: true)
        config.userContentController.addUserScript(userScript)

        webView = WKWebView(frame: container.bounds, configuration: config)
        webView.autoresizingMask = [.width, .height]
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.setValue(false, forKey: "drawsBackground")
        webView.allowsBackForwardNavigationGestures = true
        container.addSubview(webView)

        splashView = NSView(frame: container.bounds)
        splashView.autoresizingMask = [.width, .height]
        splashView.wantsLayer = true
        splashView.layer?.backgroundColor = kWindowBg.cgColor

        splashLabel = NSTextField(labelWithString: "正在启动 English Player…")
        splashLabel.font = NSFont.systemFont(ofSize: 15, weight: .medium)
        splashLabel.textColor = NSColor(white: 0.85, alpha: 1.0)
        splashLabel.alignment = .center
        splashLabel.translatesAutoresizingMaskIntoConstraints = false
        splashView.addSubview(splashLabel)
        NSLayoutConstraint.activate([
            splashLabel.centerXAnchor.constraint(equalTo: splashView.centerXAnchor),
            splashLabel.centerYAnchor.constraint(equalTo: splashView.centerYAnchor),
        ])
        container.addSubview(splashView)

        window.contentView = container
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private func bootAndLoad() {
        splashView.isHidden = false
        splashLabel.stringValue = "正在启动 English Player…"
        backend.ensureRunning { [weak self] ok in
            guard let self = self else { return }
            if ok {
                self.webView.load(URLRequest(url: kBaseURL))
            } else {
                self.splashLabel.stringValue = "本地服务启动失败，请检查 ~/.english-player/logs/desktop-backend.log"
            }
        }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        isLoadedOnce = true
        splashView.isHidden = true
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        let nsErr = error as NSError
        if nsErr.code == NSURLErrorCancelled { return }
        splashView.isHidden = false
        splashLabel.stringValue = "连接本地服务失败，正在重试…"
        backend.ensureRunning { [weak self] ok in
            if ok {
                self?.webView.load(URLRequest(url: kBaseURL))
            } else {
                self?.splashLabel.stringValue = "无法连接到 127.0.0.1:\(kDashboardPort)，可按 ⇧⌘R 重启本地服务"
            }
        }
    }

    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationAction: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
    ) {
        if let url = navigationAction.request.url,
           let host = url.host,
           host != "127.0.0.1" && host != "localhost" {
            NSWorkspace.shared.open(url)
            decisionHandler(.cancel)
            return
        }
        decisionHandler(.allow)
    }

    func webView(
        _ webView: WKWebView,
        createWebViewWith configuration: WKWebViewConfiguration,
        for navigationAction: WKNavigationAction,
        windowFeatures: WKWindowFeatures
    ) -> WKWebView? {
        if let url = navigationAction.request.url {
            if url.host == "127.0.0.1" || url.host == "localhost" {
                webView.load(URLRequest(url: url))
            } else {
                NSWorkspace.shared.open(url)
            }
        }
        return nil
    }

    // MARK: - Menu Actions
    @objc private func reloadPage() { webView.reload() }
    @objc private func goBack() { if webView.canGoBack { webView.goBack() } }
    @objc private func goForward() { if webView.canGoForward { webView.goForward() } }
    @objc private func openTabFeed() { navigateToTab("feed") }
    @objc private func openTabTraining() { navigateToTab("training") }
    @objc private func openTabBoard() { navigateToTab("board") }
    @objc private func openTabMarks() { navigateToTab("marks") }

    private func navigateToTab(_ tab: String) {
        if let url = URL(string: "http://127.0.0.1:\(kDashboardPort)/?tab=\(tab)") {
            webView.load(URLRequest(url: url))
        }
    }

    @objc private func restartBackendAction() {
        splashView.isHidden = false
        splashLabel.stringValue = "正在重启本地服务…"
        backend.restart { [weak self] ok in
            guard let self = self else { return }
            if ok {
                self.webView.reload()
            } else {
                self.splashLabel.stringValue = "重启失败，请查看日志"
            }
        }
    }

    @objc private func openProjectFolder() {
        NSWorkspace.shared.open(URL(fileURLWithPath: kProjectRoot))
    }

    private func setupMenus() {
        let mainMenu = NSMenu()

        // App Menu
        let appItem = NSMenuItem()
        mainMenu.addItem(appItem)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "关于 English Player", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        appMenu.addItem(.separator())
        let restartItem = NSMenuItem(title: "重启本地服务", action: #selector(restartBackendAction), keyEquivalent: "R")
        restartItem.keyEquivalentModifierMask = [.command, .shift]
        appMenu.addItem(restartItem)
        appMenu.addItem(withTitle: "打开项目文件夹", action: #selector(openProjectFolder), keyEquivalent: "")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "隐藏 English Player", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "退出 English Player", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu

        // Edit Menu (enables standard Cmd+C/V/X/A/Z inside WebView inputs)
        let editItem = NSMenuItem()
        mainMenu.addItem(editItem)
        let editMenu = NSMenu(title: "编辑")
        editMenu.addItem(withTitle: "撤销", action: Selector(("undo:")), keyEquivalent: "z")
        editMenu.addItem(withTitle: "重做", action: Selector(("redo:")), keyEquivalent: "Z")
        editMenu.addItem(.separator())
        editMenu.addItem(withTitle: "剪切", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "拷贝", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "粘贴", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "全选", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = editMenu

        // Navigation Menu
        let navItem = NSMenuItem()
        mainMenu.addItem(navItem)
        let navMenu = NSMenu(title: "前往")
        navMenu.addItem(withTitle: "今日推荐", action: #selector(openTabFeed), keyEquivalent: "1")
        navMenu.addItem(withTitle: "播放看板", action: #selector(openTabBoard), keyEquivalent: "2")
        navMenu.addItem(withTitle: "训练", action: #selector(openTabTraining), keyEquivalent: "3")
        navMenu.addItem(withTitle: "标记", action: #selector(openTabMarks), keyEquivalent: "4")
        navMenu.addItem(.separator())
        navMenu.addItem(withTitle: "刷新页面", action: #selector(reloadPage), keyEquivalent: "r")
        navMenu.addItem(withTitle: "后退", action: #selector(goBack), keyEquivalent: "[")
        navMenu.addItem(withTitle: "前进", action: #selector(goForward), keyEquivalent: "]")
        navItem.submenu = navMenu

        // Window Menu
        let winItem = NSMenuItem()
        mainMenu.addItem(winItem)
        let winMenu = NSMenu(title: "窗口")
        winMenu.addItem(withTitle: "最小化", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        winMenu.addItem(withTitle: "缩放", action: #selector(NSWindow.performZoom(_:)), keyEquivalent: "")
        winMenu.addItem(withTitle: "进入全屏", action: #selector(NSWindow.toggleFullScreen(_:)), keyEquivalent: "f")
        winMenu.items.last?.keyEquivalentModifierMask = [.command, .control]
        winMenu.addItem(.separator())
        winMenu.addItem(withTitle: "关闭窗口", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        winItem.submenu = winMenu

        NSApp.mainMenu = mainMenu
        NSApp.windowsMenu = winMenu
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.regular)
let delegate = AppDelegate()
app.delegate = delegate
app.run()
