# macOS 原生桌面应用封装（English Player.app）

**开始时间：** 2026-12-24 00:15（Asia/Shanghai）

## 目标

摆脱「手动开终端 + 浏览器访问 127.0.0.1:8765」的启动摩擦，把 English Player 打包成可直接放进 Dock / Spotlight 双击即开的原生 macOS 应用 `/Applications/English Player.app`。

## 技术方案

- **原生 Swift + AppKit + WKWebView（arm64 Mach-O，仅 136 KB）**：源码位于 `desktop/EnglishPlayerApp.swift`，无需 Electron/Node 运行时，低内存、秒开。
- **自动托管本地后端**：启动时先探测 `127.0.0.1:8765`，若未运行则自动带完整 Homebrew `PATH` 启动 `tools/dashboard.py --no-open`，退出时自动回收由 App 拉起的子进程。
- **桌面级学习体验增强**：
  - 透明深色标题栏融合 + 窗口尺寸与位置持久化；
  - 从 `mpv` 看完剧切回 App 时自动静默刷新进度与今日推荐（训练答题中不打断）；
  - 允许 `WKWebView` 内视频自动带声播放（训练页无需额外点画面）；
  - 完整原生 macOS 菜单栏（含 `⌘1`–`⌘4` 快速切 Tab、`⌘R` 刷新、`⇧⌘R` 重启本地服务、`⌘C/V/A` 编辑快捷键、`⌘W` 最小化到 Dock、`⌘Q` 退出）；
  - CoreGraphics 生成 1024×1024 Retina 图标并打包 `AppIcon.icns`。
- **一键构建安装脚本**：`bash desktop/build_app.sh` 编译、签名并安装到 `/Applications/English Player.app`。

## 验收标准

- [x] `bash desktop/build_app.sh` 零警告编译并安装到 `/Applications/English Player.app`。
- [x] `open -a "/Applications/English Player.app"` 正常启动并连接本地后端。
- [x] 完整 Python 单测 `105/105` 全部通过。
