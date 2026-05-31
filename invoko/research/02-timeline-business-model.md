---
title: Timeline & Business Model
type: research
module: 2-3
date-created: 2026-05-31
date-updated: 2026-05-31
status: complete
tags:
  - invoko/research
  - timeline
  - business-model
---

# 02 · Timeline & Business Model

> [!info] One-line summary
> Invoko 目前公开状态像早期 beta：官网可下载 Mac 版，标价元数据为 $0，但没有公开可核实的用户数、收入、融资或完整价格表。

## Timeline

| Date | Event | Confidence | Source |
|---|---|---:|---|
| 2026-05-24 | 官网 demo video URL 带有 `v=20260524-context-placement`，说明当日或附近更新过上下文放置演示素材 | low | homepage HTML asset URL |
| 2026-05-31 | 官网公开定位为 “AI Helper for Your Mac Screen”，提供 Download for Mac CTA | high | https://invoko.ai/ |
| 2026-05-31 | 隐私页公开描述 voice-first、screen-aware desktop assistant 的数据路径 | high | https://invoko.ai/privacy/ |

> [!warning] Timeline gap
> 未找到公开 launch 日期、版本 changelog、Product Hunt launch、App Store listing 或 GitHub release。时间线只能从官网当前状态和静态资源命名推断，不能当作公司历史事实。

## Product state

- 平台：macOS desktop app。
- 系统要求：官网 CTA 下写 `macOS 14+`。
- Beta 支持：FAQ 写明 beta 期间目标为 Apple Silicon Macs，Intel Mac 支持取决于下载选项。
- 主要能力：语音触发、屏幕上下文、action cards、文本替换、后台 agent flow、账号连接器。

## Business model

| Plan / price | Status | Notes |
|---|---|---|
| $0 | verified in JSON-LD Offer | 官网 schema.org `offers.price` 为 `0`，但这可能只是 beta/free download 元数据 |
| Paid plan | unknown | 官网有 Pricing 锚点和 Stripe 相关隐私条款，但未在抓取内容中得到明确价格矩阵 |

### Revenue model inference

最可能路径是 freemium 或 beta free → usage/subscription：

```text
Estimated active users/downloads: not found
× Paid conversion: unknown
× ARPPU: unknown
= ARR: not estimable from public data
```

> [!warning] No ARR model
> 没有下载量、活跃用户、价格、团队规模或融资披露时，不应硬估 ARR。此处只能记录“可能会走订阅 + usage/model cost 控制”的商业模型假设。

## Cost structure inference

- 模型 API 成本：隐私页称会使用 OpenAI、Anthropic 或类似 provider，相关输入会送往这些 API。
- 桌面端工程成本：macOS 权限、Accessibility、屏幕上下文、后台执行和稳定性都会带来较高端侧工程成本。
- 隐私/安全成本：语音、屏幕、账号连接器意味着需要持续投入权限设计、日志脱敏、错误监控和数据删除流程。

## Quantitative snapshot

| Metric | Result |
|---|---|
| App Store ratings | 未找到公开 listing |
| Google Play ratings | 不适用，当前是 Mac desktop |
| Download count | 未找到 |
| Search/social volume | 未能可靠获取 |
| Discord size | 邀请链接存在，成员数未抓到 |

## Sources

### Verified (primary)
- [Invoko homepage](https://invoko.ai/)
- [Invoko privacy policy](https://invoko.ai/privacy/)

### Failed / unreachable
- Product Hunt search no useful structured data.
- YouTube channel fetch did not expose subscriber count.
- 未找到 Apple App Store / Setapp / GitHub release listing。
