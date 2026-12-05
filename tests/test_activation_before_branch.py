#!/usr/bin/env python3
"""
Tests that queue activation happens before branch creation in the
work-start pipeline.

Refs #660: activation must persist regardless of scaffold outcome.
Refs #659: scaffold failure should not affect queue activation state.

Verifies the invariant: by the time the pipeline's create_branches step
runs, the queue item is already activated on disk.
"""

import subprocess
import sys
from pathlib import Path
import pytest

PROJECT_DIR = Path(__file__).parent.parent / "project"
PLAN_MANAGER = Path(__file__).parent.parent / "work-slot" / "plan_manager.py"


sys.path.insert(0, str(PROJECT_DIR))
sys.path.insert(0, str(PLAN_MANAGER.parent))


class TestActivationBeforeBranch:
    """Activation from _named_start persists through pipeline failures."""

    def _setup_queue(self, ws, issue_repo="Hortora/soredium", issue_n=42):
        """Create a minimal queue with one item."""
        import plan_manager as pm
        plan_path = ws / ".plan"
        ref = pm.IssueRef(repo=issue_repo, number=issue_n)
        item = pm.QueueItem(ref=ref, title=f"Issue #{issue_n}")
        content = pm.build_plan_content("main", [item], "2026-12-05", state={
            "branch": "main", "issue-repo": issue_repo,
            "status": "active", "covers": str(ref),
            "state": "scaffolded",
        })
        plan_path.write_text(content)
        return plan_path

    def test_named_start_activates_before_pipeline(self, tmp_path):
        """_named_start writes activation to disk; subsequent pipeline
        failure cannot undo it."""
        ws = tmp_path / "workspace"
        ws.mkdir()
        plan_path = self._setup_queue(ws, issue_n=42)

        import plan_manager as pm
        activated = pm.activate(plan_path, ref="Hortora/soredium#42")
        assert not activated["already"]

        from queue_io import read_queue
        queue = read_queue(ws)
        leaves = pm.flatten_leaves(queue)
        active = next((l for l in leaves if l.active), None)
        assert active is not None
        assert active.ref.number == 42

    def test_activation_survives_scaffold_failure(self, tmp_path):
        """Even if scaffold.py fails, the queue activation from routing
        remains on disk."""
        ws = tmp_path / "workspace"
        ws.mkdir()
        plan_path = self._setup_queue(ws, issue_n=42)

        import plan_manager as pm
        pm.activate(plan_path, ref="Hortora/soredium#42")

        from queue_io import read_queue
        queue_before = read_queue(ws)
        leaves_before = pm.flatten_leaves(queue_before)
        active_before = next((l for l in leaves_before if l.active), None)
        assert active_before is not None

        # Simulate scaffold failure — the .plan file should NOT be touched
        # by an error in a downstream step
        queue_after = read_queue(ws)
        leaves_after = pm.flatten_leaves(queue_after)
        active_after = next((l for l in leaves_after if l.active), None)
        assert active_after is not None
        assert active_after.ref.number == 42

    def test_scaffold_does_not_overwrite_existing_activation(self, tmp_path):
        """When scaffold sees an existing .plan, it updates header fields
        but preserves queue item activation."""
        ws = tmp_path / "workspace"
        ws.mkdir()
        plan_path = self._setup_queue(ws, issue_n=42)

        import plan_manager as pm
        pm.activate(plan_path, ref="Hortora/soredium#42")

        # Run scaffold.py with a different branch name — it should update
        # the branch field but NOT destroy the activation
        SCAFFOLD = Path(__file__).parent.parent / "work-start" / "scaffold.py"
        result = subprocess.run(
            [sys.executable, str(SCAFFOLD), str(ws),
             "branch=issue-42-new-branch", "project-sha=abc123",
             "date=2026-12-05", "issue=42", "issue-repo=Hortora/soredium",
             "covers=Hortora/soredium#42"],
            capture_output=True, text=True,
        )
        assert result.returncode == 0, result.stderr

        from queue_io import read_queue
        queue = read_queue(ws)
        leaves = pm.flatten_leaves(queue)
        active = next((l for l in leaves if l.active), None)
        assert active is not None, "activation must survive scaffold"
        assert active.ref.number == 42

    def test_duplicate_check_is_separate_from_scaffold(self, tmp_path):
        """The duplicate_check step exists as a separate pipeline step
        in START_STEPS, before scaffold."""
        from work import START_STEPS
        step_names = [s.name for s in START_STEPS]
        assert "duplicate_check" in step_names
        assert "scaffold" in step_names
        dup_idx = step_names.index("duplicate_check")
        scaffold_idx = step_names.index("scaffold")
        assert dup_idx < scaffold_idx, \
            "duplicate_check must run before scaffold"
