"""Integration tests for work skip/defer/defer --remove pipelines (#711).

Each pipeline: manipulates the queue, checks out the base branch, and
leaves the empty branch for later cleanup.

NOTE: plan_io auto-provisions .notes and migrates .plan there when writing
to a git repo root. Tests read from .notes/.plan after the pipeline runs.
"""
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent / "project"
sys.path.insert(0, str(PROJECT_DIR))


def _init_repo(tmp_path, name="repo", base="main"):
    repo = tmp_path / name
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-b", base], check=True,
                   capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@test"],
                   capture_output=True, check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "test"],
                   capture_output=True, check=True)
    (repo / "src.py").write_text("print('hello')\n")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True,
                   capture_output=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "initial"],
                   check=True, capture_output=True)
    return repo


def _branch(repo, name):
    subprocess.run(["git", "-C", str(repo), "checkout", "-b", name],
                   check=True, capture_output=True)


def _current_branch(repo):
    r = subprocess.run(["git", "-C", str(repo), "branch", "--show-current"],
                       capture_output=True, text=True)
    return r.stdout.strip()


def _setup_queue(repo, content):
    """Write a .plan file at the repo root (simple layout for tests)."""
    (repo / ".plan").write_text(textwrap.dedent(content))
    return repo


def _read_plan(repo):
    """Read the .plan file from wherever it ended up (root or .notes)."""
    notes_plan = repo / ".notes" / ".plan"
    root_plan = repo / ".plan"
    if notes_plan.exists():
        return notes_plan.read_text()
    if root_plan.exists():
        return root_plan.read_text()
    raise FileNotFoundError(f"No .plan found at {root_plan} or {notes_plan}")


def _run_work(repo, *extra_args):
    cmd = ["python3", str(PROJECT_DIR / "work.py")] + list(extra_args)
    cmd += [f"workspace={repo}", f"project={repo}"]
    return subprocess.run(cmd, capture_output=True, text=True, cwd=str(repo))


def _parse_output(stdout):
    result = {}
    for line in stdout.splitlines():
        if "=" in line:
            k, _, v = line.partition("=")
            result[k.strip()] = v.strip()
    return result


QUEUE_CONTENT = """\
    ## State
    branch: issue-1-test
    issue-repo: o/r
    covers: o/r#1

    ## Queue
    - [ ] o/r#1 — first item ← active
    - [ ] o/r#2 — second item
"""


class TestSkipPipeline:
    def test_skip_completes_and_returns_to_main(self, tmp_path):
        repo = _init_repo(tmp_path)
        _branch(repo, "issue-1-test")
        _setup_queue(repo, QUEUE_CONTENT)
        result = _run_work(repo, "skip",
                           "branch=issue-1-test", "base_branch=main",
                           f"plan_path={repo / '.plan'}")
        output = _parse_output(result.stdout)
        assert output.get("ACTION") == "complete", f"stdout: {result.stdout}\nstderr: {result.stderr}"
        assert _current_branch(repo) == "main"

    def test_skip_item_stays_in_queue(self, tmp_path):
        repo = _init_repo(tmp_path)
        _branch(repo, "issue-1-test")
        _setup_queue(repo, QUEUE_CONTENT)
        _run_work(repo, "skip",
                  "branch=issue-1-test", "base_branch=main",
                  f"plan_path={repo / '.plan'}")
        content = _read_plan(repo)
        assert "o/r#1" in content

    def test_skip_activates_next_item(self, tmp_path):
        repo = _init_repo(tmp_path)
        _branch(repo, "issue-1-test")
        _setup_queue(repo, QUEUE_CONTENT)
        _run_work(repo, "skip",
                  "branch=issue-1-test", "base_branch=main",
                  f"plan_path={repo / '.plan'}")
        content = _read_plan(repo)
        active_lines = [l for l in content.splitlines() if "← active" in l]
        assert any("o/r#2" in l for l in active_lines)

    def test_skip_leaves_branch_intact(self, tmp_path):
        repo = _init_repo(tmp_path)
        _branch(repo, "issue-1-test")
        _setup_queue(repo, QUEUE_CONTENT)
        _run_work(repo, "skip",
                  "branch=issue-1-test", "base_branch=main",
                  f"plan_path={repo / '.plan'}")
        branches = subprocess.run(["git", "-C", str(repo), "branch"],
                                  capture_output=True, text=True)
        assert "issue-1-test" in branches.stdout


