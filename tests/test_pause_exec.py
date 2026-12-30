"""Tests for work-pause/pause_exec.py"""

import subprocess
from pathlib import Path
import pytest


PAUSE_EXEC = Path(__file__).parent.parent / "work-pause" / "pause_exec.py"


@pytest.fixture
def clean_git_repo(tmp_path):
    """Create a clean git repository."""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
    # Initial commit
    (repo / "README.md").write_text("test")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True)
    subprocess.run(["git", "branch", "-M", "main"], cwd=repo, check=True, capture_output=True)
    return repo


@pytest.fixture
def dirty_git_repo(clean_git_repo):
    """Create a repo with uncommitted changes."""
    (clean_git_repo / "file.txt").write_text("dirty")
    return clean_git_repo


@pytest.fixture
def workspace_with_stack(tmp_path):
    """Create workspace with design/.pause-stack directory."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    subprocess.run(["git", "init"], cwd=workspace, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=workspace, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=workspace, check=True)

    # Create design dir and stack
    design = workspace / "design"
    design.mkdir()
    stack = design / ".pause-stack"
    stack.write_text("")

    # Initial commit
    subprocess.run(["git", "add", "."], cwd=workspace, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=workspace, check=True)
    # Ensure we're on main (already default branch in modern git)
    subprocess.run(["git", "branch", "-M", "main"], cwd=workspace, check=True, capture_output=True)

    return workspace


# ---------------------------------------------------------------------------
# commit-wip tests
# ---------------------------------------------------------------------------

def test_commit_wip_clean_repo(clean_git_repo):
    """commit-wip on clean repo outputs COMMITTED=clean."""
    result = subprocess.run(
        ["python3", str(PAUSE_EXEC), "commit-wip", str(clean_git_repo), "message=WIP test"],
        capture_output=True,
        text=True
    )
    assert result.returncode == 0
    assert "COMMITTED=clean" in result.stdout


def test_commit_wip_dirty_repo(dirty_git_repo):
    """commit-wip on dirty repo creates WIP commit."""
    result = subprocess.run(
        ["python3", str(PAUSE_EXEC), "commit-wip", str(dirty_git_repo), "message=WIP test"],
        capture_output=True,
        text=True
    )
    assert result.returncode == 0
    assert "COMMITTED=yes" in result.stdout

    # Verify commit was created
    log_result = subprocess.run(
        ["git", "-C", str(dirty_git_repo), "log", "-1", "--format=%s"],
        capture_output=True,
        text=True
    )
    assert "WIP test" in log_result.stdout


def test_commit_wip_missing_message():
    """commit-wip without message= fails."""
    result = subprocess.run(
        ["python3", str(PAUSE_EXEC), "commit-wip", "/tmp"],
        capture_output=True,
        text=True
    )
    assert result.returncode == 1
    assert "ERROR=missing_message" in result.stdout or "ERROR=missing_args" in result.stdout


def test_commit_wip_invalid_repo():
    """commit-wip on non-git directory fails."""
    result = subprocess.run(
        ["python3", str(PAUSE_EXEC), "commit-wip", "/tmp", "message=test"],
        capture_output=True,
        text=True
    )
    assert result.returncode == 1
    assert "ERROR=git_status_failed" in result.stdout


# ---------------------------------------------------------------------------
# push-and-stack tests
# ---------------------------------------------------------------------------

def test_push_and_stack_happy_path(workspace_with_stack, clean_git_repo, tmp_path):
    """push-and-stack succeeds with repos on working branch."""
    # Create working branch in both repos
    workspace = workspace_with_stack
    project = clean_git_repo

    subprocess.run(["git", "-C", str(workspace), "checkout", "-b", "issue-1-test"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(project), "checkout", "-b", "issue-1-test"], check=True, capture_output=True)

    result = subprocess.run(
        ["python3", str(PAUSE_EXEC), "push-and-stack",
         str(workspace), str(project),
         "branch=issue-1-test", "issue=1", "base-branch=main"],
        capture_output=True,
        text=True
    )

    assert result.returncode == 0, result.stdout
    assert "STACKED=yes" in result.stdout
    assert "PROJECT_BACKED_UP=refs/backup/repo/issue-1-test" in result.stdout
    assert "WORKSPACE_BACKED_UP=refs/backup/workspace/issue-1-test" in result.stdout
    assert "PUSHED" not in result.stdout

    # Verify stack entry was added
    stack_file = workspace / ".pause-stack"
    stack_content = stack_file.read_text()
    assert "branch: issue-1-test" in stack_content
    assert "issue: 1" in stack_content


def _bare_remote(tmp_path, repo, name="remote.git"):
    bare = tmp_path / name
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", str(bare)], check=True)
    subprocess.run(["git", "-C", str(repo), "push", "-q", "origin", "HEAD:main"], check=True,
                   capture_output=True)
    return bare


def _refs(repo):
    return subprocess.run(["git", "-C", str(repo), "for-each-ref", "--format=%(refname)"],
                          capture_output=True, text=True).stdout.split()


def test_push_and_stack_pushes_nothing(workspace_with_stack, clean_git_repo, tmp_path):
    """#515: pausing never sends a branch or the stack to a remote."""
    workspace = workspace_with_stack
    project = clean_git_repo
    subprocess.run(["git", "-C", str(project), "branch", "-M", "main"], check=True, capture_output=True)
    project_remote = _bare_remote(tmp_path, project, "project.git")
    workspace_remote = _bare_remote(tmp_path, workspace, "workspace.git")
    remote_main = subprocess.run(["git", "-C", str(workspace_remote), "rev-parse", "main"],
                                 capture_output=True, text=True).stdout.strip()

    subprocess.run(["git", "-C", str(workspace), "checkout", "-b", "issue-2-test"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(project), "checkout", "-b", "issue-2-test"], check=True, capture_output=True)
    (project / "work.txt").write_text("work")
    subprocess.run(["git", "-C", str(project), "add", "."], check=True)
    subprocess.run(["git", "-C", str(project), "commit", "-m", "work"], check=True, capture_output=True)

    result = subprocess.run(
        ["python3", str(PAUSE_EXEC), "push-and-stack",
         str(workspace), str(project),
         "branch=issue-2-test", "issue=2", "base-branch=main"],
        capture_output=True,
        text=True
    )

    assert result.returncode == 0, result.stdout
    assert "STACKED=yes" in result.stdout
    assert _refs(project_remote) == ["refs/heads/main"]
    assert _refs(workspace_remote) == ["refs/heads/main"]
    assert subprocess.run(["git", "-C", str(workspace_remote), "rev-parse", "main"],
                          capture_output=True, text=True).stdout.strip() == remote_main
    assert "refs/backup/repo/issue-2-test" in _refs(project)


