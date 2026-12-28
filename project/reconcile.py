"""Reconciliation pass: mechanically fix known misalignments before routing.

Runs at the top of every `work continue`/`work start`, after alignment but
before routing. Each function detects one pattern and returns either None
(no action) or a dict describing what was reconciled.

Pure detection functions — the caller (work.py) executes the side effects
(queue writes, stack clears, branch checkouts). This module touches nothing.

See docs/audit/686-reconciliation-audit.md for the full inventory.
"""
from __future__ import annotations

import re
from typing import Optional

from plan_manager import PlanTree, flatten_leaves


def _branch_issue(branch: str) -> str:
    m = re.match(r"issue-(\d+)(?:-|$)", branch)
    return m.group(1) if m else ""


def _number(ref: str) -> str:
    return ref.rpartition("#")[2]


def reconcile_stale_active(queue: PlanTree, *, stamped: bool) -> Optional[dict]:
    """R1: active item whose branch is stamped closed — mark done and advance.

    Only one valid answer exists: the branch is closed, the item is active,
    mark it done. The routing currently surfaces this as a decision prompt
    that says exactly "mark it done and advance the queue".
    """
    if not stamped:
        return None
    leaves = flatten_leaves(queue)
    active = next((l for l in leaves if l.active), None)
    if active is None:
        return None
    state_branch = queue.state.get("branch", "")
    if not state_branch:
        return None
    return {
        "pattern": "stale_active_item",
        "ref": str(active.ref),
        "branch": state_branch,
    }


def reconcile_paused_all_closed(queue: PlanTree,
                                 paused_branches: list[str] | None) -> Optional[dict]:
    """R3: all paused branches belong to closed queue items — clear the stack.

    When every branch on the pause stack matches a completed item,
    clearing the stack is the only valid action.
    """
    if not paused_branches:
        return None
    leaves = flatten_leaves(queue)
    for pb in paused_branches:
        pnum = _branch_issue(pb)
        if not pnum:
            return None
        if not any(_number(str(i.ref)) == pnum for i in leaves if i.completed):
            return None
        if any(_number(str(i.ref)) == pnum for i in leaves if not i.completed):
            return None
    return {
        "pattern": "paused_items_all_closed",
        "branches": paused_branches,
    }


def reconcile_queue_mismatch(queue: PlanTree, *, branch: str,
                              base_branch: str) -> Optional[dict]:
    """R4: checkout matches the active item but state.branch is stale.

    The queue's state.branch field lags behind after a transition (e.g. the
    previous item's branch is recorded but the checkout moved on). When the
    current checkout matches the active item by number and the state.branch
    doesn't, update it.
    """
    if not branch or branch == base_branch:
        return None
    state_branch = queue.state.get("branch", "")
    if not state_branch or state_branch == branch:
        return None
    leaves = flatten_leaves(queue)
    active = next((l for l in leaves if l.active), None)
    if active is None:
        return None
    branch_num = _branch_issue(branch)
    if not branch_num or _number(str(active.ref)) != branch_num:
        return None
    return {
        "pattern": "queue_mismatch",
        "ref": str(active.ref),
        "old_branch": state_branch,
        "new_branch": branch,
    }


def reconcile_active_not_checked_out(queue: PlanTree, *, command: str,
                                      branch: str, base_branch: str) -> Optional[dict]:
    """R2: active item has a branch but checkout is on base — check it out.

    Only for `continue`: the user is saying "carry on" and there's exactly
    one branch to carry on with. For `start`/`next` the user is explicitly
    asking to move on, so the existing gate is correct.

    Only when on the base branch — being on a different feature branch is
    ambiguous and needs a decision.
    """
    if command != "continue":
        return None
    if not branch or branch != base_branch:
        return None
    state_branch = queue.state.get("branch", "")
    if not state_branch:
        return None
    leaves = flatten_leaves(queue)
    active = next((l for l in leaves if l.active), None)
    if active is None:
        return None
    return {
        "pattern": "active_branch_not_checked_out",
        "ref": str(active.ref),
        "target_branch": state_branch,
    }
