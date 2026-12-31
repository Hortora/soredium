#!/usr/bin/env python3
"""project/state_assertions.py: hard-stop on state inconsistency (#717).

Tests follow a-test-must-fail-with-the-rule-removed: each assertion
test verifies the failure is returned when the invariant is violated,
AND that removing the assertion (returning None) would cause the test
to fail.
"""
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "project"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "work-slot"))

from plan_manager import PlanTree, QueueItem, IssueRef


def item(n, **kw):
    return QueueItem(ref=IssueRef("o/r", n), title=f"title {n}", **kw)


def active(n, **kw):
    return QueueItem(ref=IssueRef("o/r", n), title=f"title {n}", active=True, **kw)


def closed(n):
    return QueueItem(ref=IssueRef("o/r", n), title=f"title {n}", completed=True)


def queue(*items, **state):
    return PlanTree(heading="", queue=list(items), current_issue=None,
                    started="", state=state)


# ---------------------------------------------------------------------------
# Individual assertion tests
# ---------------------------------------------------------------------------

class TestActiveItemNotStamped:
    """Active item whose branch is stamped → assertion failure."""

    def test_stamped_active_fails_assertion(self):
        from state_assertions import assert_active_item_not_stamped
        q = queue(active(1), item(2), branch="issue-1-x")
        result = assert_active_item_not_stamped(q, stamped=True)
        assert result is not None
        assert result["assertion"] == "active_item_not_stamped"
        assert "o/r#1" in result["detail"]
        assert "issue-1-x" in result["detail"]

    def test_unstamped_active_passes(self):
        from state_assertions import assert_active_item_not_stamped
        q = queue(active(1), item(2), branch="issue-1-x")
        result = assert_active_item_not_stamped(q, stamped=False)
        assert result is None

    def test_no_active_item_passes(self):
        from state_assertions import assert_active_item_not_stamped
        q = queue(item(1), item(2), branch="issue-1-x")
        result = assert_active_item_not_stamped(q, stamped=True)
        assert result is None


class TestPausedBranchesNotAllClosed:
    """All paused branches belong to closed items → assertion failure."""

    def test_all_paused_closed_fails_assertion(self):
        from state_assertions import assert_paused_branches_not_all_closed
        q = queue(closed(1), closed(2), item(3))
        paused = ["issue-1-x", "issue-2-y"]
        result = assert_paused_branches_not_all_closed(q, paused)
        assert result is not None
        assert result["assertion"] == "paused_branches_not_all_closed"

    def test_some_paused_open_passes(self):
        from state_assertions import assert_paused_branches_not_all_closed
        q = queue(closed(1), item(2), item(3))
        paused = ["issue-1-x", "issue-2-y"]
        result = assert_paused_branches_not_all_closed(q, paused)
        assert result is None

    def test_no_paused_passes(self):
        from state_assertions import assert_paused_branches_not_all_closed
        q = queue(closed(1), item(2))
        result = assert_paused_branches_not_all_closed(q, None)
        assert result is None


class TestQueueBranchMatchesCheckout:
    """Queue state.branch stale vs checkout → assertion failure."""

    def test_stale_state_branch_fails_assertion(self):
        from state_assertions import assert_queue_branch_matches_checkout
        q = queue(active(2), item(3), branch="issue-1-old")
        result = assert_queue_branch_matches_checkout(
            q, branch="issue-2-x", base_branch="main")
        assert result is not None
        assert result["assertion"] == "queue_branch_matches_checkout"
        assert "issue-1-old" in result["detail"]
        assert "issue-2-x" in result["detail"]

    def test_matching_state_branch_passes(self):
        from state_assertions import assert_queue_branch_matches_checkout
        q = queue(active(2), item(3), branch="issue-2-x")
        result = assert_queue_branch_matches_checkout(
            q, branch="issue-2-x", base_branch="main")
        assert result is None

    def test_on_base_passes(self):
        from state_assertions import assert_queue_branch_matches_checkout
        q = queue(active(2), item(3), branch="issue-1-old")
        result = assert_queue_branch_matches_checkout(
            q, branch="main", base_branch="main")
        assert result is None


