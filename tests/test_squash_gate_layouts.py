"""No branch lands with unreviewed commits, whatever the layout (#735).

Landing Rule 4 was checked by a pipeline step that skipped "the workspace". In a
permanent clone or a single repo the workspace is the project, so nothing was
checked and `wip:` commits were published. The ceremony itself now refuses.
"""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
for sub in ("project", "work-slot", "work-end"):
    sys.path.insert(0, str(ROOT / sub))

import auto_squash  # noqa: E402
import branch_base  # noqa: E402
import close as ceremony  # noqa: E402
import scope  # noqa: E402
import squash_marker  # noqa: E402

BRANCH = "issue-1-x"
PLAN = ("# Work Plan — s\n\n## State\nstatus: active\nissue-repo: o/r\n\n"
        f"## Queue\n- [ ] o/r#1 — One ← done on {BRANCH}\n")


def g(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def commit(repo: Path, name: str, subject: str) -> str:
    (repo / name).write_text(name)
    g(repo, "add", name)
    g(repo, "commit", "-q", "-m", subject)
    return g(repo, "rev-parse", "HEAD")


def new_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    g(path, "init", "-q", "-b", "main")
    commit(path, "README.md", "init")
    return path


def work_on(repo: Path, *subjects: str, branch: str = BRANCH, parent: str = "") -> None:
    start = g(repo, "rev-parse", "HEAD")
    g(repo, "checkout", "-q", "-b", branch)
    branch_base.record(repo, branch, start, parent)
    for i, subject in enumerate(subjects):
        commit(repo, f"{branch}-{i}.txt", subject)


def single_repo(tmp_path: Path) -> tuple[Path, Path, Path]:
    """One repo that is its own workspace. Returns (workspace, code repo, canonical)."""
    repo = new_repo(tmp_path / "family" / "r")
    (repo / ".git" / "info" / "exclude").write_text(".notes\n.work-progress\n")
    g(repo, "worktree", "add", "-q", "--orphan", "-b", "notes", str(repo / ".notes"))
    (repo / ".notes" / ".plan").write_text(PLAN)
    g(repo / ".notes", "add", ".plan")
    g(repo / ".notes", "commit", "-q", "-m", "plan")
    return repo, repo, repo


def clone_of(tmp_path: Path, area: str, *names: str) -> tuple[Path, list[Path]]:
    """A slot-shaped area of clones with its queue at the root."""
    root = tmp_path / "family" / area
    root.mkdir(parents=True)
    clones = []
    for name in names:
        canonical = new_repo(tmp_path / "family" / name)
        subprocess.run(["git", "clone", "-q", "-o", "local", str(canonical), str(root / name)],
                       check=True, capture_output=True)
        clones.append(root / name)
    (root / ".slot").write_text("# Slot\n\n## Repos\n" + "".join(f"- {n}\n" for n in names))
    (root / ".plan-root").touch()
    (root / ".plan").write_text(PLAN)
    return root, clones


def permanent_clone(tmp_path: Path) -> tuple[Path, Path, Path]:
    root, [clone] = clone_of(tmp_path, "clone/r", "r")
    (root / ".permanent").touch()
    return clone, clone, tmp_path / "family" / "r"


def slot(tmp_path: Path) -> tuple[Path, Path, Path]:
    """The session stands in `a`; the work is in `b`."""
    _, [a, b] = clone_of(tmp_path, "slots/1", "a", "b")
    return a, b, tmp_path / "family" / "b"


def slot_standing_in_the_repo(tmp_path: Path) -> tuple[Path, Path, Path]:
    _, [a, _] = clone_of(tmp_path, "slots/1", "a", "b")
    return a, a, tmp_path / "family" / "a"


LAYOUTS = [single_repo, permanent_clone, slot, slot_standing_in_the_repo]


@pytest.fixture(params=LAYOUTS, ids=lambda f: f.__name__)
def area(request, tmp_path):
    return request.param(tmp_path)


class TestEveryLayout:
    def test_unreviewed_commits_do_not_land(self, area):
        workspace, repo, canonical = area
        work_on(repo, "feat: a", "fix: b")
        before = g(canonical, "rev-parse", "main")
        result = ceremony.close(workspace, land_active=False)
        assert not result.success
        assert [BRANCH in line for line in result.squash_review] == [True], result.errors
        assert g(canonical, "rev-parse", "main") == before

    def test_reviewed_commits_land(self, area):
        workspace, repo, canonical = area
        work_on(repo, "feat: a", "fix: b")
        squash_marker.mark(repo, BRANCH)
        result = ceremony.close(workspace, land_active=False)
        assert result.success, (result.errors, result.squash_review)
        assert g(canonical, "log", "--format=%s", "-2", "main").splitlines() == ["fix: b", "feat: a"]
        assert list(result.landed) == [repo.name]

    def test_the_pipeline_step_sees_it_before_landing(self, area):
        workspace, repo, _ = area
        work_on(repo, "feat: a", "fix: b")
        code, lines = scope.squash_review(workspace)
        assert code == 2 and "ERROR=squash_review_needed" in lines

    def test_the_automatic_squash_runs_there(self, area):
        workspace, repo, _ = area
        work_on(repo, "feat: a", "wip: b", "wip: c")
        _, lines = scope.auto_squash(workspace)
        assert lines[0].startswith("AUTO_SQUASH=" + repo.name)
        assert g(repo, "log", "--format=%s", f"main..{BRANCH}") == "feat: a"


class TestLandStep:
    def test_it_names_the_branches_that_need_review(self, tmp_path):
        workspace, repo, _ = permanent_clone(tmp_path)
        work_on(repo, "feat: a", "fix: b")
        code, lines = scope.land(workspace)
        assert code != 0 and "ERROR=squash_review_needed" in lines
        assert any(BRANCH in line for line in lines if line.startswith("DETAIL="))


class TestRetry:
    def test_a_review_survives_the_ceremonys_own_rewrite(self, tmp_path, monkeypatch):
        """Landing rebases the branch. Failing after that must not ask for a second review."""
        workspace, repo, canonical = permanent_clone(tmp_path)
        work_on(repo, "feat: a", "fix: b")
        squash_marker.mark(repo, BRANCH)
        commit(canonical, "other.txt", "feat: someone else")
        reviewed = g(repo, "rev-parse", BRANCH)

        monkeypatch.setattr(ceremony, "land_targets", _rebase_then_fail(ceremony.land_targets))
        with pytest.raises(RuntimeError, match="stopped after the rebase"):
            ceremony.close(workspace, land_active=False)
        assert g(repo, "rev-parse", BRANCH) != reviewed
        monkeypatch.undo()

        result = ceremony.close(workspace, land_active=False)
        assert result.success, (result.errors, result.squash_review)

    def test_a_commit_made_after_the_review_still_needs_one(self, tmp_path):
        workspace, repo, _ = permanent_clone(tmp_path)
        work_on(repo, "feat: a", "fix: b")
        squash_marker.mark(repo, BRANCH)
        commit(repo, "late.txt", "feat: late")
        assert ceremony.close(workspace, land_active=False).squash_review


def _rebase_then_fail(_real):
    def land(targets):
        import canonical_sync
        for target in targets:
            canonical_sync.rebase(target.repo, target.branch)
        raise RuntimeError("stopped after the rebase")
    return land


class TestAutomaticSquashOnAStack:
    def stacked(self, tmp_path, *subjects):
        repo = new_repo(tmp_path / "r")
        work_on(repo, "fix: item one", branch="one")
        self.parent_tip = g(repo, "rev-parse", "one")
        work_on(repo, *subjects, branch="two", parent="one")
        return repo

    def test_it_squashes_only_the_branchs_own_commits(self, tmp_path):
        repo = self.stacked(tmp_path, "feat: item two", "wip: x")
        auto_squash.squash_trivial(repo, "two", "main")
        assert g(repo, "log", "--format=%s", "main..two").splitlines() == \
            ["feat: item two", "fix: item one"]
        assert g(repo, "rev-parse", "two~1") == self.parent_tip
        assert squash_marker.review_status(repo, "two", "main") is None

    def test_the_parents_commit_does_not_name_the_childs_work(self, tmp_path):
        repo = self.stacked(tmp_path, "wip: x", "wip: y")
        assert not auto_squash.classify_branch(repo, "two", "main").trivial


class TestTheMessageIsKeptWhole:
    def test_body_and_issue_reference_survive(self, tmp_path):
        repo = new_repo(tmp_path / "r")
        work_on(repo, "feat: a\n\nWhy it matters.\n\nRefs o/r#1", "wip: b")
        auto_squash.squash_trivial(repo, BRANCH, "main")
        assert g(repo, "log", "-1", "--format=%B", BRANCH).splitlines()[-1] == "Refs o/r#1"


class TestAllWip:
    def test_it_goes_to_review_because_no_subject_says_what_changed(self, tmp_path):
        repo = new_repo(tmp_path / "r")
        work_on(repo, "wip: a", "wip: b")
        before = g(repo, "rev-parse", BRANCH)
        assert not auto_squash.classify_branch(repo, BRANCH, "main").trivial
        auto_squash.squash_trivial(repo, BRANCH, "main")
        assert g(repo, "rev-parse", BRANCH) == before


def two_done(area_root: Path) -> None:
    (area_root / ".plan").write_text(
        "# Work Plan — s\n\n## State\nstatus: active\nissue-repo: o/r\n\n"
        "## Queue\n- [ ] o/r#1 — One ← done on one\n- [ ] o/r#2 — Two ← done on two\n")


class TestARebasedBranch:
    """Rebasing puts other people's commits between the recorded start and the branch."""

    def rebased(self, tmp_path, *subjects):
        workspace, repo, canonical = permanent_clone(tmp_path)
        work_on(repo, *subjects)
        commit(canonical, "other.txt", "wip: someone else's")
        commit(canonical, "other2.txt", "fix: someone else's too")
        g(repo, "fetch", "-q", "local")
        g(repo, "rebase", "-q", "local/main")
        return workspace, repo

    def test_the_automatic_squash_leaves_their_commits_alone(self, tmp_path):
        workspace, repo = self.rebased(tmp_path, "feat: mine", "wip: mine")
        scope.auto_squash(workspace)
        assert g(repo, "log", "--format=%s", f"local/main..{BRANCH}") == "feat: mine"
        assert g(repo, "rev-parse", f"{BRANCH}~1") == g(repo, "rev-parse", "local/main")

    def test_one_commit_needs_no_review_for_their_commits(self, tmp_path):
        _, repo = self.rebased(tmp_path, "feat: mine")
        assert squash_marker.review_status(repo, BRANCH, "main") is None

    def test_a_stacked_branch_still_starts_at_its_parent(self, tmp_path):
        repo = new_repo(tmp_path / "r")
        work_on(repo, "feat: one", branch="one")
        work_on(repo, "feat: two", branch="two", parent="one")
        assert branch_base.base_of(repo, "two", "main") == g(repo, "rev-parse", "one")


class TestAutomaticSquashLeavesDoubtToReview:
    def test_when_the_record_is_stale(self, tmp_path):
        workspace, repo, _ = permanent_clone(tmp_path)
        two_done(repo.parent)
        work_on(repo, "feat: item one", "wip: b", branch="one")
        old = g(repo, "rev-parse", "one")
        work_on(repo, "wip: two a", "wip: two b", branch="two", parent="one")
        auto_squash.squash_trivial(repo, "one", "main")
        g(repo, "rebase", "-q", "--onto", "one", old, "two")
        # The parent moves on, so no branch ends inside `two` and only the record tells.
        g(repo, "branch", "-f", "one", old)
        before = g(repo, "rev-parse", "two")
        scope.auto_squash(workspace)
        assert g(repo, "rev-parse", "two") == before

    def test_when_another_branch_ends_inside_it(self, tmp_path):
        workspace, repo, _ = permanent_clone(tmp_path)
        two_done(repo.parent)
        work_on(repo, "feat: item one", branch="one")
        work_on(repo, "wip: two a", "wip: two b", branch="two", parent="one")
        branch_base.clear(repo, "two")
        before = g(repo, "rev-parse", "two")
        scope.auto_squash(workspace)
        assert g(repo, "rev-parse", "two") == before

    def test_when_something_is_staged(self, tmp_path):
        workspace, repo, _ = permanent_clone(tmp_path)
        work_on(repo, "feat: a", "wip: b")
        (repo / "secret.txt").write_text("not committed")
        g(repo, "add", "secret.txt")
        before = g(repo, "rev-parse", BRANCH)
        _, lines = scope.auto_squash(workspace)
        assert g(repo, "rev-parse", BRANCH) == before
        assert "staged" in lines[0]

    def test_a_refused_commit_returns_to_the_branch_it_found(self, tmp_path):
        workspace, repo, _ = permanent_clone(tmp_path)
        work_on(repo, "feat: a", "wip: b")
        before = g(repo, "rev-parse", BRANCH)
        g(repo, "checkout", "-q", "main")
        hook = repo / ".git" / "hooks" / "commit-msg"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        scope.auto_squash(workspace)
        assert g(repo, "branch", "--show-current") == "main"
        assert g(repo, "rev-parse", BRANCH) == before


class TestStandingInACodeRepoOfASlot:
    def test_its_unrelated_branch_stops_the_close(self, tmp_path):
        _, [a, b] = clone_of(tmp_path, "slots/1", "a", "b")
        work_on(b, "feat: one")
        work_on(a, "wip: x", "wip: y", branch="unrelated")
        result = ceremony.close(a, land_active=False)
        assert not result.success
        assert "unrelated" in result.errors[0]


class TestAMarkedCompanion:
    def topology(self, repo):
        return [(repo, "main", "direct", None, "origin", "")]

    def test_without_a_project_it_is_still_a_workspace(self, tmp_path):
        repo = new_repo(tmp_path / "ws")
        (repo / ".workspace").touch()
        assert ceremony._is_companion_workspace(repo, repo, self.topology(repo))

    def test_one_that_is_its_own_project_is_code(self, tmp_path):
        repo = new_repo(tmp_path / "ws")
        (repo / ".workspace").touch()
        (repo / "proj").symlink_to(".")
        assert not ceremony._is_companion_workspace(repo, repo, self.topology(repo))


class TestOnlyTheReviewedCommitsAreCarried:
    def fail_with_a_late_commit(self, repo, monkeypatch, name):
        def land(targets):
            commit(repo, name, "wip: made by another session")
            raise RuntimeError("stopped")
        monkeypatch.setattr(ceremony, "land_targets", land)

    def test_a_commit_made_during_the_ceremony_is_not_blessed(self, tmp_path, monkeypatch):
        workspace, repo, _ = permanent_clone(tmp_path)
        work_on(repo, "feat: a", "fix: b")
        squash_marker.mark(repo, BRANCH)
        self.fail_with_a_late_commit(repo, monkeypatch, "late.txt")
        with pytest.raises(RuntimeError):
            ceremony.close(workspace, land_active=False)
        monkeypatch.undo()
        assert ceremony.close(workspace, land_active=False).squash_review

    def test_a_branch_that_moved_since_the_check_does_not_land(self, tmp_path, monkeypatch):
        workspace, repo, canonical = permanent_clone(tmp_path)
        work_on(repo, "feat: a", "fix: b")
        squash_marker.mark(repo, BRANCH)
        before = g(canonical, "rev-parse", "main")
        real = ceremony.canonical_sync.catch_up

        def catch_up(*args, **kwargs):
            commit(repo, "late.txt", "wip: made by another session")
            return real(*args, **kwargs)
        monkeypatch.setattr(ceremony.canonical_sync, "catch_up", catch_up)
        with pytest.raises(RuntimeError, match="changed after"):
            ceremony.close(workspace, land_active=False)
        assert g(canonical, "rev-parse", "main") == before


class TestOnlyLandedCommitsAreSteppedOver:
    """Moving the start past a commit that has not landed would drop it (#735)."""

    def test_a_commit_on_the_forks_main_has_not_landed(self, tmp_path):
        workspace, repo, _ = single_repo(tmp_path)
        for name, remote in (("up", "upstream"), ("fork", "origin")):
            subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(tmp_path / name)],
                           check=True)
            g(repo, "remote", "add", remote, str(tmp_path / name))
            g(repo, "push", "-q", remote, "main")
        work_on(repo, "feat: a", "fix: b")
        g(repo, "push", "-q", "origin", f"{BRANCH}~1:main")
        g(repo, "checkout", "-q", "main")
        commit(repo, "up.txt", "feat: upstream moved")
        g(repo, "push", "-q", "upstream", "main")
        g(repo, "checkout", "-q", BRANCH)
        assert squash_marker.review_status(repo, BRANCH, "main")
        squash_marker.mark(repo, BRANCH)
        assert ceremony.close(workspace, land_active=False).success
        assert "feat: a" in g(repo, "log", "--format=%s", "main").splitlines()

    def test_a_commit_on_a_clones_own_main_has_not_landed(self, tmp_path):
        _, repo, _ = permanent_clone(tmp_path)
        start = g(repo, "rev-parse", "main")
        work_on(repo, "feat: a", "fix: b")
        g(repo, "branch", "-f", "main", f"{BRANCH}~1")
        assert branch_base.base_of(repo, BRANCH, "main") == start


