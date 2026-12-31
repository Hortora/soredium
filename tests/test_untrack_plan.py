"""Tests for scripts/untrack_plan.py — .plan untracking migration."""

import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "untrack_plan.py"


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo)] + list(args),
        capture_output=True, text=True,
    )


def _init_repo(tmp_path: Path, name: str) -> Path:
    """Create a git repo with .plan tracked on main."""
    repo = tmp_path / name
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@test.local")
    _git(repo, "config", "user.name", "Test")
    (repo / ".plan").write_text("# queue\n- [ ] item #1\n")
    _git(repo, "add", ".plan")
    _git(repo, "commit", "-q", "-m", "initial with .plan")
    return repo


def _make_slot(tmp_path: Path, slot_name: str, repo_name: str) -> tuple[Path, Path]:
    """Create a slot directory with a project repo that has .plan tracked."""
    slot = tmp_path / slot_name
    slot.mkdir(parents=True)
    (slot / ".slot").write_text("state: active\n")
    repo = _init_repo(slot, repo_name)
    return slot, repo


def _create_branch_with_plan(repo: Path, branch: str) -> None:
    """Create a branch from main that has .plan tracked."""
    _git(repo, "checkout", "-b", branch)
    (repo / ".plan").write_text(f"# queue on {branch}\n")
    _git(repo, "add", ".plan")
    _git(repo, "commit", "-q", "-m", f"update .plan on {branch}")
    _git(repo, "checkout", "main")


