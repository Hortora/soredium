"""One plan per area of work, one way in (Hortora/soredium#721).

A slot had two plans: the one the resolver reads and a leftover. Sessions found
the leftover with `find`, `plan_manager.py` accepted edits to it, and
`work continue` reported an empty queue. These tests hold the rules that make
that impossible: a fixed place for the plan, writers that refuse any other
file, every command stopping when a second plan has open items, and one
command that merges them without losing anything.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
for _d in ("project", "work-slot", "work-start", "work-pause", "work-resume"):
    sys.path.insert(0, str(ROOT / _d))

import plan_io  # noqa: E402
import plan_manager  # noqa: E402
import queue_home  # noqa: E402
import queue_io  # noqa: E402
import queue_path  # noqa: E402
from notes_store import NotesStore  # noqa: E402

PLAN = ("# Work Plan — t\n\n## State\nstatus: active\nbranch: {branch}\n"
        "issue-repo: o/proj\ncovers: o/proj#1\n\n## Queue\n{items}\n{extra}")


def plan_text(items: str, branch: str = "", extra: str = "") -> str:
    return PLAN.format(branch=branch, items=items, extra=extra)


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    assert done.returncode == 0, f"git {args}: {done.stderr}"
    return done.stdout.strip()


def run(script: str, *args: str, cwd: Path) -> tuple[int, str]:
    done = subprocess.run([sys.executable, str(ROOT / script), *args],
                          cwd=str(cwd), capture_output=True, text=True)
    return done.returncode, done.stdout + done.stderr


def files_under(area: Path) -> dict[str, str]:
    return {str(p.relative_to(area)): p.read_text() for p in sorted(area.rglob("*"))
            if p.is_file() and ".git/" not in str(p.relative_to(area)) + "/"
            and ".git" not in p.relative_to(area).parts}


def items_of(plan: Path) -> list[tuple[str, bool, bool]]:
    return [(str(i.ref), i.completed, i.active)
            for i in plan_manager.flatten_leaves(plan_manager.parse_plan(plan))]


@pytest.fixture
def slot(tmp_path):
    """A marked slot whose root is a git repo with a notes store, as mvel slot 2 was."""
    canonical = tmp_path / "fam" / "proj"
    canonical.mkdir(parents=True)
    git(canonical, "init", "-q")
    (canonical / "CLAUDE.md").write_text(
        "## Project Type\n**Type:** generic\n\n## Work Tracking\n**GitHub repo:** o/proj\n")
    git(canonical, "add", "-A")
    git(canonical, "commit", "-qm", "init")
    area = tmp_path / "fam" / "slots" / "2"
    area.mkdir(parents=True)
    git(area, "init", "-q")
    (area / ".slot").write_text("# Slot 2\n\n## Repos\n- proj (primary)\n")
    (area / ".plan-root").write_text("since: 2026-12-30\n")
    (area / ".gitignore").write_text("proj/\n.notes/\n")
    git(area, "add", "-A")
    git(area, "commit", "-qm", "slot")
    subprocess.run(["git", "clone", "-q", "-o", "local", str(canonical), str(area / "proj")],
                   check=True)
    NotesStore(area).ensure()
    return area


def with_slug(area: Path, text: str, slug: str = "ev") -> Path:
    folder = area / ".notes" / "queue" / slug
    folder.mkdir(parents=True, exist_ok=True)
    (area / ".notes" / ".active-slug").write_text(slug + "\n")
    (folder / ".plan").write_text(text)
    git(area / ".notes", "add", "-A")
    git(area / ".notes", "commit", "-qm", "plan")
    return folder / ".plan"


def with_flat(area: Path, text: str) -> Path:
    (area / ".notes" / ".plan").write_text(text)
    git(area / ".notes", "add", "-A")
    git(area / ".notes", "commit", "-qm", "flat plan")
    return area / ".notes" / ".plan"


# --- a fixed place -----------------------------------------------------------

def test_scaffold_writes_the_plan_at_the_fixed_place(slot):
    from scaffold import scaffold
    made = scaffold(slot, branch="issue-1-a", project_sha="x", issue="1", issue_repo="o/proj",
                    covers="o/proj#1", title="Real title", scale="M", complexity="High")
    assert Path(made.plan_path) == slot / ".notes" / ".plan"
    assert not (slot / ".notes" / ".active-slug").exists()
    assert not list((slot / ".notes").glob("queue/*/.plan"))
    assert not (slot / ".plan").exists()
    assert "- [ ] o/proj#1 — Real title (M/High) ← active" in Path(made.plan_path).read_text()


def test_resolving_context_moves_nothing(slot):
    """ctx.py used to move the flat plan into a slug folder on every read."""
    with_flat(slot, plan_text("- [ ] o/proj#1 — one ← active", branch="issue-1-a"))
    before = files_under(slot / ".notes")
    code, out = run("project/ctx.py", cwd=slot / "proj")
    assert code == 0, out
    assert files_under(slot / ".notes") == before
    ws = slot / "proj"
    NotesStore(ws).ensure()
    (slot / ".plan-root").unlink()
    with_flat(ws, plan_text("- [ ] o/proj#1 — one ← active", branch="issue-1-a"))
    before = files_under(ws / ".notes")
    run("project/ctx.py", cwd=ws)
    assert files_under(ws / ".notes") == before


def test_a_plan_still_in_a_slug_folder_is_read(slot):
    """Areas not converted yet keep working."""
    kept = with_slug(slot, plan_text("- [ ] o/proj#1 — one ← active"))
    assert queue_path.queue_dir(slot / "proj") == kept.parent


# --- writers refuse any other file -------------------------------------------

def test_every_library_writer_refuses_a_plan_that_is_not_the_areas(slot):
    home = with_slug(slot, plan_text("- [x] o/proj#1 — one"))
    stray = with_flat(slot, plan_text("- [ ] o/proj#1 — one"))
    before = files_under(slot)
    tree = plan_manager.parse_plan(stray)
    for write in (lambda: plan_io.write_plan(stray, stray.read_text() + "\n"),
                  lambda: plan_io.write_field(stray, "status", "idle"),
                  lambda: plan_manager.rewrite_plan(stray, tree),
                  lambda: plan_io.write_plan(slot / ".plan", stray.read_text())):
        with pytest.raises(queue_path.WrongPlanError) as refused:
            write()
        assert str(home) in str(refused.value)
    assert files_under(slot) == before


@pytest.mark.parametrize("command", [
    ("append", "issues=o/proj#2:two"), ("advance",), ("set-state", "key=issue-repo", "value=x/y"),
    ("reorder", "order=o/proj#1"), ("mark-done", "branch=b"), ("activate", "ref=o/proj#1"),
    ("remove", "issues=o/proj#1"), ("set-scale", "ref=o/proj#1", "scale=S")])
def test_the_command_line_refuses_the_stray_and_names_the_right_plan(slot, command):
    home = with_slug(slot, plan_text("- [x] o/proj#1 — one"))
    stray = with_flat(slot, plan_text("- [ ] o/proj#1 — one ← active"))
    before = files_under(slot)
    code, out = run("work-slot/plan_manager.py", command[0], str(stray), *command[1:], cwd=slot)
    assert code == 1, out
    assert "ERROR=wrong_plan" in out and str(home) in out
    assert files_under(slot) == before


def test_the_plan_a_clone_inherited_from_its_repo_is_refused(slot):
    home = with_flat(slot, plan_text("- [ ] o/proj#1 — one ← active"))
    inherited = slot / "proj" / ".plan"
    inherited.write_text(plan_text("- [ ] o/proj#9 — other"))
    with pytest.raises(queue_path.WrongPlanError) as refused:
        plan_io.write_field(inherited, "status", "idle")
    assert str(home) in str(refused.value)


@pytest.mark.parametrize("where", ["", "proj", ".notes"])
def test_a_directory_is_enough_to_name_the_plan(slot, where):
    home = with_slug(slot, plan_text("- [ ] o/proj#1 — one ← active"))
    code, out = run("work-slot/plan_manager.py", "append", str(slot / where),
                    "issues=o/proj#2:two", cwd=slot)
    assert code == 0, out
    assert [r for r, _, _ in items_of(home)] == ["o/proj#1", "o/proj#2"]


# --- a second plan stops everything ------------------------------------------

@pytest.mark.parametrize("command", [
    ("start",), ("start", "issue_n=2"), ("continue",), ("next",), ("done",), ("skip",),
    ("defer",), ("pause",), ("resume",), ("find",), ("wrap",), ("end",)])
def test_every_command_stops_on_a_second_plan_and_changes_nothing(slot, command):
    """`start #N` was used as the workaround in #721 and added a duplicate item."""
    home = with_slug(slot, plan_text("- [x] o/proj#1 — one"))
    stray = with_flat(slot, plan_text("- [x] o/proj#1 — one\n- [ ] o/proj#2 — two ← active"))
    before = files_under(slot)
    code, out = run("project/work.py", *command, cwd=slot / "proj")
    assert "STOP_REASON=competing_plans" in out, out
    assert str(home) in out and str(stray) in out
    assert "queue_home.py merge" in out
    assert "queue_empty" not in out
    assert files_under(slot) == before


