---
title: Use Case Map
type: research
module: 4b
date-created: 2026-05-31
date-updated: 2026-05-31
status: complete
tags:
  - invoko/research
  - use-cases
---

# 04 · Use Case Map

> [!info] One-line summary
> Invoko 的核心用例分三类：当前屏幕理解、文本/沟通改写、跨 app 后台执行。

## Use case archetypes

| Archetype | Situation | Invoko job | Activation moment |
|---|---|---|---|
| Inbox operator | 用户正在邮件/聊天里处理回复 | summarize, draft, rewrite, reply | 选中文本或打开邮件时 |
| Research skimmer | 用户在网页/PDF/文档中读资料 | summarize, explain, extract, save | 页面信息过载时 |
| Writing copilot | 用户在任意输入框中写东西 | rewrite, shorten, polish, replace selected text | 草稿卡住时 |
| Scheduler | 用户需要把上下文转成日程/待办 | schedule, save, create task | 对话或邮件里出现时间/事项 |
| Cross-app agent | 用户希望多个 app 之间搬运信息 | open targets, read allowed context, use authorized tools | 需要后台跑一段任务时 |
| Memory assistant | 用户有历史上下文/偏好 | use recent turns, saved artifacts, learned preferences | follow-up request |

## Best early ICPs

### 1. Mac-first knowledge workers

- 高频使用 Gmail/Slack/Notion/Calendar/Google Docs。
- 对 Raycast、Arc、Superhuman、Notion AI、ChatGPT desktop 这类效率工具有接受度。
- 痛点是上下文切换，而不是“不知道怎么问 AI”。

### 2. AI-native operators

- 已经习惯把任务交给 AI，但厌烦复制粘贴屏幕信息。
- 愿意授权屏幕/Accessibility，前提是隐私解释可信。

### 3. Founder/PM/marketer

- 需要跨邮件、文档、日程、任务工具快速处理信息。
- 对“后台 agent 帮我跑完”有直觉需求，但容错率低。

## Jobs-to-be-done

| Job | Current alternative | Why Invoko could win |
|---|---|---|
| 帮我回复当前邮件 | 复制到 ChatGPT / Gmail AI | 不需要复制上下文；可直接替换文本 |
| 总结当前页面 | 浏览器插件 / ChatGPT | 能结合 app/window/page/selection |
| 把信息存到工具里 | 手动复制到 Notion/Calendar/Task | 连接器 + agent flow 可减少搬运 |
| 让我边工作边说话 | Siri/Dictation/ChatGPT voice | 更贴近当前屏幕和工作 app |

## Activation quality bar

首个 aha moment 应该满足：

1. 用户不用解释当前页面。
2. Invoko 的输出能落回原工作位置。
3. 权限请求出现得合理，而不是开屏一次性索要所有权限。
4. 失败时能退回“在面板里继续输入/说话”，不让用户迷路。

## Sources

### Verified (primary)
- [Invoko homepage](https://invoko.ai/)
- [Invoko privacy policy](https://invoko.ai/privacy/)
