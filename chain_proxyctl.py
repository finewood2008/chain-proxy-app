#!/usr/bin/env python3
"""Control client for the Centaur-superdoor secure proxy."""

import json
import os
import socket
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import instance


SOCKET_PATH = str(instance.control_socket_path())


def main() -> int:
    command = sys.argv[1] if len(sys.argv) > 1 else "status"
    if command not in {"status", "verify"}:
        print("usage: chain-proxyctl [status|verify]", file=sys.stderr)
        return 2
    try:
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        client.settimeout(30 if command == "verify" else 3)
        client.connect(SOCKET_PATH)
        client.sendall((command + "\n").encode())
        response = json.loads(client.recv(8192))
    except Exception as exc:
        print(json.dumps({"ready": False, "reason": str(exc)}))
        return 1
    print(json.dumps(response, ensure_ascii=False, indent=2))
    return 0 if response.get("ready") else 1


if __name__ == "__main__":
    raise SystemExit(main())
