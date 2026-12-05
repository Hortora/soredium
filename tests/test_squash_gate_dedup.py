#!/usr/bin/env python3
"""
Tests that squash review gate does not emit duplicate entries per repo.

Refs #620: the nested loop in work_end_preview checked refs/squash-reviewed/<branch>
in every repo, inflating gates_refusing with one entry per repo per branch.
"""

import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "project"))

from areas import work_end_preview, Area, RepoState, WorkEndPreview


def _init_repo(path: Path) -> Path:
    subprocess.run(["git", "init", "-b", "main", str(path)], capture_output=True, check=True)
    subprocess.run(["git", "-C", str(path), "commit", "--allow-empty", "-m", "init"],
                   capture_output=True, check=True)
    return path


def _create_branch(repo: Path, branch: str):
    subprocess.run(["git", "-C", str(repo), "checkout", "-b", branch],
                   capture_output=True, check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "--allow-empty", "-m", "work"],
                   capture_output=True, check=True)
    subprocess.run(["git", "-C", str(repo), "checkout", "main"],
                   capture_output=True, check=True)


class TestSquashGateDedup:

    def test_single_entry_per_branch_across_multiple_repos(self, tmp_path):
        """With 2 repos and 1 done branch, gates_refusing should have 1 entry, not 2."""
        proj = _init_repo(tmp_path / "project")
        wksp = _init_repo(tmp_path / "workspace")
        branch = "issue-42-feature"
        _create_branch(proj, branch)
        _create_branch(wksp, branch)

        repos = [
            RepoState(name="project", path=proj, role="project", branch="main"),
            RepoState(name="workspace", path=wksp, role="workspace", branch="main"),
        ]
        area = Area(kind="canonical", path=tmp_path)

        preview = work_end_preview(area, repos, [], [], [],
                                   done_branches=[branch])

        squash_entries = [g for g in preview.gates_refusing
                          if g.startswith("squash_review_needed:")]
        assert len(squash_entries) == 1, \
            f"expected 1 squash gate entry, got {len(squash_entries)}: {squash_entries}"

    def test_multiple_branches_each_appear_once(self, tmp_path):
        """With 2 repos and 2 done branches, gates_refusing should have 2 entries."""
        proj = _init_repo(tmp_path / "project")
        wksp = _init_repo(tmp_path / "workspace")
        _create_branch(proj, "issue-42-a")
        _create_branch(proj, "issue-43-b")
        _create_branch(wksp, "issue-42-a")
        _create_branch(wksp, "issue-43-b")

        repos = [
            RepoState(name="project", path=proj, role="project", branch="main"),
            RepoState(name="workspace", path=wksp, role="workspace", branch="main"),
        ]
        area = Area(kind="canonical", path=tmp_path)

        preview = work_end_preview(area, repos, [], [], [],
                                   done_branches=["issue-42-a", "issue-43-b"])

        squash_entries = [g for g in preview.gates_refusing
                          if g.startswith("squash_review_needed:")]
        assert len(squash_entries) == 2, \
            f"expected 2 squash gate entries, got {len(squash_entries)}: {squash_entries}"

    def test_no_gate_when_squash_reviewed(self, tmp_path):
        """When squash-reviewed ref exists in any repo, no gate for that branch."""
        proj = _init_repo(tmp_path / "project")
        branch = "issue-42-feature"
        _create_branch(proj, branch)
        # Mark as squash-reviewed
        tip = subprocess.run(["git", "-C", str(proj), "rev-parse", branch],
                             capture_output=True, text=True, check=True).stdout.strip()
        subprocess.run(["git", "-C", str(proj), "update-ref",
                         f"refs/squash-reviewed/{branch}", tip],
                       capture_output=True, check=True)

        repos = [
            RepoState(name="project", path=proj, role="project", branch="main"),
        ]
        area = Area(kind="canonical", path=tmp_path)

        preview = work_end_preview(area, repos, [], [], [],
                                   done_branches=[branch])

        squash_entries = [g for g in preview.gates_refusing
                          if g.startswith("squash_review_needed:")]
        assert len(squash_entries) == 0
