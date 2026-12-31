#!/usr/bin/env python3
"""project/reconcile.py: mechanically fix known misalignments before routing (#686)."""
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


class TestStaleActiveItem:
    """R1: active item whose branch is stamped closed — mark done and advance."""

    def test_stamped_active_item_is_reconciled(self):
        from reconcile import reconcile_stale_active
        q = queue(active(1), item(2), branch="issue-1-x")
        result = reconcile_stale_active(q, stamped=True)
        assert result is not None
        assert result["pattern"] == "stale_active_item"
        assert result["ref"] == "o/r#1"

    def test_unstamped_active_item_is_not_reconciled(self):
        from reconcile import reconcile_stale_active
        q = queue(active(1), item(2), branch="issue-1-x")
        result = reconcile_stale_active(q, stamped=False)
        assert result is None

    def test_no_active_item_is_not_reconciled(self):
        from reconcile import reconcile_stale_active
        q = queue(item(1), item(2), branch="issue-1-x")
        result = reconcile_stale_active(q, stamped=False)
        assert result is None


class TestPausedItemsAllClosed:
    """R3: all paused branches belong to closed queue items — clear the stack."""

    def test_all_paused_closed_is_reconciled(self):
        from reconcile import reconcile_paused_all_closed
        q = queue(closed(1), closed(2), item(3))
        paused = ["issue-1-x", "issue-2-y"]
        result = reconcile_paused_all_closed(q, paused)
        assert result is not None
        assert result["pattern"] == "paused_items_all_closed"

    def test_some_paused_open_is_not_reconciled(self):
        from reconcile import reconcile_paused_all_closed
        q = queue(closed(1), item(2), item(3))
        paused = ["issue-1-x", "issue-2-y"]
        result = reconcile_paused_all_closed(q, paused)
        assert result is None

    def test_no_paused_is_not_reconciled(self):
        from reconcile import reconcile_paused_all_closed
        q = queue(closed(1), item(2))
        result = reconcile_paused_all_closed(q, [])
        assert result is None

    def test_none_paused_is_not_reconciled(self):
        from reconcile import reconcile_paused_all_closed
        q = queue(closed(1), item(2))
        result = reconcile_paused_all_closed(q, None)
        assert result is None

    def test_cross_repo_number_collision_is_not_reconciled(self):
        """#687: o/a#1 completed + o/b#1 open — issue-1-x is ambiguous."""
        from reconcile import reconcile_paused_all_closed
        closed_a = QueueItem(ref=IssueRef("o/a", 1), title="a1", completed=True)
        open_b = QueueItem(ref=IssueRef("o/b", 1), title="b1")
        q = queue(closed_a, open_b)
        result = reconcile_paused_all_closed(q, ["issue-1-x"])
        assert result is None

    def test_cross_repo_no_collision_is_reconciled(self):
        """#687: o/a#1 completed + o/b#2 open — no number collision, safe."""
        from reconcile import reconcile_paused_all_closed
        closed_a = QueueItem(ref=IssueRef("o/a", 1), title="a1", completed=True)
        open_b = QueueItem(ref=IssueRef("o/b", 2), title="b2")
        q = queue(closed_a, open_b)
        result = reconcile_paused_all_closed(q, ["issue-1-x"])
        assert result is not None
        assert result["pattern"] == "paused_items_all_closed"


class TestQueueMismatch:
    """R4: checkout matches active item but state.branch is stale — update it."""

    def test_stale_state_branch_is_reconciled(self):
        from reconcile import reconcile_queue_mismatch
        q = queue(active(2), item(3), branch="issue-1-old")
        result = reconcile_queue_mismatch(q, branch="issue-2-x", base_branch="main")
        assert result is not None
        assert result["pattern"] == "queue_mismatch"
        assert result["old_branch"] == "issue-1-old"
        assert result["new_branch"] == "issue-2-x"

    def test_matching_state_branch_is_not_reconciled(self):
        from reconcile import reconcile_queue_mismatch
        q = queue(active(2), item(3), branch="issue-2-x")
        result = reconcile_queue_mismatch(q, branch="issue-2-x", base_branch="main")
        assert result is None

    def test_no_active_item_is_not_reconciled(self):
        from reconcile import reconcile_queue_mismatch
        q = queue(item(2), item(3), branch="issue-1-old")
        result = reconcile_queue_mismatch(q, branch="issue-2-x", base_branch="main")
        assert result is None

    def test_on_base_branch_is_not_reconciled(self):
        from reconcile import reconcile_queue_mismatch
        q = queue(active(2), item(3), branch="issue-1-old")
        result = reconcile_queue_mismatch(q, branch="main", base_branch="main")
        assert result is None

    def test_no_state_branch_is_not_reconciled(self):
        from reconcile import reconcile_queue_mismatch
        q = queue(active(2), item(3))
        result = reconcile_queue_mismatch(q, branch="issue-2-x", base_branch="main")
        assert result is None

    def test_branch_number_must_match_active_item(self):
        from reconcile import reconcile_queue_mismatch
        q = queue(active(2), item(3), branch="issue-1-old")
        result = reconcile_queue_mismatch(q, branch="issue-99-unrelated", base_branch="main")
        assert result is None


