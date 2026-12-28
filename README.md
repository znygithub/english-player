# English Player

本地美剧/视频播放器，帮助你在真实语境里**每天持续输入英语**——不是背单词 App，而是 **repeat, repeat, repeat**。

## 项目目的

- **先输入再输出**：用你已经在看的剧/视频做材料，而不是脱离语境背词表。
- **语境优先**：在完整对话里回听、跳句、标记，而不是孤立记单词。
- **每天输入比任何事都重要**：通过观看记录和遗忘曲线，自动把「该复习的句子」推到你面前。

## 主要功能

| 功能 | 说明 |
|------|------|
| **句级播放** | 基于 ASS/SRT 字幕，Enter / ← 重播当前句、连按 2 次跳上一句、→ 下一句 |
| **重要句标记** | 右 Shift 或 M 标记想留住的句子，自动导出到 `exports/` |
| **字幕遮挡** | B 开关遮挡条、E 编辑位置，练听力时不看字幕 |
| **进度看板** | 本地 Web 看板，查看每集进度、待复习句数 |
| **滚动推荐流** | 根据你的回看/标记行为，按遗忘曲线推荐片段连播 |
| **定时提醒** | macOS 午间/晚间通知，提醒打开今日推荐（可选） |

## 环境要求

- macOS（推荐；播放器快捷键与定时提醒针对 macOS 优化）
- Python 3.10+
- [mpv](https://mpv.io/)：`brew install mpv`
- [ffprobe](https://ffmpeg.org/)（可选，用于索引视频时长）：`brew install ffmpeg`

## 快速开始

### 1. 准备视频库

仓库已内置一段约 1 分钟的《绝望主妇》样例（`video/sample/` + `library/sample-dh.json`），可直接用来快速体验：

```bash
python3 tools/library.py index --pool sample-dh
python3 tools/play.py --pool sample-dh --episode 1
```

添加你自己的剧集时：

1. 把视频和 ASS 字幕放到 `video/` 下（见 `video/README.md`）。
2. 在 `library/` 新建 manifest，例如 `library/my-show.json`（结构参考 `library/bcs-s04.json`）。
3. 索引剧集到本地数据库：

```bash
python3 tools/library.py index --pool my-show
```

### 2. 观看一集

```bash
python3 tools/play.py --pool my-show --episode 1
```

**播放快捷键：**

- `Enter` / `←` — 重播当前句
- 0.45 秒内连按 `Enter` 或 `←` — 上一句
- `→` — 下一句
- `M` 或右 `Shift` — 标记重要句
- `B` — 开关字幕遮挡条
- `E` — 编辑遮挡条位置

首次使用右 Shift 标记时，可能需要在「系统设置 → 辅助功能」中授权 Python。

### 3. 打开桌面应用（推荐）或 Web 看板

可以直接在 **应用程序（`/Applications/English Player.app`）** 或 Spotlight 搜索 `English Player` 双击打开原生 macOS 应用（自动管理本地服务，无需手动开终端或浏览器）。

如需重新编译打包桌面应用：

```bash
bash desktop/build_app.sh
```

也可以命令行启动纯 Web 看板：

```bash
python3 tools/dashboard.py
```

浏览器会打开 `http://127.0.0.1:8765`，可以：

- 查看各集进度与统计
- 浏览今日推荐片段
- 一键「播放全部」进入连播模式

**连播快捷键：**

- `ESC` — 下一段
- 双击 `ESC` — 从推荐中删除当前段
- `Cmd+ESC` — 退出连播

### 4. 安装定时提醒（可选）

```bash
bash tools/install_reminders.sh
```

会安装 launchd 任务：12:30 午间、21:00 晚间推送通知；每 5 分钟检查是否需要刷新推荐流。

## 用户旅程示例

详见 [docs/product-specs/new-user-onboarding.md](docs/product-specs/new-user-onboarding.md)。

```
第一天
  └─ 配置视频库 → 看第 1 集 → 遇到难句按 Enter 反复听 → 右 Shift 标记几句

第二天起
  └─ 收到午间/晚间提醒（若已安装）
  └─ 打开看板 → 播放「今日推荐」连播 10～15 分钟
  └─ 晚上继续看新集，系统自动记录回看与标记

持续使用
  └─ 推荐流越来越贴近你的薄弱句
  └─ 标记句自动导出到 exports/，可交给 AI 做精读分析
  └─ 看板随时续看上次进度
```

## 数据存放位置

用户数据在 `~/.english-player/`：

- `db.sqlite` — 观看记录、标记、推荐状态
- `sessions/` — 每次播放的事件日志
- `feeds/` — 每日推荐流
- `logs/` — 定时任务与连播日志

## 项目结构

```
English_player/
├── library/          # 剧集 manifest（JSON）
├── tools/            # 播放器、看板、推荐、导出等脚本
├── launchd/          # macOS 定时任务模板
├── video/            # 本地视频（不上传，需自行放置）
├── exports/          # 标记句导出（不上传，运行时生成）
├── docs/             # 项目文档（规格、设计、路线图）
├── AGENTS.md         # AI / 协作者指南
└── ARCHITECTURE.md   # 系统架构
```

完整文档索引见 [docs/README.md](docs/README.md)。

## 常用命令

```bash
# 列出剧集
python3 tools/library.py list --pool my-show

# 导入本地文件夹（MKV 自动抽 default 字幕，不复制大文件）
python3 tools/library_import.py import-dir --dir video/your-folder --pool my-show

# 手动导出标记句
python3 tools/export_marks.py --pool my-show

# 调用本机 Codex 分析已导出的标记句
python3 tools/codex_analyze_marks.py --limit 5

# 手动触发推荐刷新
python3 tools/rolling_feed.py regenerate --pool my-show

# 测试通知
python3 tools/notify_feed.py --slot noon
```

## 开发与 Git 同步

- 开发或调整文档时，记得按功能/阶段节点及时 `git commit`，避免改动堆积。
- 当天如有改动，晚上统一将本地提交同步到远端 Git 仓库（`git push`）。

## 许可

仅供个人学习使用。请自行准备拥有合法使用权的视频与字幕文件，勿将受版权保护的内容上传到公开仓库。
