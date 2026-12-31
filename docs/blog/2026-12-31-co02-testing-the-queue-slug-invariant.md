---
layout: post
title: "Testing the Queue Slug Invariant"
date: 2026-12-31
entry_type: note
subtype: diary
projects: [Hortora/soredium]
tags: [queue, testing, notes-store, slug-resolution, integration-tests]
---

# Testing the Queue Slug Invariant

The queue slug system (#707) solved a real problem: when a `.plan` file lives on a code branch, checking out a different branch makes it vanish. The fix was an orphan `notes` branch with its own worktree at `.notes/`, and within it a `queue/<slug>/` directory structure where the slug is the branch name. The `.active-slug` pointer tells `queue_dir()` which slug directory is current. Because `.notes/` is a separate worktree, it doesn't move when the main checkout switches branches.

The core logic had unit tests with mocked `_has_notes_store`, and the live migration ran on the soredium clone. What was missing: integration tests exercising the full stack on real git repos — the kind of test that catches the gap between "the function returns the right path" and "the file is actually there, committed on the right branch, and survives a checkout."

## Five things the tests pin down

The first group verifies the end-to-end cycle: `ensure_queue_dir` creates `queue/<slug>/`, `set_active_slug` writes the pointer, `write_plan` puts a `.plan` in the slug directory, and `queue_dir()` resolves back to it. Then `read_queue` parses the items and `plan_manager` can rewrite the file. Each step talks to a real git repo with a real `.notes/` worktree — no mocks.

The second group tests flat-to-slug migration. A `.plan` sitting at `.notes/.plan` (the old layout) gets moved into `queue/<branch>/.plan` by `migrate_flat_plan_to_slug`. The tests verify that the old file disappears, the new one is readable, and the migration is skipped when a slug is already set.

The third — and the one that justifies the whole slug architecture — tests branch-switching immunity. Create a slug queue, then `git checkout -b feature-a`, make a commit, `git checkout -b feature-b`, make another commit, `git checkout main`. After each switch, `queue_dir()` must return the same slug directory. `read_queue` must return the same items. `write_fields` changes made on one branch must be visible on another. This is the invariant. If it breaks, sessions on different branches would see different queues or no queue at all.

The fourth group tests the write path: `_write_and_commit` routing a slug path like `.notes/queue/issue-710-foo/.plan` through `NotesStore.write()`, which commits on the `notes` branch. The tests verify the commit lands in the right place by checking `git log` and `git ls-tree` on the notes worktree.

The fifth covers stale pointer recovery. Set `.active-slug` to a directory that doesn't exist. `queue_dir()` should fall through to `.notes/` gracefully — not crash, not return a broken path. Same for a slug directory that exists but has no `.plan` inside it. And after recovering by creating a new slug, everything works normally again.

## Why integration tests over unit tests here

The slug system's correctness depends on git worktree behaviour — specifically, that files under `.notes/` are visible regardless of which branch is checked out in the main working tree. A unit test with a mocked `_has_notes_store` can verify the resolution logic, but it can't verify that git actually works this way. The integration tests use real `git init`, real `NotesStore.ensure()`, and real `git checkout` commands. If git's worktree semantics ever change, or if a future refactor accidentally couples the notes worktree to the main checkout, these tests catch it.
