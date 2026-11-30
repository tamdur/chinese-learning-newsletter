#!/usr/bin/env bash
# Keep the 今日讀報 web server running on agentbox. Run from cron every minute
# (and @reboot). No root needed: the server binds 127.0.0.1:8765 and
# `tailscale serve` (configured once, persists across reboots) exposes it at
# https://agentbox.tail946ee6.ts.net/ on the tailnet.
set -euo pipefail
REPO="${DUBAO_REPO:-$HOME/work/dubao}"
PORT="${DUBAO_PORT:-8765}"
STATE="$HOME/.local/state/dubao"
mkdir -p "$STATE"
exec 9>"$STATE/watchdog.lock"
flock -n 9 || exit 0

if curl -fsS --max-time 5 "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then
  exit 0
fi
pkill -f "dubao_server.py --port $PORT" 2>/dev/null || true
cd "$REPO"
nohup python3 server/dubao_server.py --port "$PORT" >>"$STATE/server.log" 2>&1 &
echo "$(date -Is) restarted server (pid $!)" >>"$STATE/watchdog.log"
