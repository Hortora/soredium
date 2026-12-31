"""Tests that queue_io and plan_manager use the notes store when available."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "work-slot"))

from notes_store import NotesStore
from queue_io import read_queue, queue_dir
from queue_path import queue_dir_ensure
from plan_manager import flatten_leaves


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True,
    )


@pytest.fixture
def workspace_with_notes(tmp_path):
    """A workspace with an initialized notes store."""
    ws = tmp_path / "ws"
    ws.mkdir()
    _git(ws, "init", "-b", "main")
    _git(ws, "config", "user.email", "test@test.com")
    _git(ws, "config", "user.name", "Test")
    _git(ws, "commit", "--allow-empty", "-m", "init")
    store = NotesStore(ws)
    store.ensure()
    return ws


@pytest.fixture
def workspace_without_notes(tmp_path):
    """A workspace without a notes store — legacy behaviour."""
    ws = tmp_path / "ws"
    ws.mkdir()
    _git(ws, "init", "-b", "main")
    _git(ws, "config", "user.email", "test@test.com")
    _git(ws, "config", "user.name", "Test")
    _git(ws, "commit", "--allow-empty", "-m", "init")
    return ws


class TestQueueDirResolution:
    def test_queue_dir_returns_notes_when_available(self, workspace_with_notes):
        assert queue_dir(workspace_with_notes) == workspace_with_notes / ".notes"

    def test_queue_dir_pure_returns_workspace_when_no_notes(self, workspace_without_notes):
        """queue_dir is pure — returns workspace when no .notes exists, no mutation."""
        result = queue_dir(workspace_without_notes)
        assert result == workspace_without_notes


class TestReadQueueWithNotes:
    def test_reads_from_notes_when_available(self, workspace_with_notes):
        store = NotesStore(workspace_with_notes)
        store.write(".plan", (
            "# Work Plan — test\n\n"
            "## Queue\n"
            "- [ ] Hortora/soredium#1 — First item ← active\n\n"
            "## State\n"
            "branch: issue-1\n"
            "issue-repo: Hortora/soredium\n"
            "status: active\n"
        ), "seed plan")

        tree = read_queue(workspace_with_notes)
        assert tree is not None
        leaves = flatten_leaves(tree)
        assert len(leaves) == 1
        assert str(leaves[0].ref) == "hortora/soredium#1"
        assert tree.state.get("status", "") == "active"

    def test_ignores_workspace_plan_when_notes_has_one(self, workspace_with_notes):
        store = NotesStore(workspace_with_notes)
        store.write(".plan", (
            "# Work Plan — test\n\n"
            "## Queue\n"
            "- [ ] Hortora/soredium#1 — From notes ← active\n\n"
            "## State\nstatus: active\nbranch: b\nissue-repo: Hortora/soredium\n"
        ), "notes plan")
        (workspace_with_notes / ".plan").write_text(
            "# Work Plan — test\n\n"
            "## Queue\n"
            "- [ ] Hortora/soredium#2 — From workspace ← active\n\n"
            "## State\nstatus: active\nbranch: b\nissue-repo: Hortora/soredium\n"
        )

        tree = read_queue(workspace_with_notes)
        leaves = flatten_leaves(tree)
        assert leaves[0].ref.number == 1

    def test_reads_plan_from_workspace_root(self, workspace_without_notes):
        """Git repo with .plan at root reads it directly (no auto-migration)."""
        (workspace_without_notes / ".plan").write_text(
            "# Work Plan — test\n\n"
            "## Queue\n"
            "- [ ] Hortora/soredium#1 — From workspace ← active\n\n"
            "## State\nstatus: active\nbranch: b\nissue-repo: Hortora/soredium\n"
        )
        tree = read_queue(workspace_without_notes)
        assert tree is not None
        leaves = flatten_leaves(tree)
        assert leaves[0].ref.number == 1

    def test_reading_through_notes_never_writes(self, workspace_with_notes):
        """read_queue through notes store changes no file."""
        store = NotesStore(workspace_with_notes)
        store.write(".plan", (
            "# Work Plan — test\n\n"
            "## Queue\n"
            "- [ ] Hortora/soredium#1 — First ← active\n\n"
            "## State\nbranch: b\nissue-repo: Hortora/soredium\nstatus: active\n"
        ), "seed plan")

        notes_sha = _git(workspace_with_notes / ".notes", "rev-parse", "HEAD").stdout.strip()
        ws_status = _git(workspace_with_notes, "status", "--porcelain").stdout

        read_queue(workspace_with_notes)
        read_queue(workspace_with_notes)

        assert _git(workspace_with_notes / ".notes", "rev-parse", "HEAD").stdout.strip() == notes_sha
        assert _git(workspace_with_notes, "status", "--porcelain").stdout == ws_status


class TestWritePlanWithNotes:
    """plan_io.write_plan commits through NotesStore when writing to .notes/."""

    def test_writes_to_notes_and_commits(self, workspace_with_notes):
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "work-slot"))
        from plan_manager import build_plan_content, QueueItem as PMItem, IssueRef
        from plan_io import write_plan

        content = build_plan_content(
            "issue-1",
            [PMItem(ref=IssueRef("Hortora/soredium", 1), title="Test", active=True)],
            None,
            state={"branch": "issue-1", "issue-repo": "Hortora/soredium", "status": "active"},
        )
        notes_plan = workspace_with_notes / ".notes" / ".plan"
        write_plan(notes_plan, content)

        assert notes_plan.is_file()
        assert "Test" in notes_plan.read_text()

        log = _git(workspace_with_notes / ".notes", "log", "--oneline").stdout
        assert "update queue" in log or "update plan" in log

    def test_roundtrip_through_notes(self, workspace_with_notes):
        store = NotesStore(workspace_with_notes)
        plan_content = (
            "# Work Plan — test\n\n"
            "## Queue\n"
            "- [x] Hortora/soredium#1 — Done\n"
            "- [ ] Hortora/soredium#2 — Active ← active\n"
            "- [ ] Hortora/soredium#3 — Next\n\n"
            "## State\n"
            "branch: issue-2\n"
            "issue-repo: Hortora/soredium\n"
            "status: active\n"
        )
        store.write(".plan", plan_content, "seed plan")

        tree = read_queue(workspace_with_notes)

        assert tree is not None
        leaves = flatten_leaves(tree)
        assert len(leaves) == 3
        assert leaves[0].completed
        assert leaves[1].active
        assert tree.state.get("branch", "") == "issue-2"


class TestAutoProvisionNotes:
    """queue_dir_ensure auto-provisions .notes on write paths.

    This prevents .plan from being committed to project repos — the corruption
    that destroyed mvel's git history (#342 follow-up).

    queue_dir() remains pure (no side effects).
    queue_dir_ensure() provisions .notes for git repos that have no queue yet.
    """

    def test_ensure_provisions_notes_for_fresh_git_repo(self, workspace_without_notes):
        """A git repo with no .plan and no .notes → queue_dir_ensure provisions .notes."""
        result = queue_dir_ensure(workspace_without_notes)
        assert result == workspace_without_notes / ".notes"
        assert (workspace_without_notes / ".notes").is_dir()
        store = NotesStore(workspace_without_notes)
        assert store.available

    def test_pure_queue_dir_does_not_provision(self, workspace_without_notes):
        """queue_dir() never provisions — it returns workspace for a bare git repo."""
        result = queue_dir(workspace_without_notes)
        assert result == workspace_without_notes
        assert not (workspace_without_notes / ".notes").exists()

    def test_non_git_dir_still_falls_back_to_self(self, tmp_path):
        """A plain directory (no .git) → queue_dir_ensure returns the directory itself."""
        result = queue_dir_ensure(tmp_path)
        assert result == tmp_path
        assert not (tmp_path / ".notes").exists()

    def test_ensure_is_idempotent(self, workspace_without_notes):
        """Calling queue_dir_ensure twice doesn't break anything."""
        result1 = queue_dir_ensure(workspace_without_notes)
        result2 = queue_dir_ensure(workspace_without_notes)
        assert result1 == result2 == workspace_without_notes / ".notes"

    def test_ensure_with_existing_plan_no_notes_returns_workspace(self, workspace_without_notes):
        """When .plan exists at root and no notes store, queue_dir_ensure returns workspace."""
        plan_content = (
            "# Work Plan — test\n\n"
            "## Queue\n"
            "- [ ] mvel/mvel#500 — MVEL REPL ← active\n\n"
            "## State\n"
            "branch: issue-500-mvel-repl\n"
            "issue-repo: mvel/mvel\n"
            "status: active\n"
        )
        (workspace_without_notes / ".plan").write_text(plan_content)
        result = queue_dir_ensure(workspace_without_notes)
        assert result == workspace_without_notes

    def test_ensure_auto_migrates_root_plan_when_notes_available(self, workspace_with_notes):
        """When .plan exists at root and notes store is available, auto-migrate it.

        A plan with no branch: field stays flat at .notes/.plan.
        """
        plan_content = (
            "# Work Plan — test\n\n"
            "## Queue\n"
            "- [ ] mvel/mvel#500 — MVEL REPL ← active\n\n"
            "## State\n"
            "issue-repo: mvel/mvel\n"
            "status: active\n"
        )
        (workspace_with_notes / ".plan").write_text(plan_content)
        result = queue_dir_ensure(workspace_with_notes)
        assert result == workspace_with_notes / ".notes"
        assert not (workspace_with_notes / ".plan").exists(), \
            "root .plan should be removed after migration"
        assert (workspace_with_notes / ".notes" / ".plan").is_file(), \
            ".plan should now live in .notes"

    def test_ensure_auto_migrate_slugifies_when_branch_set(self, workspace_with_notes):
        """Auto-migrated .plan with a branch field gets slugified."""
        plan_content = (
            "# Work Plan — test\n\n"
            "## Queue\n"
            "- [ ] mvel/mvel#500 — MVEL REPL ← active\n\n"
            "## State\n"
            "branch: issue-500-mvel-repl\n"
            "issue-repo: mvel/mvel\n"
            "status: active\n"
        )
        (workspace_with_notes / ".plan").write_text(plan_content)
        result = queue_dir_ensure(workspace_with_notes)
        assert result == workspace_with_notes / ".notes"
        slug_plan = workspace_with_notes / ".notes" / "queue" / "issue-500-mvel-repl" / ".plan"
        assert slug_plan.is_file(), \
            "migrated plan should be slugified into queue/<branch>/.plan"

    def test_plan_written_through_notes_readable(self, workspace_without_notes):
        """When .plan is written through the notes store, read_queue finds it."""
        qdir = queue_dir_ensure(workspace_without_notes)
        assert qdir == workspace_without_notes / ".notes"

        store = NotesStore(workspace_without_notes)
        store.write(".plan", (
            "# Work Plan — test\n\n"
            "## Queue\n"
            "- [ ] mvel/mvel#500 — MVEL REPL ← active\n\n"
            "## State\n"
            "branch: issue-500-mvel-repl\n"
            "issue-repo: mvel/mvel\n"
            "status: active\n"
        ), "test seed")

        tree = read_queue(workspace_without_notes)
        assert tree is not None
        leaves = flatten_leaves(tree)
        assert len(leaves) == 1
        assert leaves[0].ref.number == 500


