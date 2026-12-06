"""Tests for scaffold skip guard — scaffold must not run when a queue exists (#666)."""
from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "project"))
sys.path.insert(0, str(Path(__file__).parent.parent / "work-slot"))

from queue_io import Queue, QueueItem, QueueState
from queue_test_helpers import write_queue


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


@dataclass
class FakeCtx:
    workspace: Path
    project: Path = Path(".")
    branch: str = "feat"
    base_branch: str = "main"


class TestSkipScaffoldQueueExists:

    def test_skips_when_queue_has_items(self, tmp_path):
        from work import _skip_scaffold_queue_exists
        ws = _init_repo(tmp_path / "workspace")
        write_queue(ws, Queue(
            items=[
                QueueItem(ref="o/r#1", title="First", completed=False, active=True),
                QueueItem(ref="o/r#2", title="Second", completed=False, active=False),
            ],
            state=QueueState(branch="issue-1-feat", issue_repo="o/r", status="active"),
        ))
        _git(ws, "add", ".plan")
        _git(ws, "commit", "-m", "queue")

        ctx = FakeCtx(workspace=ws)
        assert _skip_scaffold_queue_exists(ctx) is True

    def test_does_not_skip_when_no_queue(self, tmp_path):
        from work import _skip_scaffold_queue_exists
        ws = _init_repo(tmp_path / "workspace")

        ctx = FakeCtx(workspace=ws)
        assert _skip_scaffold_queue_exists(ctx) is False

    def test_skips_when_queue_has_done_items(self, tmp_path):
        from work import _skip_scaffold_queue_exists
        ws = _init_repo(tmp_path / "workspace")
        write_queue(ws, Queue(
            items=[
                QueueItem(ref="o/r#1", title="First", completed=False, active=False,
                          done_branch="issue-1-feat"),
                QueueItem(ref="o/r#2", title="Second", completed=False, active=True),
            ],
            state=QueueState(branch="issue-2-feat", issue_repo="o/r", status="active"),
        ))
        _git(ws, "add", ".plan")
        _git(ws, "commit", "-m", "queue")

        ctx = FakeCtx(workspace=ws)
        assert _skip_scaffold_queue_exists(ctx) is True
