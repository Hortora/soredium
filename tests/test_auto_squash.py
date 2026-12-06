"""Tests for auto_squash — mechanical squashing of trivially-squashable branches."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "work-end"))
sys.path.insert(0, str(Path(__file__).parent.parent / "project"))


def _git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args],
                       capture_output=True, text=True, check=True)
    return r.stdout.strip()


def _init_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-b", "main", "--template=")
    _git(path, "config", "user.email", "test@test.com")
    _git(path, "config", "user.name", "Test")
    _git(path, "commit", "--allow-empty", "-m", "init")
    return path


def _commit(repo: Path, msg: str, filename: str = "") -> str:
    if not filename:
        filename = msg.replace(" ", "_").replace(":", "").replace("#", "") + ".txt"
    (repo / filename).write_text(msg)
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", msg)
    return _git(repo, "rev-parse", "HEAD")


def _commit_count(repo: Path, base: str, branch: str) -> int:
    return int(_git(repo, "rev-list", "--count", f"{base}..{branch}"))


def _commit_messages(repo: Path, base: str, branch: str) -> list[str]:
    log = _git(repo, "log", "--format=%s", f"{base}..{branch}")
    return log.splitlines() if log else []


class TestClassifyTrivial:
    """Test the classification of commit histories as trivially squashable."""

    def test_all_wip_commits_are_trivial(self, tmp_path):
        from auto_squash import classify_branch
        repo = _init_repo(tmp_path / "repo")
        _git(repo, "checkout", "-b", "feat")
        _commit(repo, "wip: checkpoint 1", "a.txt")
        _commit(repo, "wip: checkpoint 2", "b.txt")
        _commit(repo, "wip: checkpoint 3", "c.txt")

        result = classify_branch(repo, "feat", "main")
        assert result.trivial is True
        assert result.pattern == "all_wip"

    def test_one_substantive_plus_noise_is_trivial(self, tmp_path):
        from auto_squash import classify_branch
        repo = _init_repo(tmp_path / "repo")
        _git(repo, "checkout", "-b", "feat")
        _commit(repo, "feat: add widget Refs #42", "widget.txt")
        _commit(repo, "wip: fix typo", "widget2.txt")
        _commit(repo, "wip: more tweaks", "widget3.txt")

        result = classify_branch(repo, "feat", "main")
        assert result.trivial is True
        assert result.pattern == "one_substantive_plus_noise"

    def test_all_chore_commits_are_trivial(self, tmp_path):
        from auto_squash import classify_branch
        repo = _init_repo(tmp_path / "repo")
        _git(repo, "checkout", "-b", "feat")
        _commit(repo, "chore: cleanup imports", "a.txt")
        _commit(repo, "chore: fix formatting", "b.txt")

        result = classify_branch(repo, "feat", "main")
        assert result.trivial is True
        assert result.pattern == "all_chore"

    def test_one_substantive_plus_mixed_noise_is_trivial(self, tmp_path):
        from auto_squash import classify_branch
        repo = _init_repo(tmp_path / "repo")
        _git(repo, "checkout", "-b", "feat")
        _commit(repo, "feat: add widget Refs #42", "widget.txt")
        _commit(repo, "chore: fix imports", "imports.txt")
        _commit(repo, "wip: tweak", "tweak.txt")
        _commit(repo, "style: formatting", "fmt.txt")

        result = classify_branch(repo, "feat", "main")
        assert result.trivial is True
        assert result.pattern == "one_substantive_plus_noise"
        assert result.substantive_message == "feat: add widget Refs #42"

    def test_mixed_substantive_commits_are_not_trivial(self, tmp_path):
        from auto_squash import classify_branch
        repo = _init_repo(tmp_path / "repo")
        _git(repo, "checkout", "-b", "feat")
        _commit(repo, "feat: add widget Refs #42", "widget.txt")
        _commit(repo, "fix: handle edge case Refs #42", "fix.txt")

        result = classify_branch(repo, "feat", "main")
        assert result.trivial is False

    def test_single_commit_is_trivial(self, tmp_path):
        from auto_squash import classify_branch
        repo = _init_repo(tmp_path / "repo")
        _git(repo, "checkout", "-b", "feat")
        _commit(repo, "feat: add widget Refs #42", "widget.txt")

        result = classify_branch(repo, "feat", "main")
        assert result.trivial is True
        assert result.pattern == "single_commit"


class TestMechanicalSquash:
    """Test the actual squash operation for trivial branches."""

    def test_all_wip_squashed_to_one_commit(self, tmp_path):
        from auto_squash import squash_trivial
        repo = _init_repo(tmp_path / "repo")
        _git(repo, "checkout", "-b", "feat")
        _commit(repo, "wip: checkpoint 1", "a.txt")
        _commit(repo, "wip: checkpoint 2", "b.txt")
        _commit(repo, "wip: checkpoint 3", "c.txt")
        assert _commit_count(repo, "main", "feat") == 3

        squash_trivial(repo, "feat", "main", issue_ref="Refs #42")

        assert _commit_count(repo, "main", "feat") == 1
        msgs = _commit_messages(repo, "main", "feat")
        assert "Refs #42" in msgs[0]

    def test_one_substantive_plus_noise_keeps_substantive_message(self, tmp_path):
        from auto_squash import squash_trivial
        repo = _init_repo(tmp_path / "repo")
        _git(repo, "checkout", "-b", "feat")
        _commit(repo, "feat: add widget Refs #42", "widget.txt")
        _commit(repo, "wip: fix typo", "widget2.txt")
        _commit(repo, "wip: more tweaks", "widget3.txt")

        squash_trivial(repo, "feat", "main", issue_ref="Refs #42")

        assert _commit_count(repo, "main", "feat") == 1
        msgs = _commit_messages(repo, "main", "feat")
        assert msgs[0].startswith("feat: add widget")

    def test_all_chore_squashed_to_one(self, tmp_path):
        from auto_squash import squash_trivial
        repo = _init_repo(tmp_path / "repo")
        _git(repo, "checkout", "-b", "feat")
        _commit(repo, "chore: cleanup imports", "a.txt")
        _commit(repo, "chore: fix formatting", "b.txt")
        _commit(repo, "chore: remove unused", "c.txt")

        squash_trivial(repo, "feat", "main", issue_ref="Refs #42")

        assert _commit_count(repo, "main", "feat") == 1
        msgs = _commit_messages(repo, "main", "feat")
        assert "Refs #42" in msgs[0]

    def test_squash_preserves_all_file_changes(self, tmp_path):
        from auto_squash import squash_trivial
        repo = _init_repo(tmp_path / "repo")
        _git(repo, "checkout", "-b", "feat")
        _commit(repo, "wip: add a", "a.txt")
        _commit(repo, "wip: add b", "b.txt")
        _commit(repo, "wip: add c", "c.txt")

        squash_trivial(repo, "feat", "main", issue_ref="Refs #1")

        assert (repo / "a.txt").exists()
        assert (repo / "b.txt").exists()
        assert (repo / "c.txt").exists()

    def test_squash_records_review_marker(self, tmp_path):
        from auto_squash import squash_trivial
        import squash_marker
        repo = _init_repo(tmp_path / "repo")
        _git(repo, "checkout", "-b", "feat")
        _commit(repo, "wip: checkpoint 1", "a.txt")
        _commit(repo, "wip: checkpoint 2", "b.txt")

        squash_trivial(repo, "feat", "main", issue_ref="Refs #1")

        assert squash_marker.review_status(repo, "feat", "main") is None