def test_audit_reports_a_second_plan(slot):
    with_slug(slot, plan_text("- [x] o/proj#1 — one"))
    stray = with_flat(slot, plan_text("- [ ] o/proj#2 — two ← active"))
    code, out = run("project/work.py", "audit", cwd=slot / "proj")
    assert code == 0
    assert "AUDIT=failed" in out and str(stray) in out


def test_a_second_plan_with_nothing_open_does_not_stop_work(slot):
    with_slug(slot, plan_text("- [ ] o/proj#1 — one ← active"))
    with_flat(slot, plan_text("- [x] o/proj#1 — one", extra="\n## Deferred\n- [ ] later\n"))
    assert queue_path.competing_plans(slot / "proj") == []


def test_the_plans_clones_inherited_do_not_stop_a_marked_slot(slot):
    with_flat(slot, plan_text("- [ ] o/proj#1 — one ← active"))
    (slot / "proj" / ".plan").write_text(plan_text("- [ ] o/proj#9 — other ← active"))
    assert queue_path.competing_plans(slot / "proj") == []


def test_a_leftover_beside_a_clone_is_found(tmp_path):
    """The soredium clone kept a plan at the clone root next to the one in use."""
    area = tmp_path / "clone" / "proj"
    ws = area / "proj"
    ws.mkdir(parents=True)
    (area / ".slot").write_text("# Clone\n\n## Repos\n- proj (primary)\n")
    git(ws, "init", "-q")
    git(ws, "commit", "-q", "--allow-empty", "-m", "i")
    NotesStore(ws).ensure()
    with_flat(ws, plan_text("- [ ] o/proj#1 — one ← active"))
    (area / ".plan").write_text(plan_text("- [ ] o/proj#2 — two"))
    assert queue_path.competing_plans(ws) == [area / ".plan"]


