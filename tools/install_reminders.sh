#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
AGENTS="$HOME/Library/LaunchAgents"
LOG_DIR="$HOME/.english-player/logs"

mkdir -p "$AGENTS" "$LOG_DIR"
chmod +x "$ROOT/tools/run_notify.sh" "$ROOT/tools/run_tick.sh"

for name in feed-noon feed-evening tick; do
  src="$ROOT/launchd/com.english-player.$name.plist"
  dst="$AGENTS/com.english-player.$name.plist"
  sed "s|__PROJECT_ROOT__|$ROOT|g" "$src" > "$dst"
  launchctl bootout "gui/$(id -u)/com.english-player.$name" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$dst"
  launchctl enable "gui/$(id -u)/com.english-player.$name"
  echo "Installed com.english-player.$name"
done

echo "Reminders: 12:30 午间提醒 · 21:00 晚间提醒"
echo "Rolling feed tick: every 5 minutes (auto-regenerate when idle 30+ min after play)"
echo ""
echo "若收不到通知，请检查："
echo "  系统设置 → 通知 → 脚本编辑器：允许通知、横幅，勿静音"
echo "  专注模式 / 勿扰 是否开启"
echo "  Mac 在 12:30 / 21:00 需处于唤醒状态（睡眠会推迟到下次开机）"
echo ""
echo "立即测试推送："
echo "  python3 tools/notify_feed.py --slot noon"
echo "  python3 tools/notify_feed.py --slot evening"
