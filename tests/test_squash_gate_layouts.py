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
