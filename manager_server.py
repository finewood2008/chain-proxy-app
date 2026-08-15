#!/usr/bin/env python3
"""Local manager for Centaur-superdoor secure egress profiles."""

from __future__ import annotations

import json
import os
import secrets
import shlex
import signal
import socket
import subprocess
import socketserver
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from secure_proxy import SecureChainProxy
from paths import (
    CONFIG_PATH as _CONFIG_PATH,
    PROFILES_PATH as _PROFILES_PATH,
    CONTROL_PATH as _CONTROL_PATH,
    MANAGER_SOCKET_PATH as _MANAGER_SOCKET_PATH,
    LOG_PATH as _LOG_PATH,
    ensure_dirs,
)

IS_MACOS = sys.platform == "darwin"

APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = Path(_CONFIG_PATH)
PROFILES_PATH = Path(_PROFILES_PATH)
CONTROL_PATH = Path(_CONTROL_PATH)
MANAGER_SOCKET_PATH = Path(_MANAGER_SOCKET_PATH)
LOG_PATH = Path(_LOG_PATH)
PORT = 8531
PROXY_SCRIPT = APP_DIR / "secure_proxy.py"
MAX_REQUEST_BODY = 64 * 1024
MAX_IMPORT_COMMAND = 4096
PROFILE_LOCK = threading.Lock()

DEFAULT_DNS = {
    "providers": [
        {
            "host": "cloudflare-dns.com",
            "bootstrap_ip": "104.16.248.249",
            "path": "/dns-query?name={name}&type=A",
        },
        {
            "host": "dns.google",
            "bootstrap_ip": "8.8.8.8",
            "path": "/resolve?name={name}&type=A",
        },
    ]
}

_APP_SPECS_LINUX = {
    "code": {
        "name": "Claude Code",
        "match": "@anthropic-ai/claude-code/bin/claude.exe",
        "wrapper_match": "@anthropic-ai/claude-code/bin/claude.exe",
        "proxy_kind": "env",
    },
    "desktop": {
        "name": "Claude Desktop",
        "match": "/usr/lib/claude-desktop/claude-desktop",
        "wrapper_match": "/usr/lib/claude-desktop/claude-desktop",
        "proxy_kind": "argument",
    },
    "browser": {
        "name": "Centaur-superdoor 浏览器",
        "match": "--user-data-dir=/home/user/.local/share/claude-chain-proxy-electron",
        "wrapper_match": "--user-data-dir=/home/user/.local/share/claude-chain-proxy-electron",
        "proxy_kind": "argument",
    },
}

_APP_SPECS_MACOS = {
    "code": {
        "name": "Claude Code",
        "match": "@anthropic-ai/claude-code",
        "wrapper_match": "@anthropic-ai/claude-code",
        "proxy_kind": "env",
    },
    "desktop": {
        "name": "Claude Desktop",
        "match": "/Applications/Claude.app/Contents/MacOS/Claude",
        "wrapper_match": "/Applications/Claude.app/Contents/MacOS/Claude",
        "proxy_kind": "argument",
    },
    "browser": {
        "name": "Centaur-superdoor 浏览器",
        "match": "Centaur-superdoor.app",
        "wrapper_match": "Centaur-superdoor.app",
        "proxy_kind": "argument",
        # The proxy server is injected via app.commandLine.appendSwitch and
        # therefore never appears in the process argv on macOS; the browser
        # is self-configuring, so treat it as proxied whenever it runs.
        "self_configured": True,
    },
}

APP_SPECS = _APP_SPECS_MACOS if IS_MACOS else _APP_SPECS_LINUX


def read_json(path: Path) -> dict:
    try:
        with path.open(encoding="utf-8") as source:
            return json.load(source)
    except (OSError, ValueError):
        return {}


def write_json_private(path: Path, data: dict) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as target:
            json.dump(data, target, ensure_ascii=False, indent=2)
            target.write("\n")
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def profile_document() -> dict:
    document = read_json(PROFILES_PATH)
    if isinstance(document.get("profiles"), list):
        return document

    active = read_json(CONFIG_PATH)
    if not active:
        return {"version": 1, "active_profile_id": None, "profiles": []}

    profile_id = secrets.token_hex(8)
    active["id"] = profile_id
    active["name"] = active.get("name", "US Residential")
    document = {
        "version": 1,
        "active_profile_id": profile_id,
        "profiles": [active],
    }
    write_json_private(PROFILES_PATH, document)
    return document


