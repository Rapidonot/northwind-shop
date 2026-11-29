#!/usr/bin/env python3
"""Stop hook: show the Mac notification only when the session's last message needs the user
(a command to run or paste, an approval, a decision or a question). A session that ends its
turn to wait for a reviewer or other background work stays silent. If the message can't be
read, it notifies (fail open), so a real stop is never missed."""

from __future__ import annotations

import json
import re
import subprocess
import sys

NEEDS_USER = re.compile(
    r"your turn|stopped:|waiting on you|your (own )?terminal|terminal command|before pasting"
    r"|\bpaste\b|\brun (this|the|these)\b|your (decision|approval|answer|yes|label|look)"
    r"|needs your|say (which|whether|yes|go)|reply \"|\bapprove\b|for you to",
    re.IGNORECASE,
)


def last_assistant_text(data: dict) -> str | None:
    text = data.get("last_assistant_message")
    if isinstance(text, str) and text.strip():
        return text
    path = data.get("transcript_path")
    if not path:
        return None
    last = None
    with open(path, encoding="utf-8") as transcript:
        for line in transcript:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if entry.get("type") != "assistant":
                continue
            content = (entry.get("message") or {}).get("content")
            if isinstance(content, str):
                parts = [content]
            else:
                parts = [c.get("text", "") for c in content or [] if c.get("type") == "text"]
            joined = "\n".join(p for p in parts if p.strip())
            if joined:
                last = joined
    return last


def needs_user(text: str | None) -> bool:
    if not text:
        return True  # fail open
    lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
    return bool(NEEDS_USER.search(text)) or bool(lines and lines[-1].endswith("?"))


def main() -> None:
    try:
        text = last_assistant_text(json.load(sys.stdin))
    except Exception:
        text = None
    if needs_user(text):
        subprocess.run(
            [
                "/usr/bin/osascript",
                "-e",
                'display notification "A session needs you" with title "Northwind"'
                ' sound name "Glass"',
            ],
            capture_output=True,
            check=False,
        )


if __name__ == "__main__":
    main()
