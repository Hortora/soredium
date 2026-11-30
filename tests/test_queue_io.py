"""Tests for project.queue_io — .plan reader/writer with .queue fallback."""
from __future__ import annotations

import pytest
from pathlib import Path

from project.queue_io import (
    read_queue, write_queue, Queue, QueueItem, QueueState,
    migrate_queue_to_plan, parse_covers, parse_covers_qualified, CoverRef,
    validate_queue, Finding,
)


# --- read / write basics ---

def test_read_queue_basic(tmp_path):
    (tmp_path / ".plan").write_text(
        "- [x] Hortora/soredium#381 — Implement batch processing\n"
        "- [ ] Hortora/soredium#382 — Add retry logic        ← active\n"
        "- [ ] Hortora/soredium#383 — Dashboard metrics\n"
        "\n"
        "## State\n"
        "branch: issue-382-retry-logic\n"
        "issue-repo: Hortora/soredium\n"
        "status: active\n"
    )
    q = read_queue(tmp_path)
    assert q is not None
    assert len(q.items) == 3
    assert q.items[0].completed is True
    assert q.items[0].ref == "Hortora/soredium#381"
    assert q.items[1].active is True
    assert q.items[1].ref == "Hortora/soredium#382"
    assert q.items[2].ref == "Hortora/soredium#383"
    assert q.state.branch == "issue-382-retry-logic"
    assert q.state.issue_repo == "Hortora/soredium"
    assert q.state.status == "active"


def test_read_queue_no_file(tmp_path):
    q = read_queue(tmp_path)
    assert q is None


def test_active_item(tmp_path):
    (tmp_path / ".plan").write_text(
        "- [x] Hortora/soredium#381 — Done\n"
        "- [ ] Hortora/soredium#382 — Active        ← active\n"
        "\n## State\nbranch: b\nissue-repo: R\nstatus: active\n"
    )
    q = read_queue(tmp_path)
    assert q.active_item().ref == "Hortora/soredium#382"


def test_complete_active_and_activate_next(tmp_path):
    (tmp_path / ".plan").write_text(
        "- [ ] R#1 — First        ← active\n"
        "- [ ] R#2 — Second\n"
        "\n## State\nbranch: b\nissue-repo: R\nstatus: active\n"
    )
    q = read_queue(tmp_path)
    q.complete_active()
    assert q.items[0].completed is True
    assert q.items[0].active is False
    assert q.has_next() is True
    q.activate_next()
    assert q.items[1].active is True
    assert q.active_item().ref == "R#2"


def test_complete_last_item_drains(tmp_path):
    (tmp_path / ".plan").write_text(
        "- [ ] R#1 — Only        ← active\n"
        "\n## State\nbranch: b\nissue-repo: R\nstatus: active\n"
    )
    q = read_queue(tmp_path)
    q.complete_active()
    assert q.has_next() is False
    q.set_status("drained")
    assert q.state.status == "drained"


def test_invalid_status_raises(tmp_path):
    (tmp_path / ".plan").write_text(
        "- [ ] R#1 — Task        ← active\n"
        "\n## State\nbranch: b\nissue-repo: R\nstatus: active\n"
    )
    q = read_queue(tmp_path)
    with pytest.raises(ValueError, match="invalid status"):
        q.set_status("closing:promoted")


def test_write_queue_roundtrip(tmp_path):
    (tmp_path / ".plan").write_text(
        "- [x] R#1 — Done\n"
        "- [ ] R#2 — Active        ← active\n"
        "\n## State\nbranch: b\nissue-repo: R\nstatus: active\n"
    )
    q = read_queue(tmp_path)
    write_queue(tmp_path, q)
    q2 = read_queue(tmp_path)
    assert len(q2.items) == len(q.items)
    assert q2.state.branch == q.state.branch
    assert q2.active_item().ref == q.active_item().ref


# --- .plan migration ---

