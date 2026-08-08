# 链式代理管理器 (Chain Proxy Manager)

本地桌面应用，管理多个代理服务器，一键切换出口 IP。

## 功能

- 📋 **粘贴即用** — 直接粘贴 `socks5h://user:pass@host:port` 格式的代理链接
- 📡 **多服务器管理** — 添加、编辑、删除多个代理配置，支持域名/IP
- 🔄 **一键切换** — 启动/停止代理，切换系统代理端口
- 🌐 **实时 IP 检测** — 显示当前出口 IP

## 使用

```bash
python3 server.py
# 浏览器打开 http://127.0.0.1:8531
```

或双击桌面 `链式代理管理器` 图标。

## 文件结构

```
server.py    — HTTP API + SOCKS5 代理引擎
index.html   — Web UI
app.js       — 前端逻辑
servers.json — 代理服务器配置（可手动编辑或批量导入）
```

## API

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/status` | 代理运行状态 |
| GET | `/api/servers` | 服务器列表 |
| GET | `/api/ip` | 当前出口 IP |
| POST | `/api/start` | 启动代理 `{"server": {...}}` |
| POST | `/api/stop` | 停止代理 |
| POST | `/api/save` | 保存服务器列表 |
| POST | `/api/sysproxy` | 切换系统代理端口 |