class TestScan:
    def test_finds_repo_with_plan_on_main(self, tmp_path: Path) -> None:
        slot, repo = _make_slot(tmp_path, "slot1", "project")
        result = subprocess.run(
            ["python3", "-I", str(SCRIPT), "scan", str(tmp_path)],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        assert str(repo) in result.stdout
        assert "main" in result.stdout

    def test_skips_notes_directory(self, tmp_path: Path) -> None:
        slot = tmp_path / "slot1"
        slot.mkdir()
        (slot / ".slot").write_text("state: active\n")
        notes = _init_repo(slot, ".notes")
        result = subprocess.run(
            ["python3", "-I", str(SCRIPT), "scan", str(tmp_path)],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        assert ".notes" not in result.stdout

    def test_skips_notes_branch(self, tmp_path: Path) -> None:
        slot, repo = _make_slot(tmp_path, "slot1", "project")
        _git(repo, "checkout", "--orphan", "notes")
        (repo / ".plan").write_text("# queue on notes\n")
        _git(repo, "add", ".plan")
        _git(repo, "commit", "-q", "-m", "queue on notes")
        _git(repo, "checkout", "main")
        result = subprocess.run(
            ["python3", "-I", str(SCRIPT), "scan", str(tmp_path)],
            capture_output=True, text=True,
        )
        # Should show main but not notes
        assert "main" in result.stdout
        lines = [l for l in result.stdout.splitlines() if "TRACKED_ON" in l]
        assert len(lines) == 1
        assert "notes" not in lines[0]

    def test_finds_feature_branches(self, tmp_path: Path) -> None:
        slot, repo = _make_slot(tmp_path, "slot1", "project")
        _create_branch_with_plan(repo, "feature-x")
        result = subprocess.run(
            ["python3", "-I", str(SCRIPT), "scan", str(tmp_path)],
            capture_output=True, text=True,
        )
        assert "feature-x" in result.stdout
        assert "main" in result.stdout

    def test_skips_attic(self, tmp_path: Path) -> None:
        attic = tmp_path / "attic" / "slot1"
        attic.mkdir(parents=True)
        (attic / ".slot").write_text("state: archived\n")
        _init_repo(attic, "project")
        result = subprocess.run(
            ["python3", "-I", str(SCRIPT), "scan", str(tmp_path)],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        assert "REPO=" not in result.stdout

    def test_no_affected_repos(self, tmp_path: Path) -> None:
        slot = tmp_path / "slot1"
        slot.mkdir()
        (slot / ".slot").write_text("state: active\n")
        repo = slot / "project"
        repo.mkdir()
        _git(repo, "init", "-q")
        _git(repo, "config", "user.email", "test@test.local")
        _git(repo, "config", "user.name", "Test")
        (repo / "README.md").write_text("# project\n")
        _git(repo, "add", "README.md")
        _git(repo, "commit", "-q", "-m", "initial")
        result = subprocess.run(
            ["python3", "-I", str(SCRIPT), "scan", str(tmp_path)],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        assert "No project repos" in result.stdout


class TestFix:
    def test_untrack_on_main(self, tmp_path: Path) -> None:
        _, repo = _make_slot(tmp_path, "slot1", "project")
        result = subprocess.run(
            ["python3", "-I", str(SCRIPT), "fix", str(repo)],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        assert "untracked .plan on main" in result.stdout
        # Verify .plan is no longer tracked
        ls = _git(repo, "ls-files", ".plan")
        assert not ls.stdout.strip()
        # Verify .gitignore contains .plan
        assert ".plan" in (repo / ".gitignore").read_text()

    def test_untrack_on_feature_branch(self, tmp_path: Path) -> None:
        _, repo = _make_slot(tmp_path, "slot1", "project")
        _create_branch_with_plan(repo, "feature-x")
        result = subprocess.run(
            ["python3", "-I", str(SCRIPT), "fix", str(repo)],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        assert "untracked .plan on feature-x" in result.stdout
        # Verify .plan not tracked on feature branch
        ls = _git(repo, "ls-tree", "--name-only", "feature-x", ".plan")
        assert ".plan" not in ls.stdout

    def test_returns_to_original_branch(self, tmp_path: Path) -> None:
        _, repo = _make_slot(tmp_path, "slot1", "project")
        _create_branch_with_plan(repo, "feature-x")
        result = subprocess.run(
            ["python3", "-I", str(SCRIPT), "fix", str(repo)],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        current = _git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        assert current == "main"

    def test_returns_to_non_main_branch(self, tmp_path: Path) -> None:
        _, repo = _make_slot(tmp_path, "slot1", "project")
        _create_branch_with_plan(repo, "feature-x")
        _git(repo, "checkout", "feature-x")
        result = subprocess.run(
            ["python3", "-I", str(SCRIPT), "fix", str(repo)],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        current = _git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        assert current == "feature-x"

    def test_dry_run_makes_no_changes(self, tmp_path: Path) -> None:
        _, repo = _make_slot(tmp_path, "slot1", "project")
        result = subprocess.run(
            ["python3", "-I", str(SCRIPT), "fix", str(repo), "--dry-run"],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        assert "WOULD" in result.stdout
        # .plan should still be tracked
        ls = _git(repo, "ls-files", ".plan")
        assert ls.stdout.strip() == ".plan"

    def test_refuses_uncommitted_changes(self, tmp_path: Path) -> None:
        _, repo = _make_slot(tmp_path, "slot1", "project")
        (repo / "dirty.txt").write_text("uncommitted\n")
        _git(repo, "add", "dirty.txt")
        result = subprocess.run(
            ["python3", "-I", str(SCRIPT), "fix", str(repo)],
            capture_output=True, text=True,
        )
        assert result.returncode == 1
        assert "uncommitted" in result.stdout

    def test_idempotent(self, tmp_path: Path) -> None:
        _, repo = _make_slot(tmp_path, "slot1", "project")
        subprocess.run(
            ["python3", "-I", str(SCRIPT), "fix", str(repo)],
            capture_output=True, text=True,
        )
        result = subprocess.run(
            ["python3", "-I", str(SCRIPT), "fix", str(repo)],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        assert "no branches with .plan" in result.stdout

    def test_multiple_branches_no_checkout_conflict(self, tmp_path: Path) -> None:
        """After untracking on one branch, checkout of next branch must not fail."""
        _, repo = _make_slot(tmp_path, "slot1", "project")
        _create_branch_with_plan(repo, "feature-a")
        _create_branch_with_plan(repo, "feature-b")
        result = subprocess.run(
            ["python3", "-I", str(SCRIPT), "fix", str(repo)],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        assert "WARNING" not in result.stdout
        assert "untracked .plan on feature-a" in result.stdout
        assert "untracked .plan on feature-b" in result.stdout
        # Verify both branches are clean
        for branch in ["main", "feature-a", "feature-b"]:
            ls = _git(repo, "ls-tree", "--name-only", branch, ".plan")
            assert ".plan" not in ls.stdout, f".plan still tracked on {branch}"

    def test_gitignore_already_has_plan(self, tmp_path: Path) -> None:
        _, repo = _make_slot(tmp_path, "slot1", "project")
        (repo / ".gitignore").write_text(".plan\n")
        _git(repo, "add", ".gitignore")
        _git(repo, "commit", "-q", "-m", "add gitignore")
        result = subprocess.run(
            ["python3", "-I", str(SCRIPT), "fix", str(repo)],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        assert "added .plan to .gitignore" not in result.stdout


class TestFixAll:
    def test_fixes_multiple_repos(self, tmp_path: Path) -> None:
        root = tmp_path / "family"
        root.mkdir()
        for name in ["slot1", "slot2"]:
            _make_slot(root, name, "project")
        result = subprocess.run(
            ["python3", "-I", str(SCRIPT), "fix-all", str(root)],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        assert "slot1/project" in result.stdout
        assert "slot2/project" in result.stdout
