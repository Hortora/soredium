"""Tests for project.queue_io — .plan reader with .queue fallback.

read_queue now returns PlanTree (via plan_manager). These tests verify
the facade behavior: path resolution, fallback, migration, and
read-only invariant.
"""
from __future__ import annotations

import sys
import pytest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "project"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "work-slot"))

from project.queue_io import (
    read_queue, Queue, QueueItem, QueueState,
    migrate_queue_to_plan, parse_covers, parse_covers_qualified, CoverRef,
    validate_queue, Finding,
)
from plan_manager import flatten_leaves
from queue_test_helpers import write_queue


def test_read_queue_basic(tmp_path):
    (tmp_path / ".plan").write_text(
        "# Work Plan\n\n## Queue\n"
        "- [x] hortora/soredium#381 — Implement batch processing\n"
        "- [ ] hortora/soredium#382 — Add retry logic ← active\n"
        "- [ ] hortora/soredium#383 — Dashboard metrics\n"
        "\n## State\n"
        "branch: issue-382-retry-logic\n"
        "issue-repo: Hortora/soredium\n"
        "status: active\n"
    )
    q = read_queue(tmp_path)
    assert q is not None
    leaves = flatten_leaves(q)
    assert len(leaves) == 3
    assert leaves[0].completed is True
    assert str(leaves[0].ref) == "hortora/soredium#381"
    assert leaves[1].active is True
    assert str(leaves[1].ref) == "hortora/soredium#382"
    assert str(leaves[2].ref) == "hortora/soredium#383"
    assert q.state.get("branch", "") == "issue-382-retry-logic"
    assert q.state.get("issue-repo", "") == "Hortora/soredium"
    assert q.state.get("status", "") == "active"


def test_read_queue_no_file(tmp_path):
    q = read_queue(tmp_path)
    assert q is None


def test_active_item(tmp_path):
    (tmp_path / ".plan").write_text(
        "# Work Plan\n\n## Queue\n"
        "- [x] hortora/soredium#381 — Done\n"
        "- [ ] hortora/soredium#382 — Active ← active\n"
        "\n## State\nbranch: b\nissue-repo: Hortora/soredium\nstatus: active\n"
    )
    q = read_queue(tmp_path)
    leaves = flatten_leaves(q)
    active = next((l for l in leaves if l.active), None)
    assert active is not None
    assert str(active.ref) == "hortora/soredium#382"


def test_migrate_plan_to_queue(tmp_path):
    (tmp_path / ".plan").write_text(
        "# Work Plan\n\n## Queue\n"
        "- [ ] test/repo#1 — Task ← active\n"
        "\n## State\n"
        "branch: issue-1-task\n"
        "status: active\n"
        "issue-repo: test/repo\n"
        "covers: test/repo#1\n"
    )
    q = read_queue(tmp_path)
    assert q is not None
    assert q.state.get("status", "") == "active"
    assert q.state.get("branch", "") == "issue-1-task"
    assert not (tmp_path / ".queue").exists()
    assert not (tmp_path / ".plan.bak").exists()
    assert (tmp_path / ".plan").exists()


def test_migrate_closing_state(tmp_path):
    """plan_manager reads state: closing:promoted and keeps it as-is."""
    (tmp_path / ".plan").write_text(
        "# Work Plan\n\n## Queue\n"
        "- [ ] test/repo#1 — Task ← active\n"
        "\n## State\n"
        "branch: b\n"
        "state: closing:promoted\n"
        "issue-repo: test/repo\n"
    )
    q = read_queue(tmp_path)
    assert q.state.get("state", "") == "closing:promoted"


def test_plan_wins_when_both_exist(tmp_path):
    (tmp_path / ".plan").write_text(
        "# Work Plan\n\n## Queue\n"
        "- [ ] test/repo#1 — Plan ← active\n"
        "\n## State\nbranch: b\nissue-repo: test/repo\nstatus: active\n"
    )
    (tmp_path / ".queue").write_text(
        "# Work Plan\n\n## Queue\n"
        "- [ ] test/repo#2 — Queue ← active\n"
        "\n## State\nbranch: b\nissue-repo: test/repo\nstatus: active\n"
    )
    q = read_queue(tmp_path)
    leaves = flatten_leaves(q)
    active = next((l for l in leaves if l.active), None)
    assert str(active.ref) == "test/repo#1"


