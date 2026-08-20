#!/bin/bash
set -euo pipefail

INSTANCE="${SUPERDOOR_INSTANCE:-}"
MANAGER_PORT="${SUPERDOOR_MANAGER_PORT:-8531}"
if [[ -n "$INSTANCE" ]]; then
  MANAGER_SERVICE="chain-proxy-manager-$INSTANCE.service"
else
  MANAGER_SERVICE="chain-proxy-manager.service"
fi

systemctl --user start "$MANAGER_SERVICE"
for _ in {1..20}; do
  if curl -fsS --connect-timeout 1 "http://127.0.0.1:$MANAGER_PORT/api/dashboard" >/dev/null; then
    exec xdg-open "http://127.0.0.1:$MANAGER_PORT/"
  fi
  sleep 0.1
done

notify-send -u critical "Centaur-superdoor" "本地管理页面启动失败" 2>/dev/null || true
exit 1
