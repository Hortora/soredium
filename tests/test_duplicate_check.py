#!/usr/bin/env python3
"""
Tests for work-start/duplicate_check.py

Covers: duplicate detection, skip when worklog unavailable,
covers overlap detection, clean pass.

Refs #659: extracted from scaffold.py so duplicate check is independent.
"""

import os
import subprocess
import sys
from pathlib import Path
import pytest

SCRIPT = Path(__file__).parent.parent / "work-start" / "duplicate_check.py"
SCRIPTS_DIR = Path(__file__).parent.parent / "scripts"


def run(*args, db_path=None):
    env = {**os.environ}
    if db_path:
        env["WORKLOG_DB"] = db_path
    return subprocess.run(
        [sys.executable, str(SCRIPT)] + list(args),
        capture_output=True, text=True, env=env,
    )


def parse(result):
    return dict(line.split("=", 1) for line in result.stdout.strip().splitlines() if "=" in line)


class TestDuplicateCheck:

    def test_blocks_when_issue_active_elsewhere(self, tmp_path):
        db_path = str(tmp_path / "test-worklog.db")
        sys.path.insert(0, str(SCRIPTS_DIR))
        import worklog
        conn = worklog.connect(db_path)
        worklog.record_work_start(
            conn, "issue-42-first", str(tmp_path / "other-repo"),
            issue_number=42, issue_repo="Org/repo",
        )
        conn.close()
        result = run("covers=42", "issue-repo=Org/repo", db_path=db_path)
        assert result.returncode == 1
        out = parse(result)
        assert out.get("DUPLICATE") == "yes"

    def test_works_where_nothing_is_installed(self, tmp_path, monkeypatch):
        """It found its own modules only through the installed copies under ~/.claude."""
        monkeypatch.setenv("HOME", str(tmp_path / "empty-home"))
        self.test_blocks_when_issue_active_elsewhere(tmp_path)

    def test_passes_when_no_active_work(self, tmp_path):
        db_path = str(tmp_path / "test-worklog.db")
        sys.path.insert(0, str(SCRIPTS_DIR))
        import worklog
        conn = worklog.connect(db_path)
        conn.close()
        result = run("covers=42", "issue-repo=Org/repo", db_path=db_path)
        assert result.returncode == 0
        out = parse(result)
        assert out.get("CHECKED") == "yes"

    def test_detects_covers_overlap(self, tmp_path):
        db_path = str(tmp_path / "test-worklog.db")
        sys.path.insert(0, str(SCRIPTS_DIR))
        import worklog
        conn = worklog.connect(db_path)
        worklog.record_work_start(
            conn, "issue-10-batch", str(tmp_path / "other-repo"),
            issue_number=10, issue_repo="Org/repo",
            covers="10,42",
        )
        conn.close()
        result = run("covers=42", "issue-repo=Org/repo", db_path=db_path)
        assert result.returncode == 1
        out = parse(result)
        assert out.get("DUPLICATE") == "yes"

    def test_skips_when_no_covers(self):
        result = run("issue-repo=Org/repo")
        assert result.returncode == 0
        out = parse(result)
        assert out.get("SKIPPED") == "yes"

    def test_skips_when_no_issue_repo(self):
        result = run("covers=42")
        assert result.returncode == 0
        out = parse(result)
        assert out.get("SKIPPED") == "yes"


class TestScaffoldNoLongerChecksDuplicates:
    """After #659, scaffold.py must not exit early on duplicates.

    The duplicate check is now a separate step; scaffold.py should
    always proceed to create/update the .plan and record in worklog.
    """

    SCAFFOLD = Path(__file__).parent.parent / "work-start" / "scaffold.py"

    def _run_scaffold(self, workspace, db_path, *extra_args):
        env = {**os.environ, "WORKLOG_DB": db_path}
        return subprocess.run(
            [sys.executable, str(self.SCAFFOLD), str(workspace)] + list(extra_args),
            capture_output=True, text=True, env=env,
        )

    def test_scaffold_succeeds_despite_active_duplicate(self, tmp_path):
        """scaffold.py no longer blocks on duplicates — that's duplicate_check's job."""
        ws = tmp_path / "workspace"
        ws.mkdir()
        db_path = str(tmp_path / "test-worklog.db")
        sys.path.insert(0, str(SCRIPTS_DIR))
        import worklog
        conn = worklog.connect(db_path)
        worklog.record_work_start(
            conn, "issue-42-first", str(tmp_path / "other-repo"),
            issue_number=42, issue_repo="Org/repo",
        )
        conn.close()
        result = self._run_scaffold(ws, db_path,
            "branch=issue-42-new", "project-sha=abc123",
            "date=2026-12-05", "issue=42", "issue-repo=Org/repo",
            "covers=42")
        assert result.returncode == 0, f"scaffold should not block on duplicates: {result.stderr}"
        out = dict(line.split("=", 1) for line in result.stdout.strip().splitlines() if "=" in line)
        assert out.get("CREATED") == "yes"
        assert (ws / ".plan").exists()
