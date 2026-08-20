#!/bin/bash
set -euo pipefail

APP_NAME="Centaur-superdoor"
INSTANCE="${SUPERDOOR_INSTANCE:-}"
REAL_HOME="$(python3 -c 'import pwd,os; print(pwd.getpwuid(os.getuid()).pw_dir)')"

if [[ -n "$INSTANCE" ]]; then
  CONFIG="$REAL_HOME/.config/chain-proxy/$INSTANCE/config.json"
  STATE_DIR="$REAL_HOME/.local/state/chain-proxy/$INSTANCE"
  SERVICE="chain-proxy-$INSTANCE.service"
  MANAGER_SERVICE="chain-proxy-manager-$INSTANCE.service"
  ELECTRON_PROFILE="$REAL_HOME/.local/share/claude-chain-proxy-electron-$INSTANCE"
else
  CONFIG="$REAL_HOME/.config/chain-proxy/config.json"
  STATE_DIR="$REAL_HOME/.local/state/chain-proxy"
  SERVICE="chain-proxy.service"
  MANAGER_SERVICE="chain-proxy-manager.service"
  ELECTRON_PROFILE="$REAL_HOME/.local/share/claude-chain-proxy-electron"
fi

APP_DIR="${SUPERDOOR_APP_DIR:-$REAL_HOME/项目/chain-proxy-app}"
ELECTRON="$APP_DIR/node_modules/.bin/electron"
ELECTRON_RUNTIME="$STATE_DIR/electron-runtime"
MANAGER_SOCK="$STATE_DIR/manager.sock"

export SUPERDOOR_INSTANCE="$INSTANCE"

mkdir -p "$ELECTRON_RUNTIME"
chmod 0700 "$ELECTRON_RUNTIME"
export TMPDIR="$ELECTRON_RUNTIME"

# 中文输入法（ibus）：保留 GTK、Qt 与 XIM 环境变量，并走 Wayland 文本输入路径。
export GTK_IM_MODULE="${GTK_IM_MODULE:-ibus}"
export QT_IM_MODULE="${QT_IM_MODULE:-ibus}"
export XMODIFIERS="${XMODIFIERS:-@im=ibus}"

run_electron() {
  local mode="${1:-main}"
  shift || true
  exec /usr/bin/python3 "$APP_DIR/claude_bwrap.py" \
    /usr/bin/python3 "$APP_DIR/claude_sandbox.py" \
    "$ELECTRON" --no-sandbox --ozone-platform=wayland \
    --user-data-dir="$ELECTRON_PROFILE" "$APP_DIR" \
    --proxy-server=socks5://127.0.0.1:11080 \
    '--proxy-bypass-list=localhost;127.0.0.1;[::1]' \
    '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1, EXCLUDE [::1]' \
    --disable-quic \
    "--mode=$mode" "$@"
}

notify_error() {
  notify-send -u critical "$APP_NAME" "$1" --icon=network-offline 2>/dev/null || true
}

# The Electron app is the product entry point. In recovery mode its sandbox
# exposes only the local manager bridge, never the host network.
systemctl --user start "$MANAGER_SERVICE" 2>/dev/null || true
for _ in {1..40}; do
  if curl --unix-socket "$MANAGER_SOCK" \
    -fsS --connect-timeout 1 http://localhost/api/profiles >/dev/null 2>&1; then
    break
  fi
  sleep 0.1
done
if [[ ! -r "$CONFIG" ]]; then
  notify_error "还没有 Claude 住宅代理配置，请先打开设置。"
  run_electron settings
fi

if ! systemctl --user start "$SERVICE"; then
  notify_error "代理守卫启动失败，Claude 浏览器未打开。"
  exit 1
fi

if ! "$REAL_HOME/.local/bin/chain-proxyctl" verify >/dev/null; then
  notify_error "住宅出口验证失败，Claude 浏览器保持阻断。请检查配置。"
  run_electron settings
fi

run_electron main
