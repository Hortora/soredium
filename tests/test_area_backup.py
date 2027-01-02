"""The store that pulls every branch of every area (#729), on real repos."""
from __future__ import annotations

import json
import plistlib
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "project"))

import area_backup as ab  # noqa: E402
import canonical_sync as cs  # noqa: E402
from notes_store import NotesStore  # noqa: E402

SCRIPT = Path(ab.__file__)


def g(repo: Path, *args: str, must: bool = True) -> str:
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if must and result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed in {repo}:\n{result.stderr}")
    return result.stdout.strip()


def init(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    g(path, "init", "-q", "-b", "main")
    g(path, "commit", "-q", "--allow-empty", "-m", f"init {path.name}")
    return path


def commit(repo: Path, name: str, text: str = "x\n") -> str:
    (repo / name).write_text(text)
    g(repo, "add", "-A")
    g(repo, "commit", "-q", "-m", f"add {name}")
    return g(repo, "rev-parse", "HEAD")


def bare(path: Path) -> Path:
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(path)], check=True)
    return path


def held(ref: str) -> str:
    return g(ab.store_path(), "rev-parse", "--verify", "-q", ref, must=False)


@pytest.fixture
def root(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "claude"
    path.mkdir()
    monkeypatch.setenv("SOREDIUM_AREAS_ROOT", str(path))
    monkeypatch.setenv("SOREDIUM_AREA_STORE", str(tmp_path / "hortora" / "store.git"))
    return path


def make_clone(canon: Path, area: Path, *options: str) -> Path:
    area.mkdir(parents=True, exist_ok=True)
    (area / ".slot").write_text("# area\n")
    dest = area / canon.name
    subprocess.run(["git", "clone", "-q", *options, str(canon), str(dest)],
                   check=True, capture_output=True)
    g(dest, "remote", "rename", "origin", "local")
    return dest


@pytest.fixture
def canon(root) -> Path:
    return init(root / "fam" / "engine")


@pytest.fixture
def slot(root, canon) -> Path:
    """A slot with a notes store at its root and one shared clone on a branch."""
    area = root / "fam" / "slots" / "7"
    clone = make_clone(canon, area, "--shared")
    g(clone, "checkout", "-q", "-b", "feat")
    commit(clone, "a.txt")
    init(area)
    NotesStore(area).ensure()
    return area


# --- notes, in the three layouts they exist in ---

def test_a_commit_in_the_notes_of_a_slot_is_backed_up(slot):
    tip = commit(slot / ".notes", "WORK-NOTES.md")
    assert ab.run() == []
    assert held("refs/areas/fam/slots/7/notes/tip") == tip


def test_a_commit_in_the_notes_of_a_permanent_clone_is_backed_up(root, canon):
    clone = make_clone(canon, root / "fam" / "clone" / "engine", "--shared")
    NotesStore(clone).ensure()
    tip = commit(clone / ".notes", "WORK-NOTES.md")
    assert ab.run() == []
    assert held("refs/areas/fam/clone/engine/engine/notes/tip") == tip


@pytest.mark.parametrize("where", ["fam/solo", "solo"])
def test_a_commit_in_the_notes_of_a_single_repo_is_backed_up(root, where):
    repo = init(root / where)
    NotesStore(repo).ensure()
    tip = commit(repo / ".notes", "WORK-NOTES.md")
    assert ab.run() == []
    assert held(f"refs/areas/{where}/notes/tip") == tip


def test_a_notes_folder_that_is_a_repo_of_its_own_is_backed_up(root):
    repo = init(root / "fam" / "solo")
    tip = commit(init(repo / ".notes"), "WORK-NOTES.md")
    assert ab.run() == []
    assert held("refs/areas/fam/solo/%2Enotes/main/tip") == tip


# --- what is and is not collected ---

def test_every_branch_of_every_repo_in_a_slot_is_collected(slot, canon):
    clone = slot / "engine"
    g(clone, "branch", "fix/with/slashes")
    init(slot / "wksp")
    assert ab.run() == []
    for ref in ("engine/feat", "engine/main", "engine/fix%2Fwith%2Fslashes", "wksp/main"):
        assert held(f"refs/areas/fam/slots/7/{ref}/tip"), ref


def test_a_canonical_repo_gives_its_notes_and_lifecycle_branches_only(root, canon):
    NotesStore(canon).ensure()
    g(canon, "branch", "old-and-huge")
    g(canon, "branch", "issue-1")
    g(canon, "update-ref", "refs/soredium/base/issue-1", "main")
    ab.run()
    names = g(ab.store_path(), "for-each-ref", "--format=%(refname)", "refs/areas").splitlines()
    assert names == ["refs/areas/fam/engine/issue-1/tip", "refs/areas/fam/engine/notes/tip"]


def test_the_attic_is_not_an_area(root, slot):
    (root / "fam" / "slots" / "attic").mkdir()
    slot.rename(root / "fam" / "slots" / "attic" / "7")
    assert not [s for s in ab.all_sources() if "attic" in s.name]


def test_collecting_changes_nothing_in_the_area(slot):
    def snapshot():
        return {p: p.read_bytes() for p in sorted(slot.rglob("*")) if p.is_file()}
    before = snapshot()
    ab.run()
    ab.missing(ab.all_sources())
    assert snapshot() == before


# --- names ---

AWKWARD = [".notes", "notes", "tip", "%74ip", "a..b", "a.lock", "a.", "a~b", "@", "a b", "é",
           "x%2Fy", "a:b", "-dash"]


def test_awkward_names_give_valid_refs_that_never_collide(tmp_path):
    refs = [f"refs/areas/{ab.encode(one)}/{ab.encode(two)}/tip" for one in AWKWARD for two in AWKWARD]
    assert len({r.lower() for r in refs}) == len(refs)
    for name in AWKWARD:
        ref = f"refs/areas/{ab.encode(name)}/tip"
        assert subprocess.run(["git", "check-ref-format", ref]).returncode == 0, ref


def test_two_stores_never_share_a_ref_even_when_path_and_branch_read_the_same(root):
    """solo with branch "x/notes", and solo/x with branch "notes"."""
    outer, inner = init(root / "solo"), init(root / "solo" / "x")
    g(outer, "update-ref", "refs/soredium/base/x/notes", "main")
    g(outer, "branch", "x/notes")
    NotesStore(inner).ensure()
    a, b = (next(s for s in ab.all_sources() if s.name == n) for n in ("solo", "solo/x"))
    assert ab.ref_for(a, "x/notes") != ab.ref_for(b, "notes")
    assert ab.run() == []


def test_a_branch_named_tip_does_not_block_its_neighbours(slot):
    g(slot / "engine", "branch", "tip")
    g(slot, "branch", "engine")
    assert ab.run() == []
    assert ab.missing(ab.all_sources()) == []


# --- nothing that was collected is lost ---

def _prune(store: Path) -> None:
    g(store, "gc", "-q", "--prune=now")


def test_a_deleted_branch_stays(slot):
    clone = slot / "engine"
    tip = g(clone, "rev-parse", "feat")
    ab.run()
    g(clone, "checkout", "-q", "main")
    g(clone, "branch", "-D", "feat")
    assert ab.run() == []
    _prune(ab.store_path())
    assert held("refs/areas/fam/slots/7/engine/feat/tip") == tip


def test_the_old_tip_of_a_rewritten_branch_stays_recoverable(slot):
    clone = slot / "engine"
    old = g(clone, "rev-parse", "feat")
    ab.run()
    g(clone, "commit", "-q", "--amend", "-m", "reworded")
    assert ab.run() == []
    store, ref = ab.store_path(), "refs/areas/fam/slots/7/engine/feat/tip"
    g(store, "reflog", "expire", "--all")           # with the store's own settings
    _prune(store)
    assert held(ref) == g(clone, "rev-parse", "feat")
    assert old in g(store, "log", "-g", "--format=%H", ref).splitlines()
    assert g(store, "cat-file", "-t", old) == "commit"


def test_a_slot_that_is_gone_stays_in_the_store(slot, tmp_path):
    tip = g(slot / "engine", "rev-parse", "feat")
    ab.run()
    slot.rename(tmp_path / "gone")
    assert ab.run() == []
    assert held("refs/areas/fam/slots/7/engine/feat/tip") == tip


def test_the_store_does_not_depend_on_the_repos_it_copied(slot, canon, tmp_path):
    """Slot clones borrow objects from canonical; the store must own its own."""
    ab.run()
    (canon / ".git" / "objects").rename(tmp_path / "lost")
    assert g(ab.store_path(), "fsck", "--full", "--connectivity-only") is not None
    assert g(ab.store_path(), "log", "--format=%s", "refs/areas/fam/slots/7/engine/feat/tip")


# --- a failure is never taken for a success ---

def test_a_shallow_clone_is_reported_although_git_says_success(root, canon):
    commit(canon, "one.txt")
    commit(canon, "two.txt")
    area = root / "fam" / "slots" / "8"
    area.mkdir(parents=True)
    (area / ".slot").write_text("# 8\n")
    subprocess.run(["git", "clone", "-q", "--depth=1", f"file://{canon}", str(area / "engine")],
                   check=True, capture_output=True)
    problems = ab.run()
    assert [(p.source, p.branch) for p in problems] == [("fam/slots/8/engine", "main")]
    assert "shallow" in problems[0].detail


def test_one_broken_branch_does_not_stop_the_others(slot):
    clone = slot / "engine"
    g(clone, "checkout", "-q", "-b", "broken")
    bad = commit(clone, "b.txt")
    g(clone, "checkout", "-q", "feat")
    (clone / ".git" / "objects" / bad[:2] / bad[2:]).unlink()

    problems = ab.run()

    assert [p.branch for p in problems] == ["broken"]
    assert held("refs/areas/fam/slots/7/engine/feat/tip") == g(clone, "rev-parse", "feat")


def test_a_damaged_branch_is_reported_although_git_leaves_it_out(slot):
    commit(slot, "a.txt")
    (slot / ".git" / "refs" / "heads" / "hurt").write_text("")
    sources = ab.sources_of(slot)
    assert [p.branch for p in ab.collect(sources)] == ["hurt"]
    assert [p.branch for p in ab.missing(sources)] == ["hurt"]


def test_one_repo_that_does_not_answer_does_not_stop_the_run(slot, root, monkeypatch):
    other = init(root / "fam" / "slots" / "8" / "other")
    (other.parent / ".slot").write_text("# area\n")
    real = ab.git
    def git(repo, *args, **options):
        if Path(repo) == slot and "for-each-ref" in args:
            raise subprocess.TimeoutExpired("git", 30)
        return real(repo, *args, **options)
    monkeypatch.setattr(ab, "git", git)
    [problem] = ab.run()
    assert problem.source.endswith(slot.name) and "30 seconds" in problem.detail
    assert ab.is_current()
    assert held(ab.ref_for(ab.Source(other, ab._name_of(other), "8", False), "main"))


@pytest.mark.parametrize("kind", ["slots", "worktrees", "clone"])
def test_an_area_that_lost_its_slot_file_is_still_collected(root, canon, kind):
    repo = make_clone(canon, root / "fam" / kind / "9")
    (repo.parent / ".slot").unlink()
    g(repo, "checkout", "-q", "-b", "issue-9-x")
    tip = commit(repo, "a.txt")
    source = ab.Source(repo, ab._name_of(repo), "9", False)
    assert source in ab.all_sources() and source in ab.sources_of(repo)
    ab.collect(ab.sources_of(repo))
    assert held(ab.ref_for(source, "issue-9-x")) == tip


def test_a_repo_that_cannot_be_read_is_reported(slot):
    (slot / "engine" / ".git" / "HEAD").write_text("rubbish\n")
    problems = ab.run()
    assert [p.source for p in problems] == ["fam/slots/7/engine"]
    assert held("refs/areas/fam/slots/7/notes/tip")


def test_missing_compares_and_changes_nothing(slot):
    assert {p.branch for p in ab.missing(ab.all_sources())} == {"feat", "main", "notes"}
    assert not ab.store_path().exists()
    ab.run()
    commit(slot / "engine", "later.txt")
    behind = ab.missing(ab.all_sources())
    assert [(p.branch, p.detail) for p in behind] == [("feat", "the copy is out of date")]


def test_notes_without_backup_names_only_notes(slot):
    assert [p.source for p in ab.notes_without_backup()] == ["fam/slots/7"]
    ab.run()
    assert ab.notes_without_backup() == []


def test_canonical_sync_status_names_notes_without_a_backup(slot, canon, capsys):
    assert cs.main(["status", str(canon)]) == 0
    assert "notes not backed up: fam/slots/7" in capsys.readouterr().out
    ab.run()
    cs.main(["status", str(canon)])
    assert "not backed up" not in capsys.readouterr().out


# --- the copy on the fork ---

@pytest.fixture
def fork(tmp_path, canon) -> Path:
    blessed, mirror = bare(tmp_path / "blessed.git"), bare(tmp_path / "fork.git")
    g(canon, "remote", "add", "origin", str(blessed))
    g(canon, "remote", "add", "fork", str(mirror))
    ab.send_to(tmp_path.name)
    return mirror


def _refs(repo: Path) -> list[str]:
    return g(repo, "for-each-ref", "--format=%(refname)").splitlines()


def test_code_goes_to_the_fork_and_notes_never_do(slot, fork, tmp_path):
    NotesStore(slot / "engine").ensure()
    workspace = make_clone(init(slot.parents[1] / "wsp-engine"), slot, "--shared")
    g(slot.parents[1] / "wsp-engine", "remote", "add", "origin", str(tmp_path / "blessed.git"))
    g(slot.parents[1] / "wsp-engine", "remote", "add", "fork", str(fork))
    commit(workspace, "queue.md")

    assert ab.run() == []

    assert _refs(fork) == ["refs/backup/7/feat"]
    assert g(fork, "rev-parse", "refs/backup/7/feat") == g(slot / "engine", "rev-parse", "feat")
    assert _refs(tmp_path / "blessed.git") == []


@pytest.mark.parametrize("owner", ["", "someone-else"])
def test_nothing_is_sent_to_a_repo_of_any_other_owner(slot, fork, owner):
    g(ab.store_path(), "config", "--unset", "soredium.sendTo")
    if owner:
        ab.send_to(owner)
    assert ab.run() == []
    assert _refs(fork) == []
    assert held("refs/areas/fam/slots/7/engine/feat/tip")


def test_a_backup_remote_set_to_the_shared_repo_is_still_refused(slot, canon, fork):
    """The remote's name and the repo's own settings do not decide; the owner does."""
    shared = bare(fork.parent / "casehubio" / "engine.git")
    g(canon, "remote", "set-url", "fork", str(shared))
    g(canon, "config", "soredium.backupRemote", "fork")
    assert ab.run() == []
    assert _refs(shared) == []


@pytest.mark.parametrize("url,owner", [
    ("https://github.com/me/engine.git", "me"), ("https://tok@github.com/Me/engine", "me"),
    ("git@github.com:me/engine.git", "me"), ("ssh://git@github.com/me/engine.git/", "me"),
    ("https://github.com/org/me.git", "org"), ("https://me@github.com/org/engine.git", "org"),
    ("engine", "")])
def test_the_owner_is_read_from_the_url(url, owner):
    assert ab._owner(url) == owner


def test_a_branch_is_sent_once_and_again_when_it_moves(slot, fork):
    ab.run()
    assert ab.outgoing(ab.all_sources()) == []
    g(slot / "engine", "commit", "-q", "--amend", "-m", "reworded")
    ab.collect(ab.all_sources())
    assert [i.branch for i in ab.outgoing(ab.all_sources())] == ["feat"]
    assert ab.run() == []
    assert g(fork, "rev-parse", "refs/backup/7/feat") == g(slot / "engine", "rev-parse", "feat")


def test_a_repo_without_a_fork_is_sent_nowhere(slot, canon, tmp_path):
    only = bare(tmp_path / "only.git")
    g(canon, "remote", "add", "origin", str(only))
    assert ab.run() == []
    assert _refs(only) == []


def test_a_fork_that_refuses_is_reported_and_tried_again(slot, fork, canon):
    g(canon, "remote", "set-url", "fork", str(fork.parent / "gone.git"))
    problems = ab.run()
    assert [(p.branch, p.detail.split(":")[0]) for p in problems] == [("feat", "not copied to the fork")]
    assert held("refs/areas/fam/slots/7/engine/feat/tip")       # on disk regardless
    g(canon, "remote", "set-url", "fork", str(fork))
    assert ab.run() == []
    assert _refs(fork) == ["refs/backup/7/feat"]


def test_one_branch_the_fork_refuses_does_not_hold_back_the_others(slot, fork):
    """GitHub refuses a whole push when one branch in it holds a secret."""
    g(slot / "engine", "checkout", "-q", "-b", "secret")
    commit(slot / "engine", "key.txt")
    hook = fork / "hooks" / "pre-receive"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\nif grep -q secret; then echo blocked >&2; exit 1; fi\n")
    hook.chmod(0o755)

    problems = ab.run()

    assert [p.branch for p in problems] == ["secret"]
    assert "blocked" in problems[0].detail
    assert _refs(fork) == ["refs/backup/7/feat"]


def test_credentials_are_never_printed():
    assert ab._plain("fatal: https://me:secret@github.com/x refused") == \
        "fatal: https://github.com/x refused"


# --- what a work command says ---

def test_report_is_silent_when_all_is_well_and_includes_work_just_done(slot):
    ab.run()
    tip = commit(slot / "engine", "new.txt")
    assert ab.report(slot / "engine") == []
    assert held("refs/areas/fam/slots/7/engine/feat/tip") == tip


def test_report_says_when_the_timer_never_ran(slot):
    assert ab.report(slot)[0].startswith("BACKUP_NOT_RUNNING=")


def test_report_says_when_the_timer_stopped(slot):
    ab.run()
    record = ab.store_path() / ab.LAST_RUN
    old = json.loads(record.read_text())
    old["finished"] = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    record.write_text(json.dumps(old))
    assert ab.report(slot)[0].startswith("BACKUP_NOT_RUNNING=the backup timer last finished")


def test_report_names_a_failure_in_another_area_until_it_is_repaired(root, slot, canon):
    other = make_clone(canon, root / "fam" / "slots" / "9", "--shared")
    head = (other / ".git" / "HEAD").read_text()
    (other / ".git" / "HEAD").write_text("rubbish\n")
    ab.run()
    assert ab.report(slot)[0].startswith("BACKUP_MISSING=fam/slots/9/engine reason=")
    (other / ".git" / "HEAD").write_text(head)
    ab.run()
    assert ab.report(slot) == []


def test_work_prints_the_report_on_a_first_call_only(slot):
    import work
    args = {"command": "continue", "workspace": str(slot), "project": str(slot / "engine")}
    assert any(line.startswith("BACKUP_NOT_RUNNING=") for line in work.backup_lines(args))
    assert work.backup_lines({**args, "step_done": "x"}) == []


def test_a_broken_backup_never_stops_the_command(slot, monkeypatch):
    import work
    monkeypatch.setattr(ab, "report", lambda *a: 1 / 0)
    lines = work.backup_lines({"command": "continue", "workspace": str(slot), "project": str(slot)})
    assert lines == ["WARN=backups_not_checked detail=division by zero"]


# --- command line and timer ---

def test_command_line(slot):
    def call(*args):
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)
    assert call("status").returncode == 1
    done = call("collect", str(slot / "engine"))
    assert done.returncode == 0 and "COLLECTED=2 repos" in done.stdout
    assert call("run", "offsite=no").returncode == 0
    assert call("status").returncode == 0
    assert call("collect", str(slot.parents[3])).returncode == 1
    assert "SEND_TO=nobody" in call("offsite").stdout
    assert call("send-to", "me").returncode == 0
    assert "SEND_TO=me" in call("offsite").stdout
    assert call("nonsense").returncode == 2


