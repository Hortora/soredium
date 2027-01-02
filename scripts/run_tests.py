#!/usr/bin/env python3
"""Canonical test runner for soredium.

Every LLM session and CI pipeline runs tests through this script.
It encodes parallelism, timeouts, and test categorisation.

Usage:
    python3 scripts/run_tests.py                # fast tests only
    python3 scripts/run_tests.py --all          # everything
    python3 scripts/run_tests.py --integration  # integration tests only
    python3 scripts/run_tests.py --file tests/test_close.py  # one file
"""
import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FAST_SUITES = [
    "tests/test_queue_io.py",
    "tests/test_queue_path.py",
    "tests/test_plan_manager.py",
    "tests/test_plan_io.py",
    "tests/test_scaffold_api.py",
    "tests/test_queue_file_roundtrip.py",
    "tests/test_queue_done_state.py",
    "tests/test_queue_item_metadata.py",
    "tests/test_queue_home.py",
    "tests/test_alignment.py",
    "tests/test_defer_active.py",
    "tests/test_defer_remove.py",
    "tests/test_done_multi_repo.py",
    "tests/test_empty_branch_guard.py",
    "tests/test_move_on_gate.py",
    "tests/test_queue_activate.py",
    "tests/test_work_route.py",
    "tests/test_work_health.py",
    "tests/test_scope_commands.py",
    "tests/test_pipeline_files.py",
    "tests/test_work_level_before_queue.py",
    "tests/test_work_alignment_gate.py",
    "tests/test_worktrace.py",
    "tests/test_events.py",
    "tests/test_commands.py",
    "tests/test_discover.py",
    "tests/test_cli.py",
]

INTEGRATION_SUITES = [
    "tests/test_close.py",
    "tests/test_close_integration.py",
    "tests/test_close_batch.py",
    "tests/test_work_wrap_end.py",
    "tests/test_work_self_resolved.py",
    "tests/test_branch_base.py",
    "tests/test_landing_gates.py",
    "tests/test_clone_work_end.py",
    "tests/test_clone_manager.py",
    "tests/test_post_landing_verify.py",
    "tests/test_queue_notes_integration.py",
    "tests/test_work_pipeline.py",
    "tests/test_canonical_sync.py",
    "tests/test_landed_check.py",
    "tests/test_area_backup.py",
    "tests/test_slot_backup_setup.py",
]


def run(suites: list[str], parallel: bool = True) -> int:
    cmd = [sys.executable, "-m", "pytest"]
    if parallel:
        cmd.extend(["-n", "auto"])
    cmd.append("-v")
    cmd.extend(str(ROOT / s) for s in suites)
    print(f"Running: {' '.join(cmd[-len(suites)-2:])}")
    return subprocess.run(cmd, cwd=ROOT).returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--all", action="store_true", help="Run everything")
    group.add_argument("--integration", action="store_true", help="Integration tests only")
    group.add_argument("--fast", action="store_true", help="Fast tests only (default)")
    group.add_argument("--file", type=str, help="Run one test file")
    args = parser.parse_args()

    if args.file:
        return run([args.file])
    if args.integration:
        return run(INTEGRATION_SUITES)
    if args.all:
        rc = run(FAST_SUITES)
        if rc != 0:
            print("\nFast tests failed — skipping integration.")
            return rc
        return run(INTEGRATION_SUITES)
    return run(FAST_SUITES)


if __name__ == "__main__":
    sys.exit(main())