class TestActiveBranchNotCheckedOut:
    """R2: active item has branch, checkout is on base — check it out (continue only)."""

    def test_continue_on_base_with_active_branch_is_reconciled(self):
        from reconcile import reconcile_active_not_checked_out
        q = queue(active(2), item(3), branch="issue-2-x")
        result = reconcile_active_not_checked_out(
            q, command="continue", branch="main", base_branch="main")
        assert result is not None
        assert result["pattern"] == "active_branch_not_checked_out"
        assert result["target_branch"] == "issue-2-x"

    def test_start_is_not_reconciled(self):
        from reconcile import reconcile_active_not_checked_out
        q = queue(active(2), item(3), branch="issue-2-x")
        result = reconcile_active_not_checked_out(
            q, command="start", branch="main", base_branch="main")
        assert result is None

    def test_already_on_active_branch_is_not_reconciled(self):
        from reconcile import reconcile_active_not_checked_out
        q = queue(active(2), item(3), branch="issue-2-x")
        result = reconcile_active_not_checked_out(
            q, command="continue", branch="issue-2-x", base_branch="main")
        assert result is None

    def test_no_state_branch_is_not_reconciled(self):
        from reconcile import reconcile_active_not_checked_out
        q = queue(active(2), item(3))
        result = reconcile_active_not_checked_out(
            q, command="continue", branch="main", base_branch="main")
        assert result is None

    def test_on_different_feature_branch_is_not_reconciled(self):
        """On a different feature branch — ambiguous, not mechanical."""
        from reconcile import reconcile_active_not_checked_out
        q = queue(active(2), item(3), branch="issue-2-x")
        result = reconcile_active_not_checked_out(
            q, command="continue", branch="issue-99-other", base_branch="main")
        assert result is None


class TestApplyStateAssertions:
    """Integration: apply_state_assertions replaces apply_reconciliation (#717).

    Previously these conditions were silently fixed. Now they hard-stop.
    """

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
        with patch("queue_io.read_queue", return_value=None):
            with patch("work._queue_dir", return_value=Path("/tmp")):
                args = {"command": "continue", "workspace": "/tmp/fake"}
                result_args, lines, stop = apply_state_assertions(args)
                assert lines == []
                assert not stop

    def test_clean_state_does_not_stop(self):
        """Clean state passes all assertions — no stop."""
        from work import apply_state_assertions
        q = queue(active(1), item(2), branch="issue-1-x")
        with patch("queue_io.read_queue", return_value=q):
            with patch("work._queue_dir", return_value=Path("/tmp")):
                with patch("work._is_active_branch_stamped", return_value=False):
                    with patch("work._read_paused_branches", return_value=None):
                        args = {"command": "continue", "workspace": "/tmp/fake",
                                "branch": "issue-1-x", "base_branch": "main",
                                "on_main": "no"}
                        _, lines, stop = apply_state_assertions(args)
                        assert not stop
                        assert lines == []

    def test_r1_stale_active_stops_instead_of_fixing(self):
        """Was: silently marks done. Now: hard stop."""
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
            assert stop, "must stop — not silently fix"
            assert any("ASSERTION_FAILED=active_item_not_stamped" in l for l in lines)
            assert any("ACTION=error" in l for l in lines)

    def test_r3_paused_all_closed_stops_instead_of_clearing(self, tmp_path):
        """Was: silently clears stack. Now: hard stop, stack untouched."""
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
                    "on_main": "yes", "stack_depth": "2"}
            _, lines, stop = apply_state_assertions(args)
            assert stop, "must stop — not silently fix"
            assert any("ASSERTION_FAILED=paused_branches_not_all_closed" in l for l in lines)
            assert stack_file.exists(), "stack file must NOT be deleted"

    def test_r4_queue_mismatch_stops_instead_of_updating(self):
        """Was: silently updates state.branch. Now: hard stop."""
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
            assert stop, "must stop — not silently fix"
            assert any("ASSERTION_FAILED=queue_branch_matches_checkout" in l for l in lines)