def test_push_and_stack_captures_active_slug(workspace_with_stack, clean_git_repo):
    """push-and-stack saves .notes/.active-slug to the stack entry (#708)."""
    workspace = workspace_with_stack
    project = clean_git_repo

    # Set up active slug in project's .notes
    notes = project / ".notes"
    notes.mkdir()
    (notes / ".active-slug").write_text("issue-42-auth-flow\n")

    subprocess.run(["git", "-C", str(workspace), "checkout", "-b", "issue-1-test"],
                   check=True, capture_output=True)
    subprocess.run(["git", "-C", str(project), "checkout", "-b", "issue-1-test"],
                   check=True, capture_output=True)

    result = subprocess.run(
        ["python3", str(PAUSE_EXEC), "push-and-stack",
         str(workspace), str(project),
         "branch=issue-1-test", "issue=1", "base-branch=main"],
        capture_output=True,
        text=True
    )

    assert result.returncode == 0, result.stdout
    assert "STACKED=yes" in result.stdout

    stack_file = workspace / ".pause-stack"
    content = stack_file.read_text()
    assert "active_slug: issue-42-auth-flow" in content


def test_push_and_stack_no_slug_when_absent(workspace_with_stack, clean_git_repo):
    """push-and-stack omits active_slug when .notes/.active-slug is absent (#708)."""
    workspace = workspace_with_stack
    project = clean_git_repo

    subprocess.run(["git", "-C", str(workspace), "checkout", "-b", "issue-1-test"],
                   check=True, capture_output=True)
    subprocess.run(["git", "-C", str(project), "checkout", "-b", "issue-1-test"],
                   check=True, capture_output=True)

    result = subprocess.run(
        ["python3", str(PAUSE_EXEC), "push-and-stack",
         str(workspace), str(project),
         "branch=issue-1-test", "issue=1", "base-branch=main"],
        capture_output=True,
        text=True
    )

    assert result.returncode == 0, result.stdout

    stack_file = workspace / ".pause-stack"
    content = stack_file.read_text()
    assert "active_slug" not in content