def test_the_timer_runs_the_installed_script_every_ten_minutes(tmp_path, monkeypatch, root):
    monkeypatch.setattr(ab.sys, "platform", "darwin")
    monkeypatch.setattr(ab.Path, "home", lambda: tmp_path)
    calls = []
    monkeypatch.setattr(ab, "_launchctl", lambda *a: calls.append(a) or
                        subprocess.CompletedProcess(a, 0, "", ""))
    assert ab.timer("install") == 1                     # nothing installed to run yet
    assert calls == []
    script = tmp_path / ".claude" / "skills" / "project" / "area_backup.py"
    script.parent.mkdir(parents=True)
    script.write_text("")
    assert ab.timer("install") == 0
    written = plistlib.loads(ab._timer_file().read_bytes())
    assert written["ProgramArguments"][1:] == [str(script), "run"]
    assert written["StartInterval"] == 600
    assert [c[0] for c in calls] == ["bootout", "bootstrap", "print"]


def test_a_changed_set_of_problems_is_recorded_once(slot, monkeypatch):
    import worktrace
    seen = []
    monkeypatch.setattr(worktrace, "record", lambda action, /, **d: seen.append((action, d["outcome"])))
    head = (slot / "engine" / ".git" / "HEAD").read_text()
    (slot / "engine" / ".git" / "HEAD").write_text("rubbish\n")
    ab.run()
    ab.run()
    (slot / "engine" / ".git" / "HEAD").write_text(head)
    ab.run()
    assert seen == [("area-backup", "failed"), ("area-backup", "recovered")]


