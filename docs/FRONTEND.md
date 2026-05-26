# 前端实现

看板没有独立前端工程，全部在 [`tools/dashboard.py`](../tools/dashboard.py) 内以 **内联 HTML/CSS** 渲染。

## 技术选型

| 项 | 选择 | 原因 |
|----|------|------|
| HTTP 服务 | `ThreadingHTTPServer` | 零依赖、本地单用户 |
| 模板 | Python f-string / 函数拼接 | 页面简单，无需 Jinja |
| 样式 | 内联 `<style>` | 单文件部署 |
| 交互 | HTML `<form method="POST">` | 无 JavaScript 依赖 |

## 路由

| 方法 | 路径 | 行为 |
|------|------|------|
| GET | `/`, `/index.html` | `render_dashboard(pool_id, tab)` |
| POST | `/play` | 启动 `play.py` |
| POST | `/feed/regenerate` | 刷新 noon + evening |
| POST | `/feed/play` | 单段推荐播放 |
| POST | `/feed/play-all` | 连播 |

Tab 由 query `?tab=feed|board` 控制，默认 `feed`。

## 渲染函数

- `render_dashboard()` — 页壳 + Tab 导航
- `render_feed_section()` — 推荐列表、来源标签（`watch` →「基于回看」，`fallback` →「探索片段」）
- `render_board_section()` — 汇总 + 剧集卡片

## 子进程启动

```python
subprocess.Popen(..., start_new_session=True)
```

播放类 POST 返回 `303` 重定向，避免重复提交。

## 扩展指南

- 新 Tab：在 `render_dashboard` 增加导航 + section 函数
- 新 POST 动作：在 handler 注册路径，303 回对应 Tab
- 若页面复杂度显著增加，再考虑拆出静态资源或轻量模板

产品行为见 [product-specs/dashboard.md](product-specs/dashboard.md)。