def test_migrate_plan_to_queue(tmp_path):
    (tmp_path / ".plan").write_text(
        "- [ ] R#1 — Task        ← active\n"
        "\n## State\n"
        "branch: issue-1-task\n"
        "state: active\n"
        "issue-repo: R\n"
        "covers: R#1\n"
    )
    q = read_queue(tmp_path)
    assert q is not None
    assert q.state.status == "active"
    assert q.state.branch == "issue-1-task"
    # Since Hortora/soredium#574 a read changes nothing: the older file is read in place.
    assert not (tmp_path / ".queue").exists()
    assert not (tmp_path / ".plan.bak").exists()
    assert (tmp_path / ".plan").exists()


def test_migrate_closing_state(tmp_path):
    (tmp_path / ".plan").write_text(
        "- [ ] R#1 — Task        ← active\n"
        "\n## State\n"
        "branch: b\n"
        "state: closing:promoted\n"
        "issue-repo: R\n"
    )
    q = read_queue(tmp_path)
    assert q.state.status == "active"


def test_plan_wins_when_both_exist(tmp_path):
    (tmp_path / ".plan").write_text(
        "- [ ] R#1 — Plan        ← active\n"
        "\n## State\nbranch: b\nissue-repo: R\nstatus: active\n"
    )
    (tmp_path / ".queue").write_text(
        "- [ ] R#2 — Queue        ← active\n"
        "\n## State\nbranch: b\nissue-repo: R\nstatus: active\n"
    )
    q = read_queue(tmp_path)
    assert q.active_item().ref == "R#1"


def test_preserves_deferred_section(tmp_path):
    (tmp_path / ".plan").write_text(
        "- [ ] R#1 — Task        ← active\n"
        "\n## State\nbranch: b\nissue-repo: R\nstatus: active\n"
        "\n## Deferred\n"
        "- Deferred item (M / Med)\n"
    )
    q = read_queue(tmp_path)
    assert len(q.deferred_lines) > 0
    write_queue(tmp_path, q)
    q2 = read_queue(tmp_path)
    assert len(q2.deferred_lines) == len(q.deferred_lines)


# --- covers parsing (migrated from plan_io) ---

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


# --- edge cases ---

def test_queue_with_nested_tasks(tmp_path):
    """Queue items may have indented sub-tasks (batch structure)."""
    (tmp_path / ".plan").write_text(
        "- [ ] R#1 — First        ← active\n"
        "  - [ ] Sub-task A\n"
        "  - [x] Sub-task B\n"
        "- [ ] R#2 — Second\n"
        "\n## State\nbranch: b\nissue-repo: R\nstatus: active\n"
    )
    q = read_queue(tmp_path)
    assert len(q.items) == 2
    assert q.items[0].ref == "R#1"


# --- validate_queue ---

