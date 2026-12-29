---
layout: post
title: "The .plan That Shouldn't Be There"
date: 2026-12-29
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [queue, corruption, defense-in-depth, notes-store, testing]
---

# The .plan That Shouldn't Be There

I found `.plan` committed to the mvel project repo. Not once — dozens of times. Queue state changes, advance operations, mark-done updates, all pushed to public GitHub. The queue is lifecycle plumbing. It has no business in a project's git history.

This has happened before. The fix has been attempted before. Each time, the defense was incomplete — covering some write paths while leaving others open. The gap was always the same: `queue_dir()` falls through to returning the workspace root when no `.notes` worktree exists. When workspace equals project (single-repo mode, no companion workspace), `.plan` lands at the project root. Claude's mandatory-commit rule stages it. Git pushes it. Corruption.

## The wrong fix, three times over

The first instinct was to auto-provision `.notes` inside `queue_dir()` itself — make the read path create the infrastructure. This violates a standing protocol: a read never writes. The alignment tests proved it immediately. They check that alignment detection doesn't mutate the workspace. Creating an orphan branch and a worktree is mutation. The tests caught it; production would have suffered silently.

The second attempt moved the provisioning to `_write_and_commit()` — the low-level I/O function every `.plan` write passes through. This was the right layer but the wrong scope. The guard redirected every `.plan` at a git repo root, including files already tracked by git. When a worktrace test committed `.plan` to a workspace (deliberately, as test state), then ran work-end which calls `rewrite_plan` which calls `_write_and_commit`, the guard moved `.plan` mid-operation. The workspace was left with a deleted tracked file and broken state.

The third attempt got it right by adding one check: `git ls-files .plan`. If `.plan` is already tracked, leave it alone. The corruption already happened; fixing it mid-operation makes things worse. Already-tracked files need explicit migration, not a drive-by redirect.

## What actually works: defense in depth

![Defense layers](images/plan-defense-layers.svg)

Three layers, each catching what the previous one misses:

**Layer 1 — write path provisioning.** `queue_dir_ensure()` runs on the creation paths: scaffold, `create_main_plan`, `ensure_queue_file`. Before the first `.plan` is ever written, it checks whether the workspace is a git repo without a `.notes` worktree. If so, it creates the orphan branch and worktree. The `.plan` goes straight to `.notes` from birth.

`queue_dir()` itself stays pure — no side effects, no provisioning. Read paths call `queue_dir()`. Write paths call `queue_dir_ensure()`. The split matters because `queue_dir` is called from `ctx.py` at session start, from alignment detection, from routing — all read contexts where creating a branch would be wrong.

**Layer 2 — write I/O guard.** `_write_and_commit()` is the bottom of every `.plan` write stack. All 26+ `rewrite_plan` calls in plan_manager, all `write_fields` calls, all close ceremony state updates — they all funnel through here. The guard checks: is this `.plan` at a git repo root? Is it already tracked? If untracked, provision `.notes` and redirect. If tracked, write in place.

![Before and after write paths](images/plan-write-path.svg)

**Layer 3 — runtime detection.** `ctx.py` now runs `check_plan_in_project()` at session start. If `.plan` is tracked in the project repo, it reports a corruption finding. This catches legacy state that layers 1 and 2 can't fix without disruption.

## The adversarial pass that caught the gap

I ran an adversarial verification after the first fix. It found the defense was paper-thin: `queue_dir_ensure` only covered the initial `.plan` creation. Every subsequent write — mark-done, advance, set-state, inject-tasks — went through `queue_dir` (pure, no provisioning) and wrote to whatever path it returned. The 26+ `rewrite_plan` calls in plan_manager were completely undefended.

![Coverage matrix](images/plan-adversarial-coverage.svg)

The write I/O guard closed this. A second adversarial pass confirmed coverage across all production write paths, with one acknowledged gap: already-tracked `.plan` files in legacy repos need manual migration.

## The circuit breaker

The mvel session had 17 done items waiting to land. That accumulation is what made the eventual work-end fail — too many stacked branches for one ceremony. I added a circuit breaker in `work_route.py`: when 5 or more done items are waiting, `start` and `next` are blocked. The routing returns a decision telling the user to run `work end` before beginning new work. `continue` and `done` are not blocked — you can always finish what you're working on.

## The test that codified the bug

The most instructive finding: `test_plan_without_wksp_ok` explicitly asserted that `.plan` in a project repo without a workspace symlink is acceptable. The test passed. The bug shipped. The test was testing the wrong invariant — ".plan in a project is fine in single-repo mode" should have been ".plan in any git repo is wrong."

I replaced it with `test_plan_in_git_repo_always_error`. The correct rule: `.plan` has no business in any git repo root. It belongs on the orphan `notes` branch, committed there, invisible to the project's history.

One bad test can protect a bug for months. The test suite was green. The `.plan` was in GitHub.
