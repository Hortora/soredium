"""Tests for scripts/audit_stamps.py — stamped branch audit (#679)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).parent.parent / "project"))

from audit_stamps import audit


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args],
                          capture_output=True, text=True, check=True)


def _init_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-b", "main", "--template=")
    (path / ".git" / "hooks").mkdir(exist_ok=True)
    _git(path, "commit", "--allow-empty", "-m", "init")
    return path


def _branch_with_work(repo: Path, name: str, filename: str, content: str) -> None:
    _git(repo, "checkout", "-b", name)
    (repo / filename).write_text(content)
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", f"feat: {name}")


def _hand_stamp(repo: Path, branch: str) -> None:
    """Stamp a branch by hand without landing its content."""
    _git(repo, "checkout", branch)
    _git(repo, "commit", "--allow-empty",
         "-m", "chore: branch closed — landed as fake on main")
    _git(repo, "checkout", "main")


def _land_and_stamp(repo: Path, branch: str) -> None:
    """Land content on main, then stamp the branch."""
    _git(repo, "checkout", "main")
    _git(repo, "merge", "--ff-only", branch)
    _git(repo, "checkout", branch)
    _git(repo, "commit", "--allow-empty",
         "-m", "chore: branch closed — landed as real on main")
    _git(repo, "checkout", "main")


class TestAudit:

    def test_properly_landed_branch_reports_ok(self, tmp_path):
        repo = _init_repo(tmp_path / "repo")
        _branch_with_work(repo, "b1", "a.txt", "a")
        _land_and_stamp(repo, "b1")

        results, summary = audit(repo)

        assert summary["total"] == 1
        assert summary["ok"] == 1
        assert summary["not_landed"] == 0
        assert results[0]["status"] == "ok"

    def test_hand_stamped_unlanded_branch_reports_not_landed(self, tmp_path):
        repo = _init_repo(tmp_path / "repo")
        _branch_with_work(repo, "b1", "a.txt", "a")
        _hand_stamp(repo, "b1")

        results, summary = audit(repo)

        assert summary["not_landed"] == 1
        assert results[0]["status"] == "NOT_LANDED"
        assert "a.txt" in results[0].get("missing", [])

    def test_rebased_landing_passes(self, tmp_path):
        repo = _init_repo(tmp_path / "repo")
        _branch_with_work(repo, "b1", "a.txt", "content")
        _git(repo, "checkout", "main")
        (repo / "other.txt").write_text("x")
        _git(repo, "add", ".")
        _git(repo, "commit", "-m", "feat: other work")
        _git(repo, "checkout", "b1")
        _git(repo, "rebase", "main")
        _git(repo, "checkout", "main")
        _git(repo, "merge", "--ff-only", "b1")
        _git(repo, "checkout", "b1")
        _git(repo, "commit", "--allow-empty",
             "-m", "chore: branch closed — landed as rebased on main")
        _git(repo, "checkout", "main")

        results, summary = audit(repo)

        assert summary["ok"] == 1
        assert results[0]["status"] == "ok"

    def test_squashed_landing_passes(self, tmp_path):
        repo = _init_repo(tmp_path / "repo")
        _git(repo, "checkout", "-b", "b1")
        (repo / "a.txt").write_text("first")
        _git(repo, "add", ".")
        _git(repo, "commit", "-m", "feat: first")
        (repo / "a.txt").write_text("second")
        _git(repo, "add", ".")
        _git(repo, "commit", "-m", "feat: second")
        _git(repo, "checkout", "main")
        _git(repo, "merge", "--squash", "b1")
        _git(repo, "commit", "-m", "feat: squashed b1")
        _git(repo, "checkout", "b1")
        _git(repo, "commit", "--allow-empty",
             "-m", "chore: branch closed — landed as squashed on main")
        _git(repo, "checkout", "main")

        results, summary = audit(repo)

        assert summary["ok"] == 1
        assert results[0]["status"] == "ok"

    def test_mixed_branches(self, tmp_path):
        repo = _init_repo(tmp_path / "repo")
        _branch_with_work(repo, "good", "good.txt", "g")
        _land_and_stamp(repo, "good")
        _branch_with_work(repo, "bad", "bad.txt", "b")
        _hand_stamp(repo, "bad")

        results, summary = audit(repo)

        assert summary["total"] == 2
        assert summary["ok"] == 1
        assert summary["not_landed"] == 1
        by_branch = {r["branch"]: r for r in results}
        assert by_branch["good"]["status"] == "ok"
        assert by_branch["bad"]["status"] == "NOT_LANDED"

    def test_landed_then_dropped_from_base_reports_not_landed(self, tmp_path):
        """#679: work that was landed then removed from main by a rebase
        that excluded it is reported as not landed."""
        repo = _init_repo(tmp_path / "repo")
        init_sha = _git(repo, "rev-parse", "main").stdout.strip()
        _branch_with_work(repo, "b1", "a.txt", "landed-content")
        _land_and_stamp(repo, "b1")
        _git(repo, "checkout", "main")
        _git(repo, "reset", "--hard", init_sha)
        (repo / "other.txt").write_text("divergent")
        _git(repo, "add", ".")
        _git(repo, "commit", "-m", "feat: divergent main")

        results, summary = audit(repo)

        assert summary["not_landed"] == 1, (
            f"expected dropped work to be reported, got: {results}")
        assert results[0]["status"] == "NOT_LANDED"

    def test_unstamped_branch_is_not_audited(self, tmp_path):
        repo = _init_repo(tmp_path / "repo")
        _branch_with_work(repo, "b1", "a.txt", "a")
        _git(repo, "checkout", "main")

        results, summary = audit(repo)

        assert summary["total"] == 0