def test_preserves_deferred_section(tmp_path):
    (tmp_path / ".plan").write_text(
        "# Work Plan\n\n## Queue\n"
        "- [ ] test/repo#1 — Task ← active\n"
        "\n## State\nbranch: b\nissue-repo: test/repo\nstatus: active\n"
        "\n## Deferred\n"
        "- Deferred item (M/Med)\n"
    )
    q = read_queue(tmp_path)
    assert len(q.deferred) > 0 or len(q.deferred_raw) > 0


def test_queue_with_nested_tasks(tmp_path):
    """Queue items may have indented sub-tasks (batch structure)."""
    (tmp_path / ".plan").write_text(
        "# Work Plan\n\n## Queue\n"
        "- [ ] test/repo#1 — First ← active\n"
        "  - [ ] Sub-task A\n"
        "  - [x] Sub-task B\n"
        "- [ ] test/repo#2 — Second\n"
        "\n## State\nbranch: b\nissue-repo: test/repo\nstatus: active\n"
    )
    q = read_queue(tmp_path)
    leaves = flatten_leaves(q)
    assert len(leaves) == 2
    assert str(leaves[0].ref) == "test/repo#1"


def test_validate_queue_ok(tmp_path):
    (tmp_path / ".plan").write_text(
        "# Work Plan\n\n## Queue\n"
        "- [ ] test/repo#1 — Task ← active\n"
        "\n## State\nbranch: issue-1\nissue-repo: test/repo\nstatus: active\n"
    )
    q = read_queue(tmp_path)
    findings = validate_queue(tmp_path, q, "issue-1", "main")
    assert findings == []


def test_validate_queue_missing_status(tmp_path):
    q = Queue(
        items=[QueueItem(ref="R#1", title="Task", completed=False, active=True)],
        state=QueueState(branch="issue-1", issue_repo="R", status=""),
    )
    findings = validate_queue(tmp_path, q, "issue-1", "main")
    assert len(findings) == 1
    assert findings[0].scenario == "S1_MISSING_STATUS"
    assert findings[0].auto_recoverable is True


def test_validate_queue_branch_mismatch(tmp_path):
    q = Queue(
        items=[QueueItem(ref="R#1", title="Task", completed=False, active=True)],
        state=QueueState(branch="issue-1", issue_repo="R", status="active"),
    )
    findings = validate_queue(tmp_path, q, "issue-2", "main")
    assert len(findings) == 1
    assert findings[0].scenario == "S5_BRANCH_MISMATCH"
    assert "queue=issue-1" in findings[0].detail


def test_validate_queue_branch_mismatch_on_main_ok(tmp_path):
    q = Queue(
        items=[QueueItem(ref="R#1", title="Task", completed=False, active=True)],
        state=QueueState(branch="issue-1", issue_repo="R", status="active"),
    )
    findings = validate_queue(tmp_path, q, "main", "main")
    assert findings == []


def test_validate_queue_merge_conflict(tmp_path):
    (tmp_path / ".plan").write_text(
        "<<<<<<< HEAD\n"
        "- [ ] R#1 — Task\n"
        "=======\n"
        "- [ ] R#2 — Other\n"
        ">>>>>>> branch\n"
    )
    q = Queue(
        items=[],
        state=QueueState(branch="b", issue_repo="R", status="active"),
    )
    findings = validate_queue(tmp_path, q, "b", "main")
    assert any(f.scenario == "S13_MERGE_CONFLICT" for f in findings)


# --- covers parsing ---

def test_parse_covers_bare_numbers():
    assert parse_covers("1, 2, 3") == [1, 2, 3]
    assert parse_covers("42") == [42]


def test_parse_covers_qualified():
    refs = parse_covers_qualified("Hortora/soredium#499, Hortora/soredium#498")
    assert len(refs) == 2
    assert refs[0].repo == "Hortora/soredium"
    assert refs[0].number == 499


def test_parse_covers_qualified_mixed():
    refs = parse_covers_qualified("Hortora/soredium#499, 42")
    assert len(refs) == 2
    assert refs[0].repo == "Hortora/soredium"
    assert refs[1].number == 42
    assert refs[1].repo == ""


