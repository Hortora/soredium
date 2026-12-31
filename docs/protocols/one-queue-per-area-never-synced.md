---
id: PP-20261120-7ce4e2
title: "One plan per area of work, at one fixed place, never synced; queue_path.queue_dir is the only place that decides where it is"
type: rule
scope: repo
applies_to: "Every script that reads, writes, commits or names a queue file: project/, work-end/, work-start/, work-slot/, handover/"
severity: critical
refs:
  - project/queue_path.py
  - project/queue_home.py
  - tests/test_queue_home.py
  - tests/test_one_plan_per_area.py
violation_hint: "A plan path built by hand or found with a file search; a second .plan created by a script, skill or handler; a push, pull, merge or reset of a queue between a clone and canonical; reading, committing or deleting the .plan a clone inherited in an area that carries .plan-root"
created: 2026-11-20
---

A queue belongs to one area of work: a numbered slot, a permanent clone, or a canonical workspace. The area has exactly one plan file, `.notes/.plan` where there is a notes store. Nothing copies, pushes, pulls, merges or resets it between areas.

`queue_path.queue_dir(workspace)` is the single rule for its location. Readers go through `read_queue`; writers go through `plan_manager.py` or `plan_io`, which refuse any file that is not the plan in use. Commands are given the slot, clone or workspace directory, never a path found by searching the disk. When another plan of the area has open items every command stops and names both, and `queue_home.py merge` brings them together.

In an area marked `.plan-root` the `.plan` that clones inherited from their repos is not that area's work: it is never read as a fallback, judged, committed, rewritten or removed. Slots are switched with `queue_home.py adopt`, and merged with `merge`, one at a time, by the person who owns the slot.
