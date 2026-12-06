---
layout: post
title: "The Repo That Stayed Behind"
date: 2026-12-06
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [close-ceremony, checkout, workspace, bug-fix]
---

# The Repo That Stayed Behind

The close ceremony lands branches, stamps them, advances the queue, and checks out main. That's the contract. Except one of the repos wasn't getting checked out — and nobody noticed until a workspace showed up on a stale branch days later.

The symptom was simple: casehub's workspace was sitting on `issue-250-eigentrust-calibration` while the project repo was on `main`. Both should have been on `main` after the previous ceremony ended. The alignment repair (#632) catches this and fixes it up, but that's a safety net — the question was why it happened in the first place.

The suspects from the issue were `close.py`'s checkout logic after landing, an interrupted session leaving one repo behind, or `work done` / `work pause` switching only one repo. I traced all three.

`pause_exec.py` explicitly checks out both repos — project and workspace, separately. `resume_exec.py` does the same. `work done` doesn't switch branches at all — it marks the item done and offers wrap-or-continue. Those were clean.

The bug was in `checkout_all()`. After landing, this function moves each repo off the closed branch and back to main. But it only iterated over `targets` — repos that had commits ahead of base on the working branch. A repo on the branch with zero commits ahead wasn't in that list and was silently skipped.

```python
# Before: only repos with commits to land
for target in targets:
    if _current_branch(target.repo) == target.branch:
        _checkout(target.repo, target.base_branch)
```

How does a workspace end up on the branch with no commits? The queue update was committed on main before the branch was created, so the branch point is identical to main. The workspace checks out the branch to stay in sync with the project, but never makes its own commits. When the ceremony runs, the project — with actual work — lands and gets checked out to main. The workspace? Not in `targets`. Left behind.

![checkout_all before and after](images/checkout-all-before-after.svg)

The fix passes the full topology and the set of closed branches into `checkout_all`. After processing targets, it sweeps every repo in the topology — if it's sitting on a closed branch, it gets moved to main regardless of whether it had commits to land.

There's also a secondary fix on this branch: `THEN=` suppression in the work skill. The instruction said "do not mention it to the user" but sessions were paraphrasing it as "the THEN= pipeline auto-advanced." Banning the token isn't enough when the concept leaks through synonyms. The updated wording explicitly bans the paraphrases and gives the positive instruction instead: say what the next item is, not how it got there.

The reviewer flagged one pre-existing gap worth noting: `_checkout` silently swallows failures. If `git checkout main` fails on a dirty worktree, the repo stays on the stale branch with no warning. The fix inherits this behaviour — it doesn't make it worse, but it means the safety net still has a hole in that specific scenario.