def test_the_only_plan_of_an_unmarked_slot_is_never_a_second_one(slot):
    """Without the marker the resolver names the workspace clone, which has no plan."""
    (slot / ".plan-root").unlink()
    only = slot / ".plan"
    only.write_text(plan_text("- [ ] o/proj#1 — one ← active"))
    assert queue_path.plan_in_use(slot / "proj") == only
    assert queue_path.competing_plans(slot / "proj") == []


# --- merging -----------------------------------------------------------------

def two_plans(slot):
    home = with_slug(slot, plan_text(
        "- [x] o/proj#1 — Issue #1\n- [x] o/proj#3 — three\n- [ ] o/proj#2 — issue 2 (L/High) ← active",
        branch="issue-2-b"))
    stray = with_flat(slot, plan_text(
        "- [ ] o/proj#1 — First\n- [ ] o/proj#2 — Second ← active\n- [ ] o/other#4 — four (S/Low)\n"
        "- [ ] o/proj#5 — five", extra="\n## Deferred\n- [ ] later (M / Med) [] — reason\n"))
    return home, stray


def test_merge_is_a_dry_run_unless_told(slot):
    two_plans(slot)
    before = files_under(slot)
    code, out = run("project/queue_home.py", "merge", str(slot), cwd=slot)
    assert code == 0, out
    assert "ADD=o/other#4" in out and "ADD=o/proj#5" in out and "APPLIED=no" in out
    assert files_under(slot) == before


def test_merge_keeps_every_item_and_the_state_of_the_plan_in_use(slot):
    home, stray = two_plans(slot)
    stray_text = stray.read_text()
    code, out = run("project/queue_home.py", "merge", str(slot), "--apply", cwd=slot)
    assert code == 0, out
    one = slot / ".notes" / ".plan"
    assert queue_path.queue_dir(slot / "proj") / ".plan" == one
    assert items_of(one) == [("o/proj#1", True, False), ("o/proj#3", True, False),
                             ("o/proj#2", False, True), ("o/other#4", False, False),
                             ("o/proj#5", False, False)]
    text = one.read_text()
    assert "o/proj#2 — Second (L/High)" in text      # placeholder title replaced
    assert "o/proj#1 — First" in text
    assert "o/other#4 — four (S/Low)" in text
    assert "branch: issue-2-b" in text
    assert "later" in text                            # deferred entries are carried
    kept = [p for p in (slot / ".notes").rglob(".plan.before-merge-*")]
    assert len(kept) == 2                             # both originals, renamed
    assert stray_text in [p.read_text() for p in kept]
    assert not (slot / ".notes" / ".active-slug").exists()
    assert queue_path.competing_plans(slot) == []
    assert git(slot / ".notes", "status", "--porcelain") == ""   # committed


