# Centaur-superdoor

一个具有 fail-closed 网络隔离、固定住宅出口验证和多标签的专用桌面浏览器。

## macOS 支持

本仓库已移植到 macOS。安装与差异说明见 [docs/macos.md](docs/macos.md)。

```bash
bash launchd/install-macos.sh
```

## 功能

- Electron 桌面应用：直接加载 Claude，支持多标签页并共享持久登录会话
- 多配置档案：新建、编辑、删除和启用
- 粘贴标准 `curl -x socks5h://user:password@host:port -sS https://api.ipify.org` 命令，一键检测、保存并启用
- 每个配置独立定义 Mihomo 第一跳、住宅代理第二跳和预期出口
- 固定出口 IP、国家、ASN 和时区验证
- Claude Code、Desktop 和专用浏览器的进程隔离状态
- 切换或编辑当前配置后自动重启守卫并验证；验证失败时保持阻断
- 住宅代理凭据仅保存在权限为 `0600` 的本地配置中，不会由 API 返回
- 多实例并行：多个独立 Superdoor 各自跑不同住宅出口 + 不同 Claude 账号

## 使用

打开应用菜单中的 `Centaur-superdoor`。它会先启动并验证 fail-closed 代理，然后启动专用 Electron 应用。应用默认打开 `https://ipinfo.cv/claude-ai-check` 检测页和 Claude 登录页两个标签，并激活 Claude 页。点击工具栏或标签栏的加号会新建空白标签，可在地址栏输入其他 HTTPS 网址。所有标签共享代理和登录会话。工具栏可查看当前住宅出口并打开应用内代理设置。

```text
http://127.0.0.1:8531/
```

Claude Desktop 和 Claude Code 继续使用同一个配置和守卫；它们的启动器会在启动前自动拉起代理并重新验证。

## API

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/dashboard` | 守卫、出口和 Claude 应用状态 |
| POST | `/api/verify` | 立即验证出口 |
| GET | `/api/profiles` | 返回脱敏后的配置档案 |
| POST | `/api/profiles/save` | 新建或编辑配置 |
| POST | `/api/profiles/import-curl` | 从标准 curl 命令检测并导入住宅代理 |
| POST | `/api/profiles/activate` | 启用配置并验证 |
| POST | `/api/profiles/delete` | 删除非当前配置 |

## Electron 开发

```bash
npm install
npm run check
```

日常启动请使用桌面的 `Centaur-superdoor`，它会把 Electron 放进独立网络命名空间。不要用主机直接运行 `npm start`，否则会绕过运行时的外层隔离。

## 多实例（多账号并行）

默认部署是单实例。要同时运行多个互相独立的 Superdoor（各自不同住宅出口 + 不同 Claude 账号），用 `SUPERDOOR_INSTANCE` 环境变量 + 实例化脚本。脚本随仓库分发，先部署一次：

```bash
bash scripts/install.sh
```

```bash
# 创建一个实例（只需名字，引擎端口/管理端口自动分配空闲值）
~/.local/bin/superdoor-add-instance alice
~/.local/bin/superdoor-add-instance bob

# 启动该实例的管理页并导入住宅代理（粘贴标准 curl 命令）
systemctl --user start chain-proxy-manager-alice.service
# 打开 http://127.0.0.1:<自动分配的管理端口>/ 导入出口（add-instance 输出会打印）

# 该实例的 Claude Code（首次运行引导登录该账号，登录态隔离在 ~/.superdoor/alice/home）
~/.local/bin/claude-alice "你的提示词"

# 该实例的专用浏览器
~/.local/bin/claude-alice-browser

# 删除实例
~/.local/bin/superdoor-remove-instance alice
```

图形化操作：桌面上的「Superdoor 多开管理」提供新建/打开/删除实例的菜单。

要点：

- 每个实例有独立的引擎端口（默认 `127.77.0.1:11080` 起递增）、管理端口（默认 `8531` 起递增）、Unix socket、配置目录（`~/.config/chain-proxy/<name>/`）、账号 HOME（`~/.superdoor/<name>/home`）、systemd unit（`chain-proxy-<name>.service`）和 Electron user-data-dir。
- 引擎端口与管理端口自动分配空闲值；手动指定已占用端口会被拒绝，不会静默改端口。
- 沙箱内桥接端口 `127.0.0.1:11080`/`18531` 是每个网络命名空间独立的，实例之间不需要改。
- Claude Code 的账号登录态按 HOME 隔离：`code` 模式会把 `HOME` 指向账号目录，并阻断宿主 secret-service（`SUPERDOOR_NO_DBUS=1`），OAuth token 因此落到账号 HOME 的文件凭据而非共享的 GNOME keyring。
- **每个账号务必配不同住宅出口**，共享同一出口 IP 会提高封号关联风险。
- 第一跳 Mihomo（`127.0.0.1:17897`）只是本地中继，可多实例共用。
- 仓库路径默认 `~/项目/chain-proxy-app`，可用 `SUPERDOOR_APP_DIR` 环境变量覆盖（脚本部署到别处时）。

详见 skill `chain-proxy` 的 `references/centaur-superdoor-multi-instance.md`。