class TestActiveBranchCheckedOut:
    """Continue on base with active branch → assertion failure."""

    def test_continue_on_base_with_active_branch_fails(self):
        from state_assertions import assert_active_branch_checked_out
        q = queue(active(2), item(3), branch="issue-2-x")
        result = assert_active_branch_checked_out(
            q, command="continue", branch="main", base_branch="main")
        assert result is not None
        assert result["assertion"] == "active_branch_checked_out"
        assert "issue-2-x" in result["detail"]

    def test_start_passes(self):
        from state_assertions import assert_active_branch_checked_out
        q = queue(active(2), item(3), branch="issue-2-x")
        result = assert_active_branch_checked_out(
            q, command="start", branch="main", base_branch="main")
        assert result is None

    def test_already_on_active_branch_passes(self):
        from state_assertions import assert_active_branch_checked_out
        q = queue(active(2), item(3), branch="issue-2-x")
        result = assert_active_branch_checked_out(
            q, command="continue", branch="issue-2-x", base_branch="main")
        assert result is None


class TestRunAll:
    """run_all aggregates failures."""

    def test_clean_state_returns_empty(self):
        from state_assertions import run_all
        q = queue(active(1), item(2), branch="issue-1-x")
        failures = run_all(
            q, command="continue", branch="issue-1-x",
            base_branch="main", stamped=False, paused_branches=None)
        assert failures == []

    def test_multiple_failures_returned(self):
        from state_assertions import run_all
        q = queue(active(1), item(2), branch="issue-1-x")
        failures = run_all(
            q, command="continue", branch="main",
            base_branch="main", stamped=True,
            paused_branches=None)
        assertions = {f["assertion"] for f in failures}
        assert "active_item_not_stamped" in assertions
        assert "active_branch_checked_out" in assertions


# ---------------------------------------------------------------------------
# Integration: apply_state_assertions in work.py hard-stops
# ---------------------------------------------------------------------------

class TestApplyStateAssertions:
    """apply_state_assertions replaces apply_reconciliation — stops on failure."""

    def test_skips_non_routed_commands(self):
        from work import apply_state_assertions
        args = {"command": "pause", "workspace": "/tmp/fake"}
        result_args, lines, stop = apply_state_assertions(args)
        assert result_args == args
        assert lines == []
        assert not stop

    def test_skips_mid_pipeline_calls(self):
        from work import apply_state_assertions
        args = {"command": "continue", "step_done": "load_context",
                "workspace": "/tmp/fake"}
        result_args, lines, stop = apply_state_assertions(args)
        assert result_args == args
        assert lines == []
        assert not stop

    def test_skips_when_no_queue(self):
        from work import apply_state_assertions
        with patch("queue_io.read_queue", return_value=None), \
             patch("work._queue_dir", return_value=Path("/tmp")):
            args = {"command": "continue", "workspace": "/tmp/fake"}
            result_args, lines, stop = apply_state_assertions(args)
            assert lines == []
            assert not stop

    def test_clean_state_does_not_stop(self):
        from work import apply_state_assertions
        q = queue(active(1), item(2), branch="issue-1-x")
        with patch("queue_io.read_queue", return_value=q), \
             patch("work._queue_dir", return_value=Path("/tmp")), \
             patch("work._is_active_branch_stamped", return_value=False), \
             patch("work._read_paused_branches", return_value=None):
            args = {"command": "continue", "workspace": "/tmp/fake",
                    "branch": "issue-1-x", "base_branch": "main",
                    "on_main": "no"}
            _, lines, stop = apply_state_assertions(args)
            assert not stop
            assert lines == []

    def test_stale_active_stops_pipeline(self):
        """R1: stamped branch with active item → hard stop, not silent fix."""
        from work import apply_state_assertions
        q = queue(active(1), item(2), branch="issue-1-x")
        with patch("queue_io.read_queue", return_value=q), \
             patch("work._queue_dir", return_value=Path("/tmp")), \
             patch("work._is_active_branch_stamped", return_value=True), \
             patch("work._read_paused_branches", return_value=None):
            args = {"command": "continue", "workspace": "/tmp/fake",
                    "branch": "issue-1-x", "base_branch": "main",
                    "on_main": "no"}
            _, lines, stop = apply_state_assertions(args)
            assert stop, "assertion failure must stop the pipeline"
            assert any("ASSERTION_FAILED=active_item_not_stamped" in l for l in lines)
            assert any("ACTION=error" in l for l in lines)

    def test_queue_mismatch_stops_pipeline(self):
        """R4: stale state.branch → hard stop, not silent fix."""
        from work import apply_state_assertions
        q = queue(active(2), item(3), branch="issue-1-old")
        with patch("queue_io.read_queue", return_value=q), \
             patch("work._queue_dir", return_value=Path("/tmp")), \
             patch("work._is_active_branch_stamped", return_value=False), \
             patch("work._read_paused_branches", return_value=None):
            args = {"command": "continue", "workspace": "/tmp/fake",
                    "branch": "issue-2-x", "base_branch": "main",
                    "on_main": "no"}
            _, lines, stop = apply_state_assertions(args)
            assert stop, "assertion failure must stop the pipeline"
            assert any("ASSERTION_FAILED=queue_branch_matches_checkout" in l for l in lines)

    def test_active_not_checked_out_stops_pipeline(self):
        """R2: on base with active branch → hard stop, not silent checkout."""
        from work import apply_state_assertions
        q = queue(active(2), item(3), branch="issue-2-x")
        with patch("queue_io.read_queue", return_value=q), \
             patch("work._queue_dir", return_value=Path("/tmp")), \
             patch("work._is_active_branch_stamped", return_value=False), \
             patch("work._read_paused_branches", return_value=None):
            args = {"command": "continue", "workspace": "/tmp/fake",
                    "branch": "main", "base_branch": "main",
                    "on_main": "yes"}
            _, lines, stop = apply_state_assertions(args)
            assert stop, "assertion failure must stop the pipeline"
            assert any("ASSERTION_FAILED=active_branch_checked_out" in l for l in lines)

    def test_paused_all_closed_stops_pipeline(self, tmp_path):
        """R3: all paused branches closed → hard stop, not silent stack clear."""
        from work import apply_state_assertions
        q = queue(closed(1), closed(2), item(3))
        stack_file = tmp_path / ".pause-stack"
        stack_file.write_text("issue-1-x|o/r#1\nissue-2-y|o/r#2\n")
        with patch("queue_io.read_queue", return_value=q), \
             patch("work._queue_dir", return_value=tmp_path), \
             patch("work._is_active_branch_stamped", return_value=False), \
             patch("work._read_paused_branches", return_value=["issue-1-x", "issue-2-y"]):
            args = {"command": "continue", "workspace": str(tmp_path),
                    "branch": "main", "base_branch": "main",
                    "on_main": "yes"}
            _, lines, stop = apply_state_assertions(args)
            assert stop, "assertion failure must stop the pipeline"
            assert any("ASSERTION_FAILED=paused_branches_not_all_closed" in l for l in lines)
            assert stack_file.exists(), "stack file must NOT be deleted — assertions change nothing"