def test_push_and_stack_missing_branch_arg():
    """push-and-stack without branch= fails."""
    result = subprocess.run(
        ["python3", str(PAUSE_EXEC), "push-and-stack", "/tmp/ws", "/tmp/proj", "issue=1"],
        capture_output=True,
        text=True
    )
    assert result.returncode == 1
    assert "ERROR=" in result.stdout


def test_push_and_stack_missing_issue_arg():
    """push-and-stack without issue= fails."""
    result = subprocess.run(
        ["python3", str(PAUSE_EXEC), "push-and-stack", "/tmp/ws", "/tmp/proj", "branch=test"],
        capture_output=True,
        text=True
    )
    assert result.returncode == 1
    assert "ERROR=" in result.stdout


def test_push_and_stack_checkout_main(workspace_with_stack, clean_git_repo):
    """push-and-stack checks out base-branch in project and main in workspace."""
    workspace = workspace_with_stack
    project = clean_git_repo

    subprocess.run(["git", "-C", str(workspace), "checkout", "-b", "issue-3-test"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(project), "checkout", "-b", "issue-3-test"], check=True, capture_output=True)

    result = subprocess.run(
        ["python3", str(PAUSE_EXEC), "push-and-stack",
         str(workspace), str(project),
         "branch=issue-3-test", "issue=3", "base-branch=main"],
        capture_output=True,
        text=True
    )

    assert result.returncode == 0

    # Verify repos are on correct branches
    ws_branch = subprocess.run(
        ["git", "-C", str(workspace), "branch", "--show-current"],
        capture_output=True,
        text=True
    ).stdout.strip()
    assert ws_branch == "main"

    proj_branch = subprocess.run(
        ["git", "-C", str(project), "branch", "--show-current"],
        capture_output=True,
        text=True
    ).stdout.strip()
    assert proj_branch == "main"


def test_push_and_stack_dirty_workspace(workspace_with_stack, clean_git_repo):
    """push-and-stack succeeds even when workspace has dirty files (hook artifacts)."""
    workspace = workspace_with_stack
    project = clean_git_repo

    subprocess.run(["git", "-C", str(workspace), "checkout", "-b", "issue-7-test"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(project), "checkout", "-b", "issue-7-test"], check=True, capture_output=True)

    # Simulate hook-modified files that appear after WIP commit
    (workspace / ".work-progress").write_text("code_review=done\n")
    (workspace / ".wrap-log.jsonl").write_text('{"step": "review"}\n')

    result = subprocess.run(
        ["python3", str(PAUSE_EXEC), "push-and-stack",
         str(workspace), str(project),
         "branch=issue-7-test", "issue=7", "base-branch=main"],
        capture_output=True,
        text=True
    )

    assert result.returncode == 0, f"push-and-stack failed: {result.stdout}"
    assert "STACKED=yes" in result.stdout
    assert "STASHED=" not in result.stdout
    assert "LATE_WIP=workspace" in result.stdout
    assert subprocess.run(["git", "-C", str(workspace), "stash", "list"],
                          capture_output=True, text=True).stdout == ""
    on_branch = subprocess.run(
        ["git", "-C", str(workspace), "show", "issue-7-test:.work-progress"],
        capture_output=True, text=True)
    assert on_branch.stdout == "code_review=done\n"       # kept, on the branch it belongs to

    ws_branch = subprocess.run(
        ["git", "-C", str(workspace), "branch", "--show-current"],
        capture_output=True, text=True
    ).stdout.strip()
    assert ws_branch == "main"

    stack_file = workspace / ".pause-stack"
    assert "branch: issue-7-test" in stack_file.read_text()


