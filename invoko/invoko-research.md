---
title: Invoko Research
type: full-document
date: 2026-05-31
tags: [invoko/research, full-doc]
---

# Invoko Research


## Invoko Research · Map of Content

> [!info] About this research
> 本研究确认对象为 https://invoko.ai/ 上的 Invoko：一个 macOS 桌面端、语音优先、屏幕感知的 AI agent/helper。当前公开资料较少，因此本版偏向“官网与隐私页驱动”的产品/GTM v0 判断，并明确标注缺口。

### Product classification (Phase 0)

- **Funding**: 未公开 / 疑似早期团队；未找到融资、创始人、公司主体的一手披露。
- **Growth motion**: PLG beta / waitlist-download driven；当前主要入口是官网 Download for Mac 与社媒/Discord。
- **Extensibility**: Connectors / account integrations；不是插件市场型产品。官网明确提到 Gmail、Notion、Calendar、Slack、GitHub 等连接器。
- **Platform**: Desktop app / macOS；官网写明 macOS 14+，beta 期间目标为 Apple Silicon Macs。
- **Routing**: `{ funding: unknown-early-stage, motion: PLG-beta, extensibility: connectors, platform: Desktop/macOS }`

### File structure

```text
invoko/
├── research/
└── invoko-research.md
```

### Progress

| Module | Status | File |
|---|---:|---|
| 1 · Founders & Philosophy | done, data-sparse | [[01-founders-philosophy]] |
| 2-3 · Timeline & Business Model | done, data-sparse | [[02-timeline-business-model]] |
| 4 · PLG Beta Growth Motion | done | [[03-growth-motion]] |
| 4b · Use Case Map | done | [[04-use-case-map]] |
| 5 · Connectors & Ecosystem | done | [[05-extensibility-ecosystem]] |
| 6 · Community & KOL Network | done, data-sparse | [[06-community-kol-network]] |
| 7 · Competitive Landscape | done | [[07-competitive-landscape]] |
| 8 · Risks & Ceiling | done | [[08-risks-ceiling]] |

### Recommended reading order

**Express (15 min)**
1. [[03-growth-motion]]
2. [[04-use-case-map]]
3. [[08-risks-ceiling]]

**Build intuition (60 min)**
1. [[02-timeline-business-model]]
2. [[05-extensibility-ecosystem]]
3. [[07-competitive-landscape]]
4. [[06-community-kol-network]]

### Key people

- [[Unknown founder/team]] - 未找到一手披露。
- [[Invoko]] - 官网组织名。

### Key numbers (verified vs inferred)

| Number | Status | Source |
|---|---|---|
| Price: $0 in schema.org Offer | verified from page metadata | https://invoko.ai/ |
| macOS 14+ | verified from homepage copy | https://invoko.ai/ |
| Apple Silicon target during beta | verified from FAQ JSON-LD | https://invoko.ai/ |
| Voice recordings not retained | verified from privacy page | https://invoko.ai/privacy/ |
| Screen captures not retained / processed in memory | verified from privacy page | https://invoko.ai/privacy/ |
| Downloads / active users / ARR | not found | public search and official site |

### Already-corrected facts

> [!warning]
> 用户描述“桌面端 Agent 产品”是正确方向，但官网定位不是单纯 chat app，而是“Mac desktop action layer / AI desktop helper”：它强调语音、屏幕上下文、权限、跨 app agent flow。

### Sources

