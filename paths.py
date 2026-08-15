#!/usr/bin/env python3
"""Platform-aware filesystem paths for Centaur-superdoor.

On Linux the app follows the XDG layout (``~/.config``, ``~/.local/state``).
On macOS it uses the native ``~/Library/Application Support`` container. Both
the proxy engine (``secure_proxy.py``) and the manager (``manager_server.py``)
import from here so the config, profile, and control-socket locations always
agree.
"""

from __future__ import annotations

import os
import sys

IS_MACOS = sys.platform == "darwin"

if IS_MACOS:
    # Native macOS container under ~/Library/Application Support.
    BASE_DIR = os.path.expanduser(
        "~/Library/Application Support/Centaur-superdoor"
    )
    STATE_DIR = os.path.join(BASE_DIR, "state")
else:
    # Original Linux XDG layout.
    BASE_DIR = os.path.expanduser("~/.config/chain-proxy")
    STATE_DIR = os.path.expanduser("~/.local/state/chain-proxy")

CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
PROFILES_PATH = os.path.join(BASE_DIR, "profiles.json")

CONTROL_PATH = os.path.join(STATE_DIR, "control.sock")
PROXY_SOCKET_PATH = os.path.join(STATE_DIR, "proxy.sock")
MANAGER_SOCKET_PATH = os.path.join(STATE_DIR, "manager.sock")

LOG_PATH = os.path.join(BASE_DIR, "proxy.log")


def ensure_dirs() -> None:
    os.makedirs(BASE_DIR, mode=0o700, exist_ok=True)
    os.makedirs(STATE_DIR, mode=0o700, exist_ok=True)
