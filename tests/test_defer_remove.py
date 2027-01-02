#!/usr/bin/env python3
"""plan_manager defer: no silent duplicates, and remove=yes removes (#733).

Also: when a reorder makes another item active, the branch of the old one goes
with it. Left behind, the new item looks started and its commits land on the
old item's branch.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLAN_MANAGER = ROOT / "work-slot" / "plan_manager.py"
sys.path.insert(0, str(PLAN_MANAGER.parent))

import plan_manager as pm  # noqa: E402

PLAN = """\
# Work Plan — area

## State
status: active
covers: o/r#1
branch: issue-1-first

## Queue
- [ ] o/r#1 — First ← active
- [ ] o/r#2 — Second

## Deferred
- [ ] Tidy the hook (M / Med) []
- [ ] Tidy the hook (M / Med) []
- [ ] Keep me (S / Low) [] — waits for o/r#9
"""


def new_plan(tmp_path: Path) -> Path:
    path = tmp_path / ".plan"
    path.write_text(PLAN)
    return path


def cli(command: str, path: Path, *opts: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(PLAN_MANAGER), command, str(path), *opts],
                          capture_output=True, text=True, timeout=30)


def deferred(path: Path) -> list[str]:
    return [d.title for d in pm.list_deferred(path)]


class TestDeferRemove:
    def test_removes_every_copy_and_nothing_else(self, tmp_path):
        path = new_plan(tmp_path)
        r = cli("defer", path, "title=Tidy the hook", "remove=yes")
        assert r.returncode == 0, r.stderr
        assert "REMOVED_COUNT=2" in r.stdout
        assert deferred(path) == ["Keep me"]
        assert [str(i.ref) for i in pm.parse_plan(path).queue] == ["o/r#1", "o/r#2"]

    def test_a_title_that_is_not_deferred_is_an_error_and_changes_nothing(self, tmp_path):
        path = new_plan(tmp_path)
        r = cli("defer", path, "title=Never deferred", "remove=yes")
        assert r.returncode == 1
        assert "ERROR=not_deferred" in r.stderr
        assert "remove-active" in r.stderr      # what someone dropping the active item wanted
        assert path.read_text() == PLAN


    def test_repos_limits_the_removal_to_that_item(self, tmp_path):
        """Title and repos together tell two deferred items apart when adding."""
        path = new_plan(tmp_path)
        cli("defer", path, "title=Same name", "repos=engine")
        cli("defer", path, "title=Same name", "repos=iot")
        r = cli("defer", path, "title=Same name", "repos=engine", "remove=yes")
        assert "REMOVED_COUNT=1" in r.stdout
        assert [d.repos for d in pm.list_deferred(path) if d.title == "Same name"] == [["iot"]]

    def test_an_option_without_a_value_is_refused_not_dropped(self, tmp_path):
        """`--remove` was dropped in silence, and the removal became an add."""
        path = new_plan(tmp_path)
        r = cli("defer", path, "title=Keep me too", "--remove")
        assert r.returncode == 1
        assert "ERROR=unknown_option" in r.stderr and "--remove" in r.stderr
        assert path.read_text() == PLAN


class TestDeferTwice:
    def test_the_second_call_adds_nothing(self, tmp_path):
        path = new_plan(tmp_path)
        first = cli("defer", path, "title=New gap", "scale=S", "complexity=Low")
        before = path.read_text()
        second = cli("defer", path, "title=New gap", "scale=S", "complexity=Low")
        assert "DEFERRED=New gap" in first.stdout.splitlines()
        assert second.returncode == 0
        assert "ALREADY_DEFERRED=New gap" in second.stdout
        assert path.read_text() == before

    def test_the_same_title_for_another_repo_is_another_item(self, tmp_path):
        path = new_plan(tmp_path)
        cli("defer", path, "title=Bump parent", "repos=engine")
        cli("defer", path, "title=Bump parent", "repos=iot")
        assert deferred(path).count("Bump parent") == 2


class TestUnknownOption:
    def test_an_option_defer_does_not_know_stops_it(self, tmp_path):
        path = new_plan(tmp_path)
        r = cli("defer", path, "title=Anything", "delete=yes")
        assert r.returncode == 1
        assert "ERROR=unknown_option" in r.stderr and "delete" in r.stderr
        assert path.read_text() == PLAN

    def test_remove_takes_yes_or_no_only(self, tmp_path):
        path = new_plan(tmp_path)
        r = cli("defer", path, "title=Tidy the hook", "remove=maybe")
        assert r.returncode == 1
        assert path.read_text() == PLAN


class TestReorderReleasesTheBranch:
    def test_a_new_active_item_does_not_inherit_the_old_branch(self, tmp_path):
        path = new_plan(tmp_path)
        pm.reorder_queue(path, [pm.IssueRef.parse("o/r#2"), pm.IssueRef.parse("o/r#1")])
        state = pm.parse_plan(path).state
        assert state["branch"] == ""
        assert state["covers"] == "o/r#2"

    def test_the_branch_stays_when_the_active_item_stays(self, tmp_path):
        path = new_plan(tmp_path)
        pm.reorder_queue(path, [pm.IssueRef.parse("o/r#1"), pm.IssueRef.parse("o/r#2")])
        state = pm.parse_plan(path).state
        assert state["branch"] == "issue-1-first"
        assert state["covers"] == "o/r#1"

    def test_start_now_push_active_down_leads_to_a_start_not_a_continue(self, tmp_path):
        """The whole path the user takes: the gate, then routing the named start."""
        sys.path.insert(0, str(ROOT / "project"))
        from work import _named_start, apply_named_start_gate
        path = new_plan(tmp_path)
        args = {"command": "start", "step_done": "named_start_gate",
                "choice": "start_now_push_active_down", "issue_n": "2", "issue_repo": "o/r",
                "workspace": str(tmp_path), "plan_path": str(path)}
        routed, _, stop = apply_named_start_gate(args)
        assert not stop
        routed, lines, stop = _named_start(routed)
        assert not stop
        assert "COMMAND=start" in lines, lines
        assert routed["issue_n"] == "2"
