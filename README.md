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
