# 路线图

## 已完成

| 模块 | 内容 | 文档 |
|------|------|------|
| 播放 | 句级 mpv 播放、ASS 解析、进度续播 | [playback](product-specs/playback.md) |
| 看板 | Web 看板、汇总统计、播放入口、「学到的台词」出师清单 | [dashboard](product-specs/dashboard.md) |
| 推荐流 | 遗忘曲线推荐、连播、macOS 定时通知 | [recommendation-feed](product-specs/recommendation-feed.md) |

## 进行中 / 待做

| 优先级 | 项 | 说明 |
|--------|-----|------|
| P1 | 通知点击深链至看板 | 出师文案通知已指向 `?tab=progress`；其余深链待完善 |
| P2 | 多资源池 / 自动扫描目录 | 减少手动 manifest 维护 |
| P2 | 暂停过久、慢速播放等弱信号 | 拼段权重扩展 |
| P3 | 原生 App 壳 | 替代 stdlib HTTP 看板 |
| P3 | 个性化遗忘曲线参数 | 基于历史拟合 |
| P3 | 推送后 HTML 摘要页 | 可选 |

## 非目标（持续）

- 背单词 / SRS 界面
- 在线流媒体 / DRM
- 协同过滤 / 跨用户推荐
- 自动过滤片头字幕

技术债跟踪见 [exec-plans/tech-debt-tracker.md](exec-plans/tech-debt-tracker.md)。
