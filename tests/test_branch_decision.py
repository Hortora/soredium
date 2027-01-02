#!/usr/bin/env python3
"""
Tests for apply_branch_decision — handling branch_matches_no_open_item.

Refs #633: switch_to_base_branch must actually check out the base branch
in all repos, not just update metadata.
"""

import subprocess
import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "project"))


def _init_repo(path: Path, branch: str = "main") -> Path:
    subprocess.run(["git", "init", "-b", branch, str(path)],
                   capture_output=True, check=True)
    subprocess.run(["git", "-C", str(path), "commit", "--allow-empty", "-m", "init"],
                   capture_output=True, check=True)
    return path


def _create_and_checkout(repo: Path, branch: str):
    subprocess.run(["git", "-C", str(repo), "checkout", "-b", branch],
                   capture_output=True, check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "--allow-empty", "-m", "work"],
                   capture_output=True, check=True)


def _current_branch(repo: Path) -> str:
    return subprocess.run(["git", "-C", str(repo), "branch", "--show-current"],
                          capture_output=True, text=True, check=True).stdout.strip()


class TestApplyBranchDecision:

    def test_passthrough_when_not_branch_decision(self):
        from work import apply_branch_decision
        args = {"command": "continue", "step_done": "load_context"}
        result, lines, stop = apply_branch_decision(args)
        assert result == args
        assert lines == []
        assert stop is False

    def test_switch_to_base_checks_out_main_in_project(self, tmp_path):
        from work import apply_branch_decision
        proj = _init_repo(tmp_path / "project")
        _create_and_checkout(proj, "issue-42-stale")
        assert _current_branch(proj) == "issue-42-stale"

        args = {
            "command": "continue",
            "step_done": "branch_decision",
            "choice": "switch_to_base_branch",
            "project": str(proj),
            "workspace": str(proj),
            "base_branch": "main",
        }
        result, lines, stop = apply_branch_decision(args)
        assert stop is False
        assert _current_branch(proj) == "main"

    def test_switch_to_base_checks_out_main_in_workspace(self, tmp_path):
        from work import apply_branch_decision
        proj = _init_repo(tmp_path / "project")
        wksp = _init_repo(tmp_path / "workspace")
        _create_and_checkout(proj, "issue-42-stale")
        _create_and_checkout(wksp, "issue-42-stale")

        args = {
            "command": "continue",
            "step_done": "branch_decision",
            "choice": "switch_to_base_branch",
            "project": str(proj),
            "workspace": str(wksp),
            "base_branch": "main",
        }
        result, lines, stop = apply_branch_decision(args)
        assert stop is False
        assert _current_branch(proj) == "main"
        assert _current_branch(wksp) == "main"

    def test_switch_reroutes_as_continue(self, tmp_path):
        from work import apply_branch_decision
        proj = _init_repo(tmp_path / "project")
        _create_and_checkout(proj, "issue-42-stale")

        args = {
            "command": "continue",
            "step_done": "branch_decision",
            "choice": "switch_to_base_branch",
            "project": str(proj),
            "workspace": str(proj),
            "base_branch": "main",
        }
        result, lines, stop = apply_branch_decision(args)
        assert result["command"] == "continue"
        assert "step_done" not in result
        assert "choice" not in result

    def test_missing_choice_returns_error(self):
        from work import apply_branch_decision
        args = {"command": "continue", "step_done": "branch_decision"}
        result, lines, stop = apply_branch_decision(args)
        assert stop is True
        assert any("ERROR=missing_choice" in l for l in lines)

    def test_already_on_base_is_harmless(self, tmp_path):
        from work import apply_branch_decision
        proj = _init_repo(tmp_path / "project")
        assert _current_branch(proj) == "main"

        args = {
            "command": "continue",
            "step_done": "branch_decision",
            "choice": "switch_to_base_branch",
            "project": str(proj),
            "workspace": str(proj),
            "base_branch": "main",
        }
        result, lines, stop = apply_branch_decision(args)
        assert stop is False
        assert _current_branch(proj) == "main"


class TestBranchNameNotCached:
    """Bug B from #633: build_context should prefer explicit branch arg
    over stale branch_name_produced in progress."""

    def test_explicit_branch_overrides_saved_progress(self, tmp_path):
        from progress import Progress
        ws = tmp_path / "workspace"
        ws.mkdir()
        p = Progress()
        p.set("branch_name_produced", "issue-1216-old-branch")
        p.save(ws)

        from work import build_context
        args = {
            "command": "start",
            "branch": "issue-1219-new-branch",
            "base_branch": "main",
            "workspace": str(ws),
            "project": str(ws),
            "on_main": "no",
        }
        ctx = build_context(args)
        assert ctx.branch == "issue-1219-new-branch", \
            f"expected new branch, got {ctx.branch} (stale cache won)"

    def test_saved_progress_used_when_on_base_branch(self, tmp_path):
        from progress import Progress
        from work import build_context, run_key, RUN_KEY
        ws = tmp_path / "workspace"
        ws.mkdir()
        args = {
            "command": "start",
            "issue_n": "42",
            "branch": "main",
            "base_branch": "main",
            "workspace": str(ws),
            "project": str(ws),
            "on_main": "yes",
        }
        p = Progress()
        p.set("branch_name_produced", "issue-42-saved")
        p.set(RUN_KEY, run_key(args))
        p.save(ws)

        ctx = build_context(args)
        assert ctx.branch == "issue-42-saved", \
            "saved progress should be used when on the base branch"
        other = build_context({**args, "issue_n": "43"})
        assert other.branch == "main", "another run's saved branch is never used (#562)"