def test_push_and_stack_dirty_project(workspace_with_stack, clean_git_repo):
    """push-and-stack succeeds even when project has dirty files."""
    workspace = workspace_with_stack
    project = clean_git_repo

    subprocess.run(["git", "-C", str(workspace), "checkout", "-b", "issue-8-test"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(project), "checkout", "-b", "issue-8-test"], check=True, capture_output=True)

    # Simulate dirty project repo
    (project / "uncommitted.txt").write_text("dirty")

    result = subprocess.run(
        ["python3", str(PAUSE_EXEC), "push-and-stack",
         str(workspace), str(project),
         "branch=issue-8-test", "issue=8", "base-branch=main"],
        capture_output=True,
        text=True
    )

    assert result.returncode == 0, f"push-and-stack failed: {result.stdout}"
    assert "STACKED=yes" in result.stdout

    proj_branch = subprocess.run(
        ["git", "-C", str(project), "branch", "--show-current"],
        capture_output=True, text=True
    ).stdout.strip()
    assert proj_branch == "main"
    assert subprocess.run(["git", "-C", str(project), "stash", "list"],
                          capture_output=True, text=True).stdout == ""
    assert subprocess.run(["git", "-C", str(project), "show", "issue-8-test:uncommitted.txt"],
                          capture_output=True, text=True).stdout == "dirty"


# ---------------------------------------------------------------------------
# General tests
# ---------------------------------------------------------------------------

def test_unknown_subcommand():
    """Unknown subcommand fails."""
    result = subprocess.run(
        ["python3", str(PAUSE_EXEC), "unknown"],
        capture_output=True,
        text=True
    )
    assert result.returncode == 1
    assert "ERROR=unknown_subcommand" in result.stdout


def test_missing_subcommand():
    """No subcommand fails."""
    result = subprocess.run(
        ["python3", str(PAUSE_EXEC)],
        capture_output=True,
        text=True
    )
    assert result.returncode == 1
    assert "ERROR=missing_subcommand" in result.stdout


# ---------------------------------------------------------------------------
# Slot-aware pause tests (clone context)
# ---------------------------------------------------------------------------

