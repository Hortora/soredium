"""Tests for project/ctx.py — context field extraction and path resolution."""

import subprocess
import sys
from pathlib import Path

import pytest


SCRIPT = Path(__file__).parent.parent / "project" / "ctx.py"
PROJECT_ROOT = Path(__file__).parent.parent


def run_ctx(cwd: Path) -> subprocess.CompletedProcess:
    """Execute ctx.py in the given directory."""
    return subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
        cwd=str(cwd),
    )


def parse(result: subprocess.CompletedProcess) -> dict:
    """Parse ctx.py output into a dict."""
    return dict(
        line.split("=", 1)
        for line in result.stdout.strip().splitlines()
        if "=" in line
    )


def init_repo(path: Path, claude_md: str = "") -> Path:
    """Initialize a git repo with optional CLAUDE.md content."""
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init"], cwd=str(path), capture_output=True, check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", "Test"], capture_output=True)
    subprocess.run(["git", "-C", str(path), "config", "user.email", "test@test.com"], capture_output=True)
    subprocess.run(
        ["git", "commit", "--allow-empty", "-m", "init"],
        cwd=str(path),
        capture_output=True,
        check=True,
    )
    if claude_md:
        (path / "CLAUDE.md").write_text(claude_md)
    return path


class TestPathResolution:
    """Test workspace/project path resolution via symlinks."""

    def test_single_repo_mode(self, tmp_path):
        """No symlinks → WORKSPACE==PROJECT, SINGLE_REPO=yes."""
        repo = init_repo(tmp_path / "repo")
        result = run_ctx(repo)
        data = parse(result)

        assert result.returncode == 0
        assert data["WORKSPACE"] == data["PROJECT"]
        assert data["SINGLE_REPO"] == "yes"

    def test_workspace_with_proj_symlink(self, tmp_path):
        """proj/ in workspace → WORKSPACE != PROJECT."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (workspace / "proj").symlink_to(project)

        result = run_ctx(workspace)
        data = parse(result)

        assert result.returncode == 0
        assert data["WORKSPACE"] == str(workspace)
        assert data["PROJECT"] == str(project)
        assert data["SINGLE_REPO"] == "no"

    def test_project_with_wksp_symlink(self, tmp_path):
        """wksp/ in project → WORKSPACE != PROJECT."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (project / "wksp").symlink_to(workspace)

        result = run_ctx(project)
        data = parse(result)

        assert result.returncode == 0
        assert data["WORKSPACE"] == str(workspace)
        assert data["PROJECT"] == str(project)
        assert data["SINGLE_REPO"] == "no"

    def test_returns_resolved_paths_not_symlink_paths(self, tmp_path):
        """Verify resolved paths, not symlink paths, are returned."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (workspace / "proj").symlink_to(project)
        out = parse(run_ctx(workspace))
        assert Path(out["PROJECT"]).resolve() == project.resolve()
        assert Path(out["WORKSPACE"]).resolve() == workspace.resolve()

    def test_self_referencing_proj_falls_through_to_wksp(self, tmp_path):
        """proj -> . (self-reference) is skipped; wksp used instead."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (project / "proj").symlink_to(".")
        (project / "wksp").symlink_to(workspace)

        data = parse(run_ctx(project))

        assert data["WORKSPACE"] == str(workspace)
        assert data["PROJECT"] == str(project)
        assert data["SINGLE_REPO"] == "no"

    def test_self_referencing_proj_without_wksp_is_single(self, tmp_path):
        """proj -> . with no wksp → single-repo mode."""
        repo = init_repo(tmp_path / "repo")
        (repo / "proj").symlink_to(".")

        data = parse(run_ctx(repo))

        assert data["SINGLE_REPO"] == "yes"

    def test_current_branch_captured(self, tmp_path):
        """CURRENT_BRANCH reflects the active git branch."""
        repo = init_repo(tmp_path / "project")
        subprocess.run(["git", "-C", str(repo), "checkout", "-b", "feat/test-branch"], capture_output=True)
        out = parse(run_ctx(repo))
        assert out["CURRENT_BRANCH"] == "feat/test-branch"


class TestBrokenSymlinkResolution:
    """Test workspace resolution when wksp/proj symlinks have broken targets."""

    def test_wksp_points_to_nonexistent_subdir(self, tmp_path):
        """wksp → ../workspace/engine where workspace/ exists but workspace/engine/ doesn't."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (project / "wksp").symlink_to("../workspace/engine")

        result = run_ctx(project)
        data = parse(result)

        assert result.returncode == 0
        assert data["WORKSPACE"] == str(workspace)
        assert data["PROJECT"] == str(project)
        assert data["SINGLE_REPO"] == "no"

    def test_proj_points_to_nonexistent_subdir(self, tmp_path):
        """proj → ../project/submodule where project/ exists but project/submodule/ doesn't."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (workspace / "proj").symlink_to("../project/submodule")

        result = run_ctx(workspace)
        data = parse(result)

        assert result.returncode == 0
        assert data["WORKSPACE"] == str(workspace)
        assert data["PROJECT"] == str(project)
        assert data["SINGLE_REPO"] == "no"

    def test_totally_broken_wksp_falls_to_single_repo(self, tmp_path):
        """wksp → /nonexistent/path with no git root anywhere in chain."""
        project = init_repo(tmp_path / "project")
        (project / "wksp").symlink_to("/nonexistent/path/that/does/not/exist")

        result = run_ctx(project)
        data = parse(result)

        assert result.returncode == 0
        assert data["SINGLE_REPO"] == "yes"

    def test_wksp_target_exists_still_works(self, tmp_path):
        """Normal case: wksp target exists — verify no regression."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (project / "wksp").symlink_to(workspace)

        result = run_ctx(project)
        data = parse(result)

        assert result.returncode == 0
        assert data["WORKSPACE"] == str(workspace)
        assert data["SINGLE_REPO"] == "no"

    def test_wksp_deeply_nested_walks_up(self, tmp_path):
        """wksp → ../workspace/a/b/c where workspace/ is the git root."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (project / "wksp").symlink_to("../workspace/a/b/c")

        result = run_ctx(project)
        data = parse(result)

        assert result.returncode == 0
        assert data["WORKSPACE"] == str(workspace)
        assert data["SINGLE_REPO"] == "no"


class TestSlotWorkspaceResolution:
    """#215: wksp symlink inside a slot clone points to a workspace subdir."""

    def test_wksp_to_existing_subdir_returns_subdir(self, tmp_path):
        """wksp → ../work/engine where work/ is a git repo and engine/ exists.
        WORKSPACE should be the subdir, not the git root, so .meta resolves."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "work")
        subdir = workspace / "engine"
        subdir.mkdir()
        (project / "wksp").symlink_to("../work/engine")

        result = run_ctx(project)
        data = parse(result)

        assert result.returncode == 0
        assert data["WORKSPACE"] == str(subdir.resolve())
        assert data["PROJECT"] == str(project)
        assert data["SINGLE_REPO"] == "no"

    def test_slot_meta_found_via_subdir_workspace(self, tmp_path):
        """Scaffold at work/engine/design/.meta is found when wksp → work/engine."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "work")
        subdir = workspace / "engine"
        subdir.mkdir()
        (subdir / "design").mkdir()
        (subdir / "design" / ".meta").write_text(
            "branch: issue-215-test\ncovers: 215\n"
        )
        (project / "wksp").symlink_to("../work/engine")
        subprocess.run(
            ["git", "-C", str(project), "checkout", "-b", "issue-215-test"],
            capture_output=True,
        )

        result = run_ctx(project)
        data = parse(result)

        assert result.returncode == 0
        assert data["SINGLE_REPO"] == "no"
        assert data["HAS_META"] == "yes"
        assert data["ISSUE_N"] == "215"
        assert data["BRANCH_NAME"] == "issue-215-test"

    def test_dangling_subdir_still_walks_up(self, tmp_path):
        """wksp → ../work/engine where engine/ does NOT exist — walks up to git root."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "work")
        (project / "wksp").symlink_to("../work/engine")

        result = run_ctx(project)
        data = parse(result)

        assert result.returncode == 0
        assert data["WORKSPACE"] == str(workspace)
        assert data["SINGLE_REPO"] == "no"


class TestSlotMetaDetectionViaGitRoot:
    """When workspace is a subdir, .meta at the git root must be found."""

    def test_meta_at_workspace_git_root_found_from_subdir(self, tmp_path):
        """wksp → ../work/platform but .meta at work/design/.meta, not work/platform/design/.meta."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "work")
        subdir = workspace / "platform"
        subdir.mkdir()
        (workspace / "design").mkdir()
        (workspace / "design" / ".meta").write_text(
            "branch: issue-99-test\ncovers: 99\n"
        )
        (project / "wksp").symlink_to("../work/platform")
        subprocess.run(
            ["git", "-C", str(project), "checkout", "-b", "issue-99-test"],
            capture_output=True,
        )

        result = run_ctx(project)
        data = parse(result)

        assert result.returncode == 0
        assert data["HAS_META"] == "yes", ".meta at workspace git root must be found when workspace is a subdir"
        assert data["ISSUE_N"] == "99"


