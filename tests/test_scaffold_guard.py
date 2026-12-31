"""Tests for scaffold skip guard and work start queue behavior (#666, #599)."""
from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "project"))
sys.path.insert(0, str(Path(__file__).parent.parent / "work-slot"))

from queue_io import Queue, QueueItem, QueueState
from queue_test_helpers import write_queue


def _git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args],
                       capture_output=True, text=True, check=True)
    return r.stdout.strip()


def _init_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-b", "main", "--template=")
    _git(path, "config", "user.email", "test@test.com")
    _git(path, "config", "user.name", "Test")
    _git(path, "commit", "--allow-empty", "-m", "init")
    return path


@dataclass
class FakeCtx:
    workspace: Path
    project: Path = Path(".")
    branch: str = "feat"
    base_branch: str = "main"


class TestSkipScaffoldQueueExists:

    def test_skips_when_queue_has_items(self, tmp_path):
        from work import _skip_scaffold_queue_exists
        ws = _init_repo(tmp_path / "workspace")
        write_queue(ws, Queue(
            items=[
                QueueItem(ref="o/r#1", title="First", completed=False, active=True),
                QueueItem(ref="o/r#2", title="Second", completed=False, active=False),
            ],
            state=QueueState(branch="issue-1-feat", issue_repo="o/r", status="active"),
        ))
        _git(ws, "add", ".plan")
        _git(ws, "commit", "-m", "add queue")

        ctx = FakeCtx(workspace=ws)
        assert _skip_scaffold_queue_exists(ctx) is True

    def test_does_not_skip_when_no_queue(self, tmp_path):
        from work import _skip_scaffold_queue_exists
        ws = _init_repo(tmp_path / "workspace")

        ctx = FakeCtx(workspace=ws)
        assert _skip_scaffold_queue_exists(ctx) is False

    def test_skips_when_queue_has_done_items(self, tmp_path):
        from work import _skip_scaffold_queue_exists
        ws = _init_repo(tmp_path / "workspace")
        write_queue(ws, Queue(
            items=[
                QueueItem(ref="o/r#1", title="First", completed=False, active=False,
                          done_branch="issue-1-feat"),
                QueueItem(ref="o/r#2", title="Second", completed=False, active=True),
            ],
            state=QueueState(branch="issue-2-feat", issue_repo="o/r", status="active"),
        ))
        _git(ws, "add", ".plan")
        _git(ws, "commit", "-m", "queue with done items")

        ctx = FakeCtx(workspace=ws)
        assert _skip_scaffold_queue_exists(ctx) is True


class TestMoveToTop:
    """work start #N moves an existing queue item to the front of open items."""

    def test_moves_item_ahead_of_other_open_items(self, tmp_path):
        from work import _move_to_top, _plan_manager
        pm = _plan_manager()
        ws = tmp_path / "workspace"
        ws.mkdir()
        write_queue(ws, Queue(
            items=[
                QueueItem(ref="o/r#1", title="First", completed=False, active=False),
                QueueItem(ref="o/r#2", title="Second", completed=False, active=False),
                QueueItem(ref="o/r#3", title="Third", completed=False, active=False),
            ],
            state=QueueState(branch="", issue_repo="o/r", status="idle"),
        ))
        plan_path = ws / ".plan"
        wanted = pm.IssueRef.parse("o/r#3")
        leaves = pm.flatten_leaves(pm.parse_plan(plan_path))

        _move_to_top(pm, plan_path, wanted, leaves)

        tree = pm.parse_plan(plan_path)
        refs = [str(item.ref) for item in tree.queue]
        assert refs[0] == "o/r#3", f"expected #3 at top, got {refs}"

    def test_preserves_done_items_before_open(self, tmp_path):
        from work import _move_to_top, _plan_manager
        pm = _plan_manager()
        ws = tmp_path / "workspace"
        ws.mkdir()
        write_queue(ws, Queue(
            items=[
                QueueItem(ref="o/r#1", title="First", completed=False, active=False,
                          done_branch="issue-1-feat"),
                QueueItem(ref="o/r#2", title="Second", completed=False, active=False),
                QueueItem(ref="o/r#3", title="Third", completed=False, active=False),
            ],
            state=QueueState(branch="", issue_repo="o/r", status="idle"),
        ))
        plan_path = ws / ".plan"
        wanted = pm.IssueRef.parse("o/r#3")
        leaves = pm.flatten_leaves(pm.parse_plan(plan_path))

        _move_to_top(pm, plan_path, wanted, leaves)

        tree = pm.parse_plan(plan_path)
        refs = [str(item.ref) for item in tree.queue]
        assert refs[0] == "o/r#1", "done item should stay first"
        assert refs[1] == "o/r#3", "wanted item should be first open item"

    def test_in_queue_not_first_no_active_moves_and_activates(self, tmp_path):
        """work start #3 when #3 is in the queue at position 3,
        nothing is active: should move #3 to top and activate it."""
        from work import _named_start
        ws = tmp_path / "workspace"
        ws.mkdir()
        write_queue(ws, Queue(
            items=[
                QueueItem(ref="o/r#1", title="First", completed=False, active=False),
                QueueItem(ref="o/r#2", title="Second", completed=False, active=False),
                QueueItem(ref="o/r#3", title="Third", completed=False, active=False),
            ],
            state=QueueState(branch="", issue_repo="o/r", status="idle"),
        ))
        args = {
            "issue_n": "3",
            "issue_repo": "o/r",
            "workspace": str(ws),
            "plan_path": str(ws / ".plan"),
        }
        routed, lines, stop = _named_start(args)
        assert not stop, f"should not stop: {lines}"
        joined = "\n".join(lines)
        assert "MOVED_TO_TOP=o/r#3" in joined
        assert "COMMAND=start" in joined

        from work import _plan_manager
        pm = _plan_manager()
        tree = pm.parse_plan(ws / ".plan")
        refs = [str(item.ref) for item in tree.queue]
        assert refs[0] == "o/r#3", f"expected #3 at top, got {refs}"
        active = next((i for i in tree.queue if i.active), None)
        assert active is not None and str(active.ref) == "o/r#3"


