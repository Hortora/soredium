"""#657: _mark_done_on_branch must work when the checkout is on the base branch."""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
for _d in ("project", "work-slot", "work-end"):
    sys.path.insert(0, str(ROOT / _d))

from queue_io import Queue, QueueItem, read_queue  # noqa: E402
from queue_test_helpers import write_queue  # noqa: E402
import plan_manager  # noqa: E402


@dataclass
class FakeCtx:
    workspace: Path = Path(".")
    project: Path = Path(".")
    branch: str = ""
    base_branch: str = "main"
    on_main: bool = True
    plan_path: Path | None = None


class TestMarkDoneOnBaseBranch:

    def _write_plan(self, ws: Path, branch: str = "feature-branch",
                    state_branch: str = "feature-branch") -> Path:
        write_queue(ws, Queue(
            items=[QueueItem(ref="test/repo#1", title="First", completed=False, active=True)],
            state={"branch": state_branch, "issue-repo": "test/repo", "status": "active",
                   "covers": "test/repo#1"},
        ))
        plan = ws / ".plan"
        assert plan.exists()
        return plan

    def test_on_feature_branch_returns_command(self, tmp_path):
        """When checked out on a feature branch, mark-done works as before."""
        from work import _mark_done_on_branch
        ws = tmp_path / "ws"
        ws.mkdir()
        plan = self._write_plan(ws)
        ctx = FakeCtx(workspace=ws, branch="feature-branch",
                      base_branch="main", on_main=False, plan_path=plan)
        result = _mark_done_on_branch(ctx)
        assert result is not None
        assert "mark-done" in " ".join(result)

    def test_on_main_with_state_branch_uses_state_branch(self, tmp_path):
        """When checked out on main but .plan state names a feature branch,
        mark-done should use the state branch."""
        from work import _mark_done_on_branch
        ws = tmp_path / "ws"
        ws.mkdir()
        plan = self._write_plan(ws, state_branch="issue-42-fix")
        ctx = FakeCtx(workspace=ws, branch="main",
                      base_branch="main", on_main=True, plan_path=plan)
        result = _mark_done_on_branch(ctx)
        assert result is not None
        assert "mark-done" in " ".join(result)
        assert "branch=issue-42-fix" in " ".join(result)

    def test_on_main_with_no_state_branch_uses_on_main_flag(self, tmp_path):
        """When on main with no state branch (work done directly on main),
        mark-done should use the on-main flag to mark completed directly."""
        from work import _mark_done_on_branch
        ws = tmp_path / "ws"
        ws.mkdir()
        plan = self._write_plan(ws, state_branch="")
        ctx = FakeCtx(workspace=ws, branch="main",
                      base_branch="main", on_main=True, plan_path=plan)
        result = _mark_done_on_branch(ctx)
        assert result is not None
        assert "mark-done" in " ".join(result)
        assert "on-main" in " ".join(result)

    def test_no_plan_path_still_skips(self, tmp_path):
        """When there's no plan file, mark-done should skip."""
        from work import _mark_done_on_branch
        ctx = FakeCtx(workspace=tmp_path, branch="main",
                      base_branch="main", plan_path=None)
        result = _mark_done_on_branch(ctx)
        assert result is None


class TestMarkDoneOnMain:
    """plan_manager.mark_done with on_main=True checks the item [x] and
    activates the next without recording a done_branch."""

    def test_on_main_checks_item_and_activates_next(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text("""\
# Work Plan — test

## State
branch:
status: active
issue-repo: test/repo
covers: test/repo#1

## Queue
- [ ] test/repo#1 — First ← active
- [ ] test/repo#2 — Second
""")
        result = plan_manager.mark_done(plan, on_main=True)
        assert str(result["done"]) == "test/repo#1"
        assert result["branch"] == ""
        assert str(result["next"]) == "test/repo#2"

        tree = plan_manager.parse_plan(plan)
        leaves = plan_manager.flatten_leaves(tree)
        assert leaves[0].completed is True
        assert leaves[0].done_branch == ""
        assert leaves[1].active is True

    def test_on_main_last_item_drains(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text("""\
# Work Plan — test

## State
branch:
status: active
issue-repo: test/repo

## Queue
- [ ] test/repo#1 — Only ← active
""")
        result = plan_manager.mark_done(plan, on_main=True)
        assert str(result["done"]) == "test/repo#1"
        assert result["next"] is None

        tree = plan_manager.parse_plan(plan)
        leaves = plan_manager.flatten_leaves(tree)
        assert leaves[0].completed is True