class TestSlotRootPlanDetection:
    """Plan at slot root (slots/N/.plan) must be found from any repo in the slot."""

    def test_plan_at_slot_root_found_from_project(self, tmp_path):
        """slots/N/.queue detected when CWD is slots/N/engine."""
        slot_dir = tmp_path / "slots" / "110"
        slot_dir.mkdir(parents=True)
        project = init_repo(slot_dir / "engine")
        workspace = init_repo(slot_dir / "work")
        subdir = workspace / "engine"
        subdir.mkdir()
        (project / "wksp").symlink_to("../work/engine")
        (slot_dir / ".slot").write_text(
            "# Slot 110 — test\n\n## Issue\norg/repo#1\n\n"
            "## Repos\n- engine (primary)\n"
        )
        (slot_dir / ".queue").write_text(
            "- [ ] org/repo#10 — First        ← active\n"
            "- [ ] org/repo#11 — Second\n"
            "\n## State\nbranch: issue-1-test\nissue-repo: org/repo\nstatus: active\n"
        )
        subprocess.run(
            ["git", "-C", str(project), "checkout", "-b", "issue-1-test"],
            capture_output=True,
        )

        result = run_ctx(project)
        data = parse(result)

        assert result.returncode == 0
        assert data["HAS_PLAN"] == "yes", "queue at slot root must be found from project repo"