def test_merge_can_leave_named_items_out(slot):
    two_plans(slot)
    code, out = run("project/queue_home.py", "merge", str(slot), "drop=o/proj#5", "--apply", cwd=slot)
    assert code == 0, out
    assert "DROPPED=o/proj#5" in out
    assert "o/proj#5" not in [r for r, _, _ in items_of(slot / ".notes" / ".plan")]


def test_merge_leaves_other_files_in_the_notes_store_alone(slot):
    two_plans(slot)
    notes = slot / ".notes" / "queue" / "ev" / "WORK-NOTES.md"
    notes.write_text("mid-edit by another session\n")
    run("project/queue_home.py", "merge", str(slot), "--apply", cwd=slot)
    assert notes.read_text() == "mid-edit by another session\n"
    assert "WORK-NOTES.md" in git(slot / ".notes", "status", "--porcelain", "-uall")


def test_merge_again_changes_nothing(slot):
    two_plans(slot)
    run("project/queue_home.py", "merge", str(slot), "--apply", cwd=slot)
    before = files_under(slot)
    code, out = run("project/queue_home.py", "merge", str(slot), "--apply", cwd=slot)
    assert code == 0 and "NOTHING_TO_MERGE=yes" in out
    assert files_under(slot) == before


def test_merge_moves_a_lone_slug_plan_to_the_fixed_place(slot):
    home = with_slug(slot, plan_text("- [ ] o/proj#1 — one ← active"))
    text = home.read_text()
    run("project/queue_home.py", "merge", str(slot), "--apply", cwd=slot)
    assert items_of(slot / ".notes" / ".plan") == [("o/proj#1", False, True)]
    assert "one" in text and not home.exists()


def test_merge_refuses_an_unreadable_plan(slot):
    with_slug(slot, plan_text("- [ ] o/proj#1 — one ← active"))
    with_flat(slot, "<<<<<<< ours\n- [ ] o/proj#2 — two\n=======\n>>>>>>> theirs\n")
    before = files_under(slot)
    code, out = run("project/queue_home.py", "merge", str(slot), "--apply", cwd=slot)
    assert code == 1 and "ERROR=unreadable" in out
    assert files_under(slot) == before


# --- nothing makes a second one ----------------------------------------------

def test_resume_never_changes_which_plan_is_used(slot):
    from work import RESUME_STEPS
    assert "restore_slug" not in [s.name for s in RESUME_STEPS]


def test_the_slot_skill_does_not_tell_the_session_to_write_a_plan():
    text = (ROOT / "work-slot" / "SKILL.md").read_text()
    assert "build_plan_content" not in text
    assert "rewrite_plan" not in text
    assert not re.search(r"Write the `\.plan` file", text)


def test_the_story_of_721(slot):
    """The whole sequence: the leftover exists, a session tries to queue into it."""
    home = with_slug(slot, plan_text("- [x] o/proj#1 — one"))
    stray = with_flat(slot, plan_text("- [ ] o/proj#1 — one"))
    code, out = run("work-slot/plan_manager.py", "append", str(stray), "issues=o/proj#2:two", cwd=slot)
    assert code == 1
    named = re.search(r"USE=(\S+)", out).group(1)
    assert Path(named) == home
    code, out = run("work-slot/plan_manager.py", "append", named, "issues=o/proj#2:two", cwd=slot)
    assert code == 0, out
    run("project/queue_home.py", "merge", str(slot), "--apply", cwd=slot)
    code, out = run("project/work.py", "continue", cwd=slot / "proj")
    assert "queue_empty" not in out and "ISSUE=o/proj#2" in out, out


# --- nothing else may create, move or delete a plan ---

OLD_QUEUE = "# Work Plan \u2014 t\n\n## Queue\n- [ ] o/proj#1 \u2014 one \u2190 active\n\n## State\nbranch: b\nstate: closing:review\n"


def _files(directory):
    return {str(f.relative_to(directory)): f.read_bytes() for f in directory.rglob("*")
            if f.is_file() and ".git" not in f.relative_to(directory).parts}


def test_reading_an_old_queue_file_changes_nothing(tmp_path):
    (tmp_path / ".queue").write_text(OLD_QUEUE)
    before = _files(tmp_path)
    tree = queue_io.read_queue(tmp_path)
    assert [str(i.ref) for i in tree.queue] == ["o/proj#1"]
    assert tree.state["status"] == "active"
    assert _files(tmp_path) == before


def test_reading_never_deletes_an_old_queue_file_beside_a_plan(tmp_path):
    (tmp_path / ".plan").write_text(plan_text("- [ ] o/proj#2 \u2014 two \u2190 active"))
    (tmp_path / ".queue").write_text(OLD_QUEUE)
    before = _files(tmp_path)
    assert [str(i.ref) for i in queue_io.read_queue(tmp_path).queue] == ["o/proj#2"]
    assert _files(tmp_path) == before