def test_queue_with_covers_field(tmp_path):
    """covers: field in State section is preserved."""
    (tmp_path / ".plan").write_text(
        "# Work Plan\n\n## Queue\n"
        "- [ ] test/repo#1 — Task ← active\n"
        "\n## State\nbranch: b\nissue-repo: test/repo\nstatus: active\n"
        "covers: test/repo#1\n"
    )
    q = read_queue(tmp_path)
    assert q.state.get("covers", "") == "test/repo#1"


PLAN_TEXT = (
    "# Work Plan\n\n## Queue\n"
    "- [ ] test/repo#1 — Task ← active\n"
    "- [x] test/repo#0 — Earlier\n"
    "\n## State\n"
    "branch: issue-1-task\nstatus: active\nissue-repo: test/repo\ncovers: test/repo#1\n"
)


def _snapshot(directory: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(directory.iterdir()) if p.is_file()}


class TestQueueMigration:
    """Eager .queue → .plan migration (Hortora/soredium#574)"""

    def test_reading_a_plan_file_leaves_the_directory_byte_identical(self, tmp_path):
        (tmp_path / ".plan").write_text(PLAN_TEXT)
        (tmp_path / "other.md").write_text("untouched")
        before = _snapshot(tmp_path)

        queue = read_queue(tmp_path)
        read_queue(tmp_path)

        assert _snapshot(tmp_path) == before
        leaves = flatten_leaves(queue)
        assert [str(l.ref) for l in leaves] == ["test/repo#1", "test/repo#0"]
        active = next((l for l in leaves if l.active), None)
        assert active is not None and str(active.ref) == "test/repo#1"
        assert queue.state.get("covers", "") == "test/repo#1"

    def test_reading_a_queue_migrates_it_to_plan(self, tmp_path):
        (tmp_path / ".queue").write_text(PLAN_TEXT)
        queue = read_queue(tmp_path)
        assert (tmp_path / ".plan").exists()
        assert not (tmp_path / ".queue").exists()
        assert (tmp_path / ".queue.bak").exists()
        leaves = flatten_leaves(queue)
        assert [str(l.ref) for l in leaves] == ["test/repo#1", "test/repo#0"]

    def test_the_plan_file_wins_and_queue_is_deleted_when_both_exist(self, tmp_path):
        (tmp_path / ".plan").write_text(PLAN_TEXT)
        (tmp_path / ".queue").write_text(
            "# Work Plan\n\n## Queue\n"
            "- [ ] test/repo#9 — Newer ← active\n"
            "\n## State\nbranch: b\nissue-repo: test/repo\nstatus: active\n"
        )
        q = read_queue(tmp_path)
        leaves = flatten_leaves(q)
        active = next((l for l in leaves if l.active), None)
        assert str(active.ref) == "test/repo#1"
        assert not (tmp_path / ".queue").exists()

    def test_ensure_queue_file_converts_queue_to_plan(self, tmp_path):
        from project.queue_io import ensure_queue_file
        (tmp_path / ".queue").write_text(PLAN_TEXT)
        converted = ensure_queue_file(tmp_path)
        assert converted is True
        assert (tmp_path / ".plan").exists()
        assert not (tmp_path / ".queue").exists()

    def test_ensure_queue_file_with_nothing_to_convert(self, tmp_path):
        from project.queue_io import ensure_queue_file
        (tmp_path / ".plan").write_text(PLAN_TEXT)
        converted = ensure_queue_file(tmp_path)
        assert converted is False

    def test_ensure_queue_file_deletes_stale_queue_when_plan_exists(self, tmp_path):
        from project.queue_io import ensure_queue_file
        (tmp_path / ".plan").write_text(PLAN_TEXT)
        (tmp_path / ".queue").write_text("stale")
        converted = ensure_queue_file(tmp_path)
        assert converted is False
        assert not (tmp_path / ".queue").exists()

    def test_second_read_after_migration_finds_plan(self, tmp_path):
        (tmp_path / ".queue").write_text(PLAN_TEXT)
        read_queue(tmp_path)
        assert (tmp_path / ".plan").exists()
        assert not (tmp_path / ".queue").exists()
        q = read_queue(tmp_path)
        assert q is not None
        leaves = flatten_leaves(q)
        assert [str(l.ref) for l in leaves] == ["test/repo#1", "test/repo#0"]