def public_profile(profile: dict, active_profile_id: str | None) -> dict:
    expected = profile.get("expected_exit", {})
    first_hop = profile.get("first_hop", {})
    second_hop = profile.get("second_hop", {})
    return {
        "id": profile.get("id"),
        "name": profile.get("name", "Unnamed profile"),
        "active": profile.get("id") == active_profile_id,
        "first_hop": {
            "host": first_hop.get("host", "127.0.0.1"),
            "port": first_hop.get("port", 17897),
        },
        "expected_exit": {
            "ip": expected.get("ip", "unknown"),
            "country": expected.get("country", "unknown"),
            "asn": expected.get("asn", "unknown"),
            "timezone": expected.get("timezone", "unknown"),
        },
        "second_hop": {
            "type": second_hop.get("type", "unknown"),
            "configured": bool(second_hop.get("host") and second_hop.get("port")),
            "has_username": bool(second_hop.get("username")),
            "has_password": bool(second_hop.get("password")),
        },
    }


def public_profiles() -> dict:
    document = profile_document()
    active_id = document.get("active_profile_id")
    return {
        "active_profile_id": active_id,
        "profiles": [public_profile(profile, active_id) for profile in document["profiles"]],
    }


def clean_text(value: object, field: str, max_length: int = 160) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} is required")
    result = value.strip()
    if not result or len(result) > max_length or any(ord(char) < 32 for char in result):
        raise ValueError(f"invalid {field}")
    return result


def clean_port(value: object, field: str) -> int:
    try:
        result = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid {field}") from exc
    if not 1 <= result <= 65535:
        raise ValueError(f"invalid {field}")
    return result


def clean_asn(value: object) -> int:
    try:
        result = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid exit ASN") from exc
    if result < 1:
        raise ValueError("invalid exit ASN")
    return result


def validate_ip(value: object) -> str:
    result = clean_text(value, "exit IP", 45)
    try:
        socket.inet_pton(socket.AF_INET, result)
    except OSError as exc:
        raise ValueError("invalid exit IP") from exc
    return result


def validate_country(value: object) -> str:
    result = clean_text(value, "exit country", 2).upper()
    if len(result) != 2 or not result.isalpha() or not result.isascii():
        raise ValueError("invalid exit country")
    return result


def parse_curl_proxy_command(command: object) -> dict:
    if not isinstance(command, str) or not command.strip() or len(command) > MAX_IMPORT_COMMAND:
        raise ValueError("invalid curl proxy command")
    try:
        tokens = shlex.split(command, posix=True)
    except ValueError as exc:
        raise ValueError("invalid curl proxy command") from exc
    if not tokens or Path(tokens[0]).name != "curl":
        raise ValueError("command must start with curl")

    proxy_urls = []
    targets = []
    index = 1
    while index < len(tokens):
        token = tokens[index]
        if token in {"-x", "--proxy"}:
            if index + 1 >= len(tokens):
                raise ValueError("curl proxy URL is missing")
            proxy_urls.append(tokens[index + 1])
            index += 2
            continue
        elif token.startswith("--proxy="):
            proxy_urls.append(token.split("=", 1)[1])
        elif token.startswith("-x") and token != "-x":
            proxy_urls.append(token[2:])
        elif token in {"-s", "-S", "-sS", "-Ss", "--silent", "--show-error"}:
            pass
        elif token.rstrip("/") == "https://api.ipify.org":
            targets.append(token)
        else:
            raise ValueError("unsupported curl option or target")
        index += 1
    if len(proxy_urls) != 1:
        raise ValueError("exactly one curl proxy URL is required")
    if len(targets) != 1:
        raise ValueError("curl command must target https://api.ipify.org")

    try:
        parsed = urllib.parse.urlsplit(proxy_urls[0])
        port = parsed.port
    except ValueError as exc:
        raise ValueError("invalid SOCKS5 proxy URL") from exc
    if parsed.scheme.lower() != "socks5h":
        raise ValueError("proxy URL must use socks5h://")
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ValueError("invalid SOCKS5 proxy URL")
    if not parsed.hostname or port is None or parsed.username is None or parsed.password is None:
        raise ValueError("SOCKS5 proxy URL must include username, password, host, and port")

    return {
        "type": "socks5h",
        "host": clean_text(urllib.parse.unquote(parsed.hostname), "residential proxy host"),
        "port": clean_port(port, "residential proxy port"),
        "username": clean_text(
            urllib.parse.unquote(parsed.username), "residential proxy username", 512
        ),
        "password": clean_text(
            urllib.parse.unquote(parsed.password), "residential proxy password", 512
        ),
        "note": "Imported from Centaur-superdoor curl format",
    }