def test_converting_beside_a_plan_keeps_the_old_file(tmp_path):
    (tmp_path / ".plan").write_text(plan_text("- [ ] o/proj#2 \u2014 two \u2190 active"))
    (tmp_path / ".queue").write_text(OLD_QUEUE)
    queue_io.ensure_queue_file(tmp_path)
    assert not (tmp_path / ".queue").exists()
    assert (tmp_path / ".queue.bak").read_text() == OLD_QUEUE


def test_closing_never_copies_the_plan_anywhere():
    """The close ceremony used to copy a workspace plan to the slot root,
    leaving the slot with two."""
    source = (ROOT / "work-end" / "close.py").read_text()
    assert "elevate_queue" not in source
    assert "copy2" not in source


def _recover(command, workspace):
    return subprocess.run([sys.executable, str(ROOT / "work-start" / "recover_plan.py"), command,
                           f"workspace={workspace}"], capture_output=True, text=True)


def _marker(workspace, items):
    import json
    (workspace / ".orphaned-plan").write_text(json.dumps(
        {"branch": "issue-1-old", "remaining": 1, "next_title": "one", "plan_content": plan_text(items)}))


def test_a_recovered_plan_goes_to_the_fixed_place(slot):
    workspace = slot
    home = queue_path.queue_dir(workspace) / ".plan"
    if home.exists():
        home.unlink()
    _marker(workspace, "- [ ] o/proj#1 \u2014 one")
    done = _recover("carry-forward", workspace)
    assert done.returncode == 0, done.stdout + done.stderr
    assert queue_path.plan_in_use(workspace) == workspace / ".notes" / ".plan"
    assert "o/proj#1" in (workspace / ".notes" / ".plan").read_text()
    assert not (workspace / ".orphaned-plan").exists()
    assert not list(workspace.rglob(".queue"))


def test_a_recovered_plan_never_replaces_one_in_use(slot):
    workspace = slot
    home = workspace / ".notes" / ".plan"
    home.write_text(plan_text("- [ ] o/proj#9 \u2014 nine \u2190 active"))
    _marker(workspace, "- [ ] o/proj#1 \u2014 one")
    done = _recover("carry-forward", workspace)
    assert done.returncode == 1
    assert "ERROR=plan_exists" in done.stdout
    assert items_of(home) == [("o/proj#9", False, True)]
    assert (workspace / ".orphaned-plan").exists()


@pytest.mark.parametrize("place", [".notes/.plan", ".queue"])
def test_no_plan_is_offered_to_an_area_that_has_one(slot, place):
    workspace = slot
    (workspace / place).write_text(plan_text("- [ ] o/proj#9 \u2014 nine \u2190 active")
                                   if place.endswith(".plan") else OLD_QUEUE)
    out = subprocess.run([sys.executable, "-c",
        "import sys; sys.argv=['recover_plan.py','workspace=%s','project=%s','branch=x'];"
        "sys.path.insert(0, %r); import recover_plan as r;"
        "r._wl = type('W', (), {'connect': staticmethod(lambda: 1/0)}); sys.exit(r.main())"
        % (workspace, workspace, str(ROOT / "work-start"))], capture_output=True, text=True)
    assert out.stdout.strip() == "ORPHANED_PLAN=no", out.stderr


@pytest.mark.parametrize("path", sorted((ROOT / "work" / "handlers").glob("*.md")), ids=lambda p: p.name)
def test_no_handler_writes_a_plan_by_hand(path):
    text = path.read_text()
    assert ".queue`" not in text and "write_text(" not in text


def test_create_slot_passes_the_title_on(tmp_path, monkeypatch):
    import slot_cli
    seen = {}
    monkeypatch.setattr(slot_cli, "create_slot", lambda **kw: seen.update(kw) or {
        "slot_number": 1, "slot_dir": tmp_path, "branch": "b"})
    monkeypatch.setattr(sys, "argv", ["slot_manager.py", "create-slot", str(tmp_path), "repos=proj",
                                      "branch=b", "issue=5", "issue-repo=o/proj", "title=Fix the thing"])
    try:
        slot_cli.main()
    except KeyError:
        pass          # the stub's result is only as long as the call needs
    assert seen["title"] == "Fix the thing"


