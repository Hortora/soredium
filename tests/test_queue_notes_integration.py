"""Tests that queue_io and plan_manager use the notes store when available."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "work-slot"))

from notes_store import NotesStore
from queue_io import read_queue, queue_dir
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

    def test_queue_dir_returns_workspace_when_no_notes(self, workspace_without_notes):
        assert queue_dir(workspace_without_notes) == workspace_without_notes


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

    def test_falls_back_to_workspace_when_no_notes_store(self, workspace_without_notes):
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
