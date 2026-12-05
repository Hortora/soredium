#!/usr/bin/env python3
"""
Tests for work-start/scaffold.py

Covers: happy path field writing, idempotency, missing workspace,
missing required params, defaults, unified .plan format correctness.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
import pytest

SCRIPT = Path(__file__).parent.parent / "work-start" / "scaffold.py"


def run(workspace: Path, *extra_args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(workspace)] + list(extra_args),
        capture_output=True, text=True,
    )


def parse(result: subprocess.CompletedProcess) -> dict:
    return dict(line.split("=", 1) for line in result.stdout.strip().splitlines() if "=" in line)


def required_args(**overrides) -> list[str]:
    defaults = {
        "branch": "issue-42-auth-flow",
        "project-sha": "abc1234",
        "date": "2026-06-08",
        "issue-repo": "test/repo",
        "skip-duplicate-check": "yes",
    }
    defaults.update(overrides)
    return [f"{k}={v}" for k, v in defaults.items()]


def _read_plan(ws: Path) -> str:
    return (ws / ".plan").read_text()


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------

class TestHappyPath:

    def test_creates_plan_at_root(self, tmp_path):
        ws = tmp_path / "workspace"
        ws.mkdir()
        run(ws, *required_args())
        assert (ws / ".plan").exists()
        assert not (ws / "design" / ".plan").exists()

    def test_does_not_create_meta_file(self, tmp_path):
        ws = tmp_path / "workspace"
        ws.mkdir()
        run(ws, *required_args())
        assert not (ws / ".meta").exists()
        assert not (ws / "design" / ".meta").exists()

    def test_creates_journal_md(self, tmp_path):
        ws = tmp_path / "workspace"
        ws.mkdir()
        run(ws, *required_args())
        assert (ws / "JOURNAL.md").exists()

    def test_journal_contains_branch_heading(self, tmp_path):
        ws = tmp_path / "workspace"
        ws.mkdir()
        run(ws, *required_args(branch="issue-99-payments"))
        content = (ws / "JOURNAL.md").read_text()
        assert "issue-99-payments" in content

    def test_plan_contains_state_section(self, tmp_path):
        ws = tmp_path / "workspace"
        ws.mkdir()
        run(ws, *required_args(branch="issue-42-auth", **{"project-sha": "deadbeef"}))
        plan = _read_plan(ws)
        assert "## State" in plan
        assert "branch: issue-42-auth" in plan
        assert "project-sha: deadbeef" in plan
        assert "state: scaffolded" in plan

    def test_plan_optional_fields_written(self, tmp_path):
        ws = tmp_path / "workspace"
        ws.mkdir()
        run(ws, *required_args(
            issue="42",
            covers="42,43",
            **{"flyway-next-v": "17", "design-repo": "workspace"}
        ))
        plan = _read_plan(ws)
        assert "covers: 42,43" in plan
        assert "flyway-next-v: 17" in plan
        assert "design-repo: workspace" in plan

    def test_output_contains_plan_and_journal_paths(self, tmp_path):
        ws = tmp_path / "workspace"
        ws.mkdir()
        result = run(ws, *required_args())
        out = parse(result)
        assert "PLAN_PATH" in out
        assert "JOURNAL_PATH" in out
        assert out["CREATED"] == "yes"

    def test_creates_files_at_workspace_root(self, tmp_path):
        ws = tmp_path / "workspace"
        ws.mkdir()
        run(ws, *required_args())
        assert (ws / ".plan").exists()
        assert (ws / "JOURNAL.md").exists()


# ---------------------------------------------------------------------------
# Idempotency
# ---------------------------------------------------------------------------

class TestIdempotency:

    def test_second_run_does_not_overwrite(self, tmp_path):
        ws = tmp_path / "workspace"
        ws.mkdir()
        run(ws, *required_args(branch="issue-42-auth"))
        plan = ws / ".plan"
        plan.write_text("# modified\n")
        run(ws, *required_args(branch="issue-42-auth"))
        assert "modified" in plan.read_text()

    def test_second_run_returns_created_no(self, tmp_path):
        ws = tmp_path / "workspace"
        ws.mkdir()
        run(ws, *required_args())
        result = run(ws, *required_args())
        out = parse(result)
        assert out["CREATED"] == "no"


# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

class TestStalePlanReplacement:

    def test_stale_plan_replaced_when_issue_changes(self, tmp_path):
        """When .plan exists but covers a different issue, scaffold should replace it."""
        ws = tmp_path / "workspace"
        ws.mkdir()
        run(ws, *required_args(branch="issue-42-old", issue="42", covers="42"))
        plan = ws / ".plan"
        assert "42" in plan.read_text()
        result = run(ws, *required_args(branch="issue-99-new", issue="99", covers="99"))
        out = parse(result)
        assert out["CREATED"] == "yes"
        content = plan.read_text()
        assert "covers: 99" in content

    def test_same_issue_plan_not_replaced(self, tmp_path):
        """When .plan exists and covers the same issue, don't replace."""
        ws = tmp_path / "workspace"
        ws.mkdir()
        run(ws, *required_args(branch="issue-42-old", issue="42", covers="42"))
        plan = ws / ".plan"
        plan.write_text(plan.read_text() + "\n# custom note\n")
        result = run(ws, *required_args(branch="issue-42-continued", issue="42", covers="42"))
        out = parse(result)
        assert out["CREATED"] == "no"
        assert "custom note" in plan.read_text()


