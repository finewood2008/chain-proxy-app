# Changelog

本文件记录 Centaur-superdoor 的重大版本变更。

## [2.0.0] - 2026-08-20

### 新增：多实例（多账号并行）

- 新增 `instance.py`，作为所有实例路径 / 端口 / unit 名的单点真源；用 `pwd.getpwuid()` 解析真实 HOME，避免账号 HOME 重写时连带改动 Superdoor 路径。
- 引擎（`secure_proxy.py`）、管理器（`manager_server.py`）、沙箱（`claude_sandbox.py`）、bwrap（`claude_bwrap.py`）、CLI（`chain_proxyctl.py`）全部参数化到 `SUPERDOOR_INSTANCE` 环境变量，支持并行运行多个独立实例（各自住宅出口 + 各自 Claude 账号）。
- 新增实例化脚本（`scripts/`）：
  - `superdoor-add-instance`：创建实例，引擎端口（11080 起）与管理端口（8531 起）自动分配空闲值，手动指定已占用端口会被拒绝。
  - `superdoor-remove-instance`：停止并删除实例的 unit、配置、状态、账号 HOME 与入口脚本。
  - `superdoor-instance-manager.sh`：zenity 图形菜单（新建 / 打开 / 删除 / 默认浏览器）。
  - `claude-safe-run`：多实例感知的启动器（code / desktop / browser 三模式）。
- 账号登录态隔离：`code` 模式重写 `HOME` 到 `~/.superdoor/<name>/home`，并通过 `SUPERDOOR_NO_DBUS=1` 阻断宿主 secret-service，使 OAuth token 回落到账号 HOME 的文件凭据而非共享的 GNOME keyring。
- 所有脚本支持 `SUPERDOOR_APP_DIR` 环境变量覆盖仓库路径（默认 `~/项目/chain-proxy-app`）。

## [1.0.0] - 2026-08

- 首个版本：fail-closed 安全浏览器 + 住宅出口验证 + 多标签 Electron 应用。
