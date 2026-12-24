# 字幕解析泛化、训练体验与稳定性优化

**开始时间：** 2026-12-23 00:55（Asia/Shanghai）

## 目标

围绕「每天持续输入与重复精听」核心理念，修复导入多部影视资源与训练页中的真实痛点与既有测试缺陷。

## 优化范围

1. **字幕解析泛化 (`tools/subtitle_parser.py`)**
   - 严格按 ASS 9 个逗号切分，杜绝空 `Name` 字段导致 `0000,0000,0000,,` 漏入中英文文本。
   - 不再硬编码 `{\fs14}`，自动分离任意样式的双语 ASS 与 `.srt` 文件。
   - `.segments.json` 缓存增加源文件 `mtime` 校验，修改字幕后自动刷新。
2. **训练页听感与交互升级 (`tools/dashboard.py`, `tools/training_media.py`)**
   - 增加原片倍速切换（`1.0x / 0.85x / 0.75x`，本地持久化）。
   - 后台预热下一题无字幕视频片段，减少切题等待。
   - 增加键盘快捷键（`R` 重播、`Space` 播放/暂停、`C` 切换上下文、`S` 切换语速、`1-4` 选选项、`Enter` 确认/继续）。
   - 修复 `dayKey` 使用 UTC 导致中国凌晨 0:00–08:00 连续天数误算的问题。
   - 修复完形填空干扰项未去重的问题。
   - 切片转码增加 `-ac 2` 强制立体声输出，提升 5.1/7.1 音轨原片在浏览器的清晰度与兼容性。
3. **CLI 与测试修复 (`tools/library.py`, `tools/test_recommender.py`, `tools/test_feed_session.py`)**
   - `library.py` 同时支持 `--pool` 放在子命令前后（与 README 示例一致）。
   - 修复跨日推荐测试在 UTC+8 凌晨时区不一致导致的误报，同步 `test_feed_session.py` 过期断言。
4. **全场景两阶渐进字幕解锁 (`tools/player.lua`, `tools/play.py`, `tools/training.py`, `tools/dashboard.py`)**
   - **Stage 1（解锁英文字幕）**：同一句在原速听满 3 遍 + 慢速（0.75x）听满 1 遍后，自动解锁并出现提示按钮（「查看英文字幕」/ 按 `F`）。
   - **Stage 2（解锁中文字幕）**：打开英文字幕后，带着英文字幕再听 1 遍该句，自动解锁并出现「查看中文字幕」按钮（按 `G`）；网页训练页通过 `GET /training/hint` 按需拉取中文，初始页面与题库绝不提前暴露中文。
   - **mpv 播放器**新增 `D` 键一键 `0.75x` 慢速重播当前句（播完该句自动恢复 `1.0x`），解锁提示按钮支持直接鼠标点击或按 `F` / `G` 触发。

## 验收标准

- [x] `python3 -m unittest discover -s tools -p "test_*.py"` 全部通过（0 failures）。
- [x] `python3 tools/library.py list --pool shang-chi` 正常运行。
- [x] `mpv` 加载 `player.lua` 无语法或运行时错误。
- [x] 本地看板（`:8765`）重启并验证 `/training/hint`、训练页与 `shang-chi` 资源池正常渲染。
