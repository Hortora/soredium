"""The queue file must survive rewrites through the plan_manager pipeline (#516).

plan_manager.py is the single parser/writer for `.plan` files.
These tests assert nothing is lost across rewrites.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "project"))
sys.path.insert(0, str(ROOT / "work-slot"))
sys.path.insert(0, str(ROOT / "work-end"))

import plan_manager as pm  # noqa: E402
from queue_io import read_queue  # noqa: E402

PLAN_MANAGER = ROOT / "work-slot" / "plan_manager.py"
REPO = "Hortora/soredium"

TWO_ITEM_PLAN = f"""\
# Work Plan — issue-1-first

## Queue
- [ ] {REPO}#1 — First ← active
- [ ] {REPO}#2 — Second

## State
branch: issue-1-first
issue-repo: {REPO}
status: active
"""


def cli(command: str, path: Path, *opts: str) -> subprocess.CompletedProcess:
    r = subprocess.run([sys.executable, str(PLAN_MANAGER), command, str(path), *opts],
                       capture_output=True, text=True)
    assert r.returncode == 0, f"{command} failed: {r.stdout} {r.stderr}"
    return r


def deferred_titles(path: Path) -> list[str]:
    return [d.title for d in pm.list_deferred(path)]


def new_plan(ws: Path, name: str = ".plan") -> Path:
    """A two-item plan written as text."""
    path = ws / name
    path.write_text(TWO_ITEM_PLAN)
    return path


def refs(items) -> list[str]:
    return [str(i.ref).lower() for i in items]


class TestDeferredSurvivesRewrites:

    def test_defer_without_repos_survives_the_next_write(self, tmp_path):
        path = new_plan(tmp_path)
        cli("defer", path, "title=tidy the hook", "scale=XS", "complexity=Low")
        assert deferred_titles(path) == ["tidy the hook"]

        cli("set-state", path, "key=covers", f"value={REPO}#1")

        assert deferred_titles(path) == ["tidy the hook"]

    def test_two_defers_without_repos_are_both_kept(self, tmp_path):
        path = new_plan(tmp_path)
        cli("defer", path, "title=first deferred", "scale=XS", "complexity=Low")
        cli("defer", path, "title=second deferred", "scale=M", "complexity=Med")

        assert deferred_titles(path) == ["first deferred", "second deferred"]

    def test_defer_with_repos_and_reason_round_trips(self, tmp_path):
        path = new_plan(tmp_path)
        cli("defer", path, "title=needs engine", "scale=M", "complexity=High",
            "repos=engine,agency", "reason=blocked on API")
        cli("set-state", path, "key=covers", f"value={REPO}#1")

        (item,) = pm.list_deferred(path)
        assert (item.title, item.scale, item.complexity) == ("needs engine", "M", "High")
        assert item.repos == ["engine", "agency"]
        assert item.reason == "blocked on API"

    def test_title_containing_parentheses(self, tmp_path):
        path = new_plan(tmp_path)
        cli("defer", path, "title=replace import (slot archival rewrite)", "scale=M", "complexity=Med")
        cli("set-state", path, "key=covers", f"value={REPO}#1")

        assert deferred_titles(path) == ["replace import (slot archival rewrite)"]

    def test_deferred_survives_advance(self, tmp_path):
        path = new_plan(tmp_path)
        cli("defer", path, "title=keep me", "scale=S", "complexity=Low")

        cli("advance", path)

        assert deferred_titles(path) == ["keep me"]

    def test_unparseable_deferred_line_is_kept_verbatim(self, tmp_path):
        path = new_plan(tmp_path)
        path.write_text(path.read_text() + "\n## Deferred\n- a hand-written note with no size\n")

        cli("set-state", path, "key=covers", f"value={REPO}#1")

        assert "- a hand-written note with no size" in path.read_text()

    def test_unknown_section_is_kept(self, tmp_path):
        path = new_plan(tmp_path)
        path.write_text(path.read_text() + "\n## Notes\nremember the fixture\n- and this bullet\n")

        cli("set-state", path, "key=covers", f"value={REPO}#1")

        text = path.read_text()
        assert "## Notes" in text
        assert "remember the fixture" in text
        assert "- and this bullet" in text


class TestHeading:

    def test_heading_with_empty_slug_is_not_doubled(self, tmp_path):
        path = new_plan(tmp_path)
        text = path.read_text()
        text = text.replace("# Work Plan — issue-1-first", "# Work Plan — ")
        path.write_text(text)

        cli("set-state", path, "key=covers", f"value={REPO}#1")
        cli("set-state", path, "key=covers", f"value={REPO}#2")

        headings = [l for l in path.read_text().splitlines() if l.startswith("# ")]
        assert len(headings) == 1
        assert headings[0].count("Work Plan") == 1

    def test_heading_slug_is_preserved(self, tmp_path):
        path = new_plan(tmp_path)
        text = path.read_text()
        text = text.replace("# Work Plan — issue-1-first", "# Work Plan — my-epic")
        path.write_text(text)

        cli("set-state", path, "key=covers", f"value={REPO}#1")
        cli("set-state", path, "key=covers", f"value={REPO}#2")

        headings = [l for l in path.read_text().splitlines() if l.startswith("# ")]
        assert headings == ["# Work Plan — my-epic"]


class TestSingleParser:
    """Verifies the unified parser reads plan files correctly."""

    def test_plan_manager_reads_plan(self, tmp_path):
        path = new_plan(tmp_path)

        tree = pm.parse_plan(path)

        assert refs(tree.queue) == [f"{REPO}#1".lower(), f"{REPO}#2".lower()]
        assert tree.queue[0].active and not tree.queue[1].active
        assert tree.state["branch"] == "issue-1-first"

    def test_state_deferred_queue_section_order(self, tmp_path):
        """A plan laid out State, Deferred, Queue (as seen in a live workspace)."""
        (tmp_path / ".plan").write_text(
            "\n## State\n"
            "branch: issue-1-first\nissue-repo: Hortora/soredium\nstatus: active\n\n"
            "## Deferred\n"
            "- [ ] later thing (S / Low) []\n\n"
            "## Queue\n"
            "- [x] Hortora/soredium#1 — First\n"
            "- [ ] Hortora/soredium#2 — Second ← active\n"
        )

        tree = read_queue(tmp_path)
        leaves = pm.flatten_leaves(tree)

        assert refs(leaves) == [f"{REPO}#1".lower(), f"{REPO}#2".lower()]
        active = next((l for l in leaves if l.active), None)
        assert active is not None
        assert str(active.ref).lower() == f"{REPO}#2".lower()
        assert tree.deferred

    def test_close_advances_a_plan(self, tmp_path):
        from close import advance

        path = new_plan(tmp_path)
        tree = read_queue(tmp_path)
        leaves = pm.flatten_leaves(tree)
        active = next((l for l in leaves if l.active), None)
        assert active is not None, "close.py must see the active item"

        next_item = advance(tmp_path, str(active.ref))

        assert next_item is not None
        assert str(next_item.ref).lower() == f"{REPO}#2".lower()
        tree = pm.parse_plan(path)
        assert tree.queue[0].completed
        assert tree.queue[1].active


class TestNestedTasks:

    LAYOUT = (
        "## State\nbranch: b\nissue-repo: Hortora/soredium\nstatus: active\n\n"
        "## Queue\n"
        "- [ ] Hortora/soredium#1 — First ← active\n"
        "  - [x] Batch 1: one\n"
        "    - [x] Task 1: do a thing\n"
        "    - [ ] Task 2: do another\n"
        "- [ ] Hortora/soredium#2 — Second\n"
    )

    def test_nested_batches_and_tasks_are_not_read_as_items(self, tmp_path):
        (tmp_path / ".plan").write_text(self.LAYOUT)

        tree = read_queue(tmp_path)
        leaves = pm.flatten_leaves(tree)

        assert refs(leaves) == [f"{REPO}#1".lower(), f"{REPO}#2".lower()]

    def test_nested_tasks_survive_plan_manager_round_trip(self, tmp_path):
        path = tmp_path / ".plan"
        path.write_text(self.LAYOUT)

        tree = pm.parse_plan(path)
        pm.rewrite_plan(path, tree)

        tree2 = pm.parse_plan(path)
        assert refs(tree2.queue) == [f"{REPO}#1".lower(), f"{REPO}#2".lower()]
        assert [(t.name, t.done) for t in tree2.queue[0].tasks] == [
            ("do a thing", True), ("do another", False)]

    def test_advance_skips_tasks_and_activates_the_next_issue(self, tmp_path):
        from close import advance

        (tmp_path / ".plan").write_text(self.LAYOUT)
        tree = read_queue(tmp_path)
        leaves = pm.flatten_leaves(tree)
        active = next((l for l in leaves if l.active), None)

        next_item = advance(tmp_path, str(active.ref))

        assert str(next_item.ref).lower() == f"{REPO}#2".lower()
