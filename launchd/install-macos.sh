#!/usr/bin/env bash
# Install Centaur-superdoor as a macOS login service.
#
# Sets up:
#   1. The manager (manager_server.py) as a LaunchAgent (com.centaur.superdoor.manager).
#   2. Mihomo first-hop transit as a LaunchAgent (com.centaur.superdoor.mihomo).
#   3. A Mihomo config template at the app data dir (if missing).
#   4. A `claude-superdoor` wrapper that routes Claude Code through the bridge.
#
# Re-run any time you move the repository.

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_DIR="$HOME/Library/Application Support/Centaur-superdoor"
MIHOMO_DIR="$APP_DIR/mihomo"
LAUNCH_AGENTS="$HOME/Library/LaunchAgents"
PYTHON_BIN="$(command -v python3 || echo /usr/bin/python3)"
MIHOMO_BIN="$(command -v mihomo || echo /opt/homebrew/bin/mihomo)"
MANAGER_LABEL="com.centaur.superdoor.manager"
MIHOMO_LABEL="com.centaur.superdoor.mihomo"

echo "==> Repo:        $REPO_DIR"
echo "==> Python:      $PYTHON_BIN"
echo "==> Mihomo:      $MIHOMO_BIN"
echo "==> App data:    $APP_DIR"

mkdir -p "$APP_DIR/state" "$MIHOMO_DIR" "$LAUNCH_AGENTS"

# ── Mihomo config template ────────────────────────────────────────────────
if [[ ! -f "$MIHOMO_DIR/config.yaml" ]]; then
  cp "$REPO_DIR/mihomo/config.yaml.example" "$MIHOMO_DIR/config.yaml"
  echo "==> Created Mihomo config: $MIHOMO_DIR/config.yaml"
  echo "    EDIT IT to add your IEPL transit node / subscription, then reload:"
  echo "    launchctl kickstart -k gui/\$(id -u)/$MIHOMO_LABEL"
else
  echo "==> Mihomo config already present, leaving it alone."
fi

# ── Manager LaunchAgent ───────────────────────────────────────────────────
cat > "$LAUNCH_AGENTS/$MANAGER_LABEL.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>$MANAGER_LABEL</string>
    <key>ProgramArguments</key>
    <array>
        <string>$PYTHON_BIN</string>
        <string>$REPO_DIR/manager_server.py</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>StandardOutPath</key>
    <string>$APP_DIR/manager.log</string>
    <key>StandardErrorPath</key>
    <string>$APP_DIR/manager.log</string>
</dict>
</plist>
PLIST
echo "==> Wrote $LAUNCH_AGENTS/$MANAGER_LABEL.plist"

# ── Mihomo LaunchAgent ────────────────────────────────────────────────────
cat > "$LAUNCH_AGENTS/$MIHOMO_LABEL.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>$MIHOMO_LABEL</string>
    <key>ProgramArguments</key>
    <array>
        <string>$MIHOMO_BIN</string>
        <string>-f</string>
        <string>$MIHOMO_DIR/config.yaml</string>
        <string>-d</string>
        <string>$MIHOMO_DIR</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>StandardOutPath</key>
    <string>$APP_DIR/mihomo.log</string>
    <key>StandardErrorPath</key>
    <string>$APP_DIR/mihomo.log</string>
</dict>
</plist>
PLIST
echo "==> Wrote $LAUNCH_AGENTS/$MIHOMO_LABEL.plist"

# ── Claude Code wrapper symlink ───────────────────────────────────────────
BIN_DIR="$HOME/.local/bin"
mkdir -p "$BIN_DIR"
ln -sf "$REPO_DIR/claude_macos.py" "$BIN_DIR/claude-superdoor"
echo "==> Linked $BIN_DIR/claude-superdoor -> claude_macos.py"

# ── Bootstrap ─────────────────────────────────────────────────────────────
launchctl bootout "gui/$(id -u)/$MANAGER_LABEL" 2>/dev/null || true
launchctl bootout "gui/$(id -u)/$MIHOMO_LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$LAUNCH_AGENTS/$MANAGER_LABEL.plist"
launchctl bootstrap "gui/$(id -u)" "$LAUNCH_AGENTS/$MIHOMO_LABEL.plist"

echo ""
echo "==> Done. Manager: http://127.0.0.1:8531"
echo "    To load a residential proxy, paste the curl command into the settings page."
echo "    To verify status: launchctl print gui/\$(id -u)/$MANAGER_LABEL | head -20"
