#!/usr/bin/env python3
"""Per-instance path/port derivation for Centaur-superdoor.

A single ``SUPERDOOR_INSTANCE`` environment variable names the running
instance.  When empty (the default), everything resolves to the legacy
single-instance layout under ``~/.config/chain-proxy`` and
``~/.local/state/chain-proxy`` so existing deployments keep working
unchanged.  When set (e.g. ``alice``), config/state live in per-instance
subdirectories, which is what lets several independent Superdoor
instances (each with its own residential exit and Claude account) run
side by side.

Environment:
  SUPERDOOR_INSTANCE      instance name; empty = legacy default instance
  SUPERDOOR_MANAGER_PORT  host TCP port for the manager HTTP UI (default 8531)
"""

from __future__ import annotations

import os
import pwd
from pathlib import Path


def instance_name() -> str:
    return os.environ.get("SUPERDOOR_INSTANCE", "").strip()


def home() -> Path:
    """Real host home from the passwd database, NOT the HOME env var.

    Account isolation rewrites HOME so Claude Code binds its login to a
    per-instance directory, but Superdoor's own config/state/socket paths
    must always resolve under the host user's real home regardless of HOME.
    """
    try:
        return Path(pwd.getpwuid(os.getuid()).pw_dir)
    except (KeyError, OSError):
        return Path.home()


def _child(base: Path, name: str) -> Path:
    inst = instance_name()
    return base / inst / name if inst else base / name


def config_dir() -> Path:
    return _child(home() / ".config" / "chain-proxy", "")


def config_path() -> Path:
    return config_dir() / "config.json"


def profiles_path() -> Path:
    return config_dir() / "profiles.json"


def state_dir() -> Path:
    return _child(home() / ".local" / "state" / "chain-proxy", "")


def proxy_socket_path() -> Path:
    return state_dir() / "proxy.sock"


def control_socket_path() -> Path:
    return state_dir() / "control.sock"


def manager_socket_path() -> Path:
    return state_dir() / "manager.sock"


def log_path() -> Path:
    return state_dir() / "chain-proxy.log"


def electron_profile_dir() -> Path:
    inst = instance_name()
    name = "claude-chain-proxy-electron" + (f"-{inst}" if inst else "")
    return home() / ".local" / "share" / name


def electron_runtime_dir() -> Path:
    return state_dir() / "electron-runtime"


def account_home() -> Path:
    """Per-instance HOME used to isolate the Claude login session."""
    inst = instance_name()
    return home() / ".superdoor" / inst / "home" if inst else home()


def manager_port() -> int:
    return int(os.environ.get("SUPERDOOR_MANAGER_PORT", "8531"))


def engine_service() -> str:
    inst = instance_name()
    return f"chain-proxy-{inst}.service" if inst else "chain-proxy.service"


def manager_service() -> str:
    inst = instance_name()
    return f"chain-proxy-manager-{inst}.service" if inst else "chain-proxy-manager.service"


def engine_host() -> str:
    """Host side of the engine TCP listener, from the active config."""
    cfg = read_config()
    return str(cfg.get("listen", {}).get("host", "127.77.0.1"))


def engine_port() -> int:
    """Host side of the engine TCP listener, from the active config."""
    cfg = read_config()
    return int(cfg.get("listen", {}).get("port", 11080))


def read_config() -> dict:
    import json

    try:
        with config_path().open(encoding="utf-8") as source:
            return json.load(source)
    except (OSError, ValueError):
        return {}


if __name__ == "__main__":
    print(f"instance      : {instance_name() or '(default)'}")
    print(f"config.json   : {config_path()}")
    print(f"profiles.json : {profiles_path()}")
    print(f"state dir     : {state_dir()}")
    print(f"proxy.sock    : {proxy_socket_path()}")
    print(f"control.sock  : {control_socket_path()}")
    print(f"manager.sock  : {manager_socket_path()}")
    print(f"manager port  : {manager_port()}")
    print(f"engine host   : {engine_host()}")
    print(f"engine port   : {engine_port()}")
    print(f"electron dir  : {electron_profile_dir()}")
