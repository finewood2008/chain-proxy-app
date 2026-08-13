#!/usr/bin/env python3
"""Centaur-superdoor — 本地桌面应用
端口 8531，浏览器打开配置页面
"""

import json
import os
import sys
import socket
import struct
import select
import threading
import base64
import urllib.request
import signal
import time
import subprocess
from http.server import HTTPServer, BaseHTTPRequestHandler

APP_DIR = os.path.expanduser("~/项目/chain-proxy-app")
CONFIG_FILE = os.path.join(APP_DIR, "servers.json")
STATE_FILE = os.path.join(APP_DIR, "state.json")
LOG_FILE = os.path.join(APP_DIR, "proxy.log")
PORT = 8531
# Clash 第一跳（中转）：上游住宅代理直连会 Connection refused，必须先经 Clash 日本 IEPL 专线
CLASH_HOST = "127.0.0.1"
CLASH_PORT = 7897

# ─── 代理引擎 ───

class ProxyEngine:
    def __init__(self):
        self.running = False
        self.server_socket = None
        self.thread = None
        self.listen_port = 11080
        self.current_config = None
        self.dns_cache = {}
        self.dns_lock = threading.Lock()
        self._load_state()

    def _load_state(self):
        try:
            with open(STATE_FILE) as f:
                s = json.load(f)
            self.listen_port = s.get("listen_port", 11080)
        except Exception:
            pass

    def _save_state(self):
        try:
            with open(STATE_FILE, "w") as f:
                json.dump({"listen_port": self.listen_port}, f)
        except Exception:
            pass

    def resolve_doh(self, hostname):
        with self.dns_lock:
            if hostname in self.dns_cache:
                return self.dns_cache[hostname]
        for doh in ["https://dns.google/resolve?name={}&type=A",
                     "https://cloudflare-dns.com/dns-query?name={}&type=A"]:
            try:
                req = urllib.request.Request(doh.format(hostname), headers={"Accept": "application/dns-json"})
                with urllib.request.urlopen(req, timeout=5) as resp:
                    data = json.loads(resp.read())
                    for ans in data.get("Answer", []):
                        if ans["type"] == 1:
                            ip = ans["data"]
                            with self.dns_lock:
                                self.dns_cache[hostname] = ip
                            return ip
            except Exception:
                continue
        try:
            ip = socket.getaddrinfo(hostname, 80, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
            with self.dns_lock:
                self.dns_cache[hostname] = ip
            return ip
        except Exception:
            raise RuntimeError(f"Cannot resolve {hostname}")

    def socks5_handshake(self, conn):
        data = conn.recv(2)
        if data[0] != 0x05:
            raise ValueError("Not SOCKS5")
        conn.recv(data[1])
        conn.send(b"\x05\x00")
        data = conn.recv(4)
        cmd, atyp = data[1], data[3]
        if cmd != 0x01:
            conn.send(b"\x05\x07\x00\x01\x00\x00\x00\x00\x00\x00")
            raise ValueError(f"Bad cmd: {cmd}")
        if atyp == 0x01:
            addr = socket.inet_ntoa(conn.recv(4))
        elif atyp == 0x03:
            addr = conn.recv(conn.recv(1)[0]).decode()
        else:
            conn.send(b"\x05\x08\x00\x01\x00\x00\x00\x00\x00\x00")
            raise ValueError(f"Bad atyp: {atyp}")
        port = struct.unpack(">H", conn.recv(2))[0]
        return addr, port

    def socks5_connect(self, host, port, target_host, target_port):
        """SOCKS5 连接 host:port，并 CONNECT 到 target_host:target_port（IP 格式），返回隧道 socket"""
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(15)
        s.connect((host, port))
        s.send(b"\x05\x01\x00")
        resp = s.recv(2)
        if resp != b"\x05\x00":
            s.close()
            raise RuntimeError(f"SOCKS5 handshake fail: {resp!r}")
        s.send(b"\x05\x01\x00\x01" + socket.inet_aton(target_host) + struct.pack(">H", target_port))
        resp = s.recv(10)
        if len(resp) < 2 or resp[1] != 0:
            code = resp[1] if len(resp) > 1 else "?"
            s.close()
            raise RuntimeError(f"SOCKS5 CONNECT to {target_host}:{target_port} fail: code={code}")
        return s

    def connect_to_proxy(self, target_ip, target_port):
        """两跳：SOCKS5 过 Clash(第一跳) 连到上游住宅代理(第二跳)，再 HTTP CONNECT 到目标"""
        cfg = self.current_config
        # 解析上游住宅代理地址（支持域名，用 DoH 拿到真实 IP 避免 Clash fake-ip）
        proxy_host = cfg["host"]
        try:
            socket.inet_aton(proxy_host)
        except OSError:
            proxy_host = self.resolve_doh(proxy_host)
        # 第一跳：SOCKS5 连 Clash，CONNECT 到上游住宅代理
        s = self.socks5_connect(CLASH_HOST, CLASH_PORT, proxy_host, cfg["port"])
        # 第二跳：在上游住宅代理上发 HTTP CONNECT（带 auth）到目标
        auth = base64.b64encode(f"{cfg['username']}:{cfg['password']}".encode()).decode()
        req = f"CONNECT {target_ip}:{target_port} HTTP/1.0\r\nProxy-Authorization: Basic {auth}\r\n\r\n"
        s.send(req.encode())
        ready = select.select([s], [], [], 15)
        if not ready[0]:
            s.close()
            raise RuntimeError("CONNECT timeout")
        data = s.recv(4096)
        if b"200" not in data:
            s.close()
            raise RuntimeError(f"CONNECT failed: {data.decode(errors='replace')[:100]}")
        return s

    def relay(self, a, b):
        socks = [a, b]
        while True:
            try:
                readable, _, errored = select.select(socks, [], socks, 300)
                if errored:
                    break
                for sock in readable:
                    data = sock.recv(65536)
                    if not data:
                        return
                    (b if sock is a else a).sendall(data)
            except (socket.error, OSError):
                break

    def handle_client(self, conn, addr):
        tunnel = None
        try:
            target_host, target_port = self.socks5_handshake(conn)
            target_ip = self.resolve_doh(target_host)
            tunnel = self.connect_to_proxy(target_ip, target_port)
            conn.send(b"\x05\x00\x00\x01" + socket.inet_aton("0.0.0.0") + struct.pack(">H", 0))
            self.relay(conn, tunnel)
        except Exception:
            try:
                conn.send(b"\x05\x01\x00\x01\x00\x00\x00\x00\x00\x00")
            except Exception:
                pass
        finally:
            try: conn.close()
            except Exception: pass
            if tunnel:
                try: tunnel.close()
                except Exception: pass

    def _run_server(self):
        self.server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server_socket.bind(("127.0.0.1", self.listen_port))
        self.server_socket.listen(128)
        self.server_socket.settimeout(1.0)
        while self.running:
            try:
                conn, addr = self.server_socket.accept()
                threading.Thread(target=self.handle_client, args=(conn, addr), daemon=True).start()
            except socket.timeout:
                continue
            except Exception:
                if self.running:
                    break
        try: self.server_socket.close()
        except Exception: pass

    def start(self, config):
        if self.running:
            self.stop()
        self.current_config = config
        self.running = True
        self._save_state()
        self.thread = threading.Thread(target=self._run_server, daemon=True)
        self.thread.start()
        time.sleep(0.5)
        return True

    def stop(self):
        self.running = False
        if self.server_socket:
            try: self.server_socket.close()
            except Exception: pass
        if self.thread:
            self.thread.join(timeout=3)
        self.thread = None
        self.server_socket = None

    def status(self):
        return {
            "running": self.running,
            "port": self.listen_port,
            "config": self.current_config,
        }

engine = ProxyEngine()


# ─── HTTP 路由 ───

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send_json(self, data, code=200):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", len(body))
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, path):
        filepath = os.path.join(APP_DIR, path)
        if not os.path.isfile(filepath):
            self.send_error(404)
            return
        with open(filepath, "rb") as f:
            content = f.read()
        ct = "text/html" if path.endswith(".html") else "text/css" if path.endswith(".css") else "application/javascript"
        self.send_response(200)
        self.send_header("Content-Type", f"{ct}; charset=utf-8")
        self.send_header("Content-Length", len(content))
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        if self.path == "/":
            self._send_html("index.html")
        elif self.path == "/api/status":
            self._send_json(engine.status())
        elif self.path == "/api/servers":
            try:
                with open(CONFIG_FILE) as f:
                    servers = json.load(f)
            except Exception:
                servers = []
            self._send_json(servers)
        elif self.path == "/api/ip":
            try:
                r = subprocess.run(["curl", "-x", f"socks5h://127.0.0.1:{engine.listen_port}",
                                    "-sS", "--connect-timeout", "8", "https://api.ipify.org"],
                                   capture_output=True, text=True, timeout=12)
                ip = r.stdout.strip() if r.returncode == 0 else "offline"
            except Exception:
                ip = "error"
            self._send_json({"ip": ip})
        elif self.path == "/api/sysproxy":
            try:
                port = subprocess.run(["gsettings", "get", "org.gnome.system.proxy.socks", "port"],
                                      capture_output=True, text=True).stdout.strip()
            except Exception:
                port = "?"
            self._send_json({"port": port})
        elif self.path == "/app.js":
            self._send_html("app.js")
        else:
            self.send_error(404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length)) if length > 0 else {}

        if self.path == "/api/start":
            server = body.get("server")
            if not server:
                self._send_json({"error": "no server"}, 400)
                return
            ok = engine.start(server)
            self._send_json({"ok": ok, "port": engine.listen_port})

        elif self.path == "/api/stop":
            engine.stop()
            self._send_json({"ok": True})

        elif self.path == "/api/save":
            servers = body if isinstance(body, list) else body.get("servers", [])
            if not servers:
                self._send_json({"error": "empty servers"}, 400)
                return
            try:
                os.makedirs(APP_DIR, exist_ok=True)
                with open(CONFIG_FILE, "w") as f:
                    json.dump(servers, f, ensure_ascii=False, indent=2)
                self._send_json({"ok": True})
            except Exception as e:
                self._send_json({"error": str(e)}, 500)

        elif self.path == "/api/port":
            port = body.get("port", 11080)
            engine.listen_port = int(port)
            engine._save_state()
            self._send_json({"ok": True, "port": port})

        elif self.path == "/api/sysproxy":
            port = body.get("port", 7897)
            try:
                subprocess.run(["gsettings", "set", "org.gnome.system.proxy", "mode", "manual"], timeout=3)
                subprocess.run(["gsettings", "set", "org.gnome.system.proxy.socks", "host", "127.0.0.1"], timeout=3)
                subprocess.run(["gsettings", "set", "org.gnome.system.proxy.socks", "port", str(port)], timeout=3)
                self._send_json({"ok": True, "port": port})
            except Exception as e:
                self._send_json({"error": str(e)}, 500)

        else:
            self.send_error(404)


def main():
    os.makedirs(APP_DIR, exist_ok=True)
    if not os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, "w") as f:
            json.dump([], f)

    server = HTTPServer(("127.0.0.1", PORT), Handler)
    server.allow_reuse_address = True
    print(f"Centaur-superdoor: http://127.0.0.1:{PORT}")
    sys.stdout.flush()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        engine.stop()
        server.server_close()


if __name__ == "__main__":
    main()
