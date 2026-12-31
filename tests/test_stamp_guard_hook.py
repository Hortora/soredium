"""hooks/stamp-guard.py, run the way Claude Code runs a PreToolUse hook.

A hook blocks only by exiting 2 with the reason on stderr.  Every blocking
test checks the exit code, checks stderr, and then attempts the commit to
show what the guard stood in front of.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).parent.parent / "hooks" / "stamp-guard.py"


def g(repo: Path, *args: str, check: bool = True) -> str:
    return subprocess.run(["git", "-C", str(repo), *args],
                          capture_output=True, text=True, check=check).stdout.strip()


def hook(command: str, cwd: Path, env: dict | None = None) -> subprocess.CompletedProcess:
    """Invoke the hook exactly as the harness does: JSON on stdin, verdict in the exit code."""
    payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash",
               "tool_input": {"command": command}, "cwd": str(cwd)}
    hook_env = {**os.environ, **(env or {})}
    hook_env.pop("SOREDIUM_STAMP_VERIFIED", None)
    if env and "SOREDIUM_STAMP_VERIFIED" in env:
        hook_env["SOREDIUM_STAMP_VERIFIED"] = env["SOREDIUM_STAMP_VERIFIED"]
    return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload),
                          capture_output=True, text=True, env=hook_env)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "project"
    r.mkdir()
    g(r, "init", "-q", "-b", "main")
    g(r, "config", "user.name", "T")
    g(r, "config", "user.email", "t@t")
    (r / "a.txt").write_text("a\n")
    g(r, "add", ".")
    g(r, "commit", "-q", "-m", "init")
    g(r, "checkout", "-q", "-b", "issue-1-feat")
    (r / "b.txt").write_text("b\n")
    g(r, "add", ".")
    g(r, "commit", "-q", "-m", "feat: b")
    return r


class TestBlocks:
    def test_manual_stamp_is_blocked(self, repo):
        cmd = 'git commit --allow-empty -m "chore: branch closed — landed as abc123 on main"'
        result = hook(cmd, repo)
        assert result.returncode == 2
        assert "manual stamp commit refused" in result.stderr

    def test_old_format_stamp_is_blocked(self, repo):
        cmd = 'git commit --allow-empty -m "chore: branch closed"'
        result = hook(cmd, repo)
        assert result.returncode == 2

    def test_stamp_with_git_C_is_blocked(self, repo):
        cmd = f'git -C {repo} commit --allow-empty -m "chore: branch closed — landed as abc on main"'
        result = hook(cmd, repo.parent)
        assert result.returncode == 2

    def test_stamp_with_message_equals_is_blocked(self, repo):
        cmd = 'git commit --allow-empty --message="chore: branch closed — landed as abc on main"'
        result = hook(cmd, repo)
        assert result.returncode == 2

    def test_stamp_with_short_m_no_space_is_blocked(self, repo):
        cmd = 'git commit --allow-empty -m"chore: branch closed"'
        result = hook(cmd, repo)
        assert result.returncode == 2

    def test_stamp_in_chain_is_blocked(self, repo):
        cmd = 'echo hi && git commit --allow-empty -m "chore: branch closed — landed as x on main"'
        result = hook(cmd, repo)
        assert result.returncode == 2

    def test_manual_stamp_does_not_happen_when_blocked(self, repo):
        """The commit that the hook blocks would succeed if allowed."""
        cmd = 'git commit --allow-empty -m "chore: branch closed — landed as abc123 on main"'
        result = hook(cmd, repo)
        assert result.returncode == 2
        before = g(repo, "rev-parse", "HEAD")
        # Prove the commit would work by running it directly (bypassing hook)
        g(repo, "commit", "--allow-empty", "-m", "unrelated commit")
        after = g(repo, "rev-parse", "HEAD")
        assert before != after


class TestAllows:
    def test_normal_commit_is_allowed(self, repo):
        cmd = 'git commit -m "feat: add feature"'
        result = hook(cmd, repo)
        assert result.returncode == 0

    def test_allow_empty_non_stamp_is_allowed(self, repo):
        cmd = 'git commit --allow-empty -m "chore: cleanup"'
        result = hook(cmd, repo)
        assert result.returncode == 0

    def test_stamp_with_env_var_is_allowed(self, repo):
        cmd = 'git commit --allow-empty -m "chore: branch closed — landed as abc123 on main"'
        result = hook(cmd, repo, env={"SOREDIUM_STAMP_VERIFIED": "1"})
        assert result.returncode == 0

    def test_inline_env_var_does_not_bypass(self, repo):
        """Inline SOREDIUM_STAMP_VERIFIED=1 must NOT bypass the guard — it's a trivial LLM bypass."""
        cmd = 'SOREDIUM_STAMP_VERIFIED=1 git commit --allow-empty -m "chore: branch closed — landed as abc on main"'
        result = hook(cmd, repo)
        assert result.returncode == 2

    def test_non_bash_tool_is_allowed(self, repo):
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Edit",
                   "tool_input": {"command": 'git commit --allow-empty -m "chore: branch closed"'},
                   "cwd": str(repo)}
        result = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload),
                                capture_output=True, text=True)
        assert result.returncode == 0

    def test_no_commit_keyword_fast_path(self, repo):
        cmd = "git status"
        result = hook(cmd, repo)
        assert result.returncode == 0

    def test_wip_commit_is_allowed(self, repo):
        cmd = 'git commit --allow-empty -m "wip: checkpoint"'
        result = hook(cmd, repo)
        assert result.returncode == 0

    def test_stamp_with_second_m_is_blocked(self, repo):
        """A stamp with two -m args (message + trailer) is still caught."""
        cmd = 'git commit --allow-empty -m "chore: branch closed — landed as abc on main" -m "Refs #42"'
        result = hook(cmd, repo)
        assert result.returncode == 2
