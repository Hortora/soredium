"""#517: a queue item can be done but not yet closed.

Done means the work is finished on its branch and the close ceremony has not
run for it. It is written as a suffix on an unchecked item:

    - [ ] owner/repo#1 — title ← done on issue-1-thing

Both queue modules must read it, keep it, and never treat it as closed.
"""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "work-slot"))
sys.path.insert(0, str(ROOT / "project"))

import plan_manager  # noqa: E402
import queue_io  # noqa: E402
from queue_test_helpers import write_queue  # noqa: E402

PLAN_MANAGER = ROOT / "work-slot" / "plan_manager.py"

THREE = """# Work Plan —

## State
branch: issue-1-first
status: active
issue-repo: o/r
covers: o/r#1

## Queue
- [ ] o/r#1 — first ← active
- [ ] o/r#2 — second
- [ ] o/r#3 — third
"""


@pytest.fixture
def ws(tmp_path):
    (tmp_path / ".queue").write_text(THREE)
    return tmp_path


def run(*args):
    return subprocess.run([sys.executable, str(PLAN_MANAGER), *args],
                          capture_output=True, text=True)


def leaves(ws):
    return {str(l.ref): l for l in plan_manager.flatten_leaves(plan_manager.parse_plan(ws / ".queue"))}


class TestMarkDone:
    def test_marks_the_active_item_done_on_the_queue_branch(self, ws):
        r = run("mark-done", str(ws / ".queue"))
        assert r.returncode == 0, r.stdout + r.stderr
        text = (ws / ".queue").read_text()
        assert "- [ ] o/r#1 — first ← done on issue-1-first" in text
        assert "DONE=o/r#1" in r.stdout
        assert "DONE_BRANCH=issue-1-first" in r.stdout

    def test_done_item_is_not_closed(self, ws):
        run("mark-done", str(ws / ".queue"))
        first = leaves(ws)["o/r#1"]
        assert first.completed is False
        assert first.active is False
        assert first.done_branch == "issue-1-first"

    def test_activates_the_next_item_and_clears_the_branch(self, ws):
        r = run("mark-done", str(ws / ".queue"))
        assert leaves(ws)["o/r#2"].active is True
        assert "NEXT=o/r#2" in r.stdout
        state = plan_manager.parse_plan(ws / ".queue").state
        assert state.get("branch", "") == ""
        assert state.get("covers") == "o/r#2"

    def test_explicit_branch_overrides_the_queue_branch(self, ws):
        run("mark-done", str(ws / ".queue"), "branch=other-branch")
        assert leaves(ws)["o/r#1"].done_branch == "other-branch"

    def test_refuses_without_a_branch(self, ws):
        (ws / ".queue").write_text(THREE.replace("branch: issue-1-first", "branch:"))
        r = run("mark-done", str(ws / ".queue"))
        assert r.returncode != 0
        assert "ERROR=no_branch" in r.stdout
        assert "done on" not in (ws / ".queue").read_text()

    def test_refuses_without_an_active_item(self, ws):
        (ws / ".queue").write_text(THREE.replace(" ← active", ""))
        r = run("mark-done", str(ws / ".queue"))
        assert r.returncode != 0
        assert "ERROR=no_active_issue" in r.stdout

    def test_last_item_done_leaves_no_active_item(self, ws):
        for _ in range(2):
            run("mark-done", str(ws / ".queue"))
            run("set-state", str(ws / ".queue"), "key=branch", "value=next-branch")
        r = run("mark-done", str(ws / ".queue"))
        assert "NEXT=none" in r.stdout
        assert not any(l.active for l in leaves(ws).values())
        assert all(l.done_branch for l in leaves(ws).values())

    def test_every_mark_done_offers_wrap_or_continue(self, ws):
        r = run("mark-done", str(ws / ".queue"))
        assert "OFFER=wrap_or_continue" in r.stdout
        assert "DONE_PENDING=1" in r.stdout

    def test_double_call_does_not_mark_next_item_done(self, ws):
        """#630: calling mark-done twice must not mark the newly active item done."""
        r1 = run("mark-done", str(ws / ".queue"))
        assert r1.returncode == 0, r1.stdout + r1.stderr
        r2 = run("mark-done", str(ws / ".queue"), "branch=issue-1-first")
        assert r2.returncode != 0
        assert "ERROR=item_not_started" in r2.stdout
        second = leaves(ws)["o/r#2"]
        assert second.active is True
        assert second.done_branch == ""