def detect_proxy_exit(second_hop: dict, first_hop: dict) -> dict:
    probe_config = {
        "listen": {"host": "127.0.0.1", "port": 11080},
        "first_hop": first_hop,
        "second_hop": second_hop,
        "expected_exit": {"ip": "0.0.0.0", "country": "ZZ", "asn": 1},
        "guard": {},
        "dns": DEFAULT_DNS,
    }
    probe = SecureChainProxy(probe_config)
    try:
        detected_ip = probe.fetch("api.ipify.org", "/").decode().strip()
        validate_ip(detected_ip)
        info = json.loads(probe.fetch("ipwho.is", "/"))
        info_ip = validate_ip(info.get("ip"))
        country = validate_country(info.get("country_code"))
        asn = clean_asn(info.get("connection", {}).get("asn"))
        timezone = clean_text(info.get("timezone", {}).get("id"), "exit timezone", 80)
        if info.get("success") is False or info_ip != detected_ip:
            raise ValueError("exit identity mismatch")
        return {
            "ip": detected_ip,
            "country": country,
            "asn": asn,
            "timezone": timezone,
            "fail_closed": True,
        }
    except Exception as exc:
        raise ValueError("residential proxy detection failed") from exc


def import_curl_profile(payload: dict) -> tuple[dict, dict | None, bool]:
    second_hop = parse_curl_proxy_command(payload.get("command"))
    current_config = read_json(CONFIG_PATH)
    first_hop = current_config.get(
        "first_hop",
        {"type": "socks5", "host": "127.0.0.1", "port": 17897},
    )
    expected = detect_proxy_exit(second_hop, first_hop)
    requested_name = payload.get("name")
    name = (
        clean_text(requested_name, "profile name", 60)
        if isinstance(requested_name, str) and requested_name.strip()
        else f"{expected['country']} Residential {expected['ip']}"
    )
    activate = payload.get("activate", True) is not False

    with PROFILE_LOCK:
        document = profile_document()
        candidates = [
            profile
            for profile in document["profiles"]
            if int(profile.get("second_hop", {}).get("port", 0)) == second_hop["port"]
            and profile.get("second_hop", {}).get("username") == second_hop["username"]
            and (
                profile.get("second_hop", {}).get("host") == second_hop["host"]
                or profile.get("expected_exit", {}).get("ip") == expected["ip"]
            )
        ]
        existing = next(
            (
                profile
                for profile in candidates
                if profile.get("id") == document.get("active_profile_id")
            ),
            candidates[0] if candidates else None,
        )
        profile = {
            "id": existing.get("id") if existing else secrets.token_hex(8),
            "name": existing.get("name", name) if existing and not requested_name else name,
            "listen": existing.get(
                "listen",
                {"host": "127.0.0.1", "port": 11080, "protocol": "socks5+http-connect"},
            ) if existing else {"host": "127.0.0.1", "port": 11080, "protocol": "socks5+http-connect"},
            "first_hop": first_hop,
            "second_hop": second_hop,
            "expected_exit": expected,
            "guard": existing.get("guard", {"interval_seconds": 5, "full_check_seconds": 300})
            if existing else {"interval_seconds": 5, "full_check_seconds": 300},
            "dns": existing.get("dns", DEFAULT_DNS) if existing else DEFAULT_DNS,
        }
        if existing:
            document["profiles"][document["profiles"].index(existing)] = profile
        else:
            document["profiles"].append(profile)
        duplicate_ids = {
            candidate.get("id")
            for candidate in candidates
            if candidate.get("id") != profile["id"]
        }
        if duplicate_ids:
            document["profiles"] = [
                item for item in document["profiles"] if item.get("id") not in duplicate_ids
            ]
        if activate:
            write_json_private(CONFIG_PATH, active_config(profile))
            document["active_profile_id"] = profile["id"]
        write_json_private(PROFILES_PATH, document)

    verification = restart_proxy_and_verify() if activate else None
    return public_profile(profile, document.get("active_profile_id")), verification, bool(existing)