def test_validate_queue_ok(tmp_path):
    (tmp_path / ".plan").write_text(
        "- [ ] R#1 — Task        ← active\n"
        "\n## State\nbranch: issue-1\nissue-repo: R\nstatus: active\n"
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
    """On main, branch mismatch is not flagged (queue may reference old branch)."""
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


def test_queue_with_covers_field(tmp_path):
    """covers: field in State section is preserved."""
    (tmp_path / ".plan").write_text(
        "- [ ] R#1 — Task        ← active\n"
        "\n## State\nbranch: b\nissue-repo: R\nstatus: active\n"
        "covers: R#1\n"
    )
    q = read_queue(tmp_path)
    assert q.state.covers == "R#1"
    write_queue(tmp_path, q)
    q2 = read_queue(tmp_path)
    assert q2.state.covers == "R#1"


PLAN_TEXT = ("- [ ] R#1 — Task        ← active\n- [x] R#0 — Earlier\n"
             "\n## State\nbranch: issue-1-task\nstate: active\nissue-repo: R\ncovers: R#1\n")


def _snapshot(directory: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(directory.iterdir()) if p.is_file()}


class TestReadingNeverWrites:
    """Hortora/soredium#574"""

    def test_reading_a_plan_file_leaves_the_directory_byte_identical(self, tmp_path):
        (tmp_path / ".plan").write_text(PLAN_TEXT)
        (tmp_path / "other.md").write_text("untouched")
        before = _snapshot(tmp_path)

        queue = read_queue(tmp_path)
        read_queue(tmp_path)

        assert _snapshot(tmp_path) == before
        assert [i.ref for i in queue.items] == ["R#1", "R#0"]
        assert queue.active_item().ref == "R#1" and queue.state.covers == "R#1"

    def test_reading_a_queue_fallback_leaves_it_alone_too(self, tmp_path):
        (tmp_path / ".queue").write_text(PLAN_TEXT.replace("state: active", "status: active"))
        before = _snapshot(tmp_path)
        read_queue(tmp_path)
        assert _snapshot(tmp_path) == before

    def test_the_plan_file_wins_when_both_exist(self, tmp_path):
        (tmp_path / ".plan").write_text(PLAN_TEXT)
        (tmp_path / ".queue").write_text("- [ ] R#9 — Newer        ← active\n\n## State\n"
                                         "branch: b\nissue-repo: R\nstatus: active\n")
        assert read_queue(tmp_path).active_item().ref == "R#1"

    def test_writing_converts_queue_and_keeps_old_file_aside(self, tmp_path, capsys):
        from project.queue_io import write_queue
        (tmp_path / ".queue").write_text(PLAN_TEXT.replace("state: active", "status: active"))
        queue = read_queue(tmp_path)

        write_queue(tmp_path, queue)

        assert (tmp_path / ".plan").exists()
        assert not (tmp_path / ".queue").exists()
        assert (tmp_path / ".queue.bak").read_text() == PLAN_TEXT.replace("state: active", "status: active")
        assert "MIGRATED_QUEUE=" in capsys.readouterr().err
        assert [i.ref for i in read_queue(tmp_path).items] == ["R#1", "R#0"]

    def test_ensure_queue_file_converts_once_and_says_so(self, tmp_path, capsys):
        from project.queue_io import ensure_queue_file
        (tmp_path / ".queue").write_text(PLAN_TEXT.replace("state: active", "status: active"))

        assert ensure_queue_file(tmp_path) is True
        assert "MIGRATED_QUEUE=" in capsys.readouterr().err
        assert (tmp_path / ".plan").exists() and (tmp_path / ".queue.bak").exists()
        assert ensure_queue_file(tmp_path) is False
        assert capsys.readouterr().err == ""

    def test_ensure_queue_file_with_nothing_to_convert(self, tmp_path):
        from project.queue_io import ensure_queue_file
        assert ensure_queue_file(tmp_path) is False
        assert list(tmp_path.iterdir()) == []


class TestQueueFileIsRetiredOnlyOnce:
    """When both .plan and .queue exist, writing keeps .queue alone."""

    def test_writing_when_both_exist_leaves_the_queue_file_alone(self, tmp_path, capsys):
        from project.queue_io import write_queue
        (tmp_path / ".queue").write_text("an older, tracked queue file\n")
        (tmp_path / ".plan").write_text(PLAN_TEXT.replace("state: active", "status: active"))
        queue = read_queue(tmp_path)

        write_queue(tmp_path, queue)
        write_queue(tmp_path, queue)

        assert (tmp_path / ".queue").read_text() == "an older, tracked queue file\n"
        assert not (tmp_path / ".queue.bak").exists()
        assert "MIGRATED_QUEUE" not in capsys.readouterr().err

    def test_a_tracked_queue_file_does_not_become_an_uncommitted_deletion(self, tmp_path):
        import subprocess
        from project.queue_io import write_queue
        def g(*a):
            return subprocess.run(["git", "-C", str(tmp_path), *a], capture_output=True, text=True)
        g("init", "-q", "-b", "main")
        (tmp_path / ".queue").write_text("tracked\n")
        (tmp_path / ".plan").write_text(PLAN_TEXT.replace("state: active", "status: active"))
        g("add", "-A")
        g("commit", "-q", "-m", "both files tracked")

        write_queue(tmp_path, read_queue(tmp_path))

        assert " D .queue" not in g("status", "--porcelain").stdout
        assert (tmp_path / ".queue").exists()

    def test_the_first_conversion_still_retires_queue(self, tmp_path):
        from project.queue_io import write_queue
        (tmp_path / ".queue").write_text(PLAN_TEXT.replace("state: active", "status: active"))
        write_queue(tmp_path, read_queue(tmp_path))
        assert not (tmp_path / ".queue").exists() and (tmp_path / ".queue.bak").exists()