@pytest.mark.parametrize("marked", [True, False], ids=["marked", "unmarked"])
def test_starting_a_branch_never_deletes_a_plan(slot, marked):
    """Re-entering a slot cleared `.plan` from its clones as a stale marker,
    also when that was the slot's live queue."""
    import branch_create
    if not marked:
        (slot / ".plan-root").unlink()
    plan = slot / "proj" / ".plan"
    plan.write_text(plan_text("- [ ] o/proj#1 \u2014 one \u2190 active\n- [ ] o/proj#2 \u2014 two"))
    before = plan.read_text()
    (slot / "proj" / ".close-progress").write_text("x")
    branch_create._slot_reentry_cleanup(slot)
    assert plan.read_text() == before
    assert not (slot / "proj" / ".close-progress").exists()


@pytest.mark.parametrize("where", ["root", "notes", "slug"])
def test_a_slot_with_an_active_item_is_seen_as_in_progress(slot, where):
    import slot_lifecycle
    text = plan_text("- [ ] o/proj#1 \u2014 one \u2190 active")
    if where == "root":
        plan = slot / ".plan"
        plan.write_text(text)
    else:
        plan = with_flat(slot, text) if where == "notes" else with_slug(slot, text)
    assert slot_lifecycle._has_active_plan(slot) == str(plan)


def test_a_finished_slot_and_an_inherited_plan_are_not_in_progress(slot):
    import slot_lifecycle
    with_flat(slot, plan_text("- [x] o/proj#1 \u2014 one"))
    (slot / "proj" / ".plan").write_text(plan_text("- [ ] o/other#7 \u2014 not ours \u2190 active"))
    assert slot_lifecycle._has_active_plan(slot) is None


def test_reconciling_slots_reads_the_plan_the_slot_uses(slot):
    sys.path.insert(0, str(ROOT / "scripts"))
    import reconcile_slots
    plan = with_flat(slot, plan_text("- [x] o/proj#1 \u2014 one"))
    assert reconcile_slots._check_plan_complete(slot) is True
    plan.write_text(plan_text("- [ ] o/proj#1 \u2014 one \u2190 active"))
    assert reconcile_slots._check_plan_complete(slot) is False


@pytest.fixture
def clone(tmp_path):
    """A permanent clone: its notes store is in the project clone, one level down."""
    area = tmp_path / "fam" / "clone" / "proj"
    project = area / "proj"
    project.mkdir(parents=True)
    git(project, "init", "-q")
    (project / "f").write_text("x")
    git(project, "add", "-A")
    git(project, "commit", "-qm", "init")
    (area / ".slot").write_text("# Clone\n\n## Repos\n- proj (primary)\n")
    (area / ".permanent").touch()
    NotesStore(project).ensure()
    return area


@pytest.mark.parametrize("stale_root_plan", [False, True], ids=["alone", "with-leftover"])
@pytest.mark.parametrize("layout", ["fixed", "slug"])
def test_a_clone_gives_the_same_plan_from_every_way_in(clone, layout, stale_root_plan):
    project = clone / "proj"
    text = plan_text("- [ ] o/proj#1 — one ← active")
    live = with_flat(project, text) if layout == "fixed" else with_slug(project, text)
    if stale_root_plan:
        (clone / ".plan").write_text(plan_text("- [ ] o/proj#8 — old ← active"))
    for way_in in (clone, project, project / ".notes"):
        assert queue_path.plan_in_use(way_in) == live, way_in
        assert queue_path.resolve_plan_arg(way_in) == live, way_in
        assert queue_path.competing_plans(way_in) == ([clone / ".plan"] if stale_root_plan else []), way_in


def test_a_write_to_a_clones_leftover_root_plan_is_refused(clone):
    live = with_flat(clone / "proj", plan_text("- [ ] o/proj#1 — one ← active"))
    leftover = clone / ".plan"
    leftover.write_text(plan_text("- [ ] o/proj#8 — old ← active"))
    before = leftover.read_text()
    code, out = run("work-slot/plan_manager.py", "append", str(leftover), "issues=9:nine", cwd=clone)
    assert code == 1 and "ERROR=wrong_plan" in out and f"USE={live}" in out
    assert leftover.read_text() == before


def test_merge_reports_finished_work_the_plan_in_use_does_not_know_about(slot):
    """`done on <branch>` is the only record that a branch waits to be landed."""
    with_slug(slot, plan_text("- [ ] o/proj#1 — one\n- [ ] o/proj#2 — two ← active"))
    (slot / ".plan").write_text(plan_text("- [ ] o/proj#1 — one ← done on issue-1-one"))
    report = queue_home.merge(slot)
    assert report["differs"] == ["o/proj#1 kept=open other=done on issue-1-one"]