class TestNamedStartGate:
    """work start #N when another item is active presents choices."""

    def _make_queue_with_active(self, ws, active_ref="o/r#1", items=None):
        if items is None:
            items = [
                QueueItem(ref=active_ref, title="Active", completed=False, active=True),
                QueueItem(ref="o/r#2", title="Second", completed=False, active=False),
            ]
        write_queue(ws, Queue(
            items=items,
            state=QueueState(branch="issue-1-feat", issue_repo="o/r", status="active"),
        ))

    def test_start_now_moves_to_top_and_activates(self, tmp_path):
        from work import apply_named_start_gate, _plan_manager
        pm = _plan_manager()
        ws = tmp_path / "workspace"
        ws.mkdir()
        self._make_queue_with_active(ws, items=[
            QueueItem(ref="o/r#1", title="Active", completed=False, active=True),
            QueueItem(ref="o/r#2", title="Second", completed=False, active=False),
            QueueItem(ref="o/r#3", title="Target", completed=False, active=False),
        ])
        args = {
            "step_done": "named_start_gate",
            "choice": "start_now_push_active_down",
            "issue_n": "3",
            "issue_repo": "o/r",
            "workspace": str(ws),
            "plan_path": str(ws / ".plan"),
        }
        result, lines, stop = apply_named_start_gate(args)
        assert not stop
        assert result["command"] == "start"
        joined = "\n".join(lines)
        assert "MOVED_TO_TOP=o/r#3" in joined

        tree = pm.parse_plan(ws / ".plan")
        refs = [str(item.ref) for item in tree.queue]
        assert refs[0] == "o/r#3"
        active = next((i for i in tree.queue if i.active), None)
        assert active is not None and str(active.ref) == "o/r#3"
        old_active = next((i for i in tree.queue if str(i.ref) == "o/r#1"), None)
        assert old_active is not None and not old_active.active, \
            "old active item should be deactivated"

    def test_queue_after_active_adds_after_current(self, tmp_path):
        from work import apply_named_start_gate, _plan_manager
        pm = _plan_manager()
        ws = tmp_path / "workspace"
        ws.mkdir()
        self._make_queue_with_active(ws)
        args = {
            "step_done": "named_start_gate",
            "choice": "queue_after_active",
            "issue_n": "5",
            "issue_repo": "o/r",
            "issue_title": "New issue",
            "workspace": str(ws),
            "plan_path": str(ws / ".plan"),
        }
        result, lines, stop = apply_named_start_gate(args)
        assert not stop
        assert result["command"] == "continue"
        joined = "\n".join(lines)
        assert "QUEUED=o/r#5" in joined

        tree = pm.parse_plan(ws / ".plan")
        refs = [str(item.ref) for item in tree.queue]
        assert refs[0] == "o/r#1", "active stays first"
        assert refs[1] == "o/r#5", "new issue queued after active"

    def test_continue_current_keeps_working(self, tmp_path):
        from work import apply_named_start_gate
        ws = tmp_path / "workspace"
        ws.mkdir()
        self._make_queue_with_active(ws)
        args = {
            "step_done": "named_start_gate",
            "choice": "continue_current",
            "issue_n": "5",
            "issue_repo": "o/r",
            "workspace": str(ws),
            "plan_path": str(ws / ".plan"),
        }
        result, lines, stop = apply_named_start_gate(args)
        assert not stop
        assert result["command"] == "continue"
        assert "GATE_CHOICE=continue_current" in "\n".join(lines)

    def test_ignores_other_step_done_values(self, tmp_path):
        from work import apply_named_start_gate
        args = {"step_done": "something_else", "choice": "x"}
        result, lines, stop = apply_named_start_gate(args)
        assert not stop
        assert lines == []


class TestNamedStartNoRepoName:
    """work start #N with a queue but no resolvable repo name stops with error (#719)."""

    def test_no_repo_stops_with_error(self, tmp_path):
        """When a queue exists but no repo name can be resolved from args
        or queue state, _named_start must stop with an error (#719)."""
        from work import _named_start
        ws = tmp_path / "workspace"
        ws.mkdir()
        write_queue(ws, Queue(
            items=[
                QueueItem(ref="o/r#11", title="Active", completed=False, active=True),
            ],
            state=QueueState(branch="issue-11-one", issue_repo="", status="active"),
        ))
        args = {
            "issue_n": "22",
            "workspace": str(ws),
            "plan_path": str(ws / ".plan"),
        }
        routed, lines, stop = _named_start(args)
        assert stop, "should stop when repo name is unresolvable"
        joined = "\n".join(lines)
        assert "ACTION=error" in joined
        assert "no_repo_name" in joined

    def test_no_queue_passes_through(self, tmp_path):
        """When there is no queue at all, _named_start passes through
        (the pipeline scaffolds everything from scratch)."""
        from work import _named_start
        ws = tmp_path / "workspace"
        ws.mkdir()
        args = {
            "issue_n": "22",
            "workspace": str(ws),
            "plan_path": str(ws / ".plan"),
        }
        routed, lines, stop = _named_start(args)
        assert not stop, "no queue → should pass through"
        assert lines == []
