# Centaur-superdoor — macOS 版

这是把 Centaur-superdoor 从 Linux 移植到 macOS 的说明。核心功能不变：一个
「失效即断网」(fail-closed) 的专用浏览器 + 固定住宅出口代理管理器，给 Claude 用。

## 架构差异（Linux → macOS）

Linux 版用网络命名空间 (bubblewrap `--unshare-net`) 做硬隔离，让浏览器除了本地
代理桥之外没有任何网络。macOS 没有网络命名空间，等价替代方案是 **Chromium 级
强制代理**：

- 浏览器启动时注入 `--proxy-server=socks5://127.0.0.1:11080`
- `--host-resolver-rules="MAP * ~NOTFOUND"` 把所有域名解析挡死，逼流量只能走代理
- `--proxy-bypass-list=localhost;127.0.0.1` 只放行本机管理页

代理引擎 (`secure_proxy.py`) 本身的 fail-closed 守卫不变：每 5 秒校验出口
IP / 国家 / ASN，对不上就掐断所有隧道。所以「代理一挂，浏览器就上不了网」这条
保证在 macOS 上依然成立。

其余替换：

| Linux | macOS |
|-------|-------|
| `systemctl --user` 守护 | `launchctl` + LaunchAgent；代理引擎作为管理器子进程管理 |
| `/proc` 进程监控 | `ps` / `pgrep` / `lsof` |
| `bwrap` 沙箱 (claude_bwrap.py) | Chromium 级代理强制 + `claude_macos.py` 包装器 |
| `~/.config`、`~/.local/state` | `~/Library/Application Support/Centaur-superdoor` |
| Yaru 图标 | 自带 `assets/icon.icns` |

## 依赖

- Python 3（纯标准库，无第三方依赖；系统自带的 3.9 即可）
- Node.js + Electron（浏览器外壳）
- Mihomo（第一跳中转，`brew install mihomo`）

## 安装

```bash
cd ~/Centaur-superdoor
bash launchd/install-macos.sh
```

这一步会：

1. 生成 Mihomo 配置模板到
   `~/Library/Application Support/Centaur-superdoor/mihomo/config.yaml`
2. 把 `manager_server.py` 注册成 LaunchAgent（登录自启 + KeepAlive）
3. 把 Mihomo 注册成 LaunchAgent
4. 在 `~/.local/bin/claude-superdoor` 建 Claude Code 包装器

## 两处需要你手动填的配置

### 1. Mihomo 第一跳（IEPL 专线）

编辑 `~/Library/Application Support/Centaur-superdoor/mihomo/config.yaml`，
把占位节点替换成你的日本 IEPL 专线节点（或改成订阅 URL），然后：

```bash
launchctl kickstart -k gui/$(id -u)/com.centaur.superdoor.mihomo
```

住宅代理无法直连，必须先经这条专线中转，所以这一步是硬前提。

### 2. 住宅代理（第二跳）

打开浏览器 app，点右上角设置（⚙），在「住宅 IP 代理命令」里粘贴：

```text
curl -x socks5h://user:password@host:port -sS https://api.ipify.org
```

点「检测并启用」。系统会自动探测出口 IP/国家/ASN、保存档案、重启代理并验证。

## 启动

- 浏览器：双击 `dist/Centaur-superdoor-darwin-arm64/Centaur-superdoor.app`
  （打包见下），或开发模式 `npm start`
- 管理页：直接访问 http://127.0.0.1:8531
- Claude Code 走代理：用 `claude-superdoor` 代替 `claude`

## 打包 .app

```bash
npm install
npx @electron/packager . Centaur-superdoor \
  --platform=darwin --arch=arm64 \
  --icon=assets/icon.icns \
  --app-bundle-id=com.centaur.superdoor \
  --app-version=1.0.0 \
  --overwrite --out=dist
```

生成 `dist/Centaur-superdoor-darwin-arm64/Centaur-superdoor.app`，拖进
`/Applications` 即可。

## 数据位置

| 内容 | 路径 |
|------|------|
| 配置 / 档案 | `~/Library/Application Support/Centaur-superdoor/config.json`、`profiles.json` |
| 代理控制套接字 | `~/Library/Application Support/Centaur-superdoor/state/` |
| 浏览器 Chromium 档案 | `~/Library/Application Support/Centaur-superdoor/browser-profile/` |
| 日志 | `manager.log`、`proxy.log`、`mihomo.log`（同上目录） |

## 常见问题

- **管理器不响应**：`launchctl list | grep centaur` 看进程，`tail -f ~/Library/Application\ Support/Centaur-superdoor/manager.log`
- **`first_hop` 不可用**：Mihomo 没起来或专线配置不对，查 `mihomo.log`
- **`Claude 已阻断`**：住宅代理没验证通过，看 `proxy.log` 里的 exit guard 原因
