# 前端实现

看板没有独立前端工程，全部在 [`tools/dashboard.py`](../tools/dashboard.py) 内以 **内联 HTML/CSS** 渲染。

## 技术选型

| 项 | 选择 | 原因 |
|----|------|------|
| HTTP 服务 | `ThreadingHTTPServer` | 零依赖、本地单用户 |
| 模板 | Python f-string / 函数拼接 | 页面简单，无需 Jinja |
| 样式 | 内联 `<style>` | 单文件部署 |
| 交互 | HTML 表单为主；训练关卡使用内联 JavaScript | 播放操作简单可预期，答题需要即时反馈且不能整页刷新 |

## 路由

| 方法 | 路径 | 行为 |
|------|------|------|
| GET | `/`, `/index.html` | `render_dashboard(pool_id, tab)` |
| POST | `/play` | 启动 `play.py` |
| POST | `/feed/play-all` | 兼容路由；顶部主 CTA 生成或续播今日队列 |
| POST | `/feed/daily-goal` | 更新每日目标并重排今日队列 |
| POST | `/feed/play` | 内部/调试路由；主界面不展示 |
| POST | `/training/play` | 训练答题后回听当前真实片段；返回 204，不刷新训练进度 |
| POST | `/training/grade` | 写入当前句的题型与答题对错；返回 204，不刷新训练进度 |
| GET | `/training/media` | 返回当前题的浏览器兼容无字幕 MP4，支持 Range 请求 |

Tab 由 query `?tab=feed|board` 控制，默认 `feed`。

## 渲染函数

- `render_dashboard()` — 页壳 + Tab 导航
- `render_feed_section()` — 今日复习卡、每日目标、单主按钮和启动状态；不渲染逐条推荐列表
- `render_board_section()` — 汇总 + 剧集卡片
- `render_training_section()` — 每组最多 10 题的训练关卡、即时反馈、设备本地 XP/连续天数

训练素材由 `tools/training.py` 优先读取当天 Feed，并继续补充当前季复习池。尚未训练过的句子始终排在已完成句子之前；同一层内再综合推荐优先级、调度权重、标记次数和已持久化的训练错题次数排序。当前组的下一位置保存在设备本地，旧版没有答题明细时用已有 XP 推算已完成组数，避免刷新后又从第一组开始。答对后短暂显示反馈并自动进入下一题，答错时保留「继续」供用户看完答案。`tools/training_media.py` 将核心句或前后约 8 秒的上下文转为 H.264/AAC MP4，明确排除字幕流，并缓存在 `~/.english-player/training-clips/`。浏览器只保存展示性 XP 和连续训练天数；答题记录写入本地数据库。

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
