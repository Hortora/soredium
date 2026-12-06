"""Tests for stale active item detection (#667)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "project"))
sys.path.insert(0, str(Path(__file__).parent.parent / "work-slot"))

from plan_manager import PlanTree, LeafItem, IssueRef, QueueItem, flatten_leaves
from work_route import route, Route


class TestStaleActiveDetection:
    """When an active item's branch is stamped closed, route should detect it."""

    def test_stamped_active_item_is_detected(self):
        tree = PlanTree(
            heading="Work Plan",
            queue=[
                QueueItem(ref=IssueRef(repo="o/r", number=1), title="Done item",
                          completed=False, active=True),
                QueueItem(ref=IssueRef(repo="o/r", number=2), title="Next",
                          completed=False, active=False),
            ],
            current_issue=IssueRef(repo="o/r", number=1),
            started="2026-12-06",
            state={"branch": "issue-1-done", "issue-repo": "o/r", "status": "active"},
        )
        r = route("continue", tree, "issue-1-done", "main",
                  active_branch_stamped=True)
        assert r.reason == "stale_active_item"
        assert r.stop == "decision"

    def test_unstamped_active_item_routes_normally(self):
        tree = PlanTree(
            heading="Work Plan",
            queue=[
                QueueItem(ref=IssueRef(repo="o/r", number=1), title="Active",
                          completed=False, active=True),
            ],
            current_issue=IssueRef(repo="o/r", number=1),
            started="2026-12-06",
            state={"branch": "issue-1-feat", "issue-repo": "o/r", "status": "active"},
        )
        r = route("continue", tree, "issue-1-feat", "main",
                  active_branch_stamped=False)
        assert r.reason == "active_work"
        assert r.run == "continue"