class TestSeveralTargetsInOneRun:
    def test_two_items_finished_on_one_branch_land_once(self, tmp_path):
        workspace, repo, canonical = permanent_clone(tmp_path)
        (repo.parent / ".plan").write_text(PLAN + f"- [ ] o/r#2 — Two ← done on {BRANCH}\n")
        work_on(repo, "feat: a")
        commit(canonical, "other.txt", "feat: canonical moved")
        result = ceremony.close(workspace, land_active=False)
        assert result.success, result.errors
        assert result.closed_items == ["o/r#1", "o/r#2"]
        assert g(canonical, "log", "--format=%s", "main").splitlines() == \
            ["feat: a", "feat: canonical moved", "init"]


class TestOddCommits:
    def test_a_control_character_in_a_message(self, tmp_path):
        workspace, repo, _ = permanent_clone(tmp_path)
        work_on(repo, "feat: a", "fix: b\n\nbody \x1e and \x1f here")
        squash_marker.mark(repo, BRANCH)
        assert ceremony.close(workspace, land_active=False).success

    def test_an_amend_during_the_ceremony_is_not_blessed(self, tmp_path, monkeypatch):
        workspace, repo, _ = permanent_clone(tmp_path)
        work_on(repo, "feat: a", "fix: b")
        squash_marker.mark(repo, BRANCH)
        real = ceremony.canonical_sync.catch_up

        def catch_up(*args, **kwargs):
            (repo / "new.txt").write_text("unreviewed")
            g(repo, "add", "new.txt")
            g(repo, "commit", "-q", "--amend", "--no-edit")
            return real(*args, **kwargs)
        monkeypatch.setattr(ceremony.canonical_sync, "catch_up", catch_up)
        with pytest.raises(RuntimeError):
            ceremony.close(workspace, land_active=False)
        monkeypatch.undo()
        assert ceremony.close(workspace, land_active=False).squash_review


def test_an_unstaged_pipeline_file_listed_first_is_not_dirt(tmp_path):
    repo = new_repo(tmp_path / "r")
    commit(repo, "JOURNAL.md", "chore: journal")
    (repo / "JOURNAL.md").write_text("changed")
    assert not ceremony._is_dirty(repo)
