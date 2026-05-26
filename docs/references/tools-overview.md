# 工具与 CLI 参考

English Player 无 `pip install` 包，直接在仓库根目录运行 `python3 tools/<script>.py`。

## 资源库

```bash
python3 tools/library.py index --pool <pool-id>
python3 tools/library.py list --pool <pool-id>
```

Manifest 格式：`library/<pool-id>.json`（参考 `library/bcs-s04.json`）。

## 播放

```bash
python3 tools/play.py --pool <pool-id> --episode N
python3 tools/play.py --pool <pool-id> --episode N --start 120.5
python3 tools/play.py --pool <pool-id> --episode N --start 100 --end 160 --feed
python3 tools/play.py /path/video.mp4 [--ass /path/sub.ass]  # 试播，不写库
```

## 看板

```bash
python3 tools/dashboard.py [--pool bcs-s04] [--port 8765] [--no-open]
```

## 推荐

```bash
python3 tools/play_feed.py --slot noon|evening [--pool bcs-s04]
python3 tools/rolling_feed.py regenerate --pool <pool-id>
python3 tools/notify_feed.py --slot noon|evening
bash tools/install_reminders.sh
```

## 导出

```bash
python3 tools/export_marks.py [--pool bcs-s04]
```

## 数据路径

见 `tools/paths.py`：`~/.english-player/`、`exports/`。

## 外部依赖

| 工具 | 用途 | 安装 |
|------|------|------|
| mpv | 播放 | `brew install mpv` |
| ffprobe | 视频时长 | `brew install ffmpeg` |

mpv 脚本 API 见 [官方文档](https://mpv.io/manual/master/#lua-scripting)。
