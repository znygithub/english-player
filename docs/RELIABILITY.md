# 可靠性

本地单用户工具，可靠性重点是 **数据不丢、进度不回退、异常可恢复**。

## 数据持久化

| 机制 | 说明 |
|------|------|
| 进度只增不减 | `update_episode_progress` 使用 `MAX(last_position_sec, …)` |
| 10s 心跳 | `player.lua` 定期写 `progress` 事件，异常退出尽量保留进度 |
| JSONL → SQLite | 正常退出时 `session_ingest.py` 批量入库 |
| Feed 快照 | `~/.english-player/feeds/*.json` 便于排查生成结果 |

## 失败模式

| 场景 | 行为 |
|------|------|
| mpv 未安装 | 启动前报错，`brew install mpv` 提示 |
| manifest / 文件缺失 | `FileNotFoundError`，不启动播放 |
| 看板端口占用 | `OSError`，需 `--port` 换端口 |
| 辅助功能未授权 | 右 Shift 不可用；M 键仍可用 |
| mpv 非 0 退出（连播） | `play_feed.py` 默认仍进入下一段 |
| clip 数据异常 | dashboard handler 忽略，303 回首页 |

## 定时任务

- launchd plist 模板在 `launchd/`
- 日志：`~/.english-player/logs/notify-{noon,evening}.{log,err}`
- 安装：`tools/install_reminders.sh`

## 备份建议

用户可定期复制：

- `~/.english-player/db.sqlite`
- `exports/important_sentences.{md,json}`

## 监控

无远程监控。排查顺序：session JSONL → ingest 日志 → DB 行数 → feed 快照。