def find_profile(document: dict, profile_id: str) -> dict | None:
    return next(
        (profile for profile in document["profiles"] if profile.get("id") == profile_id),
        None,
    )


def build_profile(payload: dict, existing: dict | None = None) -> dict:
    existing = existing or {}
    supplied_first = payload.get("first_hop", {})
    supplied_second = payload.get("second_hop", {})
    supplied_exit = payload.get("expected_exit", {})
    old_first = existing.get("first_hop", {})
    old_second = existing.get("second_hop", {})
    old_exit = existing.get("expected_exit", {})

    def retained_secret(field: str) -> str:
        value = supplied_second.get(field)
        if isinstance(value, str) and value:
            return clean_text(value, f"residential proxy {field}", 512)
        old_value = old_second.get(field)
        if old_value:
            return str(old_value)
        raise ValueError(f"residential proxy {field} is required")

    profile = {
        "id": existing.get("id") or secrets.token_hex(8),
        "name": clean_text(payload.get("name"), "profile name", 60),
        "listen": existing.get(
            "listen",
            {"host": "127.0.0.1", "port": 11080, "protocol": "socks5+http-connect"},
        ),
        "first_hop": {
            "type": "socks5",
            "host": clean_text(supplied_first.get("host", old_first.get("host")), "first-hop host"),
            "port": clean_port(supplied_first.get("port", old_first.get("port")), "first-hop port"),
            "note": "Mihomo dedicated inbound",
        },
        "second_hop": {
            "type": old_second.get("type", "socks5h"),
            "host": retained_secret("host"),
            "port": clean_port(
                supplied_second.get("port") or old_second.get("port"),
                "residential proxy port",
            ),
            "username": retained_secret("username"),
            "password": retained_secret("password"),
            "note": "Fixed residential proxy",
        },
        "expected_exit": {
            "ip": validate_ip(supplied_exit.get("ip", old_exit.get("ip"))),
            "country": validate_country(supplied_exit.get("country", old_exit.get("country"))),
            "asn": clean_asn(supplied_exit.get("asn", old_exit.get("asn"))),
            "timezone": clean_text(
                supplied_exit.get("timezone", old_exit.get("timezone")), "exit timezone", 80
            ),
            "fail_closed": True,
        },
        "guard": existing.get("guard", {"interval_seconds": 5, "full_check_seconds": 300}),
        "dns": existing.get("dns", DEFAULT_DNS),
    }
    return profile


def active_config(profile: dict) -> dict:
    return {key: value for key, value in profile.items() if key not in {"id", "name"}}


# ─── macOS proxy daemon management ────────────────────────────────────────

MANAGER_LABEL = "com.centaur.superdoor.manager"
LAUNCH_AGENT_PLIST = Path.home() / f"Library/LaunchAgents/{MANAGER_LABEL}.plist"


