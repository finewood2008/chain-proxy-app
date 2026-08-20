#!/bin/bash
set -euo pipefail

REAL_HOME="$(python3 -c 'import pwd,os; print(pwd.getpwuid(os.getuid()).pw_dir)')"
CFG_ROOT="$REAL_HOME/.config/chain-proxy"
BIN="$REAL_HOME/.local/bin"
# ~/.local/bin/zenity is a no-op shim (skips Steam warnings) — use the real one.
ZENITY="/usr/bin/zenity"

list_instances() {
  for d in "$CFG_ROOT"/*/; do
    [ -d "$d" ] || continue
    basename "$d"
  done
}

new_instance() {
  local result name output
  result=$($ZENITY --forms --title="新建 Superdoor 实例" \
    --text="输入实例名（如 alice）。\n引擎端口和管理端口会自动分配空闲端口，无需手动填写。" \
    --add-entry="实例名 (如 alice)" \
    --separator="|" 2>/dev/null) || return
  name=$(echo "$result" | cut -d'|' -f1 | tr -d ' ')
  if [[ -z "$name" ]]; then
    $ZENITY --error --text="实例名不能为空，已取消。" 2>/dev/null
    return
  fi
  if output=$("$BIN/superdoor-add-instance" "$name" 2>&1); then
    $ZENITY --info --title="创建成功" --text="$output" 2>/dev/null
  else
    $ZENITY --error --title="创建失败" --text="$output" 2>/dev/null
  fi
}

open_browser() {
  local inst
  inst=$($ZENITY --list --title="选择实例" --text="打开哪个实例的专用浏览器？" \
    --column="实例" $(list_instances) 2>/dev/null) || return
  [ -z "$inst" ] && return
  if [[ -x "$BIN/claude-$inst-browser" ]]; then
    nohup "$BIN/claude-$inst-browser" >/dev/null 2>&1 &
  else
    $ZENITY --error --text="实例 $inst 的浏览器入口不存在。" 2>/dev/null
  fi
}

remove_instance() {
  local inst
  inst=$($ZENITY --list --title="选择实例" --text="删除哪个实例？" \
    --column="实例" $(list_instances) 2>/dev/null) || return
  [ -z "$inst" ] && return
  if $ZENITY --question --title="确认删除" \
    --text="删除实例 $inst？\n将删除其配置、状态、账号 HOME 和入口脚本。"; then
    "$BIN/superdoor-remove-instance" "$inst" 2>&1 | \
      $ZENITY --text-info --title="删除结果" --width=520 --height=240 2>/dev/null
  fi
}

open_default() {
  nohup "$BIN/claude-chain-proxy-app.sh" >/dev/null 2>&1 &
}

action=$($ZENITY --list --title="Centaur-superdoor 多开管理" \
  --text="管理多个独立的 Superdoor 账号实例" \
  --column="操作" \
  "新建实例" \
  "打开实例浏览器" \
  "删除实例" \
  "打开默认实例浏览器" \
  --width=440 --height=360 2>/dev/null) || exit 0

case "$action" in
  "新建实例")       new_instance ;;
  "打开实例浏览器") open_browser ;;
  "删除实例")       remove_instance ;;
  "打开默认实例浏览器") open_default ;;
esac
