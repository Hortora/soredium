---
layout: post
title: "Queue State Is Not Code — Why .plan Kept Breaking the Landing"
date: 2026-12-25
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [lifecycle, landing, git, rebase, queue]
---

# Queue State Is Not Code — Why .plan Kept Breaking the Landing

We'd been fighting this for weeks. The close ceremony would start landing branches, hit a `.plan` conflict during rebase, and stop dead. Manual resolution every time. Across canonical repos, slot repos, everywhere the queue was tracked in the project tree.

The symptom was clear — `.plan` conflicts in `canonical_sync.rebase()`. But the root cause took some digging.

## The Structural Problem

`.plan` is lifecycle state. It tracks which work item is active, which are done, which are queued. It has nothing to do with the code being developed on a branch. But in repos without a `.notes/` worktree, `.plan` lived in the project tree — tracked by git, committed on every code branch.

The chain reaction was predictable once I saw it:

![The .plan conflict chain](images/2026-12-25-plan-conflict-chain.svg)

Branch A modifies `.plan` (marks items done, advances the queue). Main also gets `.plan` changes after landing previous branches. When the ceremony rebases Branch A onto updated main, `.plan` conflicts because both sides modified the same lines from the same base. Every time.

The `.notes/` worktree — an orphan `notes` branch checked out as `.notes/` — was designed to solve exactly this. Queue state lives on a separate branch from code. Code branches never see `.plan`. No conflict possible.

So why was it still happening?

## The Migration Gap

`migrate_to_notes.py` creates the `.notes/` worktree and copies `.plan` there. But it never ran `git rm --cached .plan`. The file stayed in the git index — tracked, committed on every branch, conflicting on every rebase. Adding `.plan` to `.gitignore` (which some repos had done) doesn't help for already-tracked files. `gitignore` only blocks new additions.

A scan turned up 8 affected repos: 2 canonical (permuplate, overunity) and 6 slot repos. Overunity had `.notes/` active but `.plan` still tracked — the incomplete migration in action.

## Three Layers

I didn't want to fix this once. I wanted it to stay fixed.

![Three layers of defence](images/2026-12-25-plan-fix-layers.svg)

**Layer 1 — Prevention.** `migrate_to_notes.py` now runs `git rm --cached .plan`, adds `.plan` to `.gitignore`, and commits both in one shot. Same fix in `clone_manager.create_clone`. After this, new branches cut from main won't carry `.plan` in their tree.

**Layer 2 — Recovery.** `canonical_sync._rebase_where_checked_out` now auto-resolves `.plan` conflicts. When a rebase fails and every conflicted file is `.plan`, it takes the upstream version (`--ours` in rebase terms), continues the rebase, and skips any commits that become empty after resolution. This handles old branches that already have `.plan` commits baked in — no prevention fix can help those.

The auto-resolve loops for up to 50 rounds (a branch with 50 `.plan`-conflicting commits is implausible, but the safety bound exists). If any non-`.plan` file conflicts, it aborts as before — that's a real code conflict.

**Layer 3 — Guard.** `commit_pipeline_files` in `close.py` now skips `.plan` unconditionally. The function's purpose is committing lifecycle files so the rebase has a clean working tree. But `.plan` on a code branch is the problem, not the solution. The worktree-based rebase doesn't see dirty state from the main checkout, so skipping the commit is safe.

## The Deeper Principle

The fix is straightforward once you see the invariant: `.plan` must never be tracked in git on code branches. It's lifecycle state. It belongs on the notes branch. The ceremony manages the queue independently after landing — the branch's `.plan` changes are noise.

What made this hard to pin down was that each individual mechanism worked correctly in isolation. `queue_dir()` returned the right path. `scaffold.py` wrote to the right place when `.notes/` existed. `commit_and_push_queue` short-circuited correctly. The bug was in the seam — the migration that was supposed to connect these mechanisms left a tracked file behind, and no guard caught it.

That's the kind of bug that compounds. Every new branch inherited the stale tracked `.plan`. Every landing hit the same conflict. The fix had to be layered because the problem was layered — prevention for the future, recovery for the past, and a guard to stop re-introduction.
