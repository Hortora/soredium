---
id: PP-20261201-647a01
title: "Test fixtures write .plan content as text, never through Queue types"
type: rule
scope: repo
applies_to: "Every test that creates a .plan fixture file"
severity: important
refs:
  - tests/queue_test_helpers.py
  - project/queue_io.py
violation_hint: "A test importing Queue, QueueItem, or QueueState from queue_io to construct a fixture; a test calling write_queue from queue_test_helpers when it could write text directly"
created: 2026-12-01
---

Test fixtures for `.plan` files write the content directly as text:

```python
(ws / ".plan").write_text("""\
# Work Plan — branch-name

## Queue
- [ ] owner/repo#1 — First task ← active
- [ ] owner/repo#2 — Second task

## State
branch: branch-name
issue-repo: owner/repo
status: active
covers: owner/repo#1
""")
```

Never construct `Queue(items=[QueueItem(...)], state=QueueState(...))` and serialise it. The `Queue`, `QueueItem`, and `QueueState` types in `queue_io.py` are legacy — they exist only for backward compatibility with tests not yet migrated. New tests must not use them. `tests/queue_test_helpers.py` exists for the same transitional reason and must not gain new callers.

Refs always use the full `owner/repo#N` format. Short refs like `R#1` are not parseable by plan_manager.
