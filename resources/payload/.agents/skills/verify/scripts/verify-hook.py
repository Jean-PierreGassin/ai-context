#!/usr/bin/env python3
"""Run one headless Claude Code session with given hook settings and show what its tools and hooks did."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile

TIMEOUT_SECONDS = 300
SHOWN_CHARACTERS = 500
HOOK_SUCCESS = "success"


def session_lines(stream: str) -> list[str]:
    lines = []

    for raw in stream.splitlines():
        try:
            message = json.loads(raw)
        except ValueError:
            continue

        if message.get("subtype") == "hook_response" and message.get("outcome") != HOOK_SUCCESS:
            lines.append(f"{message.get('hook_name')} {message.get('outcome')}: {str(message.get('stderr'))[:SHOWN_CHARACTERS]}")

        for block in (message.get("message") or {}).get("content") or []:
            if not isinstance(block, dict):
                continue

            if block.get("type") == "tool_use":
                lines.append(f"tool {block.get('name')}: {json.dumps(block.get('input'))[:SHOWN_CHARACTERS]}")
            elif block.get("type") == "tool_result":
                lines.append(f"result: {json.dumps(block.get('content'))[:SHOWN_CHARACTERS]}")

        if message.get("type") == "result":
            lines.append(f"reply: {str(message.get('result'))[:SHOWN_CHARACTERS]}")

    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a headless Claude Code session with the caller's PATH and a throwaway folder and state.")
    parser.add_argument("--settings", required=True, help="Settings file holding the hooks under test")
    parser.add_argument("--model", default="haiku", help="Model for the session (default: haiku)")
    parser.add_argument("--allowed-tools", default="Bash", help="Tools the session may use without asking (default: Bash)")
    parser.add_argument("--expect-output", help="Substring required in the tool results, hook messages or reply")
    parser.add_argument("prompt", nargs=argparse.REMAINDER, help="Prompt after --")
    args = parser.parse_args(argv)

    prompt = args.prompt[1:] if args.prompt[:1] == ["--"] else args.prompt
    if not prompt:
        print("usage: verify-hook.py --settings <file> [--expect-output S] -- <prompt>", file=sys.stderr)
        return 2

    with tempfile.TemporaryDirectory(prefix="verify-hook-") as root:
        work = os.path.join(root, "work")
        state = os.path.join(root, "state")
        os.makedirs(work)
        os.makedirs(state)
        command = [
            "claude", "-p", "--model", args.model, "--settings", os.path.abspath(args.settings),
            "--allowedTools", args.allowed_tools, "--output-format", "stream-json", "--verbose", "--", " ".join(prompt),
        ]
        completed = subprocess.run(
            command, cwd=work, env={**os.environ, "XDG_STATE_HOME": state}, stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=TIMEOUT_SECONDS,
        )

    lines = session_lines(completed.stdout)
    print(f"exit={completed.returncode}")
    print("\n".join(lines))
    if completed.stderr:
        print(f"stderr: {completed.stderr[:SHOWN_CHARACTERS]}")

    if args.expect_output is not None and args.expect_output not in "\n".join(lines):
        print(f"FAIL: session output missing {args.expect_output!r}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
