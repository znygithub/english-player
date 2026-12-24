# Task Plan: English Player iOS 原生应用与 Mac 互联方案

- **创建时间**: 2026-12-24 01:02
- **状态**: active
- **目标设备**: `Neilphone` (`iPhone 17 Pro`, iOS 27.2.1, UDID `00008150-001A698E3E83401C`)
- **测试设备**: `iPhone 16 Pro` Simulator (iOS 18.6)

## 1. 产品需求

将桌面端 `English Player`（`mpv + player.lua + dashboard.py`）的完整英语精听交互与产品理念移植为原生 iOS App，并打通 Mac 切分视频 → iPhone 本地离线精听的完整链路：

1. **五页签信息架构**：
   - **今日推荐**：默认首页，展示每日目标进度、基于遗忘曲线与回看/标记权重的复习队列，一键开始连播复习。
   - **播放看板**（第二页签）：资源池切换、4 格总览统计、每集带真实视频缩略图的卡片与续播入口。
   - **训练**：5 题关卡（听辨 / 关键词补全 / 语序重组），原片无字幕播放、倍速/上下文切换、60 秒渐进字幕解锁、XP/连续天数/红心。
   - **标记与数据**：重要标记句库（点击直达原片精准定位重听）+ 7 日学习趋势与掌握统计。
   - **连接电脑**：支持离线自动加载本地视频池，同时支持通过局域网直连 Mac `dashboard.py` 下载新剧集与双向同步进度/标记。
2. **手机端精听播放器核心交互**（完整移植并适配单手/横屏触控与 AirPods）：
   - 默认 **0 字幕纯盲听**（无系统自带遮挡控件）。
   - **60 秒滚动窗口渐进解锁**：盲听 3 遍 → 第 4 遍自动浮现电影级无框英文（固定上位）→ 带英文再重听 1 遍，第 5 遍自动浮现柔和暖金中文（固定下位，英文位置零跳动）。
   - **左上角极轻提示**：已解锁时在视频左上角极克制展示 `英` 或 `英 · 中`，可直接点按切换显隐。
   - **句级精准控制**：底部单手大主钮「重听本句」、独立「0.75x 慢听」（播完本句自动恢复常速）、「上一句 / 下一句」（严格精确区间匹配 + 30ms 防切头缓冲 + 连按防跳句）、「标记重要句」星标。
   - **手势与锁屏支持**：横竖屏自适应、双击画面重听、左右滑切句、后台音频会话与锁屏/耳机控制。
3. **离线大空间视频同步**：
   - 将 Mac 已切分好的《尚气与十环传奇（全片纯英精听）》全部 10 集（~2.0 GB，59m45s，809 句）直接部署到 `Neilphone` App 数据目录，开箱即可离线精听。

## 2. 技术方案

- **目录结构**：`/Users/neil/english-player/ios/`
  - `EnglishPlayer.xcodeproj`（零第三方依赖，纯 SwiftUI + AVFoundation + MediaPlayer + XCTest）
  - `EnglishPlayer/Models/`、`Engine/`、`Storage/`、`Player/`、`Views/`
  - `EnglishPlayerTests/`（覆盖断句定位、渐进解锁状态机、遗忘曲线推荐、训练生成与持久化）
- **Mac 互联接口**（扩展 `tools/dashboard.py`）：
  - `GET /api/mobile/pools`：列出全部资源池与剧集元数据
  - `GET /api/mobile/pool/<pool_id>/manifest`：下发资源池清单及全部句级 `.segments.json`
  - `GET /api/mobile/video/<pool_id>/<filename>`：支持 HTTP `Range` (`206 Partial Content`) 分段传输/流式播放
  - `POST /api/mobile/sync`：同步观看进度、重听事件与重要标记
- **签名与部署**：
  - Team `JPN34MT3AC` (`ARETA AI INC.`, 已包含 `Neilphone` 设备)，Bundle ID `ai.areta.englishplayer`
  - `xcodebuild` 编译真机 `arm64` 包 → `xcrun devicectl device install app` 安装至 `Neilphone`
  - `xcrun devicectl device copy to --domain-type appDataContainer` 推送 10 集 MP4 + `.segments.json` + `manifest.json` 至手机 `Documents/Library/shang-chi/`

## 3. 验收结果（2026-12-24 01:50）

1. **核心代码与测试**：
   - 零第三方依赖原生 SwiftUI + AVPlayer + MediaPlayer 工程已构建完成（[EnglishPlayer.xcodeproj](file:///Users/neil/english-player/ios/EnglishPlayer.xcodeproj)）。
   - `EnglishPlayerTests` **6/6 全部通过**（覆盖精确断句无串句、30ms 防切头、60 秒渐进解锁、退回上一句解锁中文、异步 seek 竞态防护、遗忘曲线推荐排序）。
   - 真机 `arm64` (`iPhoneOS 27.3 SDK`) Release 编译 **0 warning / BUILD SUCCEEDED**。
   - Mac 端新增局域网互联接口 [mobile_api.py](file:///Users/neil/english-player/tools/mobile_api.py)（含 HTTP Range 流式传片与进度同步），Python 单测 **109/109 全部通过**。
2. **模拟器实机视觉验收**：
   - 已在 `iPhone 16 Pro` Simulator 装载《尚气》真实 10 集视频与 `manifest.json`，逐页实机截图验收 `今日推荐`、`播放看板`、`竖屏精听播放器`（2.39:1 无字幕画面 + 盲听计数圆点 + 横竖屏切换）、`训练`、`连接电脑`。
3. **真机安装与全量资源部署完成（2026-12-24 22:42）**：
   - 已成功签名编译 Release `arm64` 包（`ai.areta.englishplayer`，Team `JPN34MT3AC`）并安装至 `Neilphone`（`iPhone 17 Pro`, UDID `00008150-001A698E3E83401C`）。
   - 已将全部离线资源推送至手机沙盒 `Documents/Library/shang-chi/`：`manifest.json`（`166 KB`，10 集 809 句）+ `prep/e01.html`–`e10.html`（10 份 CEFR B1–B2 互动听前预习页）+ 全部 10 集《尚气》MP4（总计 `2.0 GB`）。
   - Tab 1「今日推荐」已升级为抖音式上下滑沉浸精听流（单 `AVPlayer` 分页复用、自动循环、双击重听本句、右侧单手操作栏、60 秒渐进字幕、一键听前预习/看全集）。
4. **交互体验打磨与全集播放器统一（2026-12-24 23:40）**：
   - 统一 `今日推荐`（[TodayFeedView.swift](file:///Users/neil/english-player/ios/EnglishPlayer/Views/TodayFeedView.swift)）与 `播放看板全集播放器`（[PlayerView.swift](file:///Users/neil/english-player/ios/EnglishPlayer/Views/PlayerView.swift)）的交互与视觉：视频居中 `2.39:1`、全屏热区（双击重听 / 单击播放暂停 / 右滑下一句 / 左滑上一句）、顶部 `2.5pt` 纯当句进度细条、右侧同位拇指操作栏、左下角 `上一句 / 下一句 / 锁句` 胶囊与固定双槽字幕。
   - 新增单句循环锁定（Mac `L` 键 + iOS `锁句`）、防覆盖断点记忆（`SavedFeedClipSpec` + `ScrollViewReader` 守卫恢复）、全新玻璃质感 App 图标，并已编译安装至 `Neilphone`。
