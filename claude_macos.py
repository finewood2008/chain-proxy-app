#!/usr/bin/env python3
"""Launch Claude Code on macOS routed through the fail-closed local proxy.

macOS has no network namespace, so instead of bubblewrap isolation this points
Claude Code at the local fail-closed bridge (``127.0.0.1:11080``). The bridge
refuses to relay unless the fixed residential exit has been verified, so Claude
Code cannot reach the network unless the egress is confirmed.
"""

from __future__ import annotations

import os
import shutil
import sys

PROXY = "http://127.0.0.1:11080"
ALL_PROXY = "socks5h://127.0.0.1:11080"
NO_PROXY = "localhost,127.0.0.1,[::1]"


def find_claude() -> str | None:
    found = shutil.which("claude")
    if found:
        return found
    for candidate in (
        "/opt/homebrew/bin/claude",
        "/usr/local/bin/claude",
    ):
        if os.path.exists(candidate):
            return candidate
    return None


def main() -> int:
    claude = find_claude()
    if not claude:
        print("claude_macos.py: Claude Code not found", file=sys.stderr)
        return 2
    env = os.environ.copy()
    env["HTTP_PROXY"] = PROXY
    env["HTTPS_PROXY"] = PROXY
    env["ALL_PROXY"] = ALL_PROXY
    env["NO_PROXY"] = NO_PROXY
    os.execve(claude, [claude, *sys.argv[1:]], env)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