# --- before a clone is deleted or archived ---

def _second_repo(root: Path, slot: Path) -> Path:
    clone = make_clone(init(root / "fam" / "extra"), slot, "--shared")
    (slot / ".slot").write_text("# Slot 7\n\n## Repos\n- engine (primary)\n- extra\n")
    return clone


def test_a_repo_leaving_a_slot_is_collected_first(root, slot):
    sys.path.insert(0, str(SCRIPT.parent.parent / "work-slot"))
    import slot_lifecycle
    clone = _second_repo(root, slot)
    tip = commit(clone, "late.txt")
    slot_lifecycle.remove_repo(root / "fam", 7, "extra")
    assert not clone.exists()
    assert held("refs/areas/fam/slots/7/extra/main/tip") == tip


def test_a_repo_that_cannot_be_copied_is_not_removed(root, slot, monkeypatch, capsys):
    sys.path.insert(0, str(SCRIPT.parent.parent / "work-slot"))
    import slot_lifecycle
    clone = _second_repo(root, slot)
    monkeypatch.setattr(ab, "_fetch", lambda *a: "disk full")
    with pytest.raises(SystemExit):
        slot_lifecycle.remove_repo(root / "fam", 7, "extra")
    assert clone.exists()
    out = capsys.readouterr().out
    assert "ERROR=not_backed_up repo=extra" in out and "disk full" in out


def test_a_slot_is_collected_before_it_is_archived(root, slot):
    sys.path.insert(0, str(SCRIPT.parent.parent / "work-slot"))
    import slot_lifecycle
    tip = commit(slot / "engine", "late.txt")
    slot_lifecycle.remove_slot(root / "fam", 7, force=True)
    assert not slot.exists()
    assert held("refs/areas/fam/slots/7/engine/feat/tip") == tip
