# 产品规格 · 索引

按需跳转各模块。每个模块含 **产品规格**（做什么）与 **技术文档**（怎么做）两份文档。

## 模块一览

| 模块 | 状态 | 产品规格 | 技术文档 |
|------|------|----------|----------|
| 看板 | 已实现 | [dashboard.md](dashboard.md) | [../tech-docs/dashboard.md](../tech-docs/dashboard.md) |
| 资源配对 | 原型 | [resource-pairing.md](resource-pairing.md)（单一拖放区 · 自动配对 PRD） | `tools/library_import.py` |
| 播放 | 已实现 | [playback.md](playback.md) | [../tech-docs/playback.md](../tech-docs/playback.md) |
| 推荐流 | 已实现 | [recommendation-feed.md](recommendation-feed.md) | [../tech-docs/recommendation-feed.md](../tech-docs/recommendation-feed.md) |

术语：[复习点位 vs 推荐视频](../terminology.md)

## 横切文档

| 文档 | 说明 |
|------|------|
| [new-user-onboarding.md](new-user-onboarding.md) | 新用户从配置到每日使用的旅程 |
| [consumer-onboarding.md](consumer-onboarding.md) | 面向正式用户的产品化 onboarding 与资源导入方案 |
| [../core-beliefs.md](../core-beliefs.md) | 产品定位与学习哲学 |
| [../PRODUCT_SENSE.md](../PRODUCT_SENSE.md) | 产品边界与决策原则 |

## 关键入口

| 用途 | 命令 |
|------|------|
| 建索引 | `python3 tools/library.py index` |
| 剧集列表 | `python3 tools/library.py list` |
| 打开看板 | `python3 tools/dashboard.py` |
| 播放某集 | `python3 tools/play.py --episode N` |
| 播放推荐全部 | `python3 tools/play_feed.py --slot noon\|evening` |
| 导出重要句 | `python3 tools/export_marks.py` |
| 安装定时提醒 | `tools/install_reminders.sh` |

## 尚未实现

见 [../PLANS.md](../PLANS.md)。