class TestClaudeMdParsing:
    """Test CLAUDE.md field extraction."""

    def test_owner_repo_extracted(self, tmp_path):
        """Extract OWNER_REPO from 'GitHub repo: owner/name'."""
        claude_md = """
# Project

GitHub repo: Hortora/soredium
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        result = run_ctx(repo)
        data = parse(result)

        assert result.returncode == 0
        assert data["OWNER_REPO"] == "Hortora/soredium"

    def test_owner_repo_with_bold_markdown(self, tmp_path):
        """Extract OWNER_REPO when field uses **bold** markdown (#169)."""
        claude_md = """
# Project

**GitHub repo:** Hortora/soredium
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        result = run_ctx(repo)
        data = parse(result)

        assert result.returncode == 0
        assert data["OWNER_REPO"] == "Hortora/soredium"

    def test_owner_repo_from_repository_field(self, tmp_path):
        """Extract OWNER_REPO from 'Repository: owner/name' (#719)."""
        claude_md = """
# Project

Repository: acme/proj
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        result = run_ctx(repo)
        data = parse(result)

        assert result.returncode == 0
        assert data["OWNER_REPO"] == "acme/proj"

    def test_owner_repo_from_bold_repository_field(self, tmp_path):
        """Extract OWNER_REPO from '**Repository:** owner/name' (#719)."""
        claude_md = """
# Project

**Repository:** acme/proj
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        result = run_ctx(repo)
        data = parse(result)

        assert result.returncode == 0
        assert data["OWNER_REPO"] == "acme/proj"

    def test_owner_repo_empty_when_missing(self, tmp_path):
        """OWNER_REPO empty when CLAUDE.md has no GitHub repo."""
        repo = init_repo(tmp_path / "repo", "# Project\n\nNo repo info here.")
        result = run_ctx(repo)
        data = parse(result)

        assert result.returncode == 0
        assert data["OWNER_REPO"] == ""

    def test_base_branch_extracted(self, tmp_path):
        """Extract BASE_BRANCH from '**Project base branch:** `develop`'."""
        claude_md = """
# Project

**Project base branch:** `develop`
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        result = run_ctx(repo)
        data = parse(result)

        assert result.returncode == 0
        assert data["BASE_BRANCH"] == "develop"

    def test_base_branch_defaults_to_main(self, tmp_path):
        """BASE_BRANCH defaults to 'main' when not specified."""
        repo = init_repo(tmp_path / "repo", "# Project\n")
        result = run_ctx(repo)
        data = parse(result)

        assert result.returncode == 0
        assert data["BASE_BRANCH"] == "main"


class TestMetaParsing:
    """Test .meta file parsing."""

    def test_meta_fields_extracted(self, tmp_path):
        """Extract identity fields from .meta (migrated to .plan on read)."""
        meta_content = """branch: issue-123-test-feature
project-sha: abc123def456
issue: 123
issue-repo: owner/repo
covers: 42,43
"""
        repo = init_repo(tmp_path / "repo")
        subprocess.run(["git", "-C", str(repo), "checkout", "-b", "issue-123-test-feature"],
                       capture_output=True)
        (repo / "design").mkdir()
        (repo / "design" / ".meta").write_text(meta_content)

        result = run_ctx(repo)
        data = parse(result)

        assert result.returncode == 0
        assert data["BRANCH_NAME"] == "issue-123-test-feature"
        assert data["PROJECT_SHA"] == "abc123def456"
        assert data["ISSUE_N"] == "42"
        assert data["ISSUE_REPO"] == "owner/repo"
        assert data["COVERS"] == "42,43"

    def test_meta_missing_returns_empty(self, tmp_path):
        """All meta fields empty when .meta missing."""
        repo = init_repo(tmp_path / "repo")
        result = run_ctx(repo)
        data = parse(result)

        assert result.returncode == 0
        assert data["BRANCH_NAME"] == ""
        assert data["PROJECT_SHA"] == ""
        assert data["ISSUE_N"] == ""
        assert data["ISSUE_REPO"] == ""
        assert data["COVERS"] == ""

    def test_covers_defaults_to_issue(self, tmp_path):
        """ISSUE_N derived from covers first entry."""
        meta_content = """branch: issue-99-something
issue: 99
covers: 99
"""
        repo = init_repo(tmp_path / "repo")
        subprocess.run(["git", "-C", str(repo), "checkout", "-b", "issue-99-something"],
                       capture_output=True)
        (repo / "design").mkdir()
        (repo / "design" / ".meta").write_text(meta_content)

        result = run_ctx(repo)
        data = parse(result)

        assert result.returncode == 0
        assert data["ISSUE_N"] == "99"
        assert data["COVERS"] == "99"

    def test_issue_repo_defaults_to_owner_repo(self, tmp_path):
        """ISSUE_REPO falls back to OWNER_REPO when issue-repo absent in queue."""
        claude_md = "GitHub repo: Hortora/soredium"
        repo = init_repo(tmp_path / "repo", claude_md)
        subprocess.run(["git", "-C", str(repo), "checkout", "-b", "issue-123-test"],
                       capture_output=True)
        (repo / ".queue").write_text(
            "- [ ] Hortora/soredium#123 — Test task        ← active\n"
            "\n## State\nbranch: issue-123-test\nstatus: active\n"
            "covers: Hortora/soredium#123\n"
        )

        result = run_ctx(repo)
        data = parse(result)

        assert result.returncode == 0
        assert data["OWNER_REPO"] == "Hortora/soredium"
        assert data["ISSUE_REPO"] == "Hortora/soredium"

    def test_meta_read_from_workspace_not_project(self, tmp_path):
        """Verify .meta is read from workspace, not project, in dual-repo mode."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (workspace / "proj").symlink_to(project)
        subprocess.run(["git", "-C", str(workspace), "checkout", "-b", "ws-branch"],
                       capture_output=True)
        subprocess.run(["git", "-C", str(project), "checkout", "-b", "ws-branch"],
                       capture_output=True)
        (workspace / "design").mkdir()
        (workspace / "design" / ".meta").write_text("branch: ws-branch\ncovers: 42\n")
        (project / "design").mkdir()
        (project / "design" / ".meta").write_text("branch: proj-branch\ncovers: 999\n")
        out = parse(run_ctx(workspace))
        assert out["ISSUE_N"] == "42"
        assert out["BRANCH_NAME"] == "ws-branch"

    def test_malformed_meta_lines_skipped(self, tmp_path):
        """Lines without ': ' separator are silently ignored."""
        repo = init_repo(tmp_path / "project")
        subprocess.run(["git", "-C", str(repo), "checkout", "-b", "good-branch"],
                       capture_output=True)
        (repo / "design").mkdir()
        (repo / "design" / ".meta").write_text(
            "branch: good-branch\n"
            "this line has no separator\n"
            "covers: 42\n"
        )
        out = parse(run_ctx(repo))
        assert out["BRANCH_NAME"] == "good-branch"
        assert out["ISSUE_N"] == "42"


class TestFastPathChecks:
    """Test fast-path yes/no checks."""

    def test_claude_ok_yes_when_project_type_present(self, tmp_path):
        """CLAUDE_OK=yes when CLAUDE.md has '## Project Type' section."""
        claude_md = """
# Project

## Project Type

**Type:** java
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        result = run_ctx(repo)
        data = parse(result)

        assert result.returncode == 0
        assert data["CLAUDE_OK"] == "yes"

    def test_claude_ok_no_when_missing(self, tmp_path):
        """CLAUDE_OK=no when CLAUDE.md absent or has no project type."""
        repo = init_repo(tmp_path / "repo")
        result = run_ctx(repo)
        data = parse(result)

        assert result.returncode == 0
        assert data["CLAUDE_OK"] == "no"

    def test_workspace_ok_yes_with_symlink(self, tmp_path):
        """WORKSPACE_OK=yes when proj/ or wksp/ symlink present."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (workspace / "proj").symlink_to(project)

        result = run_ctx(workspace)
        data = parse(result)

        assert result.returncode == 0
        assert data["WORKSPACE_OK"] == "yes"

    def test_workspace_ok_yes_when_declined(self, tmp_path):
        """WORKSPACE_OK=yes when CLAUDE.md has 'workspace: declined'."""
        claude_md = """
# Project

workspace: declined
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        result = run_ctx(repo)
        data = parse(result)

        assert result.returncode == 0
        assert data["WORKSPACE_OK"] == "yes"

    def test_workspace_ok_no_when_neither(self, tmp_path):
        """WORKSPACE_OK=no when no symlink and not declined."""
        repo = init_repo(tmp_path / "repo", "# Project\n")
        result = run_ctx(repo)
        data = parse(result)

        assert result.returncode == 0
        assert data["WORKSPACE_OK"] == "no"

    def test_workspace_ok_yes_with_notes_store(self, tmp_path):
        """WORKSPACE_OK=yes when .notes/ worktree exists (no wksp/proj symlinks)."""
        repo = init_repo(tmp_path / "repo", "# Project\n")
        sys.path.insert(0, str(Path(__file__).parent.parent / "project"))
        from notes_store import NotesStore
        NotesStore(repo).ensure()
        result = run_ctx(repo)
        data = parse(result)

        assert result.returncode == 0
        assert data["WORKSPACE_OK"] == "yes"
        assert data["NOTES_PATH"] == str(repo / ".notes")

    def test_notes_path_empty_without_notes_store(self, tmp_path):
        """NOTES_PATH is empty when no .notes/ worktree exists."""
        repo = init_repo(tmp_path / "repo", "# Project\n")
        result = run_ctx(repo)
        data = parse(result)

        assert result.returncode == 0
        assert data["NOTES_PATH"] == ""

    def test_issues_ok_yes_when_enabled(self, tmp_path):
        """ISSUES_STATUS=enabled when 'Issue tracking: enabled' in CLAUDE.md."""
        claude_md = """
## Work Tracking

Issue tracking: enabled
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        result = run_ctx(repo)
        data = parse(result)

        assert result.returncode == 0
        assert data["ISSUES_STATUS"] == "enabled"
        assert "ISSUES_OK" not in data

    def test_issues_ok_yes_when_declined(self, tmp_path):
        """ISSUES_STATUS=declined when 'Issue tracking: declined' in CLAUDE.md."""
        claude_md = """
## Work Tracking

Issue tracking: declined
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        result = run_ctx(repo)
        data = parse(result)

        assert result.returncode == 0
        assert data["ISSUES_STATUS"] == "declined"
        assert "ISSUES_OK" not in data

    def test_issues_ok_no_when_absent(self, tmp_path):
        """ISSUES_STATUS=absent when no Work Tracking section."""
        repo = init_repo(tmp_path / "repo", "# Project\n")
        result = run_ctx(repo)
        data = parse(result)

        assert result.returncode == 0
        assert data["ISSUES_STATUS"] == "absent"
        assert "ISSUES_OK" not in data

    def test_issues_status_enabled_with_bold_markdown(self, tmp_path):
        """ISSUES_STATUS=enabled when field uses **bold** markdown."""
        claude_md = """
## Work Tracking

**Issue tracking:** enabled
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        result = run_ctx(repo)
        data = parse(result)

        assert result.returncode == 0
        assert data["ISSUES_STATUS"] == "enabled"


class TestWorkspaceOkCrossCheck:
    """workspace_ok must cross-check with topology — wksp to non-git dir is not OK."""

    def test_wksp_to_non_git_dir_workspace_ok_no(self, tmp_path):
        """wksp → existing directory not in any git repo → WORKSPACE_OK=no."""
        project = init_repo(tmp_path / "project")
        target = tmp_path / "not-a-repo"
        target.mkdir()
        (project / "wksp").symlink_to(target)
        data = parse(run_ctx(project))
        assert data["WORKSPACE_OK"] == "no"

    def test_wksp_to_git_repo_workspace_ok_yes(self, tmp_path):
        """wksp → valid git repo → WORKSPACE_OK=yes (regression guard)."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (project / "wksp").symlink_to(workspace)
        data = parse(run_ctx(project))
        assert data["WORKSPACE_OK"] == "yes"

    def test_wksp_to_non_git_dir_falls_back_to_single_repo(self, tmp_path):
        """wksp → non-git dir → falls back to single-repo mode, no corruption."""
        project = init_repo(tmp_path / "project")
        target = tmp_path / "not-a-repo"
        target.mkdir()
        (project / "wksp").symlink_to(target)
        data = parse(run_ctx(project))
        assert int(data["CORRUPTION_COUNT"]) == 0
        assert data["SINGLE_REPO"] == "yes"


class TestProjectType:
    """Test PROJECT_TYPE field extraction."""

    def test_project_type_from_type_prefix(self, tmp_path):
        """PROJECT_TYPE extracted from 'type: java' format."""
        claude_md = """
## Project Type

type: java
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        data = parse(run_ctx(repo))
        assert data["PROJECT_TYPE"] == "java"

    def test_project_type_from_bold_format(self, tmp_path):
        """PROJECT_TYPE extracted from '**Type:** skills' format."""
        claude_md = """
## Project Type

**Type:** skills
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        data = parse(run_ctx(repo))
        assert data["PROJECT_TYPE"] == "skills"

    def test_project_type_empty_when_no_section(self, tmp_path):
        """PROJECT_TYPE empty when no Project Type section."""
        repo = init_repo(tmp_path / "repo", "# Project\n")
        data = parse(run_ctx(repo))
        assert data["PROJECT_TYPE"] == ""

    def test_project_type_empty_when_section_but_no_type(self, tmp_path):
        """PROJECT_TYPE empty when section exists but no type line."""
        claude_md = """
## Project Type

Some other content here.
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        data = parse(run_ctx(repo))
        assert data["PROJECT_TYPE"] == ""


    def test_project_type_multi_value(self, tmp_path):
        """PROJECT_TYPE handles comma-separated types."""
        claude_md = """
## Project Type

type: java, ts
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        data = parse(run_ctx(repo))
        assert data["PROJECT_TYPE"] == "java,ts"

    def test_project_type_multi_value_no_spaces(self, tmp_path):
        """PROJECT_TYPE normalizes comma-separated without spaces."""
        claude_md = """
## Project Type

type: java,ts
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        data = parse(run_ctx(repo))
        assert data["PROJECT_TYPE"] == "java,ts"

    def test_project_type_multi_value_bold(self, tmp_path):
        """PROJECT_TYPE handles bold format with multiple types."""
        claude_md = """
## Project Type

**Type:** java, ts
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        data = parse(run_ctx(repo))
        assert data["PROJECT_TYPE"] == "java,ts"

    def test_project_type_triple(self, tmp_path):
        """PROJECT_TYPE handles three comma-separated types."""
        claude_md = """
## Project Type

type: java, ts, python
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        data = parse(run_ctx(repo))
        assert data["PROJECT_TYPE"] == "java,ts,python"


class TestMaturityStage:
    """Test MATURITY_STAGE field extraction."""

    def test_maturity_stage_default_when_absent(self, tmp_path):
        """MATURITY_STAGE defaults to pre-release when no stage field."""
        claude_md = """
## Project Type

type: java
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        data = parse(run_ctx(repo))
        assert data["MATURITY_STAGE"] == "pre-release"

    def test_maturity_stage_pre_release(self, tmp_path):
        """MATURITY_STAGE reads pre-release value."""
        claude_md = """
## Project Type

type: java
stage: pre-release
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        data = parse(run_ctx(repo))
        assert data["MATURITY_STAGE"] == "pre-release"

    def test_maturity_stage_released(self, tmp_path):
        """MATURITY_STAGE reads released value."""
        claude_md = """
## Project Type

type: java
stage: released
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        data = parse(run_ctx(repo))
        assert data["MATURITY_STAGE"] == "released"

    def test_maturity_stage_bold_format(self, tmp_path):
        """MATURITY_STAGE reads bold markdown format."""
        claude_md = """
## Project Type

**Type:** java
**Stage:** released
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        data = parse(run_ctx(repo))
        assert data["MATURITY_STAGE"] == "released"

    def test_maturity_stage_no_project_type_section(self, tmp_path):
        """MATURITY_STAGE defaults when no Project Type section at all."""
        repo = init_repo(tmp_path / "repo", "# Project\n")
        data = parse(run_ctx(repo))
        assert data["MATURITY_STAGE"] == "pre-release"


class TestIssuesStatus:
    """Test ISSUES_STATUS field (replaces ISSUES_OK)."""

    def test_issues_status_enabled(self, tmp_path):
        """ISSUES_STATUS=enabled when tracking enabled."""
        claude_md = """
## Work Tracking

Issue tracking: enabled
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        data = parse(run_ctx(repo))
        assert data["ISSUES_STATUS"] == "enabled"
        assert "ISSUES_OK" not in data

    def test_issues_status_declined(self, tmp_path):
        """ISSUES_STATUS=declined when tracking declined."""
        claude_md = """
## Work Tracking

Issue tracking: declined
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        data = parse(run_ctx(repo))
        assert data["ISSUES_STATUS"] == "declined"
        assert "ISSUES_OK" not in data

    def test_issues_status_absent(self, tmp_path):
        """ISSUES_STATUS=absent when no Work Tracking section."""
        repo = init_repo(tmp_path / "repo", "# Project\n")
        data = parse(run_ctx(repo))
        assert data["ISSUES_STATUS"] == "absent"
        assert "ISSUES_OK" not in data


class TestHasMeta:
    """Test HAS_META field."""

    def test_has_meta_yes(self, tmp_path):
        """HAS_META=yes when design/.meta exists and branch matches."""
        repo = init_repo(tmp_path / "repo")
        subprocess.run(["git", "-C", str(repo), "checkout", "-b", "test-branch"],
                       capture_output=True)
        (repo / "design").mkdir()
        (repo / "design" / ".meta").write_text("branch: test-branch\n")
        data = parse(run_ctx(repo))
        assert data["HAS_META"] == "yes"

    def test_has_meta_no(self, tmp_path):
        """HAS_META=no when design/.meta absent."""
        repo = init_repo(tmp_path / "repo")
        data = parse(run_ctx(repo))
        assert data["HAS_META"] == "no"


class TestDesignRepoKey:
    """Test DESIGN_REPO_KEY field."""

    def test_design_repo_key_from_meta(self, tmp_path):
        """DESIGN_REPO_KEY extracted from .meta."""
        repo = init_repo(tmp_path / "repo")
        (repo / "design").mkdir()
        (repo / "design" / ".meta").write_text("design-repo: mdproctor/design-repo\n")
        data = parse(run_ctx(repo))
        assert data["DESIGN_REPO_KEY"] == "mdproctor/design-repo"

    def test_design_repo_key_empty_when_no_meta(self, tmp_path):
        """DESIGN_REPO_KEY empty when .meta absent."""
        repo = init_repo(tmp_path / "repo")
        data = parse(run_ctx(repo))
        assert data["DESIGN_REPO_KEY"] == ""


class TestFileExistenceChecks:
    """Test file existence yes/no fields."""

    def test_has_arc42stories_yes(self, tmp_path):
        """HAS_ARC42STORIES=yes when ARC42STORIES.MD exists in project."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (workspace / "proj").symlink_to(project)
        (project / "ARC42STORIES.MD").write_text("# Stories\n")
        data = parse(run_ctx(workspace))
        assert data["HAS_ARC42STORIES"] == "yes"

    def test_has_arc42stories_no(self, tmp_path):
        """HAS_ARC42STORIES=no when file absent."""
        repo = init_repo(tmp_path / "repo")
        data = parse(run_ctx(repo))
        assert data["HAS_ARC42STORIES"] == "no"

    def test_has_project_artifacts_yes(self, tmp_path):
        """HAS_PROJECT_ARTIFACTS=yes when section present in CLAUDE.md."""
        claude_md = """
## Project Artifacts

Paths that are project content.
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        data = parse(run_ctx(repo))
        assert data["HAS_PROJECT_ARTIFACTS"] == "yes"

    def test_has_project_artifacts_no(self, tmp_path):
        """HAS_PROJECT_ARTIFACTS=no when section absent."""
        repo = init_repo(tmp_path / "repo", "# Project\n")
        data = parse(run_ctx(repo))
        assert data["HAS_PROJECT_ARTIFACTS"] == "no"

    def test_workspace_declined_yes(self, tmp_path):
        """WORKSPACE_DECLINED=yes when workspace declined in CLAUDE.md."""
        claude_md = """
workspace: declined
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        data = parse(run_ctx(repo))
        assert data["WORKSPACE_DECLINED"] == "yes"

    def test_workspace_declined_no(self, tmp_path):
        """WORKSPACE_DECLINED=no when not declined."""
        repo = init_repo(tmp_path / "repo", "# Project\n")
        data = parse(run_ctx(repo))
        assert data["WORKSPACE_DECLINED"] == "no"

    def test_has_platform_doc_yes_project(self, tmp_path):
        """HAS_PLATFORM_DOC=yes when docs/PLATFORM.md in project."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (workspace / "proj").symlink_to(project)
        (project / "docs").mkdir()
        (project / "docs" / "PLATFORM.md").write_text("# Platform\n")
        data = parse(run_ctx(workspace))
        assert data["HAS_PLATFORM_DOC"] == "yes"

    def test_has_platform_doc_yes_workspace(self, tmp_path):
        """HAS_PLATFORM_DOC=yes when docs/PLATFORM.md in workspace."""
        repo = init_repo(tmp_path / "repo")
        (repo / "docs").mkdir()
        (repo / "docs" / "PLATFORM.md").write_text("# Platform\n")
        data = parse(run_ctx(repo))
        assert data["HAS_PLATFORM_DOC"] == "yes"

    def test_has_platform_doc_yes_workspace_docs(self, tmp_path):
        """HAS_PLATFORM_DOC=yes when workspace/docs/PLATFORM.md exists."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (workspace / "proj").symlink_to(project)
        (workspace / "docs").mkdir()
        (workspace / "docs" / "PLATFORM.md").write_text("# Platform\n")
        data = parse(run_ctx(workspace))
        assert data["HAS_PLATFORM_DOC"] == "yes"

    def test_has_platform_doc_no(self, tmp_path):
        """HAS_PLATFORM_DOC=no when absent from all locations."""
        repo = init_repo(tmp_path / "repo")
        data = parse(run_ctx(repo))
        assert data["HAS_PLATFORM_DOC"] == "no"

    def test_has_protocols_dir_yes_project(self, tmp_path):
        """HAS_PROTOCOLS_DIR=yes when docs/protocols/ in project."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (workspace / "proj").symlink_to(project)
        (project / "docs" / "protocols").mkdir(parents=True)
        data = parse(run_ctx(workspace))
        assert data["HAS_PROTOCOLS_DIR"] == "yes"

    def test_has_protocols_dir_yes_workspace(self, tmp_path):
        """HAS_PROTOCOLS_DIR=yes when docs/protocols/ in workspace."""
        repo = init_repo(tmp_path / "repo")
        (repo / "docs" / "protocols").mkdir(parents=True)
        data = parse(run_ctx(repo))
        assert data["HAS_PROTOCOLS_DIR"] == "yes"

    def test_has_protocols_dir_yes_workspace_docs(self, tmp_path):
        """HAS_PROTOCOLS_DIR=yes when workspace/docs/protocols/ exists."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (workspace / "proj").symlink_to(project)
        (workspace / "docs" / "protocols").mkdir(parents=True)
        data = parse(run_ctx(workspace))
        assert data["HAS_PROTOCOLS_DIR"] == "yes"

    def test_has_protocols_dir_no(self, tmp_path):
        """HAS_PROTOCOLS_DIR=no when absent from all locations."""
        repo = init_repo(tmp_path / "repo")
        data = parse(run_ctx(repo))
        assert data["HAS_PROTOCOLS_DIR"] == "no"

    def test_has_sources_yes(self, tmp_path):
        """HAS_SOURCES=yes when SOURCES.md exists in project root."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (workspace / "proj").symlink_to(project)
        (project / "SOURCES.md").write_text("# Documentation Sources\n")
        data = parse(run_ctx(workspace))
        assert data["HAS_SOURCES"] == "yes"
        assert data["SOURCES_PATH"] == str(project / "SOURCES.md")

    def test_has_sources_no(self, tmp_path):
        """HAS_SOURCES=no when SOURCES.md absent."""
        repo = init_repo(tmp_path / "repo")
        data = parse(run_ctx(repo))
        assert data["HAS_SOURCES"] == "no"
        assert data["SOURCES_PATH"] == ""

    def test_has_sources_single_repo(self, tmp_path):
        """HAS_SOURCES=yes in single-repo mode."""
        repo = init_repo(tmp_path / "repo")
        (repo / "SOURCES.md").write_text("# Documentation Sources\n")
        data = parse(run_ctx(repo))
        assert data["HAS_SOURCES"] == "yes"
        assert data["SOURCES_PATH"] == str(repo / "SOURCES.md")

    def test_has_blog_routing_yes_home(self, tmp_path, monkeypatch):
        """HAS_BLOG_ROUTING=yes when ~/.claude/blog-routing.yaml exists."""
        tmp_home = tmp_path / "home"
        tmp_home.mkdir()
        monkeypatch.setenv("HOME", str(tmp_home))
        (tmp_home / ".claude").mkdir()
        (tmp_home / ".claude" / "blog-routing.yaml").write_text("# routing\n")
        repo = init_repo(tmp_path / "repo")
        data = parse(run_ctx(repo))
        assert data["HAS_BLOG_ROUTING"] == "yes"

    def test_has_blog_routing_yes_project(self, tmp_path, monkeypatch):
        """HAS_BLOG_ROUTING=yes when project/blog-routing.yaml exists."""
        monkeypatch.setenv("HOME", str(tmp_path / "fakehome"))
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (workspace / "proj").symlink_to(project)
        (project / "blog-routing.yaml").write_text("# routing\n")
        data = parse(run_ctx(workspace))
        assert data["HAS_BLOG_ROUTING"] == "yes"

    def test_has_blog_routing_yes_workspace(self, tmp_path, monkeypatch):
        """HAS_BLOG_ROUTING=yes when workspace/blog-routing.yaml exists."""
        monkeypatch.setenv("HOME", str(tmp_path / "fakehome"))
        repo = init_repo(tmp_path / "repo")
        (repo / "blog-routing.yaml").write_text("# routing\n")
        data = parse(run_ctx(repo))
        assert data["HAS_BLOG_ROUTING"] == "yes"

    def test_has_blog_routing_no(self, tmp_path, monkeypatch):
        """HAS_BLOG_ROUTING=no when absent from all locations."""
        monkeypatch.setenv("HOME", str(tmp_path / "fakehome"))
        repo = init_repo(tmp_path / "repo")
        data = parse(run_ctx(repo))
        assert data["HAS_BLOG_ROUTING"] == "no"

    def test_has_writing_style_ref_yes_writing_style(self, tmp_path):
        """HAS_WRITING_STYLE_REF=yes when CLAUDE.md mentions 'writing style' with .md reference."""
        claude_md = """
The writing-style.md guide is mandatory.
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        data = parse(run_ctx(repo))
        assert data["HAS_WRITING_STYLE_REF"] == "yes"

    def test_has_writing_style_ref_yes_blog_technical(self, tmp_path):
        """HAS_WRITING_STYLE_REF=yes when CLAUDE.md mentions 'blog-technical'."""
        claude_md = """
Load ~/claude-workspace/writing-styles/blog-technical.md before drafting.
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        data = parse(run_ctx(repo))
        assert data["HAS_WRITING_STYLE_REF"] == "yes"

    def test_has_writing_style_ref_no(self, tmp_path):
        """HAS_WRITING_STYLE_REF=no when no style reference."""
        repo = init_repo(tmp_path / "repo", "# Project\n")
        data = parse(run_ctx(repo))
        assert data["HAS_WRITING_STYLE_REF"] == "no"


class TestClaudeMdFields:
    """Test CLAUDE.md field extraction."""

    def test_blog_dir_extracted(self, tmp_path):
        """BLOG_DIR extracted from '**Blog directory:** `path`'."""
        claude_md = """
**Blog directory:** `/Users/mdproctor/claude/public/soredium/blog/`
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        data = parse(run_ctx(repo))
        assert data["BLOG_DIR"] == "/Users/mdproctor/claude/public/soredium/blog/"

    def test_blog_dir_empty_when_missing(self, tmp_path):
        """BLOG_DIR empty when not in CLAUDE.md."""
        repo = init_repo(tmp_path / "repo", "# Project\n")
        data = parse(run_ctx(repo))
        assert data["BLOG_DIR"] == ""

    def test_blog_dir_cleared_when_escapes_slot(self, tmp_path):
        """BLOG_DIR emptied when absolute path escapes slot boundary."""
        slot_dir = tmp_path / "slots" / "1"
        slot_dir.mkdir(parents=True)
        (slot_dir / ".slot").write_text("# Slot\n\n## Repos\n- engine (primary)\n")
        claude_md = '**Blog directory:** `/Users/shared/workspace/blog/`\n'
        project = init_repo(slot_dir / "engine", claude_md)
        data = parse(run_ctx(project))
        assert data["BLOG_DIR"] == "", "absolute path escaping slot should be cleared"

    def test_blog_dir_kept_when_relative_in_slot(self, tmp_path):
        """BLOG_DIR kept when relative (not absolute) in slot context."""
        slot_dir = tmp_path / "slots" / "1"
        slot_dir.mkdir(parents=True)
        (slot_dir / ".slot").write_text("# Slot\n\n## Repos\n- engine (primary)\n")
        claude_md = '**Blog directory:** `blog/`\n'
        project = init_repo(slot_dir / "engine", claude_md)
        data = parse(run_ctx(project))
        assert data["BLOG_DIR"] == "blog/"

    def test_blog_dir_kept_when_inside_slot(self, tmp_path):
        """BLOG_DIR kept when absolute but inside the slot boundary."""
        slot_dir = tmp_path / "slots" / "1"
        slot_dir.mkdir(parents=True)
        (slot_dir / ".slot").write_text("# Slot\n\n## Repos\n- engine (primary)\n")
        blog_path = str(slot_dir / "engine" / "blog")
        claude_md = f'**Blog directory:** `{blog_path}/`\n'
        project = init_repo(slot_dir / "engine", claude_md)
        data = parse(run_ctx(project))
        assert data["BLOG_DIR"] == f"{blog_path}/"

    def test_project_name_extracted(self, tmp_path):
        """PROJECT_NAME extracted from '**Name:** soredium'."""
        claude_md = """
**Name:** soredium
"""
        repo = init_repo(tmp_path / "repo", claude_md)
        data = parse(run_ctx(repo))
        assert data["PROJECT_NAME"] == "soredium"

    def test_project_name_empty_when_missing(self, tmp_path):
        """PROJECT_NAME empty when not in CLAUDE.md."""
        repo = init_repo(tmp_path / "repo", "# Project\n")
        data = parse(run_ctx(repo))
        assert data["PROJECT_NAME"] == ""


class TestInferredIssue:
    """Test INFERRED_ISSUE field — infers issue number from branch name."""

    def test_inferred_issue_from_branch_name(self, tmp_path):
        """INFERRED_ISSUE populated when no .meta and branch matches issue-NNN."""
        repo = init_repo(tmp_path / "repo")
        subprocess.run(["git", "-C", str(repo), "checkout", "-b", "issue-42-fix-bug"],
                        capture_output=True)
        data = parse(run_ctx(repo))
        assert data["INFERRED_ISSUE"] == "42"

    def test_inferred_issue_empty_when_meta_present(self, tmp_path):
        """INFERRED_ISSUE empty when .meta provides ISSUE_N."""
        repo = init_repo(tmp_path / "repo")
        subprocess.run(["git", "-C", str(repo), "checkout", "-b", "issue-42-fix-bug"],
                        capture_output=True)
        (repo / "design").mkdir()
        (repo / "design" / ".meta").write_text("branch: issue-42-fix-bug\ncovers: 42\n")
        data = parse(run_ctx(repo))
        assert data["INFERRED_ISSUE"] == ""

    def test_inferred_issue_empty_when_no_match(self, tmp_path):
        """INFERRED_ISSUE empty when branch doesn't match issue-NNN."""
        repo = init_repo(tmp_path / "repo")
        subprocess.run(["git", "-C", str(repo), "checkout", "-b", "fix-typo"],
                        capture_output=True)
        data = parse(run_ctx(repo))
        assert data["INFERRED_ISSUE"] == ""

    def test_inferred_issue_empty_on_main(self, tmp_path):
        """INFERRED_ISSUE empty on main branch."""
        repo = init_repo(tmp_path / "repo")
        data = parse(run_ctx(repo))
        assert data["INFERRED_ISSUE"] == ""

    def test_inferred_issue_multi_digit(self, tmp_path):
        """INFERRED_ISSUE handles multi-digit issue numbers."""
        repo = init_repo(tmp_path / "repo")
        subprocess.run(["git", "-C", str(repo), "checkout", "-b", "issue-1234-big-feature"],
                        capture_output=True)
        data = parse(run_ctx(repo))
        assert data["INFERRED_ISSUE"] == "1234"


class TestWorktreeResolution:
    """Test workspace/project resolution when running inside a git worktree."""

    @staticmethod
    def create_worktree(repo: Path, worktree_path: Path, branch: str) -> Path:
        """Create a git worktree from an existing repo."""
        worktree_path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["git", "-C", str(repo), "worktree", "add", str(worktree_path), "-b", branch],
            capture_output=True, check=True,
        )
        return worktree_path

    @pytest.mark.xfail(strict=True, reason="#529: worktree resolves to the main checkout's project")
    def test_worktree_resolves_wksp_from_main(self, tmp_path):
        """Worktree of project repo finds wksp/ symlink in main working tree."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (project / "wksp").symlink_to(workspace)

        wt = self.create_worktree(project, tmp_path / "wt" / "feat", "feat-branch")
        result = run_ctx(wt)
        data = parse(result)

        assert result.returncode == 0
        assert data["SINGLE_REPO"] == "no"
        assert Path(data["WORKSPACE"]).resolve() == workspace.resolve()
        assert Path(data["PROJECT"]).resolve() == wt.resolve()

    @pytest.mark.xfail(strict=True, reason="#529: worktree resolves to the main checkout's project")
    def test_worktree_resolves_proj_from_main(self, tmp_path):
        """Worktree of workspace repo finds proj/ symlink in main working tree."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (workspace / "proj").symlink_to(project)

        wt = self.create_worktree(workspace, tmp_path / "wt" / "feat", "feat-branch")
        result = run_ctx(wt)
        data = parse(result)

        assert result.returncode == 0
        assert data["SINGLE_REPO"] == "no"
        assert Path(data["WORKSPACE"]).resolve() == wt.resolve()
        assert Path(data["PROJECT"]).resolve() == project.resolve()

    def test_worktree_without_symlinks_single_repo(self, tmp_path):
        """Worktree of repo with no symlinks → single-repo mode."""
        repo = init_repo(tmp_path / "repo")
        wt = self.create_worktree(repo, tmp_path / "wt" / "feat", "feat-branch")
        result = run_ctx(wt)
        data = parse(result)

        assert result.returncode == 0
        assert data["SINGLE_REPO"] == "yes"

    def test_worktree_workspace_ok_via_main(self, tmp_path):
        """WORKSPACE_OK=yes in worktree when main working tree has symlinks."""
        project = init_repo(tmp_path / "project", "## Project Type\n\ntype: java\n")
        workspace = init_repo(tmp_path / "workspace")
        (project / "wksp").symlink_to(workspace)

        wt = self.create_worktree(project, tmp_path / "wt" / "feat", "feat-branch")
        # CLAUDE.md must be committed so the worktree has it
        subprocess.run(["git", "-C", str(project), "add", "CLAUDE.md"], capture_output=True)
        subprocess.run(["git", "-C", str(project), "commit", "-m", "add claude"],
                       capture_output=True, check=True)
        # Update worktree to pick up the commit
        subprocess.run(["git", "-C", str(wt), "merge", "main", "--no-edit"],
                       capture_output=True)

        result = run_ctx(wt)
        data = parse(result)

        assert result.returncode == 0
        assert data["WORKSPACE_OK"] == "yes"

    def test_in_worktree_field_yes(self, tmp_path):
        """IN_WORKTREE=yes when running inside a git worktree."""
        repo = init_repo(tmp_path / "repo")
        wt = self.create_worktree(repo, tmp_path / "wt" / "feat", "feat-branch")
        data = parse(run_ctx(wt))
        assert data["IN_WORKTREE"] == "yes"
        assert data["MAIN_WORKTREE_ROOT"] == str(repo.resolve())

    def test_in_worktree_field_no(self, tmp_path):
        """IN_WORKTREE=no when running in the main working tree."""
        repo = init_repo(tmp_path / "repo")
        data = parse(run_ctx(repo))
        assert data["IN_WORKTREE"] == "no"
        assert data["MAIN_WORKTREE_ROOT"] == ""

    def test_non_worktree_unchanged(self, tmp_path):
        """Regression: normal repo with wksp/ symlink still works."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (project / "wksp").symlink_to(workspace)

        data = parse(run_ctx(project))

        assert data["SINGLE_REPO"] == "no"
        assert Path(data["WORKSPACE"]).resolve() == workspace.resolve()
        assert Path(data["PROJECT"]).resolve() == project.resolve()
        assert data["IN_WORKTREE"] == "no"


class TestMetaBranchValidation:
    """Test .meta branch validation — lifecycle.py owns mismatch detection, ctx.py reports raw facts."""

    def test_meta_preserved_when_branch_mismatches_current(self, tmp_path):
        """HAS_META=yes and fields populated even on mismatch — lifecycle.py owns validation."""
        repo = init_repo(tmp_path / "repo")
        (repo / "design").mkdir()
        (repo / "design" / ".meta").write_text(
            "branch: issue-99-other-work\nissue: 99\ncovers: 99\n"
        )
        # repo is on main, .meta says issue-99-other-work → mismatch reported, not cleared
        data = parse(run_ctx(repo))
        assert data["HAS_META"] == "yes"
        assert data["ISSUE_N"] == "99"
        assert data["BRANCH_NAME"] == "issue-99-other-work"
        assert data["COVERS"] == "99"

    def test_meta_valid_when_branch_matches_current(self, tmp_path):
        """HAS_META=yes and fields populated when .meta branch matches current branch."""
        repo = init_repo(tmp_path / "repo")
        subprocess.run(
            ["git", "-C", str(repo), "checkout", "-b", "issue-42-fix"],
            capture_output=True,
        )
        (repo / "design").mkdir()
        (repo / "design" / ".meta").write_text(
            "branch: issue-42-fix\nissue: 42\ncovers: 42\n"
        )
        data = parse(run_ctx(repo))
        assert data["HAS_META"] == "yes"
        assert data["ISSUE_N"] == "42"
        assert data["BRANCH_NAME"] == "issue-42-fix"

    def test_meta_preserved_in_dual_repo_when_project_branch_differs(self, tmp_path):
        """In dual-repo mode, .meta preserved — lifecycle.py detects mismatch via BRANCH_MISMATCH."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (workspace / "proj").symlink_to(project)

        # Workspace on epic branch with .meta
        subprocess.run(
            ["git", "-C", str(workspace), "checkout", "-b", "epic-2-post-mvp"],
            capture_output=True,
        )
        (workspace / "design").mkdir()
        (workspace / "design" / ".meta").write_text(
            "branch: epic-2-post-mvp\nissue: 200\ncovers: 200\n"
        )

        # Project on a different branch (simulating a worktree scenario)
        subprocess.run(
            ["git", "-C", str(project), "checkout", "-b", "issue-17-different"],
            capture_output=True,
        )

        data = parse(run_ctx(workspace))
        assert data["HAS_META"] == "yes"
        assert data["ISSUE_N"] == "200"
        assert data["BRANCH_NAME"] == "epic-2-post-mvp"
        assert data["BRANCH_MISMATCH"] == "yes"

    def test_meta_valid_in_dual_repo_when_both_branches_match(self, tmp_path):
        """In dual-repo mode, .meta valid when both repos on the matching branch."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (workspace / "proj").symlink_to(project)

        branch = "issue-42-feature"
        subprocess.run(
            ["git", "-C", str(workspace), "checkout", "-b", branch],
            capture_output=True,
        )
        subprocess.run(
            ["git", "-C", str(project), "checkout", "-b", branch],
            capture_output=True,
        )
        (workspace / "design").mkdir()
        (workspace / "design" / ".meta").write_text(
            f"branch: {branch}\nissue: 42\ncovers: 42\n"
        )

        data = parse(run_ctx(workspace))
        assert data["HAS_META"] == "yes"
        assert data["ISSUE_N"] == "42"


class TestMetaNewFields:
    """Test new .meta field extraction."""

    def test_flyway_next_v_from_meta(self, tmp_path):
        """FLYWAY_NEXT_V extracted from .meta."""
        repo = init_repo(tmp_path / "repo")
        (repo / "design").mkdir()
        (repo / "design" / ".meta").write_text("flyway-next-v: V2025.06.18.1234\n")
        data = parse(run_ctx(repo))
        assert data["FLYWAY_NEXT_V"] == "V2025.06.18.1234"

    def test_flyway_next_v_empty_when_no_meta(self, tmp_path):
        """FLYWAY_NEXT_V empty when .meta absent."""
        repo = init_repo(tmp_path / "repo")
        data = parse(run_ctx(repo))
        assert data["FLYWAY_NEXT_V"] == ""

    def test_meta_section_hashes_from_meta(self, tmp_path):
        """META_SECTION_HASHES extracted from .meta."""
        repo = init_repo(tmp_path / "repo")
        (repo / "design").mkdir()
        (repo / "design" / ".meta").write_text("design-section-hashes: abc123,def456\n")
        data = parse(run_ctx(repo))
        assert data["META_SECTION_HASHES"] == "abc123,def456"

    def test_meta_section_hashes_empty_when_no_meta(self, tmp_path):
        """META_SECTION_HASHES empty when .meta absent."""
        repo = init_repo(tmp_path / "repo")
        data = parse(run_ctx(repo))
        assert data["META_SECTION_HASHES"] == ""


class TestSymlinkTargetValidation:
    """Symlink resolution: git root, subdir, dangling, and non-git targets.
    Tests now target topology._resolve_symlink_target (moved from ctx.py in #220)."""

    def test_symlink_to_git_root_accepted(self, tmp_path):
        """Symlink to a proper git root is accepted."""
        target = tmp_path / "real-workspace"
        target.mkdir()
        (target / ".git").mkdir()
        symlink = tmp_path / "wksp"
        symlink.symlink_to(target)

        sys.path.insert(0, str(SCRIPT.parent))
        import importlib
        import topology
        importlib.reload(topology)
        result = topology._resolve_symlink_target(symlink)
        assert result == str(target.resolve())

    def test_symlink_to_subdirectory_of_repo_returns_subdir(self, tmp_path):
        """#215: Symlink to subdirectory inside a repo returns the subdir path."""
        repo = tmp_path / "other-repo"
        repo.mkdir()
        (repo / ".git").mkdir()
        subdir = repo / "some" / "subdir"
        subdir.mkdir(parents=True)
        symlink = tmp_path / "wksp"
        symlink.symlink_to(subdir)

        sys.path.insert(0, str(SCRIPT.parent))
        import importlib
        import topology
        importlib.reload(topology)
        result = topology._resolve_symlink_target(symlink)
        assert result == str(subdir.resolve())

    def test_symlink_to_nonexistent_walks_up_to_git_root(self, tmp_path):
        """Broken symlink with git root ancestor still resolves via walk-up."""
        repo = tmp_path / "real-repo"
        repo.mkdir()
        (repo / ".git").mkdir()
        symlink = tmp_path / "wksp"
        symlink.symlink_to(repo / "nonexistent" / "deep")

        sys.path.insert(0, str(SCRIPT.parent))
        import importlib
        import topology
        importlib.reload(topology)
        result = topology._resolve_symlink_target(symlink)
        assert result == str(repo)

    def test_symlink_to_path_outside_git_repo_rejected(self, tmp_path):
        """Symlink to a path not inside any git repo returns None."""
        target = tmp_path / "not-a-repo" / "some" / "path"
        target.mkdir(parents=True)
        symlink = tmp_path / "wksp"
        symlink.symlink_to(target)

        sys.path.insert(0, str(SCRIPT.parent))
        import importlib
        import topology
        importlib.reload(topology)
        result = topology._resolve_symlink_target(symlink)
        assert result is None


class TestAuditFixes:
    """Tests for audit findings F1-F14."""

    def test_route_field_in_ctx_output(self, tmp_path):
        """F1/F3: WorkState ROUTE field must appear in ctx.py output."""
        repo = init_repo(tmp_path / "repo")
        data = parse(run_ctx(repo))
        assert "ROUTE" in data, "ROUTE must be in ctx.py output (F1 — work/SKILL.md reads it)"
        assert data["ROUTE"] == "start"

    def test_on_main_field_in_ctx_output(self, tmp_path):
        """F3: ON_MAIN must appear in ctx.py output."""
        repo = init_repo(tmp_path / "repo")
        data = parse(run_ctx(repo))
        assert data.get("ON_MAIN") == "yes"

    def test_stack_depth_in_ctx_output(self, tmp_path):
        """F3: STACK_DEPTH must appear in ctx.py output."""
        repo = init_repo(tmp_path / "repo")
        data = parse(run_ctx(repo))
        assert data.get("STACK_DEPTH") == "0"

    def test_in_slot_field_exposed(self, tmp_path):
        """F14: IN_SLOT field in output."""
        slot_dir = tmp_path / "slots" / "1"
        slot_dir.mkdir(parents=True)
        (slot_dir / ".slot").write_text("# Slot\n\n## Repos\n- engine (primary)\n")
        project = init_repo(slot_dir / "engine")
        data = parse(run_ctx(project))
        assert data.get("IN_SLOT") == "yes"

    def test_in_slot_no_outside_slot(self, tmp_path):
        repo = init_repo(tmp_path / "repo")
        data = parse(run_ctx(repo))
        assert data.get("IN_SLOT") == "no"

    def test_all_claude_md_fields_from_project(self, tmp_path):
        """F2/F5: OWNER_REPO and PROJECT_TYPE from same CLAUDE.md (project's)."""
        project = init_repo(
            tmp_path / "project",
            "## Project Type\n\n**Type:** java\n**GitHub repo:** Org/Proj\n"
        )
        workspace = init_repo(tmp_path / "workspace")
        (workspace / "proj").symlink_to(project)
        data = parse(run_ctx(workspace))
        assert data["OWNER_REPO"] == "Org/Proj"
        assert data["PROJECT_TYPE"] == "java"
        assert data["CLAUDE_OK"] == "yes"


class TestCtxResolve:
    """Test ctx.resolve() importable function."""

    def test_resolve_returns_dict(self):
        sys.path.insert(0, str(SCRIPT.parent))
        import importlib
        import ctx
        importlib.reload(ctx)
        result = ctx.resolve(cwd=str(PROJECT_ROOT))
        assert isinstance(result, dict)
        assert "WORKSPACE" in result
        assert "PROJECT" in result

    def test_resolve_matches_cli(self):
        cli_result = run_ctx(PROJECT_ROOT)
        cli_dict = parse(cli_result)

        sys.path.insert(0, str(SCRIPT.parent))
        import importlib
        import ctx
        importlib.reload(ctx)
        resolve_dict = ctx.resolve(cwd=str(PROJECT_ROOT))

        for key in ["WORKSPACE", "PROJECT", "CURRENT_BRANCH", "CLAUDE_OK",
                     "WORKSPACE_OK", "ISSUES_STATUS", "META_STATE"]:
            assert resolve_dict[key] == cli_dict[key], (
                f"{key}: resolve={resolve_dict[key]} cli={cli_dict[key]}"
            )

    def test_resolve_does_not_print(self, capsys):
        sys.path.insert(0, str(SCRIPT.parent))
        import importlib
        import ctx
        importlib.reload(ctx)
        ctx.resolve(cwd=str(PROJECT_ROOT))
        captured = capsys.readouterr()
        assert captured.out == ""


class TestSubfolderScope:
    """Test subfolder-scoped workspace resolution."""

    def test_git_root_emitted_for_single_repo(self, tmp_path):
        repo = init_repo(tmp_path / "repo", claude_md=(
            "# CLAUDE.md\n\n## Project Type\n\n**Type:** java\n"
        ))
        result = run_ctx(repo)
        data = parse(result)
        assert result.returncode == 0
        assert data["GIT_ROOT"] == data["PROJECT"]

    def test_scope_claude_md_wins_over_root(self, tmp_path):
        repo = init_repo(tmp_path / "quarkmind", claude_md=(
            "# CLAUDE.md\n\n## Project Type\n\n**Type:** generic\n"
            "\n## Work Tracking\n\nIssue tracking: enabled\n"
            "GitHub repo: Org/quarkmind\n"
        ))
        app = repo / "apps" / "foo"
        app.mkdir(parents=True)
        (app / "CLAUDE.md").write_text(
            "# CLAUDE.md\n\n## Project Type\n\n**Type:** java\n"
        )
        workspace = init_repo(tmp_path / "quarkmind-foo")
        (app / "wksp").symlink_to(workspace)
        subprocess.run(["git", "-C", str(repo), "add", "-A"], capture_output=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-m", "add app"],
                       cwd=str(repo), capture_output=True)
        result = run_ctx(app)
        data = parse(result)
        assert data["PROJECT_TYPE"] == "java"
        assert data["GIT_ROOT"] == str(repo.resolve())
        assert data["PROJECT"] == str(app.resolve())

    def test_root_fills_gap_when_scope_missing_field(self, tmp_path):
        repo = init_repo(tmp_path / "quarkmind", claude_md=(
            "# CLAUDE.md\n\n## Project Type\n\n**Type:** generic\n"
            "\n## Work Tracking\n\nIssue tracking: enabled\n"
            "GitHub repo: Org/quarkmind\n"
        ))
        app = repo / "apps" / "foo"
        app.mkdir(parents=True)
        (app / "CLAUDE.md").write_text(
            "# CLAUDE.md\n\n## Project Type\n\n**Type:** java\n"
        )
        workspace = init_repo(tmp_path / "quarkmind-foo")
        (app / "wksp").symlink_to(workspace)
        subprocess.run(["git", "-C", str(repo), "add", "-A"], capture_output=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-m", "add app"],
                       cwd=str(repo), capture_output=True)
        result = run_ctx(app)
        data = parse(result)
        assert data["OWNER_REPO"] == "Org/quarkmind"
        assert data["ISSUES_STATUS"] == "enabled"

    def test_empty_scope_field_not_overridden_by_root(self, tmp_path):
        repo = init_repo(tmp_path / "quarkmind", claude_md=(
            "# CLAUDE.md\n\n## Project Type\n\n**Type:** generic\n"
            "**Name:** quarkmind\n"
        ))
        app = repo / "apps" / "foo"
        app.mkdir(parents=True)
        (app / "CLAUDE.md").write_text(
            "# CLAUDE.md\n\n## Project Type\n\n**Type:** java\n"
            "**Name:** foo\n"
        )
        workspace = init_repo(tmp_path / "quarkmind-foo")
        (app / "wksp").symlink_to(workspace)
        subprocess.run(["git", "-C", str(repo), "add", "-A"], capture_output=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-m", "add app"],
                       cwd=str(repo), capture_output=True)
        result = run_ctx(app)
        data = parse(result)
        assert data["PROJECT_NAME"] == "foo"

    def test_single_repo_regression_output_unchanged(self, tmp_path):
        repo = init_repo(tmp_path / "repo", claude_md=(
            "# CLAUDE.md\n\n## Project Type\n\n**Type:** java\n**Stage:** pre-release\n"
            "\n## Work Tracking\n\nIssue tracking: enabled\n"
            "GitHub repo: Org/repo\n"
        ))
        result = run_ctx(repo)
        data = parse(result)
        assert data["GIT_ROOT"] == data["PROJECT"]
        assert data["PROJECT_TYPE"] == "java"
        assert data["OWNER_REPO"] == "Org/repo"
        assert data["ISSUES_STATUS"] == "enabled"
        assert data["CLAUDE_OK"] == "yes"


# ---------------------------------------------------------------------------
# Landed-not-archived scan
# ---------------------------------------------------------------------------

sys.path.insert(0, str(Path(__file__).parent.parent / "project"))
from ctx import _scan_landed_not_archived


class TestScanLandedNotArchived:
    def test_detects_landed_not_archived(self, tmp_path: Path) -> None:
        slots = tmp_path / "slots"
        slots.mkdir()
        (slots / "attic").mkdir()
        slot1 = slots / "1"
        slot1.mkdir()
        (slot1 / ".landed").write_text("branch=issue-42\n")
        # slot 1 is landed but not in attic
        result = _scan_landed_not_archived(slot1)
        assert "1" in result

    def test_excludes_archived_slots(self, tmp_path: Path) -> None:
        slots = tmp_path / "slots"
        slots.mkdir()
        attic = slots / "attic"
        attic.mkdir()
        slot2 = slots / "2"
        slot2.mkdir()
        (slot2 / ".landed").write_text("branch=issue-43\n")
        (attic / "2").mkdir()  # archived
        result = _scan_landed_not_archived(slot2)
        assert "2" not in result

    def test_ignores_active_slots(self, tmp_path: Path) -> None:
        slots = tmp_path / "slots"
        slots.mkdir()
        (slots / "attic").mkdir()
        slot3 = slots / "3"
        slot3.mkdir()
        # no .landed file — active slot
        result = _scan_landed_not_archived(slot3)
        assert result == []

    def test_returns_empty_for_none(self) -> None:
        assert _scan_landed_not_archived(None) == []

    def test_returns_empty_for_nonexistent(self, tmp_path: Path) -> None:
        assert _scan_landed_not_archived(tmp_path / "nonexistent") == []


class TestSyncStaleness:
    """#681: detect when installed skills are behind soredium source."""

    def test_no_manifest_returns_empty(self, tmp_path, monkeypatch):
        from ctx import _check_sync_staleness
        monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))
        result = _check_sync_staleness()
        assert result == {}

    def test_matching_sha_returns_empty(self, tmp_path, monkeypatch):
        from ctx import _check_sync_staleness
        skills_dir = tmp_path / ".claude" / "skills"
        skills_dir.mkdir(parents=True)
        repo = tmp_path / "repo"
        repo.mkdir()
        subprocess.run(["git", "-C", str(repo), "init"], capture_output=True)
        subprocess.run(["git", "-C", str(repo), "commit", "--allow-empty", "-m", "init"],
                        capture_output=True)
        sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                              capture_output=True, text=True).stdout.strip()
        (skills_dir / ".sync-manifest").write_text(f"source={repo}\nsha={sha}\n")
        monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))
        result = _check_sync_staleness()
        assert result == {}

    def test_stale_sha_returns_warning(self, tmp_path, monkeypatch):
        from ctx import _check_sync_staleness
        skills_dir = tmp_path / ".claude" / "skills"
        skills_dir.mkdir(parents=True)
        repo = tmp_path / "repo"
        repo.mkdir()
        subprocess.run(["git", "-C", str(repo), "init"], capture_output=True)
        subprocess.run(["git", "-C", str(repo), "commit", "--allow-empty", "-m", "init"],
                        capture_output=True)
        old_sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                                  capture_output=True, text=True).stdout.strip()
        subprocess.run(["git", "-C", str(repo), "commit", "--allow-empty", "-m", "second"],
                        capture_output=True)
        (skills_dir / ".sync-manifest").write_text(f"source={repo}\nsha={old_sha}\n")
        monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))
        result = _check_sync_staleness()
        assert result["SYNC_STALE"] == "yes"
        assert result["SYNC_BEHIND"] == "1"
