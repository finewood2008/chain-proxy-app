#!/usr/bin/env python3
"""Enter Claude's private network and expose only required desktop sockets."""

from __future__ import annotations

import os
import sys


def bind_fd(args: list[str], source: str, destination: str, read_only: bool) -> None:
    if not os.path.exists(source):
        return
    fd = os.open(source, os.O_PATH)
    os.set_inheritable(fd, True)
    args.extend(("--ro-bind-fd" if read_only else "--bind-fd", str(fd), destination))


def main() -> int:
    if len(sys.argv) < 2:
        print("claude_bwrap.py: missing application command", file=sys.stderr)
        return 2

    uid = os.getuid()
    runtime = f"/run/user/{uid}"
    wayland = os.environ.get("WAYLAND_DISPLAY", "wayland-0")
    xauthority = os.environ.get("XAUTHORITY", "")
    display = os.environ.get("DISPLAY", ":0")
    x_socket = f"/tmp/.X11-unix/X{display.split(':', 1)[-1].split('.', 1)[0]}"

    args = [
        "bwrap",
        "--unshare-net",
        "--unshare-ipc",
        "--unshare-pid",
        "--unshare-uts",
        "--die-with-parent",
        "--dev-bind",
        "/",
        "/",
        "--proc",
        "/proc",
        "--tmpfs",
        "/run",
        "--dir",
        "/run/user",
        "--dir",
        runtime,
        "--chmod",
        "0700",
        runtime,
        "--tmpfs",
        "/tmp",
        "--chmod",
        "1777",
        "/tmp",
        "--dir",
        "/tmp/.X11-unix",
        "--chmod",
        "1777",
        "/tmp/.X11-unix",
        "--dir",
        f"{runtime}/pulse",
        "--unsetenv",
        "DBUS_SESSION_BUS_ADDRESS",
        "--unsetenv",
        "DBUS_STARTER_ADDRESS",
        "--unsetenv",
        "DBUS_STARTER_BUS_TYPE",
        "--unsetenv",
        "SSH_AUTH_SOCK",
        "--unsetenv",
        "GPG_AGENT_INFO",
    ]

    bind_fd(args, f"{runtime}/{wayland}", f"{runtime}/{wayland}", read_only=False)
    bind_fd(
        args,
        f"{runtime}/{wayland}.lock",
        f"{runtime}/{wayland}.lock",
        read_only=True,
    )
    bind_fd(args, f"{runtime}/pipewire-0", f"{runtime}/pipewire-0", read_only=False)
    bind_fd(
        args,
        f"{runtime}/pipewire-0.lock",
        f"{runtime}/pipewire-0.lock",
        read_only=True,
    )
    bind_fd(args, f"{runtime}/pulse/native", f"{runtime}/pulse/native", read_only=False)
    if xauthority:
        bind_fd(args, xauthority, xauthority, read_only=True)
    bind_fd(args, x_socket, x_socket, read_only=False)

    args.extend(("--", *sys.argv[1:]))
    os.execvp(args[0], args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
