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


def ibus_socket_from_config(uid: int) -> tuple[str, str]:
    """Resolve the private IBus socket used by the current Wayland session."""
    config_dir = os.path.expanduser("~/.config/ibus/bus")
    try:
        entries = sorted(os.scandir(config_dir), key=lambda entry: entry.name)
    except OSError:
        return "", ""
    for entry in entries:
        if not entry.is_file():
            continue
        try:
            content = open(entry.path, encoding="utf-8").read()
        except OSError:
            continue
        for line in content.splitlines():
            if not line.startswith("IBUS_ADDRESS="):
                continue
            address = line.split("=", 1)[1].strip()
            if not address.startswith("unix:path="):
                continue
            socket_path = address[len("unix:path=") :].split(",", 1)[0]
            if socket_path and os.path.exists(socket_path):
                return address, socket_path
    return "", ""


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

    # Expose the DBus session bus so the input method (ibus/fcitx) can reach its
    # daemon from inside the sandbox. Without this, CJK input in the Electron
    # web contents silently fails (GTK IM module talks to ibus over the session bus).
    # SUPERDOOR_NO_DBUS=1 skips the bind entirely (used by `code` mode so the
    # sandboxed Claude Code cannot reach the host secret-service/keyring — the
    # OAuth token then falls back to a file under the per-account HOME).
    if os.environ.get("SUPERDOOR_NO_DBUS") == "1":
        args.extend(("--unsetenv", "DBUS_SESSION_BUS_ADDRESS"))
    else:
        dbus_address = os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")
        bus_socket = ""
        if dbus_address.startswith("unix:path="):
            bus_socket = dbus_address[len("unix:path="):].split(",", 1)[0]
        if not bus_socket:
            bus_socket = f"{runtime}/bus"
        bind_fd(args, bus_socket, bus_socket, read_only=False)
        args.extend(("--setenv", "DBUS_SESSION_BUS_ADDRESS", f"unix:path={bus_socket}"))

    # IBus uses a separate per-session socket discovered from ~/.config/ibus.
    # Binding only the desktop DBus socket leaves GTK/Wayland clients without
    # an input engine even though ibus-daemon is running on the host.
    ibus_address, ibus_socket = ibus_socket_from_config(uid)
    if ibus_socket:
        bind_fd(args, ibus_socket, ibus_socket, read_only=False)
        args.extend(("--setenv", "IBUS_ADDRESS", ibus_address))
    args.extend(("--setenv", "GTK_IM_MODULE", os.environ.get("GTK_IM_MODULE", "ibus")))
    args.extend(("--setenv", "QT_IM_MODULE", os.environ.get("QT_IM_MODULE", "ibus")))
    args.extend(("--setenv", "QT_IM_MODULES", os.environ.get("QT_IM_MODULES", "wayland;ibus")))
    args.extend(("--setenv", "XMODIFIERS", os.environ.get("XMODIFIERS", "@im=ibus")))

    args.extend(("--", *sys.argv[1:]))
    os.execvp(args[0], args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
