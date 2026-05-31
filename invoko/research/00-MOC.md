---
title: Invoko Research · MOC
type: moc
date-created: 2026-05-31
date-updated: 2026-05-31
status: complete
tags:
  - invoko/research
  - moc
---

# Invoko Research · Map of Content

> [!info] About this research
> 本研究确认对象为 https://invoko.ai/ 上的 Invoko：一个 macOS 桌面端、语音优先、屏幕感知的 AI agent/helper。当前公开资料较少，因此本版偏向“官网与隐私页驱动”的产品/GTM v0 判断，并明确标注缺口。

## Product classification (Phase 0)

- **Funding**: 未公开 / 疑似早期团队；未找到融资、创始人、公司主体的一手披露。
- **Growth motion**: PLG beta / waitlist-download driven；当前主要入口是官网 Download for Mac 与社媒/Discord。
- **Extensibility**: Connectors / account integrations；不是插件市场型产品。官网明确提到 Gmail、Notion、Calendar、Slack、GitHub 等连接器。
- **Platform**: Desktop app / macOS；官网写明 macOS 14+，beta 期间目标为 Apple Silicon Macs。
- **Routing**: `{ funding: unknown-early-stage, motion: PLG-beta, extensibility: connectors, platform: Desktop/macOS }`

## File structure

```text
invoko/
├── research/
└── invoko-research.md
```

## Progress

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

## Recommended reading order

**Express (15 min)**
1. [[03-growth-motion]]
2. [[04-use-case-map]]
3. [[08-risks-ceiling]]

**Build intuition (60 min)**
1. [[02-timeline-business-model]]
2. [[05-extensibility-ecosystem]]
3. [[07-competitive-landscape]]
4. [[06-community-kol-network]]

## Key people

- [[Unknown founder/team]] - 未找到一手披露。
- [[Invoko]] - 官网组织名。

## Key numbers (verified vs inferred)

| Number | Status | Source |
|---|---|---|
| Price: $0 in schema.org Offer | verified from page metadata | https://invoko.ai/ |
| macOS 14+ | verified from homepage copy | https://invoko.ai/ |
| Apple Silicon target during beta | verified from FAQ JSON-LD | https://invoko.ai/ |
| Voice recordings not retained | verified from privacy page | https://invoko.ai/privacy/ |
| Screen captures not retained / processed in memory | verified from privacy page | https://invoko.ai/privacy/ |
| Downloads / active users / ARR | not found | public search and official site |

## Already-corrected facts

> [!warning]
> 用户描述“桌面端 Agent 产品”是正确方向，但官网定位不是单纯 chat app，而是“Mac desktop action layer / AI desktop helper”：它强调语音、屏幕上下文、权限、跨 app agent flow。

## Sources

### Verified (primary)
- [Invoko homepage](https://invoko.ai/)
- [Invoko privacy policy](https://invoko.ai/privacy/)
- [Invoko X profile linked from footer](https://x.com/invoko_ai)
- [Invoko TikTok profile linked from footer](https://www.tiktok.com/@invoko_ai)
- [Invoko Instagram profile linked from footer](https://www.instagram.com/invoko_ai/)
- [Invoko YouTube profile linked from footer](https://www.youtube.com/@invoko_ai)
- [Invoko Discord invite linked from footer](https://discord.gg/qc6htqDAZC)

### Failed / unreachable
- Product Hunt search page returned bot-light/JS content without useful product data.
- YouTube channel HTML did not expose subscriber/video counts in the fetched response.
- Generic web search for founders/funding produced no reliable one-source attribution during this pass.
