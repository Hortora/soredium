"""Tests for the empty-branch guard on `work done` (#711).

When `work done` is called on a branch with no source code changes,
it must refuse and surface skip/defer/remove options as a decision.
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

    def test_repo_without_the_branch_returns_false(self, tmp_path):
        """git fails on a branch that is not there; that is not evidence of code (#734)."""
        from work import _has_code_changes
        repo = _init_repo(tmp_path)
        assert _has_code_changes(str(repo), "never-created", "main") is False

    def test_on_base_branch_returns_true(self, tmp_path):
        """On the base branch, there's no fork point check — treat as having code."""
        from work import _has_code_changes
        repo = _init_repo(tmp_path)
        assert _has_code_changes(str(repo), "main", "main") is True


class TestApplyEmptyBranchGuard:
    """Tests for apply_empty_branch_guard: the pre-pipeline decision gate."""

    def test_fires_on_empty_branch(self, tmp_path):
        from work import apply_empty_branch_guard
        repo = _init_repo(tmp_path)
        _branch(repo, "issue-42-test")
        args = {"command": "done", "branch": "issue-42-test",
                "base_branch": "main", "project": str(repo)}
        lines, stop = apply_empty_branch_guard(args)
        assert stop is True
        joined = "\n".join(lines)
        assert "DECISION=no_code_changes" in joined
        assert "skip" in joined
        assert "defer" in joined

    def test_passes_when_code_exists(self, tmp_path):
        from work import apply_empty_branch_guard
        repo = _init_repo(tmp_path)
        _branch(repo, "issue-42-test")
        _commit(repo, "code.py", "x = 1", "feat: code")
        args = {"command": "done", "branch": "issue-42-test",
                "base_branch": "main", "project": str(repo)}
        lines, stop = apply_empty_branch_guard(args)
        assert stop is False
        assert lines == []

    def test_skips_for_non_done_commands(self, tmp_path):
        from work import apply_empty_branch_guard
        for cmd in ("skip", "defer", "continue", "start"):
            args = {"command": cmd, "branch": "issue-42-test",
                    "base_branch": "main", "project": "/fake"}
            lines, stop = apply_empty_branch_guard(args)
            assert stop is False

    def test_skips_on_base_branch(self, tmp_path):
        from work import apply_empty_branch_guard
        repo = _init_repo(tmp_path)
        args = {"command": "done", "branch": "main",
                "base_branch": "main", "project": str(repo)}
        lines, stop = apply_empty_branch_guard(args)
        assert stop is False

    def test_skips_mid_pipeline(self, tmp_path):
        from work import apply_empty_branch_guard
        args = {"command": "done", "branch": "issue-42-test",
                "base_branch": "main", "project": "/fake",
                "step_done": "some_step"}
        lines, stop = apply_empty_branch_guard(args)
        assert stop is False
