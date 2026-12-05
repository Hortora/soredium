#!/usr/bin/env python3
"""PreToolUse hook: block a slot session from archiving itself.

A session running inside a slot must never:
  - mv the slot directory to attic/
  - run shutil.move targeting the slot to attic/
  - write or edit .archive-requested inside the slot

Detection: the cwd is under a directory that contains a .slot file.

Claude Code blocks a tool call only on exit code 2 with the reason on stderr.
Any failure inside this hook exits 0: a broken guard must not stop unrelated work.
"""
import json
import os
import sys


def _find_slot_root(cwd: str) -> str | None:
    """Walk up from cwd looking for a directory that contains .slot."""
    path = os.path.realpath(cwd)
    while True:
        if os.path.isfile(os.path.join(path, ".slot")):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent


def _strip_heredocs(command: str) -> str:
    """Remove heredoc bodies so we don't match text inside commit messages."""
    import re
    return re.sub(r"<<\s*['\"]?(\w+)['\"]?\n.*?\n\s*\1\s*\)", "", command, flags=re.DOTALL)


def _is_self_archive_bash(command: str, slot_root: str) -> str | None:
    """Check if a Bash command would archive this slot. Returns reason or None."""
    cleaned = _strip_heredocs(command)
    slot_real = os.path.realpath(slot_root)
    if "mv " in cleaned or "mv\t" in cleaned:
        parts = cleaned.split()
        for i, part in enumerate(parts):
            if part == "mv":
                args = parts[i + 1:]
                args = [a for a in args if not a.startswith("-")]
                for arg in args:
                    real = os.path.realpath(arg)
                    if real == slot_real or real.startswith(slot_real + os.sep):
                        if any("attic" in os.path.realpath(a) for a in args if a != arg):
                            return "mv of this slot to attic"
                break
    if "shutil.move" in cleaned:
        if slot_root in cleaned or os.path.basename(slot_root) in cleaned:
            if "attic" in cleaned:
                return "shutil.move of this slot to attic"
    return None


def _is_archive_requested_write(file_path: str, slot_root: str) -> bool:
    """Check if a Write/Edit targets .archive-requested inside this slot."""
    real = os.path.realpath(file_path)
    slot_real = os.path.realpath(slot_root)
    if not (real == slot_real or real.startswith(slot_real + os.sep)):
        return False
    return os.path.basename(real) == ".archive-requested"


def main():
    try:
        payload = json.load(sys.stdin)
        tool = payload.get("tool_name", "")
        tool_input = payload.get("tool_input") or {}
        cwd = payload.get("cwd") or os.getcwd()

        slot_root = _find_slot_root(cwd)
        if not slot_root:
            return 0

        if tool == "Bash":
            command = tool_input.get("command", "")
            if not command:
                return 0
            reason = _is_self_archive_bash(command, slot_root)
            if reason:
                print(f"BLOCK: archive refused: {reason}. "
                      f"A slot cannot archive itself — archive from a session "
                      f"outside the slot, or use work-end which handles this.",
                      file=sys.stderr)
                return 2

        elif tool in ("Write", "Edit"):
            file_path = tool_input.get("file_path", "")
            if file_path and _is_archive_requested_write(file_path, slot_root):
                print("BLOCK: cannot write .archive-requested from inside the slot. "
                      "Archive from a session outside the slot.",
                      file=sys.stderr)
                return 2

    except Exception:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
