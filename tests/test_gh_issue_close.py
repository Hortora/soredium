"""Tests for scope.py close_github_issues (#650)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

ROOT = Path(__file__).resolve().parent.parent
for _d in ("project", "work-slot", "work-end"):
    sys.path.insert(0, str(ROOT / _d))

import scope  # noqa: E402


class TestCloseGithubIssues:

    def test_closes_qualified_ref(self):
        with patch("scope.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
            lines = scope.close_github_issues(["hortora/soredium#650"])

        mock_run.assert_called_once_with(
            ["gh", "issue", "close", "--repo", "hortora/soredium", "--reason", "completed", "650"],
            capture_output=True, text=True, timeout=30,
        )
        assert lines == ["GH_ISSUE_CLOSED=hortora/soredium#650"]

    def test_closes_multiple_issues_in_order(self):
        with patch("scope.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
            lines = scope.close_github_issues(["org/repo#1", "org/repo#2"])

        assert mock_run.call_count == 2
        assert lines == ["GH_ISSUE_CLOSED=org/repo#1", "GH_ISSUE_CLOSED=org/repo#2"]

    def test_gh_failure_warns_does_not_fail(self):
        with patch("scope.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=1, stdout="", stderr="not found")
            lines = scope.close_github_issues(["org/repo#99"])

        assert len(lines) == 1
        assert lines[0].startswith("WARN=gh_issue_close_failed")
        assert "org/repo#99" in lines[0]

    def test_gh_not_on_path(self):
        with patch("scope.subprocess.run") as mock_run:
            mock_run.side_effect = FileNotFoundError("gh not found")
            lines = scope.close_github_issues(["org/repo#1"])

        assert len(lines) == 1
        assert lines[0].startswith("WARN=gh_issue_close_failed")
        assert "not installed" in lines[0]

    def test_gh_timeout(self):
        with patch("scope.subprocess.run") as mock_run:
            mock_run.side_effect = subprocess.TimeoutExpired(cmd="gh", timeout=30)
            lines = scope.close_github_issues(["org/repo#1"])

        assert len(lines) == 1
        assert lines[0].startswith("WARN=gh_issue_close_failed")

    def test_bare_number_skipped(self):
        with patch("scope.subprocess.run") as mock_run:
            lines = scope.close_github_issues(["123"])

        mock_run.assert_not_called()
        assert len(lines) == 1
        assert "WARN=" in lines[0]
        assert "unqualified" in lines[0]

    def test_empty_list(self):
        with patch("scope.subprocess.run") as mock_run:
            lines = scope.close_github_issues([])

        mock_run.assert_not_called()
        assert lines == []

    def test_mixed_success_and_failure(self):
        def side_effect(*args, **kwargs):
            ref = args[0][7]  # the issue number is at index 7
            if ref == "1":
                return MagicMock(returncode=0, stdout="", stderr="")
            return MagicMock(returncode=1, stdout="", stderr="already closed")

        with patch("scope.subprocess.run") as mock_run:
            mock_run.side_effect = side_effect
            lines = scope.close_github_issues(["org/repo#1", "org/repo#2"])

        assert lines[0] == "GH_ISSUE_CLOSED=org/repo#1"
        assert lines[1].startswith("WARN=gh_issue_close_failed")
