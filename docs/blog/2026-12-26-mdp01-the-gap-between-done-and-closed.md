---
layout: post
title: "The Gap Between Done and Closed"
date: 2026-12-26
entry_type: note
subtype: diary
projects: [hortora/soredium]
tags: [lifecycle, issues, reliability]
---

# The Gap Between Done and Closed

I noticed the same thing for the third time: an issue I'd finished weeks ago was still sitting open on GitHub. Not because the work wasn't done — it was merged, tested, running. The issue just never got closed.

The lifecycle has two moments that matter: `mark_done` (the work is finished on its branch) and `work end` (the branch is landed, the ceremony runs). GitHub issues were only closed during `work end`. If the ceremony didn't run — session ended first, ceremony failed partway, or I just moved on — the issue stayed open silently.

An audit across repos showed the scale of it:

| Repo | Done in queue | Still open | % unclosed |
|------|--------------|-----------|-----------|
| soredium | 66 | 8 | 12% |
| quarkmind | 61 | 8 | 13% |
| platform | 94 | 7 | 7% |

One in eight finished items had a GitHub issue that was never closed.

## The wrong question

The issue tracks "is this work done?" — not "has it been merged?" Landing and closing are separate concerns. The ceremony already has its own verification for whether content reached the base branch. The GitHub issue should close when the work is done, because that's when the question it represents is answered.

The fix was straightforward: `mark_done()` now calls `gh issue close` immediately. Failure warns but never blocks the queue operation — if GitHub is down, the work still advances.

![Before and after: issue closure moved from work end to mark-done](images/2026-12-26-issue-close-gap.svg)

## Two paths, one gap

The first fix covered `mark_done()` — the path taken when you're on a feature branch. We ran `work done` and checked. The issue was still open.

The done command fell through to `advance()` instead — the other path, taken when the checkout is on the base branch. `advance()` ticks the queue checkbox but had no GitHub integration at all. Same gap, different entry point.

Both paths close the issue now. `scope.py`'s `close_github_issues()` remains as a secondary safety net during the ceremony, but it's idempotent — `gh issue close` on an already-closed issue returns exit 0.

## Catching stale installs

The second issue was related. `queue_path.py` had been fixed in soredium but the installed copy at `~/.claude/skills/` was stale — `sync-local` hadn't been run after the fix landed. The function resolved to the wrong directory, the wrap pipeline's queue sync step failed, and nobody noticed because it failed silently.

`sync-local` now writes a `.sync-manifest` recording the source repo path and git SHA. At session start, `ctx.py` compares the recorded SHA against the source's current HEAD. If they diverge, it emits `SYNC_STALE=yes` with how many commits behind. A warning, not a gate — but enough to catch the class of bug where a fix exists but hasn't been installed.

The two problems are connected. Both are about the gap between "this was done" and "the system knows it was done." An issue closed in the queue but open on GitHub. A fix landed in the source but stale in the install. In both cases, the work was finished. The world just hadn't been told.
