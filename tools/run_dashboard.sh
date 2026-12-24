#!/bin/bash
# Start / stop / status for the English Player dashboard (persistent via launchd).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LOG_DIR="${ENGLISH_PLAYER_LOG_DIR:-$HOME/.english-player/logs}"
PORT="${ENGLISH_PLAYER_DASHBOARD_PORT:-8765}"
HOST="${ENGLISH_PLAYER_DASHBOARD_HOST:-127.0.0.1}"
POOL="${ENGLISH_PLAYER_DASHBOARD_POOL:-bcs-s04}"
LABEL="com.english-player.dashboard"
PLIST="$HOME/Library/LaunchAgents/${LABEL}.plist"

mkdir -p "$LOG_DIR"

export PATH="${HOME}/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"

dashboard_python() {
  if [[ -n "${ENGLISH_PLAYER_PYTHON:-}" ]]; then
    echo "$ENGLISH_PLAYER_PYTHON"
    return
  fi
  local candidates=(
    "${HOME}/miniforge3/envs/test/bin/python3"
    "${HOME}/.venvs/english-player/bin/python3"
    python3
  )
  local py
  for py in "${candidates[@]}"; do
    if [[ -x "$py" ]] || command -v "$py" >/dev/null 2>&1; then
      echo "$py"
      return
    fi
  done
  echo python3
}

dashboard_pid_on_port() {
  local pid
  pid="$(lsof -tiTCP:"$PORT" -sTCP:LISTEN 2>/dev/null | head -1 || true)"
  if [[ -z "$pid" ]]; then
    return 1
  fi
  local cmd
  cmd="$(ps -p "$pid" -o command= 2>/dev/null || true)"
  if [[ "$cmd" == *"dashboard.py"* ]]; then
    echo "$pid"
    return 0
  fi
  echo "Port $PORT is used by another process (pid=$pid): $cmd" >&2
  return 2
}

is_dashboard_running() {
  dashboard_pid_on_port >/dev/null 2>&1
}

cmd_start() {
  if is_dashboard_running; then
    echo "Dashboard already running on port $PORT (pid $(dashboard_pid_on_port))"
    return 0
  fi
  cd "$ROOT"
  exec "$(dashboard_python)" tools/dashboard.py --pool "$POOL" --host "$HOST" --port "$PORT" --no-open
}

cmd_stop() {
  local pid rc=0
  if ! pid="$(dashboard_pid_on_port 2>/dev/null)"; then
    echo "Dashboard not running on port $PORT"
    return 0
  fi
  echo "Stopping dashboard pid $pid on port $PORT"
  kill "$pid" 2>/dev/null || rc=$?
  for _ in $(seq 1 20); do
    if ! kill -0 "$pid" 2>/dev/null; then
      echo "Stopped."
      return 0
    fi
    sleep 0.25
  done
  echo "Sending SIGKILL to pid $pid"
  kill -9 "$pid" 2>/dev/null || true
  return "$rc"
}

cmd_restart() {
  cmd_stop || true
  sleep 0.5
  if [[ -f "$PLIST" ]]; then
    launchctl kickstart -k "gui/$(id -u)/${LABEL}" 2>/dev/null && {
      echo "Restarted via launchd on port $PORT"
      return 0
    }
  fi
  nohup "$0" start >>"$LOG_DIR/dashboard.stdout.log" 2>>"$LOG_DIR/dashboard.err" &
  disown
  echo "Restarted in background on port $PORT (not launchd-managed)"
}

cmd_status() {
  if pid="$(dashboard_pid_on_port 2>/dev/null)"; then
    echo "running pid=$pid port=$PORT url=http://127.0.0.1:$PORT/"
    if [[ -f "$PLIST" ]]; then
      launchctl print "gui/$(id -u)/${LABEL}" 2>/dev/null | grep -E 'state =|last exit|runs =|pid =' || true
    fi
    return 0
  fi
  echo "not running (port $PORT)"
  if [[ -f "$PLIST" ]]; then
    launchctl print "gui/$(id -u)/${LABEL}" 2>/dev/null | grep -E 'state =|last exit|runs =' || true
  fi
  return 1
}

cmd_install() {
  local src="$ROOT/launchd/com.english-player.dashboard.plist"
  mkdir -p "$HOME/Library/LaunchAgents"
  sed "s|__PROJECT_ROOT__|$ROOT|g" "$src" > "$PLIST"
  launchctl bootout "gui/$(id -u)/${LABEL}" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$PLIST"
  launchctl enable "gui/$(id -u)/${LABEL}"
  launchctl kickstart -k "gui/$(id -u)/${LABEL}" 2>/dev/null || true
  echo "Installed and started ${LABEL} on port $PORT"
  echo "Logs: $LOG_DIR/dashboard.stdout.log  $LOG_DIR/dashboard.err"
}

case "${1:-start}" in
  start) cmd_start ;;
  stop) cmd_stop ;;
  restart) cmd_restart ;;
  status) cmd_status ;;
  install) cmd_install ;;
  *)
    echo "Usage: $0 {start|stop|restart|status|install}" >&2
    exit 2
    ;;
esac
