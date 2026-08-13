#!/usr/bin/env python3
"""Run one application in a network namespace with only a Unix proxy bridge."""

from __future__ import annotations

import os
import select
import socket
import subprocess
import sys
import threading


PROXY_SOCKET = os.path.expanduser("~/.local/state/chain-proxy/proxy.sock")
LOCAL_PROXY = ("127.0.0.1", 11080)
MANAGER_SOCKET = os.path.expanduser("~/.local/state/chain-proxy/manager.sock")
LOCAL_MANAGER = ("127.0.0.1", 18531)


def relay(client: socket.socket, socket_path: str) -> None:
    upstream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        upstream.connect(socket_path)
        sockets = [client, upstream]
        while True:
            readable, _, errored = select.select(sockets, [], sockets, 60)
            if errored:
                return
            for source in readable:
                data = source.recv(65536)
                if not data:
                    return
                (upstream if source is client else client).sendall(data)
    except OSError:
        pass
    finally:
        client.close()
        upstream.close()


def bridge_loop(server: socket.socket, socket_path: str) -> None:
    while True:
        client, _ = server.accept()
        threading.Thread(target=relay, args=(client, socket_path), daemon=True).start()


def listen(address: tuple[str, int], socket_path: str) -> socket.socket:
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(address)
    server.listen(128)
    threading.Thread(target=bridge_loop, args=(server, socket_path), daemon=True).start()
    return server


def main() -> int:
    if len(sys.argv) < 2:
        print("claude_sandbox.py: missing application command", file=sys.stderr)
        return 2
    if not os.path.exists(PROXY_SOCKET):
        print("Claude blocked: residential proxy socket is unavailable", file=sys.stderr)
        return 1
    servers = [listen(LOCAL_PROXY, PROXY_SOCKET)]
    if os.path.exists(MANAGER_SOCKET):
        servers.append(listen(LOCAL_MANAGER, MANAGER_SOCKET))
    try:
        return subprocess.call(sys.argv[1:])
    finally:
        for server in servers:
            server.close()


if __name__ == "__main__":
    raise SystemExit(main())
