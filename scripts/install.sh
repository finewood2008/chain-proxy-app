#!/bin/bash
set -euo pipefail

# Centaur-superdoor 部署脚本
# 把仓库 scripts/ 里的运维脚本安装到 ~/.local/bin，桌面启动器安装到 ~/桌面。
#
# 用法：
#   bash scripts/install.sh
#
# 多实例相关脚本（superdoor-add-instance / superdoor-remove-instance /
# superdoor-instance-manager.sh / claude-safe-run）部署后即可用。
# 仓库路径默认 ~/项目/chain-proxy-app，可用 SUPERDOOR_APP_DIR 覆盖。

REAL_HOME="$(python3 -c 'import pwd,os; print(pwd.getpwuid(os.getuid()).pw_dir)')"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BIN_DIR="$REAL_HOME/.local/bin"
DESKTOP_DIR="$REAL_HOME/桌面"

echo "== 安装运维脚本 -> $BIN_DIR =="
mkdir -p "$BIN_DIR"
for f in claude-safe-run claude-chain-proxy-app.sh chain-proxy-app.sh \
         superdoor-add-instance superdoor-remove-instance superdoor-instance-manager.sh \
         claude-superdoor claude-desktop; do
  cp "$REPO_DIR/scripts/$f" "$BIN_DIR/$f"
  chmod 755 "$BIN_DIR/$f"
  echo "  $f"
done

# 入口 symlink
ln -sf claude-superdoor "$BIN_DIR/claude"
ln -sf "$REPO_DIR/chain_proxyctl.py" "$BIN_DIR/chain-proxyctl"
echo "  claude -> claude-superdoor"
echo "  chain-proxyctl -> $REPO_DIR/chain_proxyctl.py"

echo "== 安装桌面启动器 -> $DESKTOP_DIR =="
cp "$REPO_DIR/desktop/Centaur-superdoor.desktop" "$DESKTOP_DIR/Centaur-superdoor.desktop"
cp "$REPO_DIR/desktop/Superdoor-多开管理.desktop" "$DESKTOP_DIR/Superdoor-多开管理.desktop"
chmod 755 "$DESKTOP_DIR/Centaur-superdoor.desktop" "$DESKTOP_DIR/Superdoor-多开管理.desktop"
echo "  Centaur-superdoor.desktop"
echo "  Superdoor-多开管理.desktop"

echo
echo "完成。多实例入口："
echo "  新建实例     superdoor-add-instance <name>"
echo "  图形管理     桌面上的「Superdoor 多开管理」"
echo "  默认浏览器   桌面上的「Centaur-superdoor」"
