"""hooks/archive-guard.py — blocks a slot session from archiving itself.

A session running inside a slot must never move the slot to attic or write
.archive-requested. The hook detects "am I inside this slot?" by checking
if the cwd is under the slot directory, and blocks with exit code 2.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).parent.parent / "hooks" / "archive-guard.py"


def hook_bash(command: str, cwd: Path) -> subprocess.CompletedProcess:
    payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash",
               "tool_input": {"command": command}, "cwd": str(cwd)}
    return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload),
                          capture_output=True, text=True)


def hook_write(file_path: str, cwd: Path) -> subprocess.CompletedProcess:
    payload = {"hook_event_name": "PreToolUse", "tool_name": "Write",
               "tool_input": {"file_path": file_path, "content": "x"}, "cwd": str(cwd)}
    return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload),
                          capture_output=True, text=True)


def hook_edit(file_path: str, cwd: Path) -> subprocess.CompletedProcess:
    payload = {"hook_event_name": "PreToolUse", "tool_name": "Edit",
               "tool_input": {"file_path": file_path, "old_string": "a", "new_string": "b"},
               "cwd": str(cwd)}
    return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload),
                          capture_output=True, text=True)


@pytest.fixture
def slot(tmp_path):
    """A slot directory with a .slot file and a repo clone inside."""
    family = tmp_path / "family"
    slots = family / "slots"
    slot_dir = slots / "3"
    slot_dir.mkdir(parents=True)
    (slot_dir / ".slot").write_text("# Slot 3\n")
    repo = slot_dir / "engine"
    repo.mkdir()
    attic = family / "attic"
    attic.mkdir()
    return slot_dir, repo, attic


class TestBashBlocks:

    def test_mv_slot_to_attic_blocked_from_inside_slot(self, slot):
        slot_dir, repo, attic = slot
        cmd = f"mv {slot_dir} {attic}/"
        result = hook_bash(cmd, repo)
        assert result.returncode == 2
        assert "BLOCK" in result.stderr
        assert "archive" in result.stderr.lower()

    def test_mv_slot_to_attic_blocked_from_slot_root(self, slot):
        slot_dir, repo, attic = slot
        cmd = f"mv {slot_dir} {attic}/"
        result = hook_bash(cmd, slot_dir)
        assert result.returncode == 2

    def test_shutil_move_to_attic_blocked(self, slot):
        slot_dir, repo, attic = slot
        cmd = f"python3 -c 'import shutil; shutil.move(\"{slot_dir}\", \"{attic}/\")'"
        result = hook_bash(cmd, repo)
        assert result.returncode == 2
        assert "BLOCK" in result.stderr

    def test_mv_something_else_not_blocked(self, slot):
        slot_dir, repo, attic = slot
        cmd = f"mv /tmp/something {attic}/"
        result = hook_bash(cmd, repo)
        assert result.returncode == 0

    def test_mv_from_outside_slot_not_blocked(self, slot, tmp_path):
        slot_dir, repo, attic = slot
        cmd = f"mv {slot_dir} {attic}/"
        result = hook_bash(cmd, tmp_path)
        assert result.returncode == 0

    def test_non_mv_command_not_blocked(self, slot):
        slot_dir, repo, _ = slot
        result = hook_bash("ls -la", repo)
        assert result.returncode == 0

    def test_heredoc_content_not_matched(self, slot):
        """Commit messages mentioning 'attic' or 'shutil.move' must not trigger."""
        slot_dir, repo, attic = slot
        cmd = ("git commit -m \"$(cat <<'EOF'\n"
               f"feat: archive guard blocks mv to attic and shutil.move\n"
               "EOF\n)\"")
        result = hook_bash(cmd, repo)
        assert result.returncode == 0


class TestWriteBlocks:

    def test_write_archive_requested_blocked_from_inside_slot(self, slot):
        slot_dir, repo, _ = slot
        result = hook_write(str(slot_dir / ".archive-requested"), repo)
        assert result.returncode == 2
        assert "BLOCK" in result.stderr

    def test_write_archive_requested_from_outside_not_blocked(self, slot, tmp_path):
        slot_dir, _, _ = slot
        result = hook_write(str(slot_dir / ".archive-requested"), tmp_path)
        assert result.returncode == 0

    def test_write_normal_file_not_blocked(self, slot):
        slot_dir, repo, _ = slot
        result = hook_write(str(repo / "README.md"), repo)
        assert result.returncode == 0


class TestEditBlocks:

    def test_edit_archive_requested_blocked_from_inside_slot(self, slot):
        slot_dir, repo, _ = slot
        result = hook_edit(str(slot_dir / ".archive-requested"), repo)
        assert result.returncode == 2
        assert "BLOCK" in result.stderr

    def test_edit_normal_file_not_blocked(self, slot):
        slot_dir, repo, _ = slot
        result = hook_edit(str(repo / "README.md"), repo)
        assert result.returncode == 0


class TestSlotDetection:

    def test_not_in_a_slot_allows_everything(self, tmp_path):
        repo = tmp_path / "project"
        repo.mkdir()
        result = hook_bash(f"mv {repo} /tmp/attic/", repo)
        assert result.returncode == 0

    def test_short_slot_name_does_not_false_positive_on_shutil(self, tmp_path):
        """A slot named '3' must not match arbitrary commands containing '3'."""
        family = tmp_path / "family"
        slot_dir = family / "slots" / "3"
        slot_dir.mkdir(parents=True)
        (slot_dir / ".slot").write_text("# Slot 3\n")
        repo = slot_dir / "engine"
        repo.mkdir()
        cmd = "python3 -c 'import shutil; shutil.move(\"/tmp/file3\", \"/tmp/attic/\")'"
        result = hook_bash(cmd, repo)
        assert result.returncode == 0, f"false positive: {result.stderr}"

    def test_nested_deep_inside_slot_still_detected(self, slot):
        slot_dir, repo, attic = slot
        deep = repo / "src" / "main"
        deep.mkdir(parents=True)
        cmd = f"mv {slot_dir} {attic}/"
        result = hook_bash(cmd, deep)
        assert result.returncode == 2
