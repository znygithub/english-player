---
title: Connectors & Ecosystem
type: research
module: 5
date-created: 2026-05-31
date-updated: 2026-05-31
status: complete
tags:
  - invoko/research
  - ecosystem
  - connectors
---

# 05 · Connectors & Ecosystem

> [!info] One-line summary
> Invoko 当前不是插件生态产品，而是连接器驱动的桌面 action layer；生态价值取决于它能否安全地连接用户最常用的工作 app。

## Connector surface

官网 FAQ 明确点名：

- Gmail
- Notion
- Calendar
- Slack
- GitHub

页面静态资源/图标还出现：

- Chrome
- YouTube
- Google Drive
- Google Docs
- Google Sheets
- Figma
- Discord
- Linear

> [!warning]
> 图标出现不等于官方深度集成。严格表述应为“官网视觉/预加载资源中出现这些 app 图标”，只有 FAQ 中 Gmail、Notion、Calendar、Slack、GitHub 被明确作为 account connectors 提及。

## Ecosystem shape

| Layer | Product role |
|---|---|
| macOS permissions | microphone, screen access, accessibility |
| Current context | app, window title, URL, selected text, focused field, screenshot |
| Account connectors | deeper actions in work tools |
| Agent flow | longer tasks across apps |
| Memory/artifacts | recent turns, task history, saved context, learned preferences |

## Developer ecosystem status

未找到 API、SDK、plugin marketplace、MCP server 或 developer docs。当前更像 closed product integration，而不是开放平台。

## Strategic implication

Invoko 的生态护城河不是“插件数量”，而是：

1. 端侧权限和上下文读取的稳定性。
2. 对主流 work apps 的动作覆盖深度。
3. 授权前后的用户信任。
4. 每个 connector 是否能带来明确重复使用场景。

## Sources

### Verified (primary)
- [Invoko homepage](https://invoko.ai/)
- [Invoko privacy policy](https://invoko.ai/privacy/)
