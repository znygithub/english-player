# 新用户上手

从第一次配置到形成每日习惯的用户旅程。

## 前置条件

- macOS（推荐）
- Python 3.10+、[mpv](https://mpv.io/)、可选 [ffmpeg/ffprobe](https://ffmpeg.org/)

## 第一天

```
配置视频库
  └─ **方式 A（推荐 · 主路径）**：[资源配对 Tab](resource-pairing.md)（`/?tab=pair`）
       把视频、字幕、文件夹或 `.zip` / `.rar` 拖进**同一个框**，自动分类左右栏、自动配对，确认后导入
       详见 [resource-pairing.md](resource-pairing.md)；`.rar` 需本机安装 unar（`brew install unar`）
  └─ 方式 B（手动）：视频 + ASS 字幕放入 `video/`，创建 `library/<pool-id>.json`
  └─ python3 tools/library.py index --pool <pool-id>

首次观看
  └─ python3 tools/play.py --pool <pool-id> --episode 1
  └─ Enter / ← 重听难句 · 连按 2 次跳上一句 · → 下一句 · M 标记重要句

可选
  └─ python3 tools/dashboard.py 查看看板
  └─ bash tools/install_reminders.sh 安装午间/晚间提醒
```

## 第二天起

```
收到提醒（若已安装 launchd）
  └─ 打开看板 → 今日推荐 Tab
  └─ 「开始复习 / 复习」连播 10～15 分钟复习

继续输入
  └─ 晚上看新集，系统自动记录回看与标记
  └─ 推荐流越来越贴近薄弱句
```

## 持续使用

- 标记句自动导出到 `exports/important_sentences.md`，可交给 AI 精读
- 看板随时续看上次进度
- 今日推荐按每日目标生成内部队列；调整目标会重排，主按钮继续从第一条未播视频开始

## 常见卡点

| 问题 | 处理 |
|------|------|
| 右 Shift 无法标记 | 系统设置 → 辅助功能 → 授权 Python；或改用 M 键 |
| 看板打不开 | 确认 `dashboard.py` 进程在运行；检查端口 8765 |
| 无推荐片段 | 先看一两集并按 M / Enter / ← 产生重点句子；冷启动不展示假推荐 |
| 视频不上传 | `video/` 仅本地使用，勿提交到公开仓库 |

完整命令见 [README.md](../../README.md)。
