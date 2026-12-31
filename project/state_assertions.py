"""Pre-command state assertions: hard-stop on invariant violations (#717).

Replaces silent reconciliation. Each function detects one invariant
violation and returns None (holds) or a failure dict. The caller
(work.py) stops with ASSERTION_FAILED= and changes nothing.

Detection reuses reconcile.py — the detection logic is unchanged.
What changed: detected states stop the pipeline instead of being
silently fixed by the session that did not cause the problem.
"""
from __future__ import annotations

from typing import Optional

from plan_manager import PlanTree

from reconcile import (
    reconcile_stale_active,
    reconcile_paused_all_closed,
    reconcile_queue_mismatch,
    reconcile_active_not_checked_out,
)


def assert_active_item_not_stamped(queue: PlanTree, *, stamped: bool) -> Optional[dict]:
    """The active item's branch must not be stamped closed."""
    r = reconcile_stale_active(queue, stamped=stamped)
    if r is None:
        return None
    return {
        "assertion": "active_item_not_stamped",
        "detail": (f"{r['ref']} is active but its branch {r['branch']} is stamped "
                   f"closed — the session that stamped it should have marked it done"),
        "ref": r["ref"],
        "branch": r["branch"],
    }


def assert_paused_branches_not_all_closed(
        queue: PlanTree, paused_branches: list[str] | None) -> Optional[dict]:
    """Paused branches must not all belong to closed items."""
    r = reconcile_paused_all_closed(queue, paused_branches)
    if r is None:
        return None
    return {
        "assertion": "paused_branches_not_all_closed",
        "detail": (f"pause stack has {len(r['branches'])} branch(es) that all belong "
                   f"to closed items — the session that closed them should have "
                   f"cleared the stack"),
        "branches": r["branches"],
    }


def assert_queue_branch_matches_checkout(
        queue: PlanTree, *, branch: str, base_branch: str) -> Optional[dict]:
    """The queue's state.branch must match the checked-out branch."""
    r = reconcile_queue_mismatch(queue, branch=branch, base_branch=base_branch)
    if r is None:
        return None
    return {
        "assertion": "queue_branch_matches_checkout",
        "detail": (f"queue state.branch is {r['old_branch']} but checkout is on "
                   f"{r['new_branch']} (matches active item {r['ref']}) — "
                   f"a transition updated the checkout but not the queue"),
        "ref": r["ref"],
        "old_branch": r["old_branch"],
        "new_branch": r["new_branch"],
    }


def assert_active_branch_checked_out(
        queue: PlanTree, *, command: str, branch: str,
        base_branch: str) -> Optional[dict]:
    """When continuing, the active item's branch must be checked out."""
    r = reconcile_active_not_checked_out(
        queue, command=command, branch=branch, base_branch=base_branch)
    if r is None:
        return None
    return {
        "assertion": "active_branch_checked_out",
        "detail": (f"{r['ref']} is active on branch {r['target_branch']} but "
                   f"checkout is on {base_branch} — a session left the checkout "
                   f"on the base branch after finishing work"),
        "ref": r["ref"],
        "target_branch": r["target_branch"],
    }


def run_all(queue: PlanTree, *, command: str, branch: str,
            base_branch: str, stamped: bool,
            paused_branches: list[str] | None) -> list[dict]:
    """Run all assertions and return failures (empty = all passed)."""
    failures = []
    for check in (
        lambda: assert_active_item_not_stamped(queue, stamped=stamped),
        lambda: assert_paused_branches_not_all_closed(queue, paused_branches),
        lambda: assert_queue_branch_matches_checkout(
            queue, branch=branch, base_branch=base_branch),
        lambda: assert_active_branch_checked_out(
            queue, command=command, branch=branch, base_branch=base_branch),
    ):
        r = check()
        if r:
            failures.append(r)
    return failures