@pytest.fixture
def slot_clone_setup(tmp_path):
    """Create a slot layout: original repos + clone-based slot.

    Layout:
      tmp_path/
        family/
          project/          <- original project repo
          worktrees/
            3/
              project/      <- git clone --shared of family/project
              work/         <- git clone --shared of workspace
        workspace/          <- original workspace repo (with design/.pause-stack)
    """
    family = tmp_path / "family"
    family.mkdir()

    # Original project repo
    orig_project = family / "project"
    orig_project.mkdir()
    subprocess.run(["git", "init"], cwd=orig_project, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=orig_project, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=orig_project, check=True)
    (orig_project / "README.md").write_text("project")
    subprocess.run(["git", "add", "."], cwd=orig_project, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=orig_project, check=True)
    subprocess.run(["git", "branch", "-M", "main"], cwd=orig_project, check=True, capture_output=True)

    # Original workspace repo
    orig_workspace = tmp_path / "workspace"
    orig_workspace.mkdir()
    subprocess.run(["git", "init"], cwd=orig_workspace, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=orig_workspace, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=orig_workspace, check=True)
    design = orig_workspace / "design"
    design.mkdir()
    (design / ".pause-stack").write_text("")
    subprocess.run(["git", "add", "."], cwd=orig_workspace, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=orig_workspace, check=True)
    subprocess.run(["git", "branch", "-M", "main"], cwd=orig_workspace, check=True, capture_output=True)

    # Create slot directory
    slot_dir = family / "worktrees" / "3"
    slot_dir.mkdir(parents=True)
    (slot_dir / ".slot").write_text("# Slot 3\n")

    # Clone project into slot
    slot_project = slot_dir / "project"
    subprocess.run(
        ["git", "clone", "--shared", str(orig_project), str(slot_project)],
        check=True, capture_output=True,
    )
    subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=slot_project, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=slot_project, check=True)
    subprocess.run(["git", "-C", str(slot_project), "remote", "rename", "origin", "local"],
                   check=True, capture_output=True)
    subprocess.run(["git", "-C", str(slot_project), "checkout", "-b", "issue-50-feature"],
                   check=True, capture_output=True)

    # Clone workspace into slot
    slot_workspace = slot_dir / "work"
    subprocess.run(
        ["git", "clone", "--shared", str(orig_workspace), str(slot_workspace)],
        check=True, capture_output=True,
    )
    subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=slot_workspace, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=slot_workspace, check=True)
    subprocess.run(["git", "-C", str(slot_workspace), "remote", "rename", "origin", "local"],
                   check=True, capture_output=True)
    subprocess.run(["git", "-C", str(slot_workspace), "checkout", "-b", "issue-50-feature"],
                   check=True, capture_output=True)
    # Ensure design dir exists in workspace clone
    (slot_workspace / "design").mkdir(exist_ok=True)

    return {
        "family": family,
        "orig_project": orig_project,
        "orig_workspace": orig_workspace,
        "slot_dir": slot_dir,
        "slot_project": slot_project,
        "slot_workspace": slot_workspace,
    }