class TestMigratePlanToNotes:
    """Explicit migration of .plan from project root to .notes."""

    def test_migrate_moves_plan_and_commits(self, workspace_without_notes):
        from queue_path import _ensure_notes_for_git_repo, _migrate_plan_to_notes
        plan_content = (
            "# Work Plan — test\n\n"
            "## Queue\n"
            "- [ ] mvel/mvel#500 — MVEL REPL ← active\n\n"
            "## State\n"
            "branch: issue-500-mvel-repl\n"
            "issue-repo: mvel/mvel\n"
            "status: active\n"
        )
        (workspace_without_notes / ".plan").write_text(plan_content)
        notes_path = _ensure_notes_for_git_repo(workspace_without_notes)
        assert notes_path is not None

        _migrate_plan_to_notes(workspace_without_notes)

        assert not (workspace_without_notes / ".plan").exists()
        assert (notes_path / ".plan").is_file()
        assert (notes_path / ".plan").read_text() == plan_content

        tree = read_queue(workspace_without_notes)
        assert tree is not None
        leaves = flatten_leaves(tree)
        assert len(leaves) == 1
        assert leaves[0].ref.number == 500


class TestWriteLayerGuard:
    """_write_and_commit redirects .plan from git repo root to .notes.

    This is the last-resort defense: even when a caller passes an explicit
    path at the project root, the write I/O layer catches it.
    """

    def test_write_plan_to_git_repo_root_redirects_to_notes(self, workspace_without_notes):
        """write_plan(workspace/.plan, ...) redirects to .notes automatically."""
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "work-slot"))
        from plan_io import write_plan
        content = (
            "# Work Plan — test\n\n"
            "## Queue\n"
            "- [ ] mvel/mvel#500 — MVEL REPL ← active\n\n"
            "## State\n"
            "branch: issue-500-mvel-repl\n"
            "issue-repo: mvel/mvel\n"
            "status: active\n"
        )
        target = workspace_without_notes / ".plan"
        write_plan(target, content)

        assert not target.exists(), \
            ".plan should NOT exist at the project root"
        assert (workspace_without_notes / ".notes" / ".plan").is_file(), \
            ".plan should have been redirected to .notes"
        assert (workspace_without_notes / ".notes" / ".plan").read_text() == content

    def test_write_fields_to_git_repo_root_redirects_to_notes(self, workspace_without_notes):
        """write_fields(workspace/.plan, ...) redirects to .notes automatically."""
        from plan_io import write_fields
        plan_content = (
            "# Work Plan — test\n\n"
            "## Queue\n"
            "- [ ] mvel/mvel#500 — MVEL REPL ← active\n\n"
            "## State\n"
            "branch: issue-500-mvel-repl\n"
            "issue-repo: mvel/mvel\n"
            "status: active\n"
        )
        target = workspace_without_notes / ".plan"
        target.write_text(plan_content)

        write_fields(target, {"branch": "new-branch"})

        assert not target.exists(), \
            ".plan should NOT remain at the project root"
        notes_plan = workspace_without_notes / ".notes" / ".plan"
        assert notes_plan.is_file()
        assert "new-branch" in notes_plan.read_text()

    def test_rewrite_plan_to_git_repo_root_redirects_to_notes(self, workspace_without_notes):
        """plan_manager.rewrite_plan(workspace/.plan, ...) redirects."""
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "work-slot"))
        from plan_manager import parse_plan, rewrite_plan
        plan_content = (
            "# Work Plan — test\n\n"
            "- [ ] mvel/mvel#500 — MVEL REPL ← active\n\n"
            "## State\n"
            "branch: issue-500\n"
            "issue-repo: mvel/mvel\n"
            "status: active\n"
        )
        target = workspace_without_notes / ".plan"
        target.write_text(plan_content)

        tree = parse_plan(target)
        rewrite_plan(target, tree)

        assert not target.exists(), \
            ".plan should NOT remain at the project root"
        assert (workspace_without_notes / ".notes" / ".plan").is_file()

    def test_already_tracked_plan_stays_in_place(self, workspace_without_notes):
        """When .plan is already tracked by git, the guard does NOT redirect.

        Legacy/migration state must be fixed through explicit migration, not
        silently mid-write — which disrupts git state and breaks operations.
        """
        from plan_io import write_fields
        plan_content = (
            "# Work Plan — test\n\n"
            "## Queue\n"
            "- [ ] mvel/mvel#500 — MVEL REPL ← active\n\n"
            "## State\n"
            "branch: issue-500\n"
            "issue-repo: mvel/mvel\n"
            "status: active\n"
        )
        target = workspace_without_notes / ".plan"
        target.write_text(plan_content)
        _git(workspace_without_notes, "add", ".plan")
        _git(workspace_without_notes, "commit", "-m", "tracked .plan")

        write_fields(target, {"branch": "new-branch"})

        assert target.is_file(), \
            ".plan should stay at workspace root when already tracked"
        assert "new-branch" in target.read_text()
        assert not (workspace_without_notes / ".notes" / ".plan").exists()

    def test_non_git_dir_writes_normally(self, tmp_path):
        """Write to a non-git directory works as before — no redirect."""
        from plan_io import write_plan
        content = (
            "# Work Plan — test\n\n"
            "## Queue\n"
            "- [ ] o/r#1 — Test ← active\n\n"
            "## State\n"
            "status: active\n"
        )
        target = tmp_path / ".plan"
        write_plan(target, content)
        assert target.is_file()
        assert not (tmp_path / ".notes").exists()


class TestPlanManagerWithNotes:
    def test_rewrite_plan_commits_in_notes(self, workspace_with_notes):
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "work-slot"))
        from plan_manager import parse_plan, rewrite_plan

        store = NotesStore(workspace_with_notes)
        plan_content = (
            "# Work Plan — test\n\n"
            "- [ ] Hortora/soredium#1 — First        ← active\n\n"
            "## State\n"
            "branch: issue-1\n"
            "issue-repo: Hortora/soredium\n"
            "status: active\n"
            "started: 2026-11-19\n"
        )
        store.write(".plan", plan_content, "seed")

        plan_path = workspace_with_notes / ".notes" / ".plan"
        tree = parse_plan(plan_path)
        rewrite_plan(plan_path, tree)

        log = _git(workspace_with_notes / ".notes", "log", "--oneline").stdout
        assert "update queue" in log
