#!/usr/bin/env python3
"""plan_manager remove_active command (#711).

remove_active removes the active item from the queue entirely (not to
deferred) and activates the next open item.  Used by `work defer --remove`.
"""
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

PLAN_MANAGER = Path(__file__).resolve().parent.parent / "work-slot" / "plan_manager.py"
sys.path.insert(0, str(PLAN_MANAGER.parent))

import plan_manager  # noqa: E402


def run_pm(tmp_path, command, **opts):
    queue_file = tmp_path / ".queue"
    args = ["python3", str(PLAN_MANAGER), command, str(queue_file)]
    for k, v in opts.items():
        args.append(f"{k}={v}")
    return subprocess.run(args, capture_output=True, text=True)


def write_queue(tmp_path, content):
    (tmp_path / ".queue").write_text(textwrap.dedent(content))


class TestRemoveActive:
    def test_removes_active_from_queue_not_to_deferred(self, tmp_path):
        write_queue(tmp_path, """\
            ## State
            branch: issue-1-x
            issue-repo: o/r
            covers: o/r#1

            ## Queue
            - [ ] o/r#1 — first item ← active
            - [ ] o/r#2 — second item
        """)
        result = run_pm(tmp_path, "remove-active")
        assert result.returncode == 0
        assert "REMOVED=o/r#1" in result.stdout
        content = (tmp_path / ".queue").read_text()
        assert "o/r#1" not in content.split("## Queue")[1] if "## Queue" in content else True
        assert "Deferred" not in content or "o/r#1" not in content.split("## Deferred")[-1]

    def test_activates_next_item(self, tmp_path):
        write_queue(tmp_path, """\
            ## State
            branch: issue-1-x
            issue-repo: o/r
            covers: o/r#1

            ## Queue
            - [ ] o/r#1 — first item ← active
            - [ ] o/r#2 — second item
            - [ ] o/r#3 — third item
        """)
        result = run_pm(tmp_path, "remove-active")
        assert result.returncode == 0
        assert "NEXT=o/r#2" in result.stdout

    def test_clears_state_branch(self, tmp_path):
        write_queue(tmp_path, """\
            ## State
            branch: issue-1-x
            issue-repo: o/r
            covers: o/r#1

            ## Queue
            - [ ] o/r#1 — first item ← active
            - [ ] o/r#2 — second item
        """)
        run_pm(tmp_path, "remove-active")
        content = (tmp_path / ".queue").read_text()
        for line in content.splitlines():
            if line.startswith("branch:"):
                assert line.strip() == "branch:" or "issue-1-x" not in line

    def test_fails_with_no_active_item(self, tmp_path):
        write_queue(tmp_path, """\
            ## State
            issue-repo: o/r

            ## Queue
            - [ ] o/r#1 — first item
            - [ ] o/r#2 — second item
        """)
        result = run_pm(tmp_path, "remove-active")
        assert result.returncode != 0

    def test_last_item_removed_leaves_empty_queue(self, tmp_path):
        write_queue(tmp_path, """\
            ## State
            branch: issue-1-x
            issue-repo: o/r
            covers: o/r#1

            ## Queue
            - [ ] o/r#1 — only item ← active
        """)
        result = run_pm(tmp_path, "remove-active")
        assert result.returncode == 0
        assert "NEXT=" in result.stdout
        content = (tmp_path / ".queue").read_text()
        assert "o/r#1" not in content.split("## Queue")[1] if "## Queue" in content else True

    def test_item_not_in_deferred_section(self, tmp_path):
        """Verify remove_active does NOT add item to deferred, unlike defer_active."""
        write_queue(tmp_path, """\
            ## State
            branch: issue-1-x
            issue-repo: o/r
            covers: o/r#1

            ## Queue
            - [ ] o/r#1 — first item ← active
            - [ ] o/r#2 — second item
        """)
        run_pm(tmp_path, "remove-active")
        content = (tmp_path / ".queue").read_text()
        if "## Deferred" in content:
            deferred_section = content.split("## Deferred")[1]
            assert "first item" not in deferred_section