def test_a_plan_no_command_reads_is_named_as_such_and_merge_recovers_it(tmp_path):
    """A `.notes` folder that is not a notes store: its plan is invisible."""
    area = tmp_path / "repo"
    (area / ".notes").mkdir(parents=True)
    git(area, "init", "-q")
    (area / "f").write_text("x")
    git(area, "add", "f")
    git(area, "commit", "-qm", "init")
    lost = area / ".notes" / ".plan"
    lost.write_text(plan_text("- [ ] o/proj#4 — four ← active"))
    import work
    lines, stop = work.apply_one_plan_gate({"workspace": str(area)})
    detail = next(l for l in lines if l.startswith("DETAIL="))
    assert stop and "no command reads" in detail and "more than one" not in detail
    assert "PLAN_IN_USE=none" in lines
    queue_home.merge(area, apply=True)
    assert [str(i.ref) for i in queue_io.read_queue(area).queue] == ["o/proj#4"]
    assert work.apply_one_plan_gate({"workspace": str(area)}) == ([], False)


# --- found by the independent review ---

@pytest.fixture
def unmarked(slot):
    """The same slot without the marker, with a second clone."""
    (slot / ".plan-root").unlink()
    subprocess.run(["git", "clone", "-q", str(slot / "proj"), str(slot / "other")], check=True)
    return slot


ONE = "- [ ] o/proj#1 — one ← active"


@pytest.mark.parametrize("where", ["slot-notes", "slot-root", "clone-notes"])
def test_an_unmarked_slot_gives_the_same_plan_from_every_way_in(unmarked, where):
    import scaffold
    if where == "clone-notes":
        NotesStore(unmarked / "proj").ensure()
        live = with_flat(unmarked / "proj", plan_text(ONE))
        ways = (unmarked, unmarked / "proj")
    else:
        live = with_flat(unmarked, plan_text(ONE)) if where == "slot-notes" else unmarked / ".plan"
        live.write_text(plan_text(ONE))
        ways = (unmarked, unmarked / "proj", unmarked / "other")
    for way in ways:
        assert queue_path.plan_in_use(way) == live, way
        assert queue_path.resolve_plan_arg(way) == live, way
        assert queue_path.queue_dir(way) / ".plan" == live, way
        assert queue_path.competing_plans(way) == [], way
        assert [str(i.ref) for i in queue_io.read_queue(way).queue] == ["o/proj#1"], way
    scaffold.scaffold(unmarked / "proj", branch="issue-1-x", project_sha="abc", issue="1",
                      issue_repo="o/proj", covers="o/proj#1")
    left = list(unmarked.rglob(".plan"))
    assert len(left) == 1, "scaffold must not add a second plan"
    assert items_of(left[0]) == [("o/proj#1", False, True)]


def test_an_unmarked_slot_with_two_plans_is_never_merged_into_a_clone(unmarked):
    """It has to be given its root queue first: merging from inside one clone
    would take the queue away from the rest of the slot."""
    (unmarked / ".plan").write_text(plan_text(ONE))
    (unmarked / "proj" / ".plan").write_text(plan_text("- [ ] o/x#9 — inherited ← active"))
    before = files_under(unmarked)
    for way in (unmarked, unmarked / "proj"):
        with pytest.raises(queue_home.AdoptError) as refused:
            queue_home.merge(way, apply=True)
        assert refused.value.code == "adopt_first"
    import work
    lines, stop = work.apply_one_plan_gate({"workspace": str(unmarked / "proj")})
    assert stop and any(l.startswith("NEXT=") and " adopt " in l and " merge " not in l for l in lines)
    assert files_under(unmarked) == before


@pytest.mark.parametrize("place", [".plan", ".notes/.plan", ".notes/queue/s/.plan"])
def test_the_archive_guard_sees_every_plan_of_an_unmarked_slot(unmarked, place):
    import slot_lifecycle
    plan = unmarked / "other" / place
    plan.parent.mkdir(parents=True, exist_ok=True)
    plan.write_text(plan_text(ONE))
    assert slot_lifecycle._has_active_plan(unmarked) == str(plan)


def test_a_plan_left_under_design_stops_work_and_merge_recovers_it(slot):
    (slot / "design").mkdir()
    (slot / "design" / ".plan").write_text(plan_text(ONE))
    assert queue_path.competing_plans(slot) == [slot / "design" / ".plan"]
    queue_home.merge(slot, apply=True)
    assert [str(i.ref) for i in queue_io.read_queue(slot).queue] == ["o/proj#1"]
    assert not (slot / "design" / ".plan").exists()


def test_a_command_on_an_area_without_a_plan_says_so(slot):
    code, out = run("work-slot/plan_manager.py", "append", str(slot), "issues=o/proj#9:nine", cwd=slot)
    assert code == 1 and "ERROR=no_plan" in out and "Traceback" not in out


