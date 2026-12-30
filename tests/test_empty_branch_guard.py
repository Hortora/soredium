"""Tests for the empty-branch guard on `work done` (#711).

When `work done` is called on a branch with no source code changes,
it must refuse and surface skip/defer/remove options.
"""
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "project"))


LIFECYCLE_FILES = {".plan", ".active-slug", "JOURNAL.md", ".work-progress",
                   ".wrap-log.jsonl", ".land-ledger.jsonl", ".pause-stack"}


def _init_repo(tmp_path, base="main"):
    """Create a git repo with one commit on the base branch and a feature branch."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-b", base], check=True,
                   capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@test"],
                   capture_output=True, check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "test"],
                   capture_output=True, check=True)
    (repo / "src.py").write_text("print('hello')\n")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True,
                   capture_output=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "initial"],
                   check=True, capture_output=True)
    return repo


def _branch(repo, name):
    subprocess.run(["git", "-C", str(repo), "checkout", "-b", name],
                   check=True, capture_output=True)


def _commit(repo, filename, content, msg):
    (repo / filename).write_text(content)
    subprocess.run(["git", "-C", str(repo), "add", filename], check=True,
                   capture_output=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", msg],
                   check=True, capture_output=True)


class TestHasCodeChanges:
    """Unit tests for _has_code_changes detection."""

    def test_branch_with_source_changes_returns_true(self, tmp_path):
        from work import _has_code_changes
        repo = _init_repo(tmp_path)
        _branch(repo, "feature")
        _commit(repo, "new_file.py", "code", "feat: add code")
        assert _has_code_changes(str(repo), "feature", "main") is True

    def test_branch_with_only_lifecycle_files_returns_false(self, tmp_path):
        from work import _has_code_changes
        repo = _init_repo(tmp_path)
        _branch(repo, "feature")
        _commit(repo, ".plan", "queue state", "chore: queue")
        assert _has_code_changes(str(repo), "feature", "main") is False

    def test_branch_with_no_commits_returns_false(self, tmp_path):
        from work import _has_code_changes
        repo = _init_repo(tmp_path)
        _branch(repo, "feature")
        assert _has_code_changes(str(repo), "feature", "main") is False

    def test_branch_with_mixed_changes_returns_true(self, tmp_path):
        from work import _has_code_changes
        repo = _init_repo(tmp_path)
        _branch(repo, "feature")
        _commit(repo, ".plan", "queue state", "chore: queue")
        _commit(repo, "real_code.java", "class X {}", "feat: implementation")
        assert _has_code_changes(str(repo), "feature", "main") is True

    def test_on_base_branch_returns_true(self, tmp_path):
        """On the base branch, there's no fork point check — treat as having code."""
        from work import _has_code_changes
        repo = _init_repo(tmp_path)
        assert _has_code_changes(str(repo), "main", "main") is True