class TestDeferPipeline:
    def test_defer_moves_to_deferred_and_returns_to_main(self, tmp_path):
        repo = _init_repo(tmp_path)
        _branch(repo, "issue-1-test")
        _setup_queue(repo, QUEUE_CONTENT)
        result = _run_work(repo, "defer",
                           "branch=issue-1-test", "base_branch=main",
                           f"plan_path={repo / '.plan'}")
        output = _parse_output(result.stdout)
        assert output.get("ACTION") == "complete", f"stdout: {result.stdout}\nstderr: {result.stderr}"
        assert _current_branch(repo) == "main"
        content = _read_plan(repo)
        assert "Deferred" in content

    def test_defer_activates_next_item(self, tmp_path):
        repo = _init_repo(tmp_path)
        _branch(repo, "issue-1-test")
        _setup_queue(repo, QUEUE_CONTENT)
        _run_work(repo, "defer",
                  "branch=issue-1-test", "base_branch=main",
                  f"plan_path={repo / '.plan'}")
        content = _read_plan(repo)
        active_lines = [l for l in content.splitlines() if "← active" in l]
        assert any("o/r#2" in l for l in active_lines)


class TestDeferRemovePipeline:
    def test_defer_remove_completes_and_returns_to_main(self, tmp_path):
        repo = _init_repo(tmp_path)
        _branch(repo, "issue-1-test")
        _setup_queue(repo, QUEUE_CONTENT)
        result = _run_work(repo, "defer", "remove=yes",
                           "branch=issue-1-test", "base_branch=main",
                           f"plan_path={repo / '.plan'}")
        output = _parse_output(result.stdout)
        assert output.get("ACTION") == "complete", f"stdout: {result.stdout}\nstderr: {result.stderr}"
        assert _current_branch(repo) == "main"

    def test_defer_remove_drops_item_from_queue(self, tmp_path):
        repo = _init_repo(tmp_path)
        _branch(repo, "issue-1-test")
        _setup_queue(repo, QUEUE_CONTENT)
        _run_work(repo, "defer", "remove=yes",
                  "branch=issue-1-test", "base_branch=main",
                  f"plan_path={repo / '.plan'}")
        content = _read_plan(repo)
        queue_section = content.split("## Queue")[1] if "## Queue" in content else ""
        assert "o/r#1" not in queue_section

    def test_defer_remove_does_not_add_to_deferred(self, tmp_path):
        repo = _init_repo(tmp_path)
        _branch(repo, "issue-1-test")
        _setup_queue(repo, QUEUE_CONTENT)
        _run_work(repo, "defer", "remove=yes",
                  "branch=issue-1-test", "base_branch=main",
                  f"plan_path={repo / '.plan'}")
        content = _read_plan(repo)
        if "## Deferred" in content:
            deferred = content.split("## Deferred")[1]
            assert "first item" not in deferred

    def test_defer_remove_activates_next_item(self, tmp_path):
        repo = _init_repo(tmp_path)
        _branch(repo, "issue-1-test")
        _setup_queue(repo, QUEUE_CONTENT)
        _run_work(repo, "defer", "remove=yes",
                  "branch=issue-1-test", "base_branch=main",
                  f"plan_path={repo / '.plan'}")
        content = _read_plan(repo)
        active_lines = [l for l in content.splitlines() if "← active" in l]
        assert any("o/r#2" in l for l in active_lines)