def test_merge_keeps_lines_it_cannot_read_and_says_so(slot):
    with_slug(slot, plan_text(ONE + "\n- [ ] write the guide"))
    (slot / ".plan").write_text(plan_text("- [ ] o/proj#5: five\n- [ ] #6 — six"))
    report = queue_home.merge(slot, apply=True)
    text = (slot / ".notes" / ".plan").read_text()
    assert report["unread"] == ["- [ ] write the guide", "- [ ] o/proj#5: five"]
    assert "write the guide" in text and "o/proj#5: five" in text
    assert "o/proj#6 — six" in text, "a bare number belongs to the plan's issue-repo"


def test_merge_names_the_file_when_a_bare_number_has_no_repo(slot):
    with_slug(slot, plan_text(ONE))
    stray = slot / ".plan"
    stray.write_text("## Queue\n- [ ] #6 — six\n\n## State\nstatus: active\n")
    before = files_under(slot)
    code, out = run("project/queue_home.py", "merge", str(slot), "--apply", cwd=slot)
    assert code == 1 and "ERROR=unreadable" in out and str(stray) in out and "Traceback" not in out
    assert files_under(slot) == before


def test_merge_puts_a_new_child_under_the_epic_it_belongs_to(slot):
    with_slug(slot, plan_text("- [ ] o/proj#1 — big (epic)\n  - [ ] o/proj#2 — two ← active"))
    (slot / ".plan").write_text(plan_text("- [ ] o/proj#1 — big (epic)\n  - [ ] o/proj#3 — three"))
    queue_home.merge(slot, apply=True)
    queue = plan_manager.parse_plan(slot / ".notes" / ".plan").queue
    assert [str(i.ref) for i in queue] == ["o/proj#1"]
    assert [str(c.ref) for c in queue[0].children] == ["o/proj#2", "o/proj#3"]


def test_merge_carries_tasks_and_sections_and_reports_the_other_plans_active_item(slot):
    with_slug(slot, plan_text("- [ ] o/proj#1 — one\n- [ ] o/proj#2 — two"))
    (slot / ".plan").write_text(plan_text(
        "- [ ] o/proj#1 — one ← active\n  - [ ] Batch 1: core\n    - [ ] Task 1: write it",
        branch="issue-1-one", extra="\n## Reading\n- a paper\n"))
    report = queue_home.merge(slot, apply=True)
    text = (slot / ".notes" / ".plan").read_text()
    assert "write it" in text and "## Reading" in text and "- a paper" in text
    assert "o/proj#1 active in " + str(slot / ".plan") + " on branch issue-1-one, not carried over" in report["differs"]


def test_merge_makes_a_drained_plan_active_when_it_gains_open_work(slot):
    with_slug(slot, plan_text("- [x] o/proj#1 — one").replace("status: active", "status: drained"))
    (slot / ".plan").write_text(plan_text("- [ ] o/proj#2 — two\n", extra="## Deferred\n- something noted\n"))
    queue_home.merge(slot, apply=True)
    tree = queue_io.read_queue(slot)
    assert tree.state["status"] == "active"
    assert not any(i.active for i in tree.queue)
    assert "- something noted" in tree.deferred_raw


def test_merge_reports_a_tracked_file_it_removed(slot):
    with_slug(slot, plan_text(ONE))
    stray = slot / ".plan"
    stray.write_text(plan_text("- [ ] o/proj#2 — two"))
    git(slot, "add", "-f", ".plan")
    git(slot, "commit", "-qm", "tracked")
    assert queue_home.merge(slot, apply=True)["tracked"] == [str(stray)]


def test_an_unconverted_queue_file_is_never_displaced(tmp_path):
    area = tmp_path / "r"
    (area / "design").mkdir(parents=True)
    (area / ".queue").write_text(OLD_QUEUE)
    (area / "design" / ".plan").write_text(plan_text("- [ ] o/proj#2 — two"))
    with pytest.raises(queue_home.AdoptError) as refused:
        queue_home.merge(area, apply=True)
    assert refused.value.code == "old_queue_file"
    _marker(area, "- [ ] o/proj#7 — seven")
    done = _recover("carry-forward", area)
    assert done.returncode == 1 and "ERROR=plan_exists" in done.stdout


def test_the_ceremony_itself_stops_on_a_second_plan(slot):
    """`work sync` runs close.py directly, past the check in work.py."""
    sys.path.insert(0, str(ROOT / "work-end"))
    import close
    with_flat(slot, plan_text(ONE))
    (slot / ".plan").write_text(plan_text("- [ ] o/proj#2 — two"))
    before = files_under(slot)
    result = close.close(slot)
    assert not result.success and "more than one plan" in result.errors[0]
    assert files_under(slot) == before
