"""`work done` in a slot of several repos (#734).

The item's branch may be in any repo of the slot, not in the one the session
stands in. Every part of `done` has to look there: the no-code guard, the repo
handed to mark-done, and the branch the item is recorded on.
"""
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
for sub in ("project", "work-slot"):
    sys.path.insert(0, str(ROOT / sub))

import branch_base  # noqa: E402
import plan_manager as pm  # noqa: E402
import work  # noqa: E402

BRANCH = "issue-47-fix"


def g(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def commit(repo: Path, name: str, text: str = "x\n") -> str:
    (repo / name).write_text(text)
    g(repo, "add", name)
    g(repo, "commit", "-q", "-m", f"feat: {name}")
    return g(repo, "rev-parse", "HEAD")


def new_repo(path: Path, base: str = "main") -> Path:
    path.mkdir(parents=True)
    g(path, "init", "-q", "-b", base)
    commit(path, "README.md")
    return path


@pytest.fixture
def slot(tmp_path):
    """Slot 2 as it was: the session stands in `app`, the item belongs to `lsp`."""
    root = tmp_path / "slots" / "2"
    root.mkdir(parents=True)
    (root / ".slot").write_text("# Slot 2\n\n## Repos\n- app (primary)\n- lsp\n- lib\n")
    for name in ("app", "lsp", "lib"):
        new_repo(root / name)
    (root / ".plan").write_text(
        "# Work Plan — s\n\n## State\nstatus: active\ncovers: o/lsp#47\n"
        f"branch: {BRANCH}\n\n## Queue\n- [ ] o/lsp#47 — Fix ← active\n- [ ] o/app#9 — Next\n")
    return root


def guard(slot: Path, checkout: str = BRANCH):
    return work.apply_empty_branch_guard({
        "command": "done", "branch": checkout, "base_branch": "main",
        "project": str(slot / "app"), "workspace": str(slot), "slot_path": str(slot)})


def done_command(slot: Path, checkout: str = BRANCH) -> list[str]:
    return work._finish_active_command(SimpleNamespace(
        plan_path=slot / ".plan", branch=checkout, base_branch="main",
        project=slot / "app", workspace=slot, slot_path=slot))


class TestGuard:
    def test_code_in_another_repo_of_the_slot_counts(self, slot):
        g(slot / "lsp", "checkout", "-q", "-b", BRANCH)
        commit(slot / "lsp", "fix.py")
        assert guard(slot) == ([], False)

    def test_a_repo_without_the_branch_does_not_count_as_code(self, slot):
        """The branch is empty and two repos lack it: still nothing was done."""
        g(slot / "app", "checkout", "-q", "-b", BRANCH)
        lines, stop = guard(slot)
        assert stop and "DECISION=no_code_changes" in lines

    def test_it_holds_when_the_session_stands_in_a_repo_on_main(self, slot):
        g(slot / "lsp", "checkout", "-q", "-b", BRANCH)
        lines, stop = guard(slot, checkout="main")
        assert stop and "DECISION=no_code_changes" in lines

    def test_commits_of_the_parent_branch_are_not_this_items_work(self, slot):
        lsp = slot / "lsp"
        g(lsp, "checkout", "-q", "-b", "issue-46-parent")
        tip = commit(lsp, "parent.py")
        g(lsp, "checkout", "-q", "-b", BRANCH)
        branch_base.record(lsp, BRANCH, tip, "issue-46-parent")
        lines, stop = guard(slot)
        assert stop and "DECISION=no_code_changes" in lines
        commit(lsp, "own.py")
        assert guard(slot) == ([], False)

    def test_commits_picked_up_by_a_rebase_onto_main_are_not_this_items_work(self, slot):
        """`work resume` rebases without moving the recorded base, which stays an ancestor."""
        lsp = slot / "lsp"
        cut_from = g(lsp, "rev-parse", "main")
        g(lsp, "checkout", "-q", "-b", BRANCH)
        branch_base.record(lsp, BRANCH, cut_from)
        g(lsp, "checkout", "-q", "main")
        commit(lsp, "someone_else.py")
        g(lsp, "checkout", "-q", BRANCH)
        g(lsp, "rebase", "-q", "main")
        lines, stop = guard(slot)
        assert stop and "DECISION=no_code_changes" in lines

    def test_a_repo_whose_base_branch_is_master(self, slot):
        old = new_repo(slot / "old", base="master")
        (slot / ".slot").write_text("# Slot 2\n\n## Repos\n- app (primary)\n- old\n")
        g(old, "checkout", "-q", "-b", BRANCH)
        lines, stop = guard(slot)
        assert stop and "DECISION=no_code_changes" in lines


class TestReposWithBranch:
    def test_the_sessions_own_repo_comes_first_and_each_repo_once(self, slot):
        for name in ("app", "lsp"):
            g(slot / name, "checkout", "-q", "-b", BRANCH)
        found = work._repos_with_branch(str(slot / "lsp"), str(slot), BRANCH)
        assert found == [str(slot / "lsp"), str(slot / "app")]


class TestMarkDone:
    def test_mark_done_is_given_the_repo_that_has_the_branch(self, slot):
        g(slot / "lsp", "checkout", "-q", "-b", BRANCH)
        commit(slot / "lsp", "fix.py")
        command = done_command(slot)
        assert command[2] == "mark-done"
        assert f"repo={slot / 'lsp'}" in command

    def test_standing_on_main_the_item_is_marked_done_not_closed(self, slot):
        """`advance` ticks the item off as landed. Its branch has not landed."""
        g(slot / "lsp", "checkout", "-q", "-b", BRANCH)
        commit(slot / "lsp", "fix.py")
        command = done_command(slot, checkout="main")
        assert command[2] == "mark-done"
        assert f"branch={BRANCH}" in command

    def test_wrap_marks_it_done_in_the_right_repo_too(self, slot):
        g(slot / "lsp", "checkout", "-q", "-b", BRANCH)
        commit(slot / "lsp", "fix.py")
        command = work._mark_done_on_branch(SimpleNamespace(
            plan_path=slot / ".plan", branch=BRANCH, base_branch="main",
            project=slot / "app", workspace=slot, slot_path=slot))
        assert f"repo={slot / 'lsp'}" in command

    def test_a_branch_no_repo_has_is_reported_not_closed_as_landed(self, slot):
        command = done_command(slot, checkout="main")
        assert command[2] == "mark-done"        # which refuses with branch_not_found
        assert f"branch={BRANCH}" in command and f"repo={slot / 'app'}" in command

    def test_a_repo_whose_branch_is_already_closed_is_not_chosen(self, slot):
        """mark-done refuses a stamped branch; the live one in the other repo is meant."""
        for name in ("lsp", "lib"):
            g(slot / name, "checkout", "-q", "-b", BRANCH)
        commit(slot / "lsp", "fix.py")
        g(slot / "lsp", "commit", "-q", "--allow-empty", "-m", "chore: branch closed — landed as x on main")
        commit(slot / "lib", "fix.py")
        assert f"repo={slot / 'lib'}" in done_command(slot)

    def test_work_on_main_with_no_branch_still_completes_the_item(self, slot):
        plan = slot / ".plan"
        plan.write_text(plan.read_text().replace(f"branch: {BRANCH}", "branch: "))
        assert done_command(slot, checkout="main")[2] == "advance"


class TestMoveOnGate:
    """`work next`, then "it is done": the third way to mark an item done."""

    @pytest.fixture
    def ran(self, monkeypatch):
        commands = []
        monkeypatch.setattr(work, "run_script", lambda cmd, **kw: commands.append(cmd) or {})
        return commands

    def choose_done(self, slot, checkout=BRANCH):
        return work.apply_move_on_gate({
            "command": "next", "step_done": "move_on_gate", "choice": "done",
            "plan_path": str(slot / ".plan"),
            "branch": checkout, "base_branch": "main", "project": str(slot / "app"),
            "workspace": str(slot), "slot_path": str(slot)})

    @pytest.mark.parametrize("checkout", [BRANCH, "main"])
    def test_it_marks_the_items_branch_in_the_repo_that_has_it(self, slot, ran, checkout):
        g(slot / "lsp", "checkout", "-q", "-b", BRANCH)
        commit(slot / "lsp", "fix.py")
        _, _, stop = self.choose_done(slot, checkout)
        assert not stop
        assert ran[0][2] == "mark-done"
        assert f"branch={BRANCH}" in ran[0] and f"repo={slot / 'lsp'}" in ran[0]

    def test_it_refuses_a_branch_with_no_code(self, slot, ran):
        g(slot / "lsp", "checkout", "-q", "-b", BRANCH)
        _, lines, stop = self.choose_done(slot)
        assert stop and "DECISION=no_code_changes" in lines
        assert ran == []

    def test_work_done_on_main_records_no_branch(self, slot, ran):
        plan = slot / ".plan"
        plan.write_text(plan.read_text().replace(f"branch: {BRANCH}", "branch: "))
        self.choose_done(slot, "main")
        assert "on-main=yes" in ran[0]
        assert not [arg for arg in ran[0] if arg.startswith("branch=")]


class TestNamedStart:
    def start(self, slot):
        return work._named_start({
            "command": "start", "issue_n": "47", "issue_repo": "o/lsp", "branch": "main",
            "base_branch": "main", "project": str(slot / "app"), "workspace": str(slot),
            "slot_path": str(slot)})

    def test_an_active_item_whose_branch_is_in_another_repo_continues(self, slot):
        g(slot / "lsp", "branch", BRANCH)
        routed, lines, stop = self.start(slot)
        assert not stop and routed["command"] == "continue"

    def test_a_branch_no_repo_has_is_still_reported(self, slot):
        _, lines, stop = self.start(slot)
        assert stop and "DECISION=active_branch_missing" in lines


class TestQueueAfterActive:
    def test_the_item_in_progress_stays_active_on_its_branch(self, slot):
        """An item skipped earlier sits before the active one and must not take over."""
        plan = slot / ".plan"
        plan.write_text(
            "# Work Plan — s\n\n## State\nstatus: active\ncovers: o/lsp#47\n"
            f"branch: {BRANCH}\n\n## Queue\n- [ ] o/app#9 — Skipped\n"
            "- [ ] o/lsp#47 — Fix ← active\n- [ ] o/app#10 — Later\n")
        work.apply_named_start_gate({
            "command": "start", "step_done": "named_start_gate", "choice": "queue_after_active",
            "issue_n": "11", "issue_repo": "o/app", "workspace": str(slot), "plan_path": str(plan)})
        tree = pm.parse_plan(plan)
        assert [i.ref.number for i in tree.queue] == [9, 47, 11, 10]
        assert [i.ref.number for i in tree.queue if i.active] == [47]
        assert tree.state["branch"] == BRANCH and tree.state["covers"] == "o/lsp#47"
