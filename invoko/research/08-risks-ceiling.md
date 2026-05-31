---
title: Risks & Ceiling
type: research
module: 8
date-created: 2026-05-31
date-updated: 2026-05-31
status: complete
tags:
  - invoko/research
  - risks
---

# 08 · Risks & Ceiling

> [!info] One-line summary
> Invoko 的最大风险不是“模型不够强”，而是桌面权限信任、首次成功率、跨 app 稳定性和平台/大厂夹击。

## Core risks

| Risk | Severity | Evidence / signal | Mitigation |
|---|---:|---|---|
| Privacy trust barrier | high | 产品需要 microphone、screen context、accessibility、connectors | 权限分阶段、强本地处理叙事、可审计日志 |
| First-run permission drop-off | high | 官网和隐私页花大量篇幅解释权限，说明这是关键阻力 | 只在用例需要时请求权限 |
| Agent unreliability | high | 跨 app 打开目标、读取上下文、使用授权工具天然脆弱 | 先做好短任务和可恢复失败 |
| Platform dependency | high | macOS Accessibility / screen permissions / Apple Silicon beta | 维持 Apple 生态合规，避免被系统更新打断 |
| App-native AI squeeze | high | Gmail/Notion/Slack/GitHub 等都可内置 AI | 聚焦跨 app 工作流而非单 app 功能 |
| Model cost / latency | medium | 隐私页提到使用 OpenAI、Anthropic 等 provider | 对轻任务做路由、缓存、模型分层 |
| Founder/company opacity | medium | 未找到创始人/融资/团队信息 | 增加 about/launch/founder story 以建立信任 |

## Ceiling

Invoko 的天花板取决于它能否从“AI 小助手”变成“Mac 上的工作动作层”。如果它只能做改写和总结，天花板会被 ChatGPT desktop、Claude desktop、app-native AI 压低；如果它能稳定完成跨 app 的授权动作，并让用户相信它不会乱看乱存，天花板会接近新一代 Raycast/automation layer。

## Kill zones

1. **Apple/Siri/Shortcuts 系统级整合**：系统权限和分发优势极强。
2. **OpenAI/Anthropic desktop agents**：模型心智与账号优势强。
3. **Raycast/launcher AI evolution**：Mac power users 已有启动器习惯。
4. **App-native AI**：单 app 内任务由原生 AI 接管。

## What to monitor

- 官网是否从 beta/free 转为明确价格页。
- 是否发布创始人/launch story。
- Discord 活跃度和用户反馈主题。
- 是否出现 API/SDK/MCP 或插件生态。
- 是否有 app store / Setapp / Product Hunt 等分发节点。
- 社媒 demo 是否持续更新，是否出现用户自发分享。

## Sources

### Verified (primary)
- [Invoko homepage](https://invoko.ai/)
- [Invoko privacy policy](https://invoko.ai/privacy/)