class ProxyDaemon:
    """Runs ``secure_proxy.py`` as a managed child process (macOS)."""

    def __init__(self) -> None:
        self._process: subprocess.Popen | None = None
        self._lock = threading.RLock()

    def _spawn(self) -> None:
        if not CONFIG_PATH.exists():
            return
        ensure_dirs()
        log_file = LOG_PATH.open("a", encoding="utf-8")
        self._process = subprocess.Popen(
            [sys.executable, str(PROXY_SCRIPT)],
            cwd=str(APP_DIR),
            stdout=log_file,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

    def start(self) -> None:
        with self._lock:
            self.stop()
            self._spawn()

    def restart(self) -> None:
        self.start()

    def stop(self) -> None:
        with self._lock:
            proc = self._process
            self._process = None
            if proc is None:
                return
            if proc.poll() is None:
                try:
                    proc.send_signal(signal.SIGTERM)
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()

    def is_running(self) -> bool:
        with self._lock:
            proc = self._process
        return bool(proc is not None and proc.poll() is None)

    @property
    def pid(self) -> int:
        with self._lock:
            proc = self._process
        return int(proc.pid or 0) if proc else 0


proxy_daemon = ProxyDaemon()


def _macos_process_command(pid: int) -> str:
    try:
        result = subprocess.run(
            ["ps", "-p", str(pid), "-o", "command="],
            capture_output=True,
            text=True,
            timeout=3,
        )
        return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _macos_proxy_connection_count(pid: int) -> int:
    try:
        result = subprocess.run(
            ["lsof", "-n", "-P", "-iTCP:11080", "-a", "-p", str(pid)],
            capture_output=True,
            text=True,
            timeout=3,
        )
        return sum(1 for line in result.stdout.splitlines()[1:] if "ESTABLISHED" in line)
    except (OSError, subprocess.SubprocessError):
        return 0


def _macos_process_environment(pid: int) -> dict:
    try:
        result = subprocess.run(
            ["ps", "Eww", "-p", str(pid), "-o", "command="],
            capture_output=True,
            text=True,
            timeout=3,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    line = result.stdout.strip()
    if not line:
        return {}
    env: dict[str, str] = {}
    for token in shlex.split(line):
        if "=" not in token:
            continue
        if token.startswith(("http://", "https://")):
            continue
        key, value = token.split("=", 1)
        env[key] = value
    return env


def restart_proxy_and_verify() -> dict:
    if IS_MACOS:
        proxy_daemon.restart()
        deadline = time.monotonic() + 12
        status: dict = {"ready": False, "reason": "proxy service is starting"}
        while time.monotonic() < deadline:
            status = proxy_request(timeout=1)
            if status.pop("control_connected", False) and status.get("reason") != "starting":
                break
            time.sleep(0.25)
        if status.get("reason") == "proxy service is starting":
            return status
        return proxy_request("verify", timeout=30)

    result = subprocess.run(
        ["systemctl", "--user", "restart", "chain-proxy.service"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    if result.returncode != 0:
        return {"ready": False, "reason": "proxy service restart failed"}

    deadline = time.monotonic() + 12
    status = {"ready": False, "reason": "proxy service is starting"}
    while time.monotonic() < deadline:
        status = proxy_request(timeout=1)
        if status.pop("control_connected", False) and status.get("reason") != "starting":
            break
        time.sleep(0.25)
    if status.get("reason") == "proxy service is starting":
        return status
    return proxy_request("verify", timeout=30)


def save_profile(payload: dict) -> tuple[dict, dict | None]:
    with PROFILE_LOCK:
        document = profile_document()
        profile_id = payload.get("id")
        existing = find_profile(document, profile_id) if profile_id else None
        if profile_id and not existing:
            raise KeyError("profile not found")
        profile = build_profile(payload, existing)
        if existing:
            document["profiles"][document["profiles"].index(existing)] = profile
        else:
            document["profiles"].append(profile)
        write_json_private(PROFILES_PATH, document)

        verification = None
        if document.get("active_profile_id") == profile["id"]:
            write_json_private(CONFIG_PATH, active_config(profile))
            verification = restart_proxy_and_verify()
        return public_profile(profile, document.get("active_profile_id")), verification


def activate_profile(profile_id: str) -> dict:
    with PROFILE_LOCK:
        document = profile_document()
        profile = find_profile(document, profile_id)
        if not profile:
            raise KeyError("profile not found")
        write_json_private(CONFIG_PATH, active_config(profile))
        document["active_profile_id"] = profile_id
        write_json_private(PROFILES_PATH, document)
        return restart_proxy_and_verify()


def delete_profile(profile_id: str) -> None:
    with PROFILE_LOCK:
        document = profile_document()
        if document.get("active_profile_id") == profile_id:
            raise ValueError("active profile cannot be deleted")
        profile = find_profile(document, profile_id)
        if not profile:
            raise KeyError("profile not found")
        document["profiles"].remove(profile)
        write_json_private(PROFILES_PATH, document)


def proxy_request(command: str = "status", timeout: float = 3.0) -> dict:
    try:
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        client.settimeout(timeout)
        client.connect(str(CONTROL_PATH))
        client.sendall((command + "\n").encode())
        response = bytearray()
        while len(response) < 65536:
            chunk = client.recv(8192)
            if not chunk:
                break
            response.extend(chunk)
            if b"\n" in response:
                break
        client.close()
        result = json.loads(response)
        result["control_connected"] = True
        return result
    except (OSError, ValueError) as exc:
        return {
            "ready": False,
            "reason": str(exc),
            "active_tunnels": 0,
            "control_connected": False,
        }


def systemctl_properties(unit: str) -> dict:
    if IS_MACOS:
        running = proxy_daemon.is_running()
        return {"active": running, "enabled": LAUNCH_AGENT_PLIST.exists(), "pid": proxy_daemon.pid}
    try:
        result = subprocess.run(
            [
                "systemctl",
                "--user",
                "show",
                unit,
                "-p",
                "ActiveState",
                "-p",
                "UnitFileState",
                "-p",
                "MainPID",
            ],
            capture_output=True,
            text=True,
            timeout=3,
        )
        values = {}
        for line in result.stdout.splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                values[key] = value
        return {
            "active": values.get("ActiveState") == "active",
            "enabled": values.get("UnitFileState") == "enabled",
            "pid": int(values.get("MainPID", "0") or 0),
        }
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"active": False, "enabled": False, "pid": 0}


def net_namespace(pid: int) -> str | None:
    if IS_MACOS:
        return None
    try:
        return os.readlink(f"/proc/{pid}/ns/net")
    except OSError:
        return None


def process_environment(pid: int) -> dict[str, str]:
    if IS_MACOS:
        return _macos_process_environment(pid)
    try:
        raw = Path(f"/proc/{pid}/environ").read_bytes()
    except OSError:
        return {}
    result = {}
    for item in raw.split(b"\0"):
        if b"=" not in item:
            continue
        key, value = item.split(b"=", 1)
        result[key.decode(errors="replace")] = value.decode(errors="replace")
    return result


def tcp_state(pid: int) -> tuple[bool, int]:
    if IS_MACOS:
        return False, _macos_proxy_connection_count(pid)
    listening = False
    established = 0
    for table in ("tcp", "tcp6"):
        try:
            lines = Path(f"/proc/{pid}/net/{table}").read_text().splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            fields = line.split()
            local_port = int(fields[1].rsplit(":", 1)[1], 16)
            remote_port = int(fields[2].rsplit(":", 1)[1], 16)
            state = fields[3]
            if local_port == 11080 and state == "0A":
                listening = True
            if state == "01" and 11080 in (local_port, remote_port):
                established += 1
    return listening, established // 2


def has_empty_route_table(pid: int) -> bool:
    if IS_MACOS:
        return False
    try:
        lines = Path(f"/proc/{pid}/net/route").read_text().splitlines()
    except OSError:
        return False
    return len(lines) == 1


def find_app_processes(match: str) -> list[tuple[int, str]]:
    if IS_MACOS:
        try:
            result = subprocess.run(
                ["pgrep", "-fi", match],
                capture_output=True,
                text=True,
                timeout=3,
            )
            pids = [int(line) for line in result.stdout.splitlines() if line.strip().isdigit()]
        except (OSError, ValueError, subprocess.SubprocessError):
            pids = []
        processes = []
        for pid in pids:
            command = _macos_process_command(pid)
            if command:
                processes.append((pid, command))
        return processes
    matches = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            command = (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode()
        except OSError:
            continue
        if match in command:
            matches.append((int(entry.name), command))
    return matches


def _app_status_macos(spec: dict) -> dict:
    processes = find_app_processes(spec["match"])
    pids = [pid for pid, _command in processes]
    proxy_configured = False
    bridge_listening = port_open("127.0.0.1", 11080)
    proxy_connections = 0

    for pid, command in processes:
        if spec["proxy_kind"] == "argument":
            proxy_configured = proxy_configured or "--proxy-server=socks5://127.0.0.1:11080" in command
        else:
            env = process_environment(pid)
            proxy_configured = proxy_configured or (
                env.get("HTTPS_PROXY") == "http://127.0.0.1:11080"
                and env.get("ALL_PROXY") == "socks5h://127.0.0.1:11080"
            )
        proxy_connections = max(proxy_connections, _macos_proxy_connection_count(pid))

    running = bool(processes)
    if spec.get("self_configured"):
        proxy_configured = running
    # macOS has no network namespace: Chromium-level proxy enforcement
    # (proxy-server + host-resolver-rules) is the isolation boundary.
    isolated = running and proxy_configured
    protected = running and proxy_configured and bridge_listening
    if not running:
        state = "stopped"
    elif protected and proxy_connections:
        state = "proxied"
    elif protected:
        state = "protected"
    else:
        state = "unsafe"

    return {
        "name": spec["name"],
        "running": running,
        "protected": protected,
        "state": state,
        "isolated": isolated,
        "sandbox_wrapped": False,
        "route_isolated": False,
        "proxy_configured": proxy_configured,
        "bridge_listening": bridge_listening,
        "proxy_connections": proxy_connections,
        "processes": len(pids),
        "pids": pids,
        "network_namespaces": [],
    }


def app_status(spec: dict, host_namespace: str | None) -> dict:
    if IS_MACOS:
        return _app_status_macos(spec)
    processes = find_app_processes(spec["match"])
    wrappers = find_app_processes(spec["wrapper_match"])
    namespaces = set()
    proxy_configured = False
    bridge_listening = False
    proxy_connections = 0
    route_isolated = False
    pids = []

    for pid, command in processes:
        namespace = net_namespace(pid)
        if namespace:
            namespaces.add(namespace)
        pids.append(pid)
        route_isolated = route_isolated or has_empty_route_table(pid)
        if spec["proxy_kind"] == "argument":
            proxy_configured = proxy_configured or "--proxy-server=socks5://127.0.0.1:11080" in command
        else:
            env = process_environment(pid)
            proxy_configured = proxy_configured or (
                env.get("HTTPS_PROXY") == "http://127.0.0.1:11080"
                and env.get("ALL_PROXY") == "socks5h://127.0.0.1:11080"
            )
        listening, connections = tcp_state(pid)
        bridge_listening = bridge_listening or listening
        proxy_connections = max(proxy_connections, connections)

    running = bool(processes)
    wrapped = any(
        "bwrap " in command and "--unshare-net" in command
        for _pid, command in wrappers
    )
    if spec["proxy_kind"] == "env" and wrapped and route_isolated and bridge_listening:
        # The service sandbox cannot always read bwrap child environments. The
        # isolated app has no route other than its local fail-closed bridge.
        proxy_configured = True
    namespace_isolated = bool(namespaces) and host_namespace not in namespaces
    isolated = running and wrapped and (namespace_isolated or route_isolated)
    protected = running and isolated and proxy_configured and bridge_listening
    if not running:
        state = "stopped"
    elif protected and proxy_connections:
        state = "proxied"
    elif protected:
        state = "protected"
    else:
        state = "unsafe"

    return {
        "name": spec["name"],
        "running": running,
        "protected": protected,
        "state": state,
        "isolated": isolated,
        "sandbox_wrapped": wrapped,
        "route_isolated": route_isolated,
        "proxy_configured": proxy_configured,
        "bridge_listening": bridge_listening,
        "proxy_connections": proxy_connections,
        "processes": len(pids),
        "pids": pids,
        "network_namespaces": sorted(namespaces),
    }


def port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.4):
            return True
    except OSError:
        return False


def dashboard_status() -> dict:
    config = read_json(CONFIG_PATH)
    profiles = profile_document()
    active_profile = find_profile(profiles, profiles.get("active_profile_id"))
    expected = config.get("expected_exit", {})
    first_hop = config.get("first_hop", {})
    guard = proxy_request()
    guard.pop("control_connected", None)
    host_namespace = net_namespace(os.getpid())
    apps = {
        key: app_status(spec, host_namespace)
        for key, spec in APP_SPECS.items()
    }
    service = systemctl_properties("chain-proxy.service")
    first_hop_ready = port_open(
        str(first_hop.get("host", "127.0.0.1")), int(first_hop.get("port", 17897))
    )
    ready = bool(guard.get("ready") and service["active"] and first_hop_ready)
    return {
        "ready": ready,
        "profile": {
            "id": profiles.get("active_profile_id"),
            "name": active_profile.get("name", "Unknown") if active_profile else "Unknown",
        },
        "guard": guard,
        "expected_exit": {
            "ip": expected.get("ip", "unknown"),
            "country": expected.get("country", "unknown"),
            "asn": expected.get("asn", "unknown"),
            "timezone": expected.get("timezone", "unknown"),
        },
        "service": service,
        "first_hop": {
            "ready": first_hop_ready,
            "host": first_hop.get("host", "127.0.0.1"),
            "port": first_hop.get("port", 17897),
        },
        "apps": apps,
        "host_network_namespace": host_namespace,
        "generated_at": int(time.time()),
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "CentaurSuperdoor/3"

    def log_message(self, *_args) -> None:
        pass

    def send_bytes(self, content: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, data: dict, status: int = 200) -> None:
        self.send_bytes(
            json.dumps(data, ensure_ascii=False).encode(),
            "application/json; charset=utf-8",
            status,
        )

    def read_json_body(self) -> dict:
        if self.headers.get_content_type() != "application/json":
            raise ValueError("application/json is required")
        length = int(self.headers.get("Content-Length", "0"))
        if length < 1 or length > MAX_REQUEST_BODY:
            raise ValueError("invalid request size")
        payload = json.loads(self.rfile.read(length))
        if not isinstance(payload, dict):
            raise ValueError("JSON object is required")
        return payload

    def mutation_allowed(self) -> bool:
        origin = self.headers.get("Origin")
        host = self.headers.get("Host", "").lower()
        allowed_hosts = {
            "127.0.0.1:8531",
            "localhost:8531",
            "127.0.0.1:18531",
            "localhost:18531",
        }
        if host not in allowed_hosts:
            return False
        return not origin or origin.lower() in {f"http://{item}" for item in allowed_hosts}

    def serve_file(self, name: str, content_type: str) -> None:
        path = APP_DIR / name
        try:
            self.send_bytes(path.read_bytes(), content_type)
        except OSError:
            self.send_error(404)

    def do_GET(self) -> None:
        path = urllib.parse.urlsplit(self.path).path
        if path == "/":
            self.serve_file("index.html", "text/html; charset=utf-8")
        elif path == "/app.js":
            self.serve_file("app.js", "application/javascript; charset=utf-8")
        elif path == "/api/dashboard":
            self.send_json(dashboard_status())
        elif path == "/api/profiles":
            self.send_json(public_profiles())
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        path = urllib.parse.urlsplit(self.path).path
        if not self.mutation_allowed():
            self.send_json({"error": "request origin rejected"}, 403)
            return
        if path == "/api/verify":
            result = proxy_request("verify", timeout=30)
            status = dashboard_status()
            status["verification"] = result
            self.send_json(status, 200 if result.get("ready") else 503)
            return
        try:
            payload = self.read_json_body()
            if path == "/api/profiles/save":
                profile, verification = save_profile(payload)
                self.send_json(
                    {"profile": profile, "verification": verification},
                    200,
                )
            elif path == "/api/profiles/import-curl":
                profile, verification, updated = import_curl_profile(payload)
                self.send_json(
                    {
                        "profile": profile,
                        "verification": verification,
                        "updated": updated,
                    },
                    200 if not verification or verification.get("ready") else 503,
                )
            elif path == "/api/profiles/activate":
                profile_id = clean_text(payload.get("id"), "profile id", 64)
                verification = activate_profile(profile_id)
                self.send_json(
                    {"ok": verification.get("ready", False), "verification": verification},
                    200 if verification.get("ready") else 503,
                )
            elif path == "/api/profiles/delete":
                profile_id = clean_text(payload.get("id"), "profile id", 64)
                delete_profile(profile_id)
                self.send_json({"ok": True})
            else:
                self.send_error(404)
        except KeyError:
            self.send_json({"error": "profile not found"}, 404)
        except (ValueError, json.JSONDecodeError) as exc:
            self.send_json({"error": str(exc)}, 400)
        except (OSError, subprocess.SubprocessError):
            self.send_json({"error": "profile operation failed"}, 500)


class ThreadingUnixHTTPServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


def main() -> None:
    ensure_dirs()
    profile_document()
    if IS_MACOS:
        proxy_daemon.start()
    MANAGER_SOCKET_PATH.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        MANAGER_SOCKET_PATH.unlink()
    except FileNotFoundError:
        pass
    unix_server = ThreadingUnixHTTPServer(str(MANAGER_SOCKET_PATH), Handler)
    os.chmod(MANAGER_SOCKET_PATH, 0o600)
    unix_thread = threading.Thread(target=unix_server.serve_forever, daemon=True)
    unix_thread.start()
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Centaur-superdoor: http://127.0.0.1:{PORT}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        unix_server.shutdown()
        unix_server.server_close()
        if IS_MACOS:
            proxy_daemon.stop()
        try:
            MANAGER_SOCKET_PATH.unlink()
        except FileNotFoundError:
            pass


if __name__ == "__main__":
    main()
