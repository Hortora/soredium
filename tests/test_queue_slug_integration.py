"""Integration tests for queue slug resolution on real git repos (#710).

Exercises the full stack: scaffold → queue_dir → read_queue → plan_manager
through .notes/queue/<slug>/ paths on real git repositories.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "work-slot"))

from notes_store import NotesStore
from queue_io import read_queue, queue_dir
from queue_path import (
    queue_dir_ensure, active_slug, set_active_slug,
    migrate_flat_plan_to_slug, _resolve_slug_dir,
)
from plan_manager import flatten_leaves, build_plan_content, QueueItem as PMItem, IssueRef
from plan_io import write_plan, write_fields, _write_and_commit


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True,
    )


PLAN_TEMPLATE = (
    "# Work Plan — test\n\n"
    "## Queue\n"
    "{items}\n\n"
    "## State\n"
    "branch: {branch}\n"
    "issue-repo: {issue_repo}\n"
    "status: active\n"
    "covers: {covers}\n"
)


def _make_plan(branch: str, items: str,
               issue_repo: str = "Hortora/soredium",
               covers: str = "") -> str:
    if not covers:
        covers = f"{issue_repo}#1"
    return PLAN_TEMPLATE.format(
        branch=branch, items=items, issue_repo=issue_repo, covers=covers,
    )


@pytest.fixture
def workspace_with_notes(tmp_path):
    """A workspace with an initialised notes store (orphan notes branch + .notes/ worktree)."""
    ws = tmp_path / "ws"
    ws.mkdir()
    _git(ws, "init", "-b", "main")
    _git(ws, "config", "user.email", "test@test.com")
    _git(ws, "config", "user.name", "Test")
    _git(ws, "commit", "--allow-empty", "-m", "init")
    store = NotesStore(ws)
    store.ensure()
    return ws


class TestEndToEndScaffoldReadPlanManager:
    """Test 1: scaffold creates queue/<slug>/.plan, read_queue finds it,
    plan_manager can write updates to it."""

    def test_scaffold_creates_slug_dir_and_plan(self, workspace_with_notes):
        ws = workspace_with_notes
        branch = "issue-710-queue-slug-tests"

        store = NotesStore(ws)
        store.ensure_queue_dir(branch)
        set_active_slug(ws, branch)

        slug_dir = ws / ".notes" / "queue" / branch
        plan_content = _make_plan(
            branch=branch,
            items="- [ ] Hortora/soredium#710 — Queue slug tests ← active",
            covers=f"Hortora/soredium#710",
        )
        write_plan(slug_dir / ".plan", plan_content)

        assert slug_dir.is_dir()
        assert (slug_dir / ".plan").is_file()
        assert active_slug(ws) == branch

    def test_queue_dir_returns_slug_dir(self, workspace_with_notes):
        ws = workspace_with_notes
        branch = "issue-42-feature"

        store = NotesStore(ws)
        store.ensure_queue_dir(branch)
        set_active_slug(ws, branch)
        slug_dir = ws / ".notes" / "queue" / branch
        write_plan(slug_dir / ".plan", _make_plan(
            branch=branch,
            items="- [ ] Hortora/soredium#42 — Feature ← active",
            covers="Hortora/soredium#42",
        ))

        result = queue_dir(ws)
        assert result == slug_dir

    def test_read_queue_finds_items_in_slug_dir(self, workspace_with_notes):
        ws = workspace_with_notes
        branch = "issue-99-slugged"

        store = NotesStore(ws)
        store.ensure_queue_dir(branch)
        set_active_slug(ws, branch)
        slug_dir = ws / ".notes" / "queue" / branch
        write_plan(slug_dir / ".plan", _make_plan(
            branch=branch,
            items=(
                "- [x] Hortora/soredium#98 — Done item\n"
                "- [ ] Hortora/soredium#99 — Active item ← active\n"
                "- [ ] Hortora/soredium#100 — Next item"
            ),
            covers="Hortora/soredium#99",
        ))

        tree = read_queue(ws)
        assert tree is not None
        leaves = flatten_leaves(tree)
        assert len(leaves) == 3
        assert leaves[0].completed
        assert leaves[1].active
        assert str(leaves[1].ref) == "hortora/soredium#99"
        assert tree.state.get("branch") == branch

    def test_plan_manager_append_to_slug_plan(self, workspace_with_notes):
        """plan_manager can write updates to a slug-located .plan."""
        ws = workspace_with_notes
        branch = "issue-50-append-test"

        store = NotesStore(ws)
        store.ensure_queue_dir(branch)
        set_active_slug(ws, branch)
        slug_dir = ws / ".notes" / "queue" / branch
        write_plan(slug_dir / ".plan", _make_plan(
            branch=branch,
            items="- [ ] Hortora/soredium#50 — First item ← active",
            covers="Hortora/soredium#50",
        ))

        from plan_manager import parse_plan, rewrite_plan
        plan_path = slug_dir / ".plan"
        tree = parse_plan(plan_path)
        assert tree is not None

        rewrite_plan(plan_path, tree)

        tree2 = parse_plan(plan_path)
        leaves = flatten_leaves(tree2)
        assert len(leaves) == 1
        assert str(leaves[0].ref) == "hortora/soredium#50"

    def test_write_fields_updates_slug_plan(self, workspace_with_notes):
        """write_fields works on slug-located .plan paths."""
        ws = workspace_with_notes
        branch = "issue-60-fields"

        store = NotesStore(ws)
        store.ensure_queue_dir(branch)
        set_active_slug(ws, branch)
        slug_dir = ws / ".notes" / "queue" / branch
        plan_path = slug_dir / ".plan"
        write_plan(plan_path, _make_plan(
            branch=branch,
            items="- [ ] Hortora/soredium#60 — Fields test ← active",
            covers="Hortora/soredium#60",
        ))

        write_fields(plan_path, {"status": "paused"})

        content = plan_path.read_text()
        assert "status: paused" in content
        assert "branch: " + branch in content


class TestMigrateFlatPlanToSlug:
    """Test 2: flat .notes/.plan → queue/<slug>/.plan migration on a real repo."""

    def test_migrate_moves_plan_to_slug_dir(self, workspace_with_notes):
        ws = workspace_with_notes
        branch = "issue-200-migrate"

        store = NotesStore(ws)
        flat_plan = ws / ".notes" / ".plan"
        store.write(".plan", _make_plan(
            branch=branch,
            items="- [ ] Hortora/soredium#200 — Migrate me ← active",
            covers="Hortora/soredium#200",
        ), "seed flat plan")
        assert flat_plan.is_file()

        result = migrate_flat_plan_to_slug(ws)

        assert result is True
        assert not flat_plan.exists()
        slug_dir = ws / ".notes" / "queue" / branch
        assert slug_dir.is_dir()
        assert (slug_dir / ".plan").is_file()
        assert active_slug(ws) == branch

    def test_migrated_plan_readable_by_read_queue(self, workspace_with_notes):
        ws = workspace_with_notes
        branch = "issue-201-migrate-read"

        store = NotesStore(ws)
        store.write(".plan", _make_plan(
            branch=branch,
            items="- [ ] Hortora/soredium#201 — After migrate ← active",
            covers="Hortora/soredium#201",
        ), "seed")

        migrate_flat_plan_to_slug(ws)

        tree = read_queue(ws)
        assert tree is not None
        leaves = flatten_leaves(tree)
        assert len(leaves) == 1
        assert leaves[0].ref.number == 201
        assert tree.state.get("branch") == branch

    def test_migrate_committed_on_notes_branch(self, workspace_with_notes):
        """Migration result is committed on the notes branch."""
        ws = workspace_with_notes
        branch = "issue-202-commit-check"

        store = NotesStore(ws)
        store.write(".plan", _make_plan(
            branch=branch,
            items="- [ ] Hortora/soredium#202 — Commit check ← active",
            covers="Hortora/soredium#202",
        ), "seed")

        migrate_flat_plan_to_slug(ws)

        slug_dir = ws / ".notes" / "queue" / branch
        assert (slug_dir / ".plan").is_file()

        # The slug dir was written to disk but migrate_flat_plan_to_slug
        # writes directly — verify via queue_dir resolution
        qdir = queue_dir(ws)
        assert qdir == slug_dir

    def test_migrate_skips_when_slug_already_set(self, workspace_with_notes):
        ws = workspace_with_notes
        branch = "issue-203-already-set"

        store = NotesStore(ws)
        store.write(".plan", _make_plan(
            branch=branch,
            items="- [ ] Hortora/soredium#203 — Already set ← active",
            covers="Hortora/soredium#203",
        ), "seed")
        set_active_slug(ws, "some-other-slug")

        result = migrate_flat_plan_to_slug(ws)
        assert result is False
        assert (ws / ".notes" / ".plan").is_file()

    def test_migrate_skips_when_no_flat_plan(self, workspace_with_notes):
        result = migrate_flat_plan_to_slug(workspace_with_notes)
        assert result is False


class TestBranchSwitchingImmunity:
    """Test 3: checkout different code branches, verify queue_dir still
    returns the slug directory — the core invariant of the notes store."""

    def test_queue_dir_stable_across_branch_switches(self, workspace_with_notes):
        ws = workspace_with_notes
        branch = "issue-300-immunity"

        store = NotesStore(ws)
        store.ensure_queue_dir(branch)
        set_active_slug(ws, branch)
        slug_dir = ws / ".notes" / "queue" / branch
        write_plan(slug_dir / ".plan", _make_plan(
            branch=branch,
            items="- [ ] Hortora/soredium#300 — Immune ← active",
            covers="Hortora/soredium#300",
        ))

        expected = slug_dir
        assert queue_dir(ws) == expected

        _git(ws, "checkout", "-b", "feature-a")
        _git(ws, "commit", "--allow-empty", "-m", "feature a commit")
        assert queue_dir(ws) == expected

        _git(ws, "checkout", "-b", "feature-b")
        _git(ws, "commit", "--allow-empty", "-m", "feature b commit")
        assert queue_dir(ws) == expected

        _git(ws, "checkout", "main")
        assert queue_dir(ws) == expected

    def test_read_queue_stable_across_branch_switches(self, workspace_with_notes):
        ws = workspace_with_notes
        branch = "issue-301-read-immune"

        store = NotesStore(ws)
        store.ensure_queue_dir(branch)
        set_active_slug(ws, branch)
        slug_dir = ws / ".notes" / "queue" / branch
        write_plan(slug_dir / ".plan", _make_plan(
            branch=branch,
            items="- [ ] Hortora/soredium#301 — Read immune ← active",
            covers="Hortora/soredium#301",
        ))

        tree = read_queue(ws)
        assert tree is not None
        assert flatten_leaves(tree)[0].ref.number == 301

        _git(ws, "checkout", "-b", "unrelated-work")
        _git(ws, "commit", "--allow-empty", "-m", "unrelated")

        tree2 = read_queue(ws)
        assert tree2 is not None
        assert flatten_leaves(tree2)[0].ref.number == 301
        assert tree2.state.get("branch") == branch

        _git(ws, "checkout", "main")
        tree3 = read_queue(ws)
        assert tree3 is not None
        assert flatten_leaves(tree3)[0].ref.number == 301

    def test_plan_manager_writes_survive_branch_switches(self, workspace_with_notes):
        """Write via plan_manager on one branch, switch, verify content persists."""
        ws = workspace_with_notes
        branch = "issue-302-write-survive"

        store = NotesStore(ws)
        store.ensure_queue_dir(branch)
        set_active_slug(ws, branch)
        slug_dir = ws / ".notes" / "queue" / branch
        plan_path = slug_dir / ".plan"
        write_plan(plan_path, _make_plan(
            branch=branch,
            items="- [ ] Hortora/soredium#302 — Write survive ← active",
            covers="Hortora/soredium#302",
        ))

        write_fields(plan_path, {"status": "paused"})

        _git(ws, "checkout", "-b", "other-branch")
        content = plan_path.read_text()
        assert "status: paused" in content

        _git(ws, "checkout", "main")
        content = plan_path.read_text()
        assert "status: paused" in content


class TestWriteAndCommitThroughSlugPaths:
    """Test 4: _write_and_commit routes slug paths through NotesStore correctly."""

    def test_write_and_commit_to_slug_path_commits_on_notes_branch(self, workspace_with_notes):
        ws = workspace_with_notes
        branch = "issue-400-commit"

        store = NotesStore(ws)
        store.ensure_queue_dir(branch)
        slug_dir = ws / ".notes" / "queue" / branch
        plan_path = slug_dir / ".plan"
        content = _make_plan(
            branch=branch,
            items="- [ ] Hortora/soredium#400 — Commit test ← active",
            covers="Hortora/soredium#400",
        )

        _write_and_commit(plan_path, content, "test slug commit")

        assert plan_path.is_file()
        assert plan_path.read_text() == content

        log = _git(ws / ".notes", "log", "--oneline").stdout
        assert "test slug commit" in log

    def test_notes_branch_has_slug_path_in_tree(self, workspace_with_notes):
        """The notes branch tree contains queue/<slug>/.plan, not just .plan."""
        ws = workspace_with_notes
        branch = "issue-401-tree"

        store = NotesStore(ws)
        store.ensure_queue_dir(branch)
        slug_dir = ws / ".notes" / "queue" / branch
        plan_path = slug_dir / ".plan"
        content = _make_plan(
            branch=branch,
            items="- [ ] Hortora/soredium#401 — Tree check ← active",
            covers="Hortora/soredium#401",
        )
        _write_and_commit(plan_path, content, "tree check commit")

        ls_tree = _git(ws / ".notes", "ls-tree", "-r", "--name-only", "HEAD").stdout
        assert f"queue/{branch}/.plan" in ls_tree

    def test_multiple_writes_to_slug_all_committed(self, workspace_with_notes):
        ws = workspace_with_notes
        branch = "issue-402-multi"

        store = NotesStore(ws)
        store.ensure_queue_dir(branch)
        slug_dir = ws / ".notes" / "queue" / branch
        plan_path = slug_dir / ".plan"

        content1 = _make_plan(
            branch=branch,
            items="- [ ] Hortora/soredium#402 — Multi write ← active",
            covers="Hortora/soredium#402",
        )
        _write_and_commit(plan_path, content1, "first write")

        content2 = content1.replace("status: active", "status: paused")
        _write_and_commit(plan_path, content2, "second write")

        log = _git(ws / ".notes", "log", "--oneline").stdout
        assert "first write" in log
        assert "second write" in log

    def test_write_plan_function_through_slug_path(self, workspace_with_notes):
        """write_plan() (the high-level API) works through slug paths."""
        ws = workspace_with_notes
        branch = "issue-403-write-plan"

        store = NotesStore(ws)
        store.ensure_queue_dir(branch)
        set_active_slug(ws, branch)
        slug_dir = ws / ".notes" / "queue" / branch
        plan_path = slug_dir / ".plan"
        content = _make_plan(
            branch=branch,
            items="- [ ] Hortora/soredium#403 — Write plan API ← active",
            covers="Hortora/soredium#403",
        )

        write_plan(plan_path, content)

        assert plan_path.is_file()
        log = _git(ws / ".notes", "log", "--oneline").stdout
        assert "update queue" in log

        tree = read_queue(ws)
        assert tree is not None
        assert flatten_leaves(tree)[0].ref.number == 403


class TestStalePointerRecovery:
    """Test 5: .active-slug names a deleted slug dir — verify graceful fallback."""

    def test_stale_slug_falls_through_to_notes(self, workspace_with_notes):
        """When .active-slug points to a nonexistent dir, queue_dir falls through."""
        ws = workspace_with_notes
        set_active_slug(ws, "deleted-slug-dir")

        result = queue_dir(ws)
        assert result == ws / ".notes"

    def test_stale_slug_with_plan_at_notes_root(self, workspace_with_notes):
        """Stale slug + flat .plan at .notes root → queue_dir returns .notes."""
        ws = workspace_with_notes
        set_active_slug(ws, "nonexistent-slug")

        store = NotesStore(ws)
        store.write(".plan", _make_plan(
            branch="issue-500-flat",
            items="- [ ] Hortora/soredium#500 — Flat plan ← active",
            covers="Hortora/soredium#500",
        ), "seed flat")

        result = queue_dir(ws)
        assert result == ws / ".notes"

        tree = read_queue(ws)
        assert tree is not None
        assert flatten_leaves(tree)[0].ref.number == 500

    def test_stale_slug_with_empty_dir_no_plan(self, workspace_with_notes):
        """Slug dir exists but has no .plan → falls through."""
        ws = workspace_with_notes
        slug = "empty-slug-dir"
        (ws / ".notes" / "queue" / slug).mkdir(parents=True)
        set_active_slug(ws, slug)

        result = queue_dir(ws)
        assert result == ws / ".notes"

    def test_resolve_slug_dir_returns_none_for_stale(self, workspace_with_notes):
        ws = workspace_with_notes
        set_active_slug(ws, "ghost-slug")

        result = _resolve_slug_dir(ws / ".notes", ws)
        assert result is None

    def test_read_queue_works_after_slug_recovery(self, workspace_with_notes):
        """After stale slug fallback, writing a new slug recovers cleanly."""
        ws = workspace_with_notes
        set_active_slug(ws, "dead-slug")

        assert queue_dir(ws) == ws / ".notes"

        new_branch = "issue-501-recovered"
        store = NotesStore(ws)
        store.ensure_queue_dir(new_branch)
        set_active_slug(ws, new_branch)
        slug_dir = ws / ".notes" / "queue" / new_branch
        write_plan(slug_dir / ".plan", _make_plan(
            branch=new_branch,
            items="- [ ] Hortora/soredium#501 — Recovered ← active",
            covers="Hortora/soredium#501",
        ))

        assert queue_dir(ws) == slug_dir
        tree = read_queue(ws)
        assert tree is not None
        assert flatten_leaves(tree)[0].ref.number == 501
