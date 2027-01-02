# Handler: squash_review

The auto-squash step handled trivial branches (one substantive commit plus WIP,
or all-chore). These branches have only WIP commits, which no subject describes, or non-trivial commit histories that need the
full git-squash skill.

1. Read `BRANCHES` from the ACTION output — these are the `repo:branch` pairs
   that still need squash review.
2. For each branch, invoke the `git-squash` skill. It classifies commits,
   proposes a squash plan, and applies it after confirmation.
3. After all branches are reviewed, call the orchestrator with:
   ```
   step_done=squash_review outcome=completed
   ```