class TestDoneSurvivesRewrites:
    def test_plan_manager_rewrite_keeps_the_marker(self, ws):
        run("mark-done", str(ws / ".queue"))
        run("set-state", str(ws / ".queue"), "key=branch", "value=issue-2-second")
        assert "- [ ] o/r#1 — first ← done on issue-1-first" in (ws / ".queue").read_text()

    def test_read_queue_reads_the_marker(self, ws):
        run("mark-done", str(ws / ".queue"))
        tree = queue_io.read_queue(ws)
        flat = plan_manager.flatten_leaves(tree)
        first = flat[0]
        assert (first.completed, first.active, first.done_branch) == (False, False, "issue-1-first")
        assert first.title == "first"
        plan_manager.rewrite_plan(ws / ".queue", tree)
        assert leaves(ws)["o/r#1"].done_branch == "issue-1-first"
        assert leaves(ws)["o/r#1"].title == "first"

    def test_ascii_arrow_is_accepted(self, ws):
        (ws / ".queue").write_text(THREE.replace("first ← active", "first <- done on b1"))
        assert leaves(ws)["o/r#1"].done_branch == "b1"
        tree = queue_io.read_queue(ws)
        flat = plan_manager.flatten_leaves(tree)
        assert flat[0].done_branch == "b1"


class TestNothingSkipsADoneItemIntoClosed:
    def test_advance_never_activates_a_done_item(self, ws):
        run("mark-done", str(ws / ".queue"))                       # 1 done, 2 active
        run("advance", str(ws / ".queue"))                         # 2 closed, 3 active
        got = leaves(ws)
        assert got["o/r#3"].active is True
        assert got["o/r#1"].done_branch == "issue-1-first" and not got["o/r#1"].completed

    def test_activate_next_skips_done_items(self, ws):
        run("mark-done", str(ws / ".queue"))
        run("advance", str(ws / ".queue"))
        got = leaves(ws)
        assert got["o/r#3"].active is True
        assert got["o/r#2"].completed is True

    def test_has_next_is_false_when_only_done_items_remain(self, ws):
        for _ in range(3):
            run("mark-done", str(ws / ".queue"))
            run("set-state", str(ws / ".queue"), "key=branch", "value=next-b")
        flat = plan_manager.flatten_leaves(plan_manager.parse_plan(ws / ".queue"))
        assert all(l.done_branch for l in flat)
        assert not any(not l.completed and not l.done_branch for l in flat)

    def test_done_items_listed_in_queue_order(self, ws):
        run("mark-done", str(ws / ".queue"))
        run("set-state", str(ws / ".queue"), "key=branch", "value=issue-2-second")
        run("mark-done", str(ws / ".queue"))
        tree = queue_io.read_queue(ws)
        flat = plan_manager.flatten_leaves(tree)
        done = [(str(l.ref), l.done_branch) for l in flat if l.done_branch]
        assert done == [("o/r#1", "issue-1-first"), ("o/r#2", "issue-2-second")]

    def test_mark_completed_closes_one_named_item(self, ws):
        run("mark-done", str(ws / ".queue"))
        plan_manager.mark_completed(ws / ".queue", plan_manager.IssueRef.parse("o/r#1"))
        got = leaves(ws)
        assert got["o/r#1"].completed is True and got["o/r#1"].done_branch == ""
        assert got["o/r#2"].active is True

    def test_mark_completed_clears_all_done_annotations(self, ws):
        """#706: landing 2+ items must clear all done_branch annotations."""
        run("mark-done", str(ws / ".queue"))
        run("set-state", str(ws / ".queue"), "key=branch", "value=issue-2-second")
        run("mark-done", str(ws / ".queue"))
        for ref_str in ("o/r#1", "o/r#2"):
            plan_manager.mark_completed(
                ws / ".queue", plan_manager.IssueRef.parse(ref_str))
        got = leaves(ws)
        assert got["o/r#1"].completed and got["o/r#1"].done_branch == ""
        assert got["o/r#2"].completed and got["o/r#2"].done_branch == ""
        assert got["o/r#3"].active is True

    def test_no_stale_done_waiting_after_completion(self, ws):
        """#706: after mark_completed, DONE_WAITING must be 0."""
        run("mark-done", str(ws / ".queue"))
        plan_manager.mark_completed(
            ws / ".queue", plan_manager.IssueRef.parse("o/r#1"))
        tree = queue_io.read_queue(ws)
        flat = plan_manager.flatten_leaves(tree)
        done_waiting = [l for l in flat if l.done_branch]
        assert len(done_waiting) == 0, \
            f"done_waiting should be 0, got {[(str(l.ref), l.done_branch) for l in done_waiting]}"

    def test_partial_completion_leaves_other_annotations_intact(self, ws):
        """#706: completing one of two done items preserves the other's annotation."""
        run("mark-done", str(ws / ".queue"))
        run("set-state", str(ws / ".queue"), "key=branch", "value=issue-2-second")
        run("mark-done", str(ws / ".queue"))
        plan_manager.mark_completed(
            ws / ".queue", plan_manager.IssueRef.parse("o/r#1"))
        got = leaves(ws)
        assert got["o/r#1"].completed and got["o/r#1"].done_branch == ""
        assert not got["o/r#2"].completed and got["o/r#2"].done_branch == "issue-2-second"
