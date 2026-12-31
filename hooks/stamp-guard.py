#!/usr/bin/env python3
"""PreToolUse hook for Bash: block manual stamp commits.

A stamp commit (``chore: branch closed — landed as <SHA> on <branch>``) must
only be created by the close ceremony (``work-end/close.py``), which verifies
the branch's content is on the base branch via a tree-diff check before
stamping.  An LLM that runs ``git commit --allow-empty -m "chore: branch
closed..."`` directly bypasses that verification and can stamp branches whose
work never reached main.

Blocked:
  - any ``git commit --allow-empty`` whose message starts with
    ``chore: branch closed``, unless the environment variable
    ``SOREDIUM_STAMP_VERIFIED`` is set (only close.py sets it after
    the tree-diff check passes)

Allowed:
  - everything that is not a stamp commit
  - stamp commits when ``SOREDIUM_STAMP_VERIFIED`` is in the environment
"""
import json
import os
import re
import shlex
import sys

_STAMP_PREFIX = "chore: branch closed"
_SEPARATORS = {"&&", "||", ";", "|", "&", "(", ")", "{", "}"}


def _segments(command):
    """Split a shell command line into simple commands."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars="&|;(){}")
    lexer.whitespace_split = True
    lexer.commenters = ""
    segment = []
    for token in lexer:
        if token in _SEPARATORS or set(token) <= set("&|;"):
            if segment:
                yield segment
            segment = []
        else:
            segment.append(token)
    if segment:
        yield segment


def _is_stamp_attempt(command):
    """True when the command contains a git commit whose message looks like a stamp."""
    for words in _segments(command):
        while words and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]):
            env_assign = words[0]
            if env_assign.startswith("SOREDIUM_STAMP_VERIFIED="):
                return False
            words = words[1:]
        if not words:
            continue
        if os.path.basename(words[0]) != "git":
            continue
        i = 1
        while i < len(words) and words[i].startswith("-"):
            if words[i] in ("-C", "-c", "--git-dir", "--work-tree"):
                i += 2
            else:
                i += 1
        if i >= len(words) or words[i] != "commit":
            continue
        has_allow_empty = "--allow-empty" in words[i:]
        if not has_allow_empty:
            continue
        args = words[i + 1:]
        j = 0
        while j < len(args):
            if args[j] in ("-m", "--message"):
                if j + 1 < len(args) and args[j + 1].startswith(_STAMP_PREFIX):
                    return True
                j += 2
            elif args[j].startswith("-m"):
                msg = args[j][2:]
                if msg.startswith(_STAMP_PREFIX):
                    return True
                j += 1
            elif args[j].startswith("--message="):
                msg = args[j][len("--message="):]
                if msg.startswith(_STAMP_PREFIX):
                    return True
                j += 1
            else:
                j += 1
    return False


def main():
    try:
        payload = json.load(sys.stdin)
        if payload.get("tool_name", "Bash") != "Bash":
            return 0
        command = (payload.get("tool_input") or {}).get("command", "")
        if "commit" not in command:
            return 0
        if os.environ.get("SOREDIUM_STAMP_VERIFIED"):
            return 0
        if _is_stamp_attempt(command):
            print(
                "BLOCK: manual stamp commit refused. Stamp commits must go through the "
                "close ceremony (`work end`), which verifies branch content is on the "
                "base branch before stamping. Direct `git commit --allow-empty` with a "
                "stamp message bypasses that verification.\n"
                "Use: python3 ~/.claude/skills/project/work.py end",
                file=sys.stderr,
            )
            return 2
    except Exception:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