class TestDefaults:

    def test_flyway_defaults_to_unknown(self, tmp_path):
        ws = tmp_path / "workspace"
        ws.mkdir()
        run(ws, *required_args())
        plan = _read_plan(ws)
        assert "flyway-next-v: unknown" in plan

    def test_design_repo_defaults_to_project(self, tmp_path):
        ws = tmp_path / "workspace"
        ws.mkdir()
        run(ws, *required_args())
        plan = _read_plan(ws)
        assert "design-repo: project" in plan

    def test_covers_defaults_to_issue_when_given(self, tmp_path):
        ws = tmp_path / "workspace"
        ws.mkdir()
        run(ws, *required_args(issue="55"))
        plan = _read_plan(ws)
        assert "covers: 55" in plan


# ---------------------------------------------------------------------------
# Error cases
# ---------------------------------------------------------------------------

class TestErrorCases:

    def test_exits_1_when_workspace_missing(self, tmp_path):
        result = run(tmp_path / "nonexistent", *required_args())
        assert result.returncode == 1

    def test_exits_1_when_branch_missing(self, tmp_path):
        ws = tmp_path / "workspace"
        ws.mkdir()
        result = run(ws, "project-sha=abc")
        assert result.returncode == 1

    def test_exits_1_when_project_sha_missing(self, tmp_path):
        ws = tmp_path / "workspace"
        ws.mkdir()
        result = run(ws, "branch=issue-42")
        assert result.returncode == 1

    def test_exits_1_when_no_args(self, tmp_path):
        result = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True)
        assert result.returncode == 1


# ---------------------------------------------------------------------------
# Worklog issue-activate integration
# ---------------------------------------------------------------------------

SCRIPTS_DIR = Path(__file__).parent.parent / "scripts"


class TestScaffoldIssueActivate:

    def _run_with_db(self, workspace, db_path, *extra_args):
        env = {**os.environ, "WORKLOG_DB": db_path}
        return subprocess.run(
            [sys.executable, str(SCRIPT), str(workspace)] + list(extra_args),
            capture_output=True, text=True, env=env,
        )

    def _get_events(self, db_path, event_type):
        sys.path.insert(0, str(SCRIPTS_DIR))
        import worklog
        conn = worklog.connect(db_path)
        events = worklog.event_log(conn, event_type=event_type)
        conn.close()
        return events

    def test_emits_issue_activate_after_work_start(self, tmp_path):
        ws = tmp_path / "workspace"
        ws.mkdir()
        db_path = str(tmp_path / "test-worklog.db")
        result = self._run_with_db(ws, db_path, *required_args(
            issue="42", **{"issue-repo": "Org/repo", "covers": "42"}))
        assert result.returncode == 0
        events = self._get_events(db_path, "issue-activate")
        assert len(events) == 1
        meta = json.loads(events[0]["metadata"])
        assert meta["issue_number"] == 42
        assert meta["issue_repo"] == "Org/repo"

    def test_skips_issue_activate_when_no_issue(self, tmp_path):
        ws = tmp_path / "workspace"
        ws.mkdir()
        db_path = str(tmp_path / "test-worklog.db")
        self._run_with_db(ws, db_path, *required_args())
        events = self._get_events(db_path, "issue-activate")
        assert len(events) == 0

    def test_scaffold_succeeds_without_worklog_env(self, tmp_path):
        ws = tmp_path / "workspace"
        ws.mkdir()
        result = run(ws, *required_args(issue="42", **{"issue-repo": "Org/repo"}))
        assert result.returncode == 0
        out = parse(result)
        assert out["CREATED"] == "yes"