def test_pause_in_slot_writes_to_original_workspace(slot_clone_setup):
    """When pausing from a slot clone, stack entry should be written to
    the original workspace's pause stack, not the clone's."""
    s = slot_clone_setup

    result = subprocess.run(
        ["python3", str(PAUSE_EXEC), "push-and-stack",
         str(s["slot_workspace"]), str(s["slot_project"]),
         "branch=issue-50-feature", "issue=50", "base-branch=main"],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0
    assert "STACKED=yes" in result.stdout

    # The entry reaches the ORIGINAL workspace, where every session reads the stack
    orig_stack = s["orig_workspace"] / ".pause-stack"
    orig_content = orig_stack.read_text()
    assert "branch: issue-50-feature" in orig_content
    assert "PROJECT_BACKED_UP=refs/backup/3/issue-50-feature" in result.stdout
    assert "refs/backup/3/issue-50-feature" in _refs(s["orig_project"])
    merges = subprocess.run(["git", "-C", str(s["orig_workspace"]), "rev-list", "--merges", "--count", "main"],
                            capture_output=True, text=True).stdout.strip()
    assert merges == "0"


def test_pause_in_slot_leaves_a_busy_canonical_workspace_alone(slot_clone_setup):
    """The canonical workspace may be on another branch with uncommitted work. Pausing a
    slot used to check out main there and pull."""
    s = slot_clone_setup
    canon = s["orig_workspace"]
    subprocess.run(["git", "-C", str(canon), "checkout", "-q", "-b", "someone-elses-work"], check=True)
    (canon / "draft.md").write_text("uncommitted\n")

    result = subprocess.run(
        ["python3", str(PAUSE_EXEC), "push-and-stack",
         str(s["slot_workspace"]), str(s["slot_project"]),
         "branch=issue-50-feature", "issue=50", "base-branch=main"],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stdout
    head = subprocess.run(["git", "-C", str(canon), "branch", "--show-current"],
                          capture_output=True, text=True).stdout.strip()
    assert head == "someone-elses-work"
    assert (canon / "draft.md").read_text() == "uncommitted\n"
    on_main = subprocess.run(["git", "-C", str(canon), "show", "main:.pause-stack"],
                             capture_output=True, text=True).stdout
    assert "branch: issue-50-feature" in on_main


def test_pause_in_slot_includes_slot_path(slot_clone_setup):
    """Stack entry written from a slot should include the slot directory path."""
    s = slot_clone_setup

    subprocess.run(
        ["python3", str(PAUSE_EXEC), "push-and-stack",
         str(s["slot_workspace"]), str(s["slot_project"]),
         "branch=issue-50-feature", "issue=50", "base-branch=main"],
        capture_output=True,
        text=True,
    )

    orig_stack = s["orig_workspace"] / ".pause-stack"
    orig_content = orig_stack.read_text()
    assert f"slot: {s['slot_dir']}" in orig_content


def test_pause_outside_slot_has_no_slot_field(workspace_with_stack, clean_git_repo):
    """When pausing from a normal (non-slot) repo, no slot field should appear."""
    workspace = workspace_with_stack
    project = clean_git_repo

    subprocess.run(["git", "-C", str(workspace), "checkout", "-b", "issue-1-test"],
                   check=True, capture_output=True)
    subprocess.run(["git", "-C", str(project), "checkout", "-b", "issue-1-test"],
                   check=True, capture_output=True)

    subprocess.run(
        ["python3", str(PAUSE_EXEC), "push-and-stack",
         str(workspace), str(project),
         "branch=issue-1-test", "issue=1", "base-branch=main"],
        capture_output=True,
        text=True,
    )

    stack_file = workspace / ".pause-stack"
    content = stack_file.read_text()
    assert "branch: issue-1-test" in content
    assert "slot:" not in content


class TestPauseIntent:
    def test_write_intent_creates_file(self, tmp_path):
        workspace = tmp_path / "workspace"
        (workspace / "design").mkdir(parents=True)
        result = subprocess.run(
            ["python3", str(PAUSE_EXEC), "write-intent",
             str(workspace), "branch=issue-42-foo"],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        assert "INTENT=written" in result.stdout
        intent = (workspace / ".pausing").read_text()
        assert "branch: issue-42-foo" in intent
        assert "wip_project: pending" in intent
        assert "checkout_main: pending" in intent

    def test_update_intent_marks_step_done(self, tmp_path):
        workspace = tmp_path / "workspace"
        (workspace / "design").mkdir(parents=True)
        subprocess.run(
            ["python3", str(PAUSE_EXEC), "write-intent",
             str(workspace), "branch=issue-42-foo"],
            capture_output=True, text=True, check=True,
        )
        result = subprocess.run(
            ["python3", str(PAUSE_EXEC), "update-intent",
             str(workspace), "step=wip_project"],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        intent = (workspace / ".pausing").read_text()
        assert "wip_project: done" in intent
        assert "wip_workspace: pending" in intent

    def test_clear_intent_removes_file(self, tmp_path):
        workspace = tmp_path / "workspace"
        (workspace / "design").mkdir(parents=True)
        subprocess.run(
            ["python3", str(PAUSE_EXEC), "write-intent",
             str(workspace), "branch=issue-42-foo"],
            capture_output=True, text=True, check=True,
        )
        assert (workspace / ".pausing").exists()
        result = subprocess.run(
            ["python3", str(PAUSE_EXEC), "clear-intent", str(workspace)],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        assert not (workspace / ".pausing").exists()

    def test_update_intent_noop_when_no_file(self, tmp_path):
        workspace = tmp_path / "workspace"
        (workspace / "design").mkdir(parents=True)
        result = subprocess.run(
            ["python3", str(PAUSE_EXEC), "update-intent",
             str(workspace), "step=wip_project"],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