# ---------------------------------------------------------------------------
# Audit command
# ---------------------------------------------------------------------------

class TestRunAudit:
    """work audit: check and report without stopping."""

    def test_audit_no_queue(self):
        from work import run_audit
        with patch("queue_io.read_queue", return_value=None), \
             patch("work._queue_dir", return_value=Path("/tmp")), \
             capsys_patch() as capsys:
            args = {"command": "audit", "workspace": "/tmp/fake",
                    "branch": "main", "base_branch": "main",
                    "on_main": "yes"}
            rc = run_audit(args)
            assert rc == 0
            out = capsys.getvalue()
            assert "AUDIT=no_queue" in out

    def test_audit_clean_state(self):
        from work import run_audit
        q = queue(active(1), item(2), branch="issue-1-x")
        with patch("queue_io.read_queue", return_value=q), \
             patch("work._queue_dir", return_value=Path("/tmp")), \
             patch("work._is_active_branch_stamped", return_value=False), \
             patch("work._read_paused_branches", return_value=None), \
             capsys_patch() as capsys:
            args = {"command": "audit", "workspace": "/tmp/fake",
                    "branch": "issue-1-x", "base_branch": "main",
                    "on_main": "no"}
            rc = run_audit(args)
            assert rc == 0
            out = capsys.getvalue()
            assert "AUDIT=passed" in out

    def test_audit_reports_failures_without_stopping(self):
        from work import run_audit
        q = queue(active(1), item(2), branch="issue-1-x")
        with patch("queue_io.read_queue", return_value=q), \
             patch("work._queue_dir", return_value=Path("/tmp")), \
             patch("work._is_active_branch_stamped", return_value=True), \
             patch("work._read_paused_branches", return_value=None), \
             capsys_patch() as capsys:
            args = {"command": "audit", "workspace": "/tmp/fake",
                    "branch": "issue-1-x", "base_branch": "main",
                    "on_main": "no"}
            rc = run_audit(args)
            assert rc == 0, "audit always returns 0 — it reports, not stops"
            out = capsys.getvalue()
            assert "AUDIT=failed" in out
            assert "ASSERTION_FAILED=active_item_not_stamped" in out


import contextlib
import io


@contextlib.contextmanager
def capsys_patch():
    """Capture stdout for run_audit which prints directly."""
    buf = io.StringIO()
    with patch("sys.stdout", buf):
        yield buf
