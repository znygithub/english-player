# 质量验收

各模块验收标准汇总。详细 Given/When/Then 见对应产品规格。

## 看板

- [x] 默认「今日推荐」Tab；切换「播放看板」展示汇总与卡片
- [x] 刷新后进度、回看、标记与真实观看一致
- [x] 进度 ≥90% 显示「已看完」
- [x] 「播放本集」从上次进度续播
- [x] 今日推荐只展示今日复习卡和一个开始/继续复习入口

→ [product-specs/dashboard.md](product-specs/dashboard.md)

## 播放

- [x] Enter / ← / → 按句跳转，字幕不显示在画面
- [x] M 标记计入看板与推荐；macOS 右 Shift 等效（需授权）
- [x] 续播不回退进度；直接路径试播不写库
- [x] 重要句导出含英/中语境

→ [product-specs/playback.md](product-specs/playback.md)

## 推荐

- [x] 复习队列来自高权重重点句；冷启动引导先看剧
- [x] 推荐模式 ↓ / Delete / ESC 行为正确（单段 vs 连播）
- [x] 顶部主按钮生成或续播今日队列；主界面无播放全部/重新生成
- [x] launchd 12:30 / 21:00 通知
- [ ] 通知点击深链至看板

→ [product-specs/recommendation-feed.md](product-specs/recommendation-feed.md)

## 回归检查清单

```bash
python3 tools/library.py list --pool bcs-s04
python3 tools/dashboard.py --no-open --port 8766   # 手动浏览器验证
python3 tools/test_scheduler.py
python3 -m py_compile tools/*.py
```