#### Verified (primary)
- [Invoko homepage](https://invoko.ai/)
- [Invoko privacy policy](https://invoko.ai/privacy/)
- [Invoko X profile linked from footer](https://x.com/invoko_ai)
- [Invoko TikTok profile linked from footer](https://www.tiktok.com/@invoko_ai)
- [Invoko Instagram profile linked from footer](https://www.instagram.com/invoko_ai/)
- [Invoko YouTube profile linked from footer](https://www.youtube.com/@invoko_ai)
- [Invoko Discord invite linked from footer](https://discord.gg/qc6htqDAZC)

#### Failed / unreachable
- Product Hunt search page returned bot-light/JS content without useful product data.
- YouTube channel HTML did not expose subscriber/video counts in the fetched response.
- Generic web search for founders/funding produced no reliable one-source attribution during this pass.

---


## 01 · Founders & Philosophy

> [!info] One-line summary
> Invoko 的公开哲学不是“聊天机器人”，而是“在用户当前 Mac 工作上下文旁边出现、经许可读取屏幕、经许可执行跨 app 动作”的桌面行动层。

### Founder profiles

#### [[Unknown founder/team]] · product team

- 未在官网、隐私页、页脚社媒链接中找到创始人/CEO/公司主体的一手介绍。
- 官网组织 JSON-LD 仅列出组织名 `Invoko`、官网 URL、logo 与联系邮箱 `hey@invoko.ai`。
- 因缺少创始人访谈，本模块不把产品文案误写成创始人哲学；以下只提炼“产品公开立场”。

> [!warning] Founder gap
> 未找到创始人姓名、融资主体、公司注册名、团队所在地的一手来源。后续需要 LinkedIn、X 创始人账号、工商/公司注册或官方 launch post 补证。

### Philosophy

#### Principle 1: 从 chat 转向 screen-context action

> [!quote]
> "Invoko lives on your desktop, understands the work in front of you, and helps you reply, summarize, rewrite, schedule, save, or run background tasks." — [Invoko homepage](https://invoko.ai/)

这句话把定位从“和 AI 聊天”推向“AI 贴在当前工作流旁边”。增长含义是：价值主张应围绕节省上下文切换，而不是模型能力。

#### Principle 2: 语音优先，但不是 always listening

> [!quote]
> "No. Invoko starts when you invoke it with a shortcut, tap, or request." — [Invoko FAQ](https://invoko.ai/)

桌面 agent 最大的心理阻力是监听和窥屏。Invoko 把触发条件写在 FAQ 中，说明隐私解释本身就是 onboarding 的一部分。

#### Principle 3: 屏幕感知必须按需、最小化

> [!quote]
> "Invoko can use the current app, window title, page URL, selected text, focused field, and a screenshot when the task needs it." — [Invoko FAQ](https://invoko.ai/)

这体现了“足够上下文”而不是“全量桌面记忆”的策略。它对高频轻任务有利，但也要求权限文案极清楚。

#### Principle 4: 短任务留在面板，长任务进入 agent flow

> [!quote]
> "Some actions answer in-panel, some replace selected text, and longer tasks can move into the agent flow." — [Invoko FAQ](https://invoko.ai/)

产品把交互拆成三层：面板回答、文本替换、后台代理。这个层级有助于避免所有任务都被迫进入沉重的 agent UI。

#### Principle 5: 连接器增强，而非上手前置条件

> [!quote]
> "Core voice, screen, reply, and writing flows work without connected accounts." — [Invoko FAQ](https://invoko.ai/)

这对 PLG 很重要：用户可以先在本地屏幕和写作场景获得价值，再逐步授权 Gmail、Notion、Calendar、Slack、GitHub。

#### Principle 6: 本地数据与权限优先

> [!quote]
> "Voice recordings are deleted after transcription." — [Invoko privacy policy](https://invoko.ai/privacy/)

隐私页反复强调语音、屏幕截图和本地历史的处理方式。对桌面 agent 来说，这不是合规附件，而是信任门槛。

### Key open questions

1. 创始团队是谁？是否有既往 AI agent、桌面自动化、语音产品经验？
2. 模型层是自研、聚合还是纯调用 OpenAI/Anthropic 等第三方？
3. 当前 Download for Mac 对应的是公开 beta、私测安装包，还是 waitlist 后分发？
4. 收费计划是否已上线？官网 schema 写 price 为 0，但页内有 Pricing 导航。

### Sources

#### Verified (primary)
- [Invoko homepage](https://invoko.ai/)
- [Invoko privacy policy](https://invoko.ai/privacy/)

#### Failed / unreachable
- 未找到创始人一手访谈、融资公告、launch post。

---


## 02 · Timeline & Business Model

> [!info] One-line summary
> Invoko 目前公开状态像早期 beta：官网可下载 Mac 版，标价元数据为 $0，但没有公开可核实的用户数、收入、融资或完整价格表。

### Timeline

| Date | Event | Confidence | Source |
|---|---|---:|---|
| 2026-05-24 | 官网 demo video URL 带有 `v=20260524-context-placement`，说明当日或附近更新过上下文放置演示素材 | low | homepage HTML asset URL |
| 2026-05-31 | 官网公开定位为 “AI Helper for Your Mac Screen”，提供 Download for Mac CTA | high | https://invoko.ai/ |
| 2026-05-31 | 隐私页公开描述 voice-first、screen-aware desktop assistant 的数据路径 | high | https://invoko.ai/privacy/ |

> [!warning] Timeline gap
> 未找到公开 launch 日期、版本 changelog、Product Hunt launch、App Store listing 或 GitHub release。时间线只能从官网当前状态和静态资源命名推断，不能当作公司历史事实。

### Product state

- 平台：macOS desktop app。
- 系统要求：官网 CTA 下写 `macOS 14+`。
- Beta 支持：FAQ 写明 beta 期间目标为 Apple Silicon Macs，Intel Mac 支持取决于下载选项。
- 主要能力：语音触发、屏幕上下文、action cards、文本替换、后台 agent flow、账号连接器。

### Business model

| Plan / price | Status | Notes |
|---|---|---|
| $0 | verified in JSON-LD Offer | 官网 schema.org `offers.price` 为 `0`，但这可能只是 beta/free download 元数据 |
| Paid plan | unknown | 官网有 Pricing 锚点和 Stripe 相关隐私条款，但未在抓取内容中得到明确价格矩阵 |

#### Revenue model inference

最可能路径是 freemium 或 beta free → usage/subscription：

```text
Estimated active users/downloads: not found
× Paid conversion: unknown
× ARPPU: unknown
= ARR: not estimable from public data
```

> [!warning] No ARR model
> 没有下载量、活跃用户、价格、团队规模或融资披露时，不应硬估 ARR。此处只能记录“可能会走订阅 + usage/model cost 控制”的商业模型假设。

### Cost structure inference

- 模型 API 成本：隐私页称会使用 OpenAI、Anthropic 或类似 provider，相关输入会送往这些 API。
- 桌面端工程成本：macOS 权限、Accessibility、屏幕上下文、后台执行和稳定性都会带来较高端侧工程成本。
- 隐私/安全成本：语音、屏幕、账号连接器意味着需要持续投入权限设计、日志脱敏、错误监控和数据删除流程。

### Quantitative snapshot

| Metric | Result |
|---|---|
| App Store ratings | 未找到公开 listing |
| Google Play ratings | 不适用，当前是 Mac desktop |
| Download count | 未找到 |
| Search/social volume | 未能可靠获取 |
| Discord size | 邀请链接存在，成员数未抓到 |

### Sources

#### Verified (primary)
- [Invoko homepage](https://invoko.ai/)
- [Invoko privacy policy](https://invoko.ai/privacy/)

#### Failed / unreachable
- Product Hunt search no useful structured data.
- YouTube channel fetch did not expose subscriber count.
- 未找到 Apple App Store / Setapp / GitHub release listing。

---


## 03 · PLG Beta Growth Motion

> [!info] One-line summary
> Invoko 的增长钩子不是“更强模型”，而是把 Mac 上的真实工作瞬间包装成可演示、可分享、可授权的桌面动作。

### Growth motion hypothesis

Invoko 适合走早期 PLG：用户从官网下载 Mac app，先用语音 + 屏幕上下文完成 reply、rewrite、summarize、schedule 等轻任务，再逐步授权账号连接器和后台 agent。

#### Wedge: screen-aware micro-actions

官网高频出现的动词是 reply、summarize、rewrite、schedule、save、extract、capture、search、check。这些不是宏大自动化，而是工作流里很容易被视频演示的短动作。

> [!important]
> 早期增长素材应围绕“打开某个真实工作页面，Invoko 不需要你复述上下文，就能给出下一步”来做，而不是泛泛展示聊天框。

### Natural channels for desktop AI

| Channel | Fit | Why |
|---|---:|---|
| X / short demo videos | high | 页脚已链接 X；桌面 agent 的价值适合 10-30 秒演示 |
| TikTok / Instagram / YouTube Shorts | high | 页脚已链接，对“Mac productivity hack”人群适配 |
| Discord | medium-high | 页脚有 Discord invite；适合作为 beta feedback 和 power-user 社群 |
| SEO | medium | 官网关键词覆盖 Mac AI assistant、screen-aware AI、AI agent for Mac，但内容页较少 |
| Product Hunt / Hacker News | medium | 适合 launch spike，但当前未找到可靠公开页面 |
| Paid ads | low-medium | 信任门槛高，冷启动广告不如 demo/KOL 更有效 |

### Paid acquisition signals

未找到 Meta Ad Library、Google Ads Transparency、TikTok Ads 中可核实的投放数据。对早期 Mac agent 来说，这并不意外；更可能是创始团队/产品账号通过演示视频、KOL 试用、Discord beta 来获客。

### SEO baseline

官网已经设置：

- Title: `Invoko — AI Helper for Your Mac Screen`
- Description: `Invoko lives on your desktop...`
- Keywords: `Mac AI assistant`, `desktop action layer`, `screen-aware AI`, `AI agent for Mac`

> [!tip]
> 如果要做增长，SEO 可以从 programmatic/用例页开始：`AI reply assistant for Mac`, `screen aware AI assistant`, `voice AI for Mac`, `AI assistant for Gmail on Mac`, `AI agent for Notion/GitHub/Calendar`。

### Conversion funnel

1. **Awareness**: demo video/social post shows Invoko beside active app.
2. **Landing**: homepage explains desktop helper + privacy.
3. **Activation**: Download for Mac; first successful reply/rewrite/summarize.
4. **Trust expansion**: user grants microphone, screen access, accessibility, then account connectors.
5. **Retention**: memory, saved artifacts, task history, learned preferences.
6. **Monetization**: likely subscription/usage after beta once repeated workflows are proven.

### Growth constraints

- 权限解释太长会损耗转化，太短会损耗信任。
- 只展示“能看屏幕”会让用户焦虑；必须同时展示“何时不看、何时删除、如何关闭”。
- 如果 demo 过于理想化，用户首次失败会迅速流失。

### Sources

#### Verified (primary)
- [Invoko homepage](https://invoko.ai/)
- [Invoko privacy policy](https://invoko.ai/privacy/)
- [Invoko X profile linked from footer](https://x.com/invoko_ai)
- [Invoko TikTok profile linked from footer](https://www.tiktok.com/@invoko_ai)
- [Invoko Instagram profile linked from footer](https://www.instagram.com/invoko_ai/)
- [Invoko YouTube profile linked from footer](https://www.youtube.com/@invoko_ai)
- [Invoko Discord invite linked from footer](https://discord.gg/qc6htqDAZC)

---


## 04 · Use Case Map

> [!info] One-line summary
> Invoko 的核心用例分三类：当前屏幕理解、文本/沟通改写、跨 app 后台执行。

### Use case archetypes

| Archetype | Situation | Invoko job | Activation moment |
|---|---|---|---|
| Inbox operator | 用户正在邮件/聊天里处理回复 | summarize, draft, rewrite, reply | 选中文本或打开邮件时 |
| Research skimmer | 用户在网页/PDF/文档中读资料 | summarize, explain, extract, save | 页面信息过载时 |
| Writing copilot | 用户在任意输入框中写东西 | rewrite, shorten, polish, replace selected text | 草稿卡住时 |
| Scheduler | 用户需要把上下文转成日程/待办 | schedule, save, create task | 对话或邮件里出现时间/事项 |
| Cross-app agent | 用户希望多个 app 之间搬运信息 | open targets, read allowed context, use authorized tools | 需要后台跑一段任务时 |
| Memory assistant | 用户有历史上下文/偏好 | use recent turns, saved artifacts, learned preferences | follow-up request |

### Best early ICPs

#### 1. Mac-first knowledge workers

- 高频使用 Gmail/Slack/Notion/Calendar/Google Docs。
- 对 Raycast、Arc、Superhuman、Notion AI、ChatGPT desktop 这类效率工具有接受度。
- 痛点是上下文切换，而不是“不知道怎么问 AI”。

#### 2. AI-native operators

- 已经习惯把任务交给 AI，但厌烦复制粘贴屏幕信息。
- 愿意授权屏幕/Accessibility，前提是隐私解释可信。

#### 3. Founder/PM/marketer

- 需要跨邮件、文档、日程、任务工具快速处理信息。
- 对“后台 agent 帮我跑完”有直觉需求，但容错率低。

### Jobs-to-be-done

| Job | Current alternative | Why Invoko could win |
|---|---|---|
| 帮我回复当前邮件 | 复制到 ChatGPT / Gmail AI | 不需要复制上下文；可直接替换文本 |
| 总结当前页面 | 浏览器插件 / ChatGPT | 能结合 app/window/page/selection |
| 把信息存到工具里 | 手动复制到 Notion/Calendar/Task | 连接器 + agent flow 可减少搬运 |
| 让我边工作边说话 | Siri/Dictation/ChatGPT voice | 更贴近当前屏幕和工作 app |

### Activation quality bar

首个 aha moment 应该满足：

1. 用户不用解释当前页面。
2. Invoko 的输出能落回原工作位置。
3. 权限请求出现得合理，而不是开屏一次性索要所有权限。
4. 失败时能退回“在面板里继续输入/说话”，不让用户迷路。

### Sources

#### Verified (primary)
- [Invoko homepage](https://invoko.ai/)
- [Invoko privacy policy](https://invoko.ai/privacy/)

---


## 05 · Connectors & Ecosystem

> [!info] One-line summary
> Invoko 当前不是插件生态产品，而是连接器驱动的桌面 action layer；生态价值取决于它能否安全地连接用户最常用的工作 app。

### Connector surface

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

### Ecosystem shape

| Layer | Product role |
|---|---|
| macOS permissions | microphone, screen access, accessibility |
| Current context | app, window title, URL, selected text, focused field, screenshot |
| Account connectors | deeper actions in work tools |
| Agent flow | longer tasks across apps |
| Memory/artifacts | recent turns, task history, saved context, learned preferences |

### Developer ecosystem status

未找到 API、SDK、plugin marketplace、MCP server 或 developer docs。当前更像 closed product integration，而不是开放平台。

### Strategic implication

Invoko 的生态护城河不是“插件数量”，而是：

1. 端侧权限和上下文读取的稳定性。
2. 对主流 work apps 的动作覆盖深度。
3. 授权前后的用户信任。
4. 每个 connector 是否能带来明确重复使用场景。

### Sources

#### Verified (primary)
- [Invoko homepage](https://invoko.ai/)
- [Invoko privacy policy](https://invoko.ai/privacy/)

---


## 06 · Community & KOL Network

> [!info] One-line summary
> Invoko 已经搭好典型 beta 社群入口：X、TikTok、Instagram、YouTube、Discord；但公开规模数据本次没有可靠抓到。

### Official community surfaces

| Surface | URL | Role |
|---|---|---|
| X | https://x.com/invoko_ai | launch updates, demo clips, founder/product voice |
| TikTok | https://www.tiktok.com/@invoko_ai | short-form demo / productivity hacks |
| Instagram | https://www.instagram.com/invoko_ai/ | visual brand + short-form |
| YouTube | https://www.youtube.com/@invoko_ai | longer demos / tutorials |
| Discord | https://discord.gg/qc6htqDAZC | beta feedback / support / community |

### Likely KOL categories

| Category | Why relevant | Example angle |
|---|---|---|
| Mac productivity creators | Audience already buys workflow tools | "AI helper that sees your Mac screen when invoked" |
| AI agents / automation creators | Care about agent capability | "background agent across apps, but permission-gated" |
| Founder/operator creators | High email/docs/calendar load | "reply/summarize/schedule without copy-paste" |
| Privacy-conscious Mac creators | Trust bottleneck is central | "screen-aware AI without always watching" |

### Community strategy read

Invoko 的社群入口说明团队知道这是一个需要“演示 + 解释 + 信任”的品类。Discord 对 beta 阶段尤其重要，因为桌面 agent 的 bug 和失败案例强依赖用户环境：macOS 版本、权限状态、app 组合、语言、输入法和屏幕内容都可能影响体验。

### Data gaps

- X follower count: 未抓到。
- TikTok follower/video metrics: 未抓到。
- YouTube subscriber/video counts: 页面 fetch 无结构化结果。
- Discord member count: 邀请页未抓取到。

### Sources

#### Verified (primary)
- [Invoko homepage footer links](https://invoko.ai/)
- [Invoko X](https://x.com/invoko_ai)
- [Invoko TikTok](https://www.tiktok.com/@invoko_ai)
- [Invoko Instagram](https://www.instagram.com/invoko_ai/)
- [Invoko YouTube](https://www.youtube.com/@invoko_ai)
- [Invoko Discord invite](https://discord.gg/qc6htqDAZC)

---


## 07 · Competitive Landscape

> [!info] One-line summary
> Invoko 位于 Mac 桌面 AI assistant、屏幕感知 agent、工作流启动器和 app 内置 AI 的交叉点，竞争不是单一产品，而是用户是否愿意多装一个权限很深的桌面层。

### Competitor map

| Competitor type | Examples | Threat | Invoko differentiation |
|---|---|---:|---|
| General AI desktop apps | ChatGPT desktop, Claude desktop | high | Invoko 更强调当前屏幕、action cards、跨 app 后台任务 |
| Mac launchers / automation | Raycast, Alfred, Shortcuts | high | Invoko 用自然语音和屏幕上下文降低配置成本 |
| Browser AI assistants | Arc/Perplexity-style browser assistants, extensions | medium | Invoko 不限浏览器页面，覆盖 Mac app |
| App-native AI | Gmail/Docs/Notion/Slack/GitHub Copilot | high | Invoko 跨工具，但 app-native 有分发和权限优势 |
| Agent platforms | OpenAI Operator/ChatGPT agent, Claude Computer Use-like flows | medium-high | Invoko 的优势在本地 Mac 常驻和轻交互 |
| Meeting/voice assistants | Granola, Superwhisper, Wispr Flow | medium | Invoko 不止语音输入/会议，而是屏幕动作层 |

### Positioning axis

| Axis | Low end | High end | Invoko position |
|---|---|---|---|
| Scope | single app | whole desktop | whole desktop |
| Interaction | typed chat | voice + screen + action | voice-first + screen-aware |
| Autonomy | answer only | background agent | staged: panel → replace → agent flow |
| Trust burden | low | high | high, mitigated by privacy messaging |

### Why this category is hard

桌面端 agent 同时要赢过三件事：

1. 用户已经在用的通用 AI 桌面 app。
2. macOS 自带能力和成熟 launcher。
3. 各工作 app 自己的 AI 功能。

Invoko 的机会在“跨 app 上下文 + 低摩擦语音触发 + 可直接落回当前工作表面”。如果不能把这些动作做得比复制粘贴进 ChatGPT 明显更快，它会被通用 AI app 吞掉。

### Competitive growth implication

- 不要正面说“比 ChatGPT 更聪明”；要说“你不用描述当前屏幕”。
- 不要先卖全自动 agent；先卖 reply/rewrite/summarize 等低风险动作。
- 对 Raycast/Alfred 用户，强调自然语言和屏幕上下文；对 ChatGPT desktop 用户，强调落回原 app 和授权工具动作。

### Sources

#### Verified (primary for Invoko)
- [Invoko homepage](https://invoko.ai/)
- [Invoko privacy policy](https://invoko.ai/privacy/)

#### Secondary / category knowledge
- Competitor set is category inference from widely known products; this pass did not fetch each competitor's current pages.

---


## 08 · Risks & Ceiling

> [!info] One-line summary
> Invoko 的最大风险不是“模型不够强”，而是桌面权限信任、首次成功率、跨 app 稳定性和平台/大厂夹击。

### Core risks

| Risk | Severity | Evidence / signal | Mitigation |
|---|---:|---|---|
| Privacy trust barrier | high | 产品需要 microphone、screen context、accessibility、connectors | 权限分阶段、强本地处理叙事、可审计日志 |
| First-run permission drop-off | high | 官网和隐私页花大量篇幅解释权限，说明这是关键阻力 | 只在用例需要时请求权限 |
| Agent unreliability | high | 跨 app 打开目标、读取上下文、使用授权工具天然脆弱 | 先做好短任务和可恢复失败 |
| Platform dependency | high | macOS Accessibility / screen permissions / Apple Silicon beta | 维持 Apple 生态合规，避免被系统更新打断 |
| App-native AI squeeze | high | Gmail/Notion/Slack/GitHub 等都可内置 AI | 聚焦跨 app 工作流而非单 app 功能 |
| Model cost / latency | medium | 隐私页提到使用 OpenAI、Anthropic 等 provider | 对轻任务做路由、缓存、模型分层 |
| Founder/company opacity | medium | 未找到创始人/融资/团队信息 | 增加 about/launch/founder story 以建立信任 |

### Ceiling

Invoko 的天花板取决于它能否从“AI 小助手”变成“Mac 上的工作动作层”。如果它只能做改写和总结，天花板会被 ChatGPT desktop、Claude desktop、app-native AI 压低；如果它能稳定完成跨 app 的授权动作，并让用户相信它不会乱看乱存，天花板会接近新一代 Raycast/automation layer。

### Kill zones

1. **Apple/Siri/Shortcuts 系统级整合**：系统权限和分发优势极强。
2. **OpenAI/Anthropic desktop agents**：模型心智与账号优势强。
3. **Raycast/launcher AI evolution**：Mac power users 已有启动器习惯。
4. **App-native AI**：单 app 内任务由原生 AI 接管。

### What to monitor

- 官网是否从 beta/free 转为明确价格页。
- 是否发布创始人/launch story。
- Discord 活跃度和用户反馈主题。
- 是否出现 API/SDK/MCP 或插件生态。
- 是否有 app store / Setapp / Product Hunt 等分发节点。
- 社媒 demo 是否持续更新，是否出现用户自发分享。

### Sources

#### Verified (primary)
- [Invoko homepage](https://invoko.ai/)
- [Invoko privacy policy](https://invoko.ai/privacy/)

---
