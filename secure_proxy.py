#!/usr/bin/env python3
"""Fail-closed local proxy for the fixed Claude residential egress."""

from __future__ import annotations

import base64
import ipaddress
import json
import os
import select
import socket
import ssl
import struct
import threading
import time
import urllib.parse


CONFIG_PATH = os.path.expanduser("~/.config/chain-proxy/config.json")
CONTROL_PATH = os.path.expanduser("~/.local/state/chain-proxy/control.sock")
PROXY_SOCKET_PATH = os.path.expanduser("~/.local/state/chain-proxy/proxy.sock")
MAX_HEADER = 64 * 1024
MAX_HTTP_BODY = 1024 * 1024


def recv_exact(sock: socket.socket, size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise ConnectionError("unexpected EOF")
        data.extend(chunk)
    return bytes(data)


def recv_headers(sock: socket.socket) -> tuple[bytes, bytes]:
    data = bytearray()
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(4096)
        if not chunk:
            raise ConnectionError("unexpected EOF while reading headers")
        data.extend(chunk)
        if len(data) > MAX_HEADER:
            raise ValueError("headers too large")
    head, rest = bytes(data).split(b"\r\n\r\n", 1)
    return head, rest


def decode_chunked(body: bytes) -> bytes:
    result = bytearray()
    pos = 0
    while True:
        end = body.find(b"\r\n", pos)
        if end < 0:
            raise ValueError("invalid chunked response")
        size = int(body[pos:end].split(b";", 1)[0], 16)
        pos = end + 2
        if size == 0:
            return bytes(result)
        result.extend(body[pos : pos + size])
        pos += size + 2


class SecureChainProxy:
    def __init__(self, config: dict):
        self.config = config
        self.listen = config["listen"]
        self.first_hop = config["first_hop"]
        self.second_hop = config["second_hop"]
        self.expected = config["expected_exit"]
        self.guard_config = config.get("guard", {})
        self.state_lock = threading.Lock()
        self.ready = False
        self.reason = "starting"
        self.last_verified = None
        self.active_lock = threading.Lock()
        self.active_pairs: set[tuple[socket.socket, socket.socket]] = set()
        self.dns_lock = threading.Lock()
        self.dns_cache: dict[str, tuple[float, str]] = {}
        self.stop_event = threading.Event()

    def log(self, message: str) -> None:
        print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {message}", flush=True)

    def set_ready(self, ready: bool, reason: str) -> None:
        should_close = False
        with self.state_lock:
            old_ready = self.ready
            self.ready = ready
            self.reason = reason
            if ready:
                self.last_verified = int(time.time())
            should_close = old_ready and not ready
        if old_ready != ready:
            self.log("exit guard ready" if ready else f"exit guard blocked: {reason}")
        if should_close:
            self.close_active_tunnels()

    def status(self) -> dict:
        with self.state_lock:
            ready = self.ready
            reason = self.reason
            last_verified = self.last_verified
        with self.active_lock:
            active = len(self.active_pairs)
        ip = self.expected["ip"]
        masked_ip = ".".join(ip.split(".")[:2] + ["x", "x"])
        return {
            "ready": ready,
            "reason": reason,
            "exit": masked_ip,
            "country": self.expected["country"],
            "asn": self.expected["asn"],
            "last_verified": last_verified,
            "active_tunnels": active,
        }

    def is_ready(self) -> bool:
        with self.state_lock:
            return self.ready

    def close_active_tunnels(self) -> None:
        with self.active_lock:
            pairs = list(self.active_pairs)
            self.active_pairs.clear()
        for pair in pairs:
            for sock in pair:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    sock.close()
                except OSError:
                    pass

    @staticmethod
    def socks5_address(target_host: str) -> bytes:
        try:
            address = ipaddress.ip_address(target_host)
        except ValueError:
            encoded = target_host.encode("idna")
            if not encoded or len(encoded) > 255:
                raise ValueError("invalid SOCKS hostname")
            return b"\x03" + bytes([len(encoded)]) + encoded
        if address.version != 4:
            raise ValueError("IPv6 is disabled for this proxy")
        return b"\x01" + address.packed

    @staticmethod
    def read_socks5_reply(upstream: socket.socket) -> None:
        reply = recv_exact(upstream, 4)
        if reply[0] != 5 or reply[1] != 0:
            code = reply[1] if len(reply) > 1 else "?"
            raise ConnectionError(f"SOCKS connect failed ({code})")
        atyp = reply[3]
        if atyp == 1:
            recv_exact(upstream, 4)
        elif atyp == 3:
            recv_exact(upstream, recv_exact(upstream, 1)[0])
        elif atyp == 4:
            recv_exact(upstream, 16)
        else:
            raise ConnectionError("invalid SOCKS reply")
        recv_exact(upstream, 2)

    def socks5_connect(self, target_host: str, target_port: int) -> socket.socket:
        upstream = socket.create_connection(
            (self.first_hop["host"], int(self.first_hop["port"])), timeout=15
        )
        try:
            upstream.sendall(b"\x05\x01\x00")
            if recv_exact(upstream, 2) != b"\x05\x00":
                raise ConnectionError("first-hop SOCKS authentication failed")
            request = (
                b"\x05\x01\x00"
                + self.socks5_address(target_host)
                + struct.pack(">H", target_port)
            )
            upstream.sendall(request)
            self.read_socks5_reply(upstream)
            return upstream
        except Exception:
            upstream.close()
            raise

    def connect_residential_socks5(self, target_host: str, target_port: int) -> socket.socket:
        sh = self.second_hop
        tunnel = self.socks5_connect(sh["host"], int(sh["port"]))
        username = str(sh.get("username", "")).encode()
        password = str(sh.get("password", "")).encode()
        if not username or not password or len(username) > 255 or len(password) > 255:
            tunnel.close()
            raise ValueError("invalid residential SOCKS credentials")
        try:
            tunnel.sendall(b"\x05\x01\x02")
            if recv_exact(tunnel, 2) != b"\x05\x02":
                raise ConnectionError("residential SOCKS authentication method rejected")
            tunnel.sendall(
                b"\x01"
                + bytes([len(username)])
                + username
                + bytes([len(password)])
                + password
            )
            if recv_exact(tunnel, 2) != b"\x01\x00":
                raise ConnectionError("residential SOCKS authentication failed")
            tunnel.sendall(
                b"\x05\x01\x00"
                + self.socks5_address(target_host)
                + struct.pack(">H", target_port)
            )
            self.read_socks5_reply(tunnel)
            return tunnel
        except Exception:
            tunnel.close()
            raise

    def connect_residential_http(self, target_host: str, target_port: int) -> socket.socket:
        sh = self.second_hop
        tunnel = self.socks5_connect(sh["host"], int(sh["port"]))
        auth = base64.b64encode(f"{sh['username']}:{sh['password']}".encode()).decode()
        request = (
            f"CONNECT {target_host}:{target_port} HTTP/1.0\r\n"
            f"Proxy-Authorization: Basic {auth}\r\n"
            "\r\n"
        )
        try:
            tunnel.sendall(request.encode("ascii"))
            head, rest = recv_headers(tunnel)
            status = head.split(b"\r\n", 1)[0].split()
            if len(status) < 2 or status[1] != b"200":
                raise ConnectionError("residential proxy rejected CONNECT")
            if rest:
                raise ConnectionError("unexpected residential proxy response body")
            return tunnel
        except Exception:
            tunnel.close()
            raise

    def connect_residential(self, target_host: str, target_port: int) -> socket.socket:
        proxy_type = str(self.second_hop.get("type", "http")).lower()
        if proxy_type in {"socks5", "socks5h"}:
            return self.connect_residential_socks5(target_host, target_port)
        if proxy_type == "http":
            return self.connect_residential_http(target_host, target_port)
        raise ValueError("unsupported residential proxy type")

    def https_get(self, host: str, path: str, target_ip: str) -> bytes:
        raw = self.connect_residential(target_ip, 443)
        context = ssl.create_default_context()
        tls = context.wrap_socket(raw, server_hostname=host)
        try:
            request = (
                f"GET {path} HTTP/1.1\r\nHost: {host}\r\n"
                "User-Agent: chain-proxy-guard/1.0\r\n"
                "Accept: application/json,text/plain,*/*\r\n"
                "Accept-Encoding: identity\r\nConnection: close\r\n\r\n"
            )
            tls.sendall(request.encode("ascii"))
            response = bytearray()
            while len(response) <= MAX_HTTP_BODY + MAX_HEADER:
                chunk = tls.recv(16384)
                if not chunk:
                    break
                response.extend(chunk)
            if len(response) > MAX_HTTP_BODY + MAX_HEADER:
                raise ValueError("HTTP response too large")
        finally:
            tls.close()
        head, body = bytes(response).split(b"\r\n\r\n", 1)
        lines = head.split(b"\r\n")
        status = lines[0].split()
        if len(status) < 2 or status[1] != b"200":
            raise ConnectionError("guard endpoint returned non-200 response")
        headers = {}
        for line in lines[1:]:
            if b":" in line:
                key, value = line.split(b":", 1)
                headers[key.strip().lower()] = value.strip().lower()
        if headers.get(b"transfer-encoding") == b"chunked":
            body = decode_chunked(body)
        return body

    def resolve_doh(self, hostname: str) -> str:
        try:
            address = ipaddress.ip_address(hostname)
            if address.version != 4:
                raise ValueError("IPv6 is disabled for this proxy")
            return str(address)
        except ValueError:
            pass
        now = time.monotonic()
        with self.dns_lock:
            cached = self.dns_cache.get(hostname)
            if cached and cached[0] > now:
                return cached[1]
        last_error = None
        for provider in self.config["dns"]["providers"]:
            try:
                query = urllib.parse.quote(hostname, safe="")
                path = provider["path"].format(name=query)
                body = self.https_get(provider["host"], path, provider["bootstrap_ip"])
                payload = json.loads(body)
                for answer in payload.get("Answer", []):
                    if answer.get("type") == 1:
                        ip = str(ipaddress.IPv4Address(answer["data"]))
                        ttl = max(30, min(int(answer.get("TTL", 300)), 600))
                        with self.dns_lock:
                            self.dns_cache[hostname] = (now + ttl, ip)
                        return ip
            except Exception as exc:
                last_error = exc
        raise ConnectionError(f"residential DoH resolution failed: {last_error}")

    def fetch(self, host: str, path: str) -> bytes:
        proxy_type = str(self.second_hop.get("type", "http")).lower()
        target = host if proxy_type in {"socks5", "socks5h"} else self.resolve_doh(host)
        return self.https_get(host, path, target)

    def verify_exit(self, full: bool) -> tuple[bool, str]:
        expected_ip = self.expected["ip"]
        try:
            ipify = self.fetch("api.ipify.org", "/").decode().strip()
            trace = self.fetch("www.cloudflare.com", "/cdn-cgi/trace").decode()
            trace_data = dict(
                line.split("=", 1) for line in trace.splitlines() if "=" in line
            )
            if ipify != expected_ip or trace_data.get("ip") != expected_ip:
                return False, "fixed exit IP mismatch"
            if trace_data.get("loc") != self.expected["country"]:
                return False, "exit country mismatch"
            if full:
                info = json.loads(self.fetch("ipwho.is", "/"))
                if info.get("ip") != expected_ip or info.get("country_code") != self.expected["country"]:
                    return False, "independent exit identity mismatch"
                if int(info.get("connection", {}).get("asn", 0)) != int(self.expected["asn"]):
                    return False, "exit ASN mismatch"
            return True, "verified"
        except Exception:
            return False, "exit verification unavailable"

    def guard_loop(self) -> None:
        interval = int(self.guard_config.get("interval_seconds", 5))
        full_interval = int(self.guard_config.get("full_check_seconds", 300))
        last_full = 0.0
        while not self.stop_event.is_set():
            full = time.monotonic() - last_full >= full_interval
            ok, reason = self.verify_exit(full=full)
            if ok and full:
                last_full = time.monotonic()
            self.set_ready(ok, reason)
            self.stop_event.wait(interval)

    def relay(self, client: socket.socket, upstream: socket.socket) -> None:
        client.settimeout(None)
        upstream.settimeout(None)
        pair = (client, upstream)
        with self.active_lock:
            self.active_pairs.add(pair)
        try:
            if not self.is_ready():
                return
            sockets = [client, upstream]
            while self.is_ready():
                readable, _, errored = select.select(sockets, [], sockets, 30)
                if errored:
                    return
                for source in readable:
                    data = source.recv(65536)
                    if not data:
                        return
                    destination = upstream if source is client else client
                    destination.sendall(data)
        finally:
            with self.active_lock:
                self.active_pairs.discard(pair)
            for sock in pair:
                try:
                    sock.close()
                except OSError:
                    pass

    def parse_socks_request(self, client: socket.socket) -> tuple[str, int]:
        version, methods = recv_exact(client, 2)
        if version != 5:
            raise ValueError("not SOCKS5")
        recv_exact(client, methods)
        client.sendall(b"\x05\x00")
        version, command, _, atyp = recv_exact(client, 4)
        if version != 5 or command != 1:
            raise ValueError("unsupported SOCKS command")
        if atyp == 1:
            host = socket.inet_ntoa(recv_exact(client, 4))
        elif atyp == 3:
            host = recv_exact(client, recv_exact(client, 1)[0]).decode("idna")
        else:
            raise ValueError("IPv6 SOCKS targets are disabled")
        return host, struct.unpack(">H", recv_exact(client, 2))[0]

    def handle_socks(self, client: socket.socket) -> None:
        try:
            host, port = self.parse_socks_request(client)
            proxy_type = str(self.second_hop.get("type", "http")).lower()
            target = host if proxy_type in {"socks5", "socks5h"} else self.resolve_doh(host)
            upstream = self.connect_residential(target, port)
            client.sendall(b"\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00")
            self.relay(client, upstream)
        except Exception:
            try:
                client.sendall(b"\x05\x01\x00\x01\x00\x00\x00\x00\x00\x00")
            except OSError:
                pass

    def handle_http(self, client: socket.socket) -> None:
        try:
            head, pending = recv_headers(client)
            first_line = head.split(b"\r\n", 1)[0].decode("ascii", errors="replace")
            parts = first_line.split()
            if len(parts) < 2 or parts[0].upper() != "CONNECT":
                client.sendall(b"HTTP/1.1 405 Method Not Allowed\r\nContent-Length: 0\r\n\r\n")
                return
            authority = parts[1]
            host, port_text = authority.rsplit(":", 1) if ":" in authority else (authority, "443")
            proxy_type = str(self.second_hop.get("type", "http")).lower()
            target = host if proxy_type in {"socks5", "socks5h"} else self.resolve_doh(host)
            upstream = self.connect_residential(target, int(port_text))
            client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            if pending:
                upstream.sendall(pending)
            self.relay(client, upstream)
        except Exception:
            try:
                client.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
            except OSError:
                pass

    def handle_client(self, client: socket.socket) -> None:
        client.settimeout(15)
        try:
            if not self.is_ready():
                client.close()
                return
            first = client.recv(1, socket.MSG_PEEK)
            if first == b"\x05":
                self.handle_socks(client)
            else:
                self.handle_http(client)
        finally:
            try:
                client.close()
            except OSError:
                pass

    def control_loop(self) -> None:
        os.makedirs(os.path.dirname(CONTROL_PATH), mode=0o700, exist_ok=True)
        try:
            os.unlink(CONTROL_PATH)
        except FileNotFoundError:
            pass
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(CONTROL_PATH)
        os.chmod(CONTROL_PATH, 0o600)
        server.listen(8)
        while not self.stop_event.is_set():
            conn, _ = server.accept()
            with conn:
                try:
                    request = conn.recv(128).decode().strip()
                    if request == "verify":
                        ok, reason = self.verify_exit(full=True)
                        self.set_ready(ok, reason)
                    response = self.status()
                    try:
                        conn.sendall((json.dumps(response) + "\n").encode())
                    except BrokenPipeError:
                        pass
                except Exception:
                    try:
                        conn.sendall(b'{"ready":false,"reason":"control error"}\n')
                    except (BrokenPipeError, ConnectionResetError):
                        pass

    def unix_proxy_loop(self) -> None:
        try:
            os.unlink(PROXY_SOCKET_PATH)
        except FileNotFoundError:
            pass
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(PROXY_SOCKET_PATH)
        os.chmod(PROXY_SOCKET_PATH, 0o600)
        server.listen(128)
        while not self.stop_event.is_set():
            client, _ = server.accept()
            threading.Thread(target=self.handle_client, args=(client,), daemon=True).start()

    def serve(self) -> None:
        threading.Thread(target=self.control_loop, daemon=True).start()
        threading.Thread(target=self.unix_proxy_loop, daemon=True).start()
        threading.Thread(target=self.guard_loop, daemon=True).start()
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((self.listen["host"], int(self.listen["port"])))
        server.listen(128)
        self.log(f"listening on {self.listen['host']}:{self.listen['port']} (fail-closed)")
        while True:
            client, _ = server.accept()
            threading.Thread(target=self.handle_client, args=(client,), daemon=True).start()


def main() -> None:
    with open(CONFIG_PATH, encoding="utf-8") as config_file:
        config = json.load(config_file)
    SecureChainProxy(config).serve()


if __name__ == "__main__":
    main()
