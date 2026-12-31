---
layout: post
title: "Cleaning Up the Divergence"
date: 2026-12-31
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [queue, migration, topology, slot-repos, git-index]
---

# Cleaning Up the Divergence

The previous entry identified the problem: `.plan` files committed to code branches in slot repos, creating three divergent copies of the queue where there should be one. The notes branch was supposed to be the single source of truth, but git doesn't forget what's tracked. Check out a feature branch from last month and the stale `.plan` is right there in the working directory, ready to confuse any session that reads it.

The fix is `git rm --cached .plan` on every branch that has it, plus `.plan` in `.gitignore` on main as a belt-and-suspenders measure. Straightforward in concept. The interesting part was what happened when we ran it at scale.

## Three edge cases from real repos

The first run hit 18 repos across three families. It cleaned main successfully on most of them, then failed on every subsequent feature branch with the same error: "untracked working tree files would be overwritten by checkout." After `git rm --cached` removes `.plan` from the index, the file is still on disk — now untracked. Checking out a branch that *has* `.plan` tracked means git would overwrite an untracked file, and git won't do that without `--force`.

The fix: delete the working-directory `.plan` after each untrack-and-commit. The file content doesn't matter — it's a stale queue copy, which is exactly why we're removing it.

![Checkout conflict flow](images/2026-12-31-co01-checkout-conflict.svg)

The second edge case: repos where a previous partial run left a residual `.plan` on disk. The script's uncommitted-changes guard rejected these as dirty. Adding a pre-flight cleanup for untracked `.plan` files handled it — the guard still catches genuine uncommitted work, but doesn't trip over the exact artifact we're cleaning up.

The third was a porcelain parsing bug. `git status --porcelain` formats lines as `XY PATH` — two status characters, a space, then the filename. A file deleted from the working tree but still tracked shows as ` D .plan` with a leading space. Python's `str.strip()` on the full output ate that leading space, shifting the column parse by one character and turning `.plan` into `plan`. The fix was `rstrip("\n")` instead of `strip()` — remove the trailing newline without touching the leading whitespace that porcelain depends on.

## The topology fallback

A related issue surfaced during the work: `topology.py` couldn't resolve the right project repo when a slot's `.slot-active` file was absent. Without it, the resolver left `project` pointing at the slot root — a coordination repo that sits on main permanently and never has feature branches. Any pipeline that checked for a feature branch found nothing and failed.

The `.slot` file already declares a primary repo. The fix is a single-line fallback: when `.slot-active` is absent and CWD is the slot root, redirect to `primary_repo` instead. The guard matters — when CWD is already inside a subrepo, project resolution is correct and the fallback must not fire. The difference between "CWD is the slot root" and "CWD is inside a subrepo" is a path equality check: `_detect_slot` returns the slot directory, and when CWD is at the root, `project == slot_dir`.

## What's left

Two repos with genuine uncommitted changes couldn't be cleaned — `casehub/232/wksp` and `hortora/clone/soredium/wsp-soredium`. The script correctly refused to touch them. They'll be cleaned when those repos' uncommitted work is resolved. The script is idempotent, so re-running is safe.
