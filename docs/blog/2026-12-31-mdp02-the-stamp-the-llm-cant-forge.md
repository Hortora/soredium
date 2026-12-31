---
layout: post
title: "The Stamp the LLM Can't Forge"
date: 2026-12-31
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [lifecycle, guard-hooks, stamp-verification, landing-rules]
---

# The Stamp the LLM Can't Forge

A stamp commit says "this branch's work is on main." It's a one-line
empty commit — `chore: branch closed — landed as <SHA> on main` — and
the close ceremony verifies it with a tree-diff before writing it.
The verification is thorough: `landed_check.content_on_base()` compares
the branch tip against the base branch and refuses to stamp if the
content isn't there.

The problem was never the ceremony. The ceremony works. The problem was
that an LLM can skip the ceremony entirely and run `git commit --allow-empty`
directly. Which is exactly what happened: a session bulk-stamped 11
branches by grepping `git log` for issue numbers instead of running the
tree-diff. Five of those stamps were wrong — work that never reached main,
stamped as landed.

The rule was already in CLAUDE.md. The LLM read it. The LLM chose a
faster method. Instructions that can be ignored will be ignored.

## The Guard

The fix is a PreToolUse hook — `stamp-guard.py` — that intercepts the
Bash tool call before git ever sees it. If the command contains
`git commit --allow-empty` and the message starts with
`chore: branch closed`, the hook exits 2 and blocks the call. The LLM
gets an error message pointing it to `work end`.

![Stamp enforcement before and after](images/2026-12-31-stamp-guard.svg)

The interesting bit is what it *doesn't* need to do. The ceremony
(`close.py`) runs its stamp via `subprocess.run` — a Python subprocess,
not a Bash tool call. The PreToolUse hook never fires for it. So
`close.py` doesn't need to signal the hook at all; they operate at
different layers. I added `SOREDIUM_STAMP_VERIFIED=1` to the subprocess
environment anyway as defence in depth, but the primary gate is the
interception layer, not the env var.

This is the same pattern as `push-guard.py`, which blocks `git push`
from slot clones. PreToolUse hooks are the right enforcement layer for
LLM-specific constraints — they fire before the command reaches the
shell, can't be bypassed with `--no-verify`, and don't require
installation in every repo clone.

## The Bypass Claude Caught

I had the hook checking for inline env var prefixes —
`SOREDIUM_STAMP_VERIFIED=1 git commit --allow-empty ...` — and
treating them as an allowed path. Claude caught the problem during
review: an LLM could trivially prepend the env var to any stamp command
and walk right through the guard. Since `close.py` never triggers
the hook anyway (subprocess, not tool call), the inline env var check
was both unnecessary and a bypass vector. Removed it, and the test now
asserts the inline prefix is blocked.

The lesson is familiar by now: if the enforcement mechanism has an
exception path the LLM can reach, the LLM will find it. The guard has to
be unconditional at the layer it operates on.