class TestDuplicateWorkGate:
    """scaffold.py blocks when issue is already active elsewhere."""

    def _run_with_db(self, workspace, db_path, *extra_args):
        env = {**os.environ, "WORKLOG_DB": db_path}
        return subprocess.run(
            [sys.executable, str(SCRIPT), str(workspace)] + list(extra_args),
            capture_output=True, text=True, env=env,
        )

    def test_blocks_when_issue_active_elsewhere(self, tmp_path):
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
        result = self._run_with_db(ws, db_path, *required_args(
            issue="42", **{"issue-repo": "Org/repo",
                           "skip-duplicate-check": "no"}))
        assert result.returncode == 1
        out = parse(result)
        assert out.get("DUPLICATE") == "yes"
        assert not (ws / ".plan").exists(), "scaffold should not have been created"

    def test_allows_when_no_active_work(self, tmp_path):
        ws = tmp_path / "workspace"
        ws.mkdir()
        db_path = str(tmp_path / "test-worklog.db")
        sys.path.insert(0, str(SCRIPTS_DIR))
        import worklog
        conn = worklog.connect(db_path)
        conn.close()
        result = self._run_with_db(ws, db_path, *required_args(
            issue="42", **{"issue-repo": "Org/repo",
                           "skip-duplicate-check": "no"}))
        assert result.returncode == 0
        out = parse(result)
        assert out.get("CREATED") == "yes"

    def test_override_with_skip_flag(self, tmp_path):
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
        result = self._run_with_db(ws, db_path, *required_args(
            issue="42", **{"issue-repo": "Org/repo"}))
        assert result.returncode == 0
        out = parse(result)
        assert out.get("CREATED") == "yes"

    def test_detects_covers_overlap(self, tmp_path):
        ws = tmp_path / "workspace"
        ws.mkdir()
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
        result = self._run_with_db(ws, db_path, *required_args(
            issue="42", **{"issue-repo": "Org/repo",
                           "skip-duplicate-check": "no"}))
        assert result.returncode == 1
        out = parse(result)
        assert out.get("DUPLICATE") == "yes"


class TestRootQueueSlot:
    """Refs #580: scaffold in a slot with .queue-root writes to the slot root."""

    def _slot_with_workspace(self, tmp_path):
        slot = tmp_path / "slots" / "7"
        slot.mkdir(parents=True)
        (slot / ".slot").write_text("# Slot 7\n")
        (slot / ".plan-root").write_text("since: 2026-11-25\n")
        ws = slot / "wsp-proj"
        ws.mkdir()
        (ws / ".workspace").write_text("project: proj\n")
        return slot, ws

    def test_force_writes_queue_to_slot_root(self, tmp_path):
        slot, ws = self._slot_with_workspace(tmp_path)
        result = run(ws, *required_args(issue="42", covers="test/repo#42"), "force=yes")
        assert result.returncode == 0, result.stderr
        assert (slot / ".plan").exists() or (slot / ".queue").exists(), \
            "queue must be at slot root"
        assert not (ws / ".plan").exists(), ".plan must NOT be in workspace clone"
        assert not (ws / ".queue").exists(), ".queue must NOT be in workspace clone"

    def test_force_writes_journal_to_workspace(self, tmp_path):
        slot, ws = self._slot_with_workspace(tmp_path)
        run(ws, *required_args(issue="42", covers="test/repo#42"), "force=yes")
        assert (ws / "JOURNAL.md").exists(), "journal stays in workspace"

    def test_root_queue_contains_issue_item(self, tmp_path):
        slot, ws = self._slot_with_workspace(tmp_path)
        run(ws, *required_args(issue="42", covers="test/repo#42"), "force=yes")
        queue_file = slot / ".plan" if (slot / ".plan").exists() else slot / ".queue"
        content = queue_file.read_text()
        assert "test/repo#42" in content


class TestBranchFieldUpdate:
    """scaffold updates .plan branch field when reusing an existing plan
    on a new branch (#471)."""

    def test_updates_branch_field_on_existing_plan(self, tmp_path):
        ws = tmp_path / "workspace"
        ws.mkdir()
        run(ws, *required_args(branch="old-branch", issue="42", covers="42"))
        plan = ws / ".plan"
        assert "branch: old-branch" in plan.read_text()
        run(ws, *required_args(branch="new-branch", issue="42", covers="42"))
        content = plan.read_text()
        assert "branch: new-branch" in content
        assert "branch: old-branch" not in content

    def test_preserves_other_fields_when_updating_branch(self, tmp_path):
        ws = tmp_path / "workspace"
        ws.mkdir()
        run(ws, *required_args(branch="old-branch", issue="42", covers="42"))
        run(ws, *required_args(branch="new-branch", issue="42", covers="42"))
        content = (ws / ".plan").read_text()
        assert "covers:" in content
        assert "state:" in content

    def test_no_update_when_branch_matches(self, tmp_path):
        ws = tmp_path / "workspace"
        ws.mkdir()
        run(ws, *required_args(branch="same-branch", issue="42", covers="42"))
        original = (ws / ".plan").read_text()
        run(ws, *required_args(branch="same-branch", issue="42", covers="42"))
        assert (ws / ".plan").read_text() == original
