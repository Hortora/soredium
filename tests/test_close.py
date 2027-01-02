"""Tests for work-end/close.py — atomic close ceremony."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "work-end"))
sys.path.insert(0, str(Path(__file__).parent.parent / "project"))
sys.path.insert(0, str(Path(__file__).parent.parent / "work-slot"))

from queue_io import read_queue, Queue, QueueItem, QueueState
from queue_test_helpers import write_queue
from plan_manager import flatten_leaves


# --- helpers ---

def _init_repo(path: Path, branch: str = "main") -> None:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", branch, "--template=", str(path)],
                   capture_output=True, check=True)
    (path / ".git" / "hooks").mkdir(exist_ok=True)
    subprocess.run(["git", "-C", str(path), "commit",
                     "--allow-empty", "-m", "init"],
                   capture_output=True, check=True)


def _create_branch_with_commit(repo: Path, branch: str) -> None:
    subprocess.run(["git", "-C", str(repo), "checkout", "-b", branch],
                   capture_output=True, check=True)
    (repo / f"{branch}-file.txt").write_text("content")
    subprocess.run(["git", "-C", str(repo), "add", "."],
                   capture_output=True, check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "work on " + branch],
                   capture_output=True, check=True)


def _make_queue(ws: Path, branch: str = "issue-1-feat",
                issue_repo: str = "R", number: int = 1,
                title: str = "Feat") -> None:
    write_queue(ws, Queue(
        items=[QueueItem(ref=f"{issue_repo}#{number}", title=title,
                         completed=False, active=True)],
        state={"branch": branch, "issue-repo": issue_repo, "status": "active"},
    ))


# --- resolve tests ---

class TestResolve:
    def test_resolve_single_repo(self, tmp_path: Path) -> None:
        from close import resolve, CloseTarget

        repo = tmp_path / "project"
        _init_repo(repo)
        _create_branch_with_commit(repo, "issue-1-feat")

        ws = tmp_path / "workspace"
        ws.mkdir()
        _make_queue(ws, "issue-1-feat")

        with patch("close.discover_repo_topology") as mock_topo:
            mock_topo.return_value = [
                (repo, "main", "direct", None, "origin", ""),
            ]
            targets = resolve(ws)

        assert len(targets) == 1
        assert targets[0].branch == "issue-1-feat"
        assert targets[0].base_branch == "main"
        assert targets[0].transport == "direct"
        assert targets[0].canonical is None
        assert targets[0].push_target == "origin"
        assert targets[0].mirror_target == ""
        assert targets[0].is_workspace is False

    def test_resolve_no_branch_returns_empty(self, tmp_path: Path) -> None:
        from close import resolve

        repo = tmp_path / "project"
        _init_repo(repo)

        ws = tmp_path / "workspace"
        ws.mkdir()
        _make_queue(ws, "nonexistent")

        with patch("close.discover_repo_topology") as mock_topo:
            mock_topo.return_value = [
                (repo, "main", "direct", None, "origin", ""),
            ]
            targets = resolve(ws)

        assert len(targets) == 0

    def test_resolve_branch_no_commits_returns_empty(self, tmp_path: Path) -> None:
        """Branch exists but has no commits ahead of base → not a target."""
        from close import resolve

        repo = tmp_path / "project"
        _init_repo(repo)
        subprocess.run(["git", "-C", str(repo), "checkout", "-b", "issue-1-feat"],
                       capture_output=True, check=True)

        ws = tmp_path / "workspace"
        ws.mkdir()
        _make_queue(ws, "issue-1-feat")

        with patch("close.discover_repo_topology") as mock_topo:
            mock_topo.return_value = [
                (repo, "main", "direct", None, "origin", ""),
            ]
            targets = resolve(ws)

        assert len(targets) == 0

    @pytest.mark.parametrize("companion", [True, False])
    def test_only_a_companion_repo_is_marked_workspace(self, tmp_path: Path, companion: bool) -> None:
        """A repo that is its own workspace is the project, not a workspace (#735)."""
        from close import resolve

        ws, proj = tmp_path / "workspace", tmp_path / "project"
        repos = [ws, proj] if companion else [ws]
        for repo in repos:
            _init_repo(repo)
            _create_branch_with_commit(repo, "issue-1-feat")
        _make_queue(ws, "issue-1-feat")

        with patch("close.discover_repo_topology") as mock_topo:
            mock_topo.return_value = [(r, "main", "direct", None, "origin", "") for r in repos]
            targets = resolve(ws)

        assert {t.repo.name: t.is_workspace for t in targets} == (
            {"workspace": True, "project": False} if companion else {"workspace": False})

    def test_resolve_multi_repo(self, tmp_path: Path) -> None:
        """Two repos with the same branch → two targets."""
        from close import resolve

        proj = tmp_path / "project"
        _init_repo(proj)
        _create_branch_with_commit(proj, "issue-1-feat")

        ws = tmp_path / "workspace"
        _init_repo(ws)
        _create_branch_with_commit(ws, "issue-1-feat")

        _make_queue(ws, "issue-1-feat")

        with patch("close.discover_repo_topology") as mock_topo:
            mock_topo.return_value = [
                (proj, "main", "direct", None, "origin", ""),
                (ws, "main", "direct", None, "origin", ""),
            ]
            targets = resolve(ws)

        assert len(targets) == 2
        ws_target = [t for t in targets if t.is_workspace][0]
        proj_target = [t for t in targets if not t.is_workspace][0]
        assert ws_target.repo == ws
        assert proj_target.repo == proj


# --- preflight tests ---

class TestPreflight:
    def test_preflight_clean(self, tmp_path: Path) -> None:
        from close import preflight, CloseTarget

        repo = tmp_path / "project"
        _init_repo(repo)
        _create_branch_with_commit(repo, "issue-1-feat")

        target = CloseTarget(
            repo=repo, branch="issue-1-feat", base_branch="main",
            transport="direct", canonical=None,
            push_target="origin", mirror_target="",
            is_workspace=False,
        )
        result = preflight([target])
        assert result["errors"] == []

    def test_preflight_dirty_worktree(self, tmp_path: Path) -> None:
        from close import preflight, CloseTarget

        repo = tmp_path / "project"
        _init_repo(repo)
        _create_branch_with_commit(repo, "issue-1-feat")
        (repo / "uncommitted.txt").write_text("dirty")

        target = CloseTarget(
            repo=repo, branch="issue-1-feat", base_branch="main",
            transport="direct", canonical=None,
            push_target="origin", mirror_target="",
            is_workspace=False,
        )
        result = preflight([target])
        assert len(result["errors"]) == 1
        assert "uncommitted changes" in result["errors"][0]

    def test_preflight_no_base_branch(self, tmp_path: Path) -> None:
        from close import preflight, CloseTarget

        repo = tmp_path / "project"
        _init_repo(repo, branch="develop")
        _create_branch_with_commit(repo, "issue-1-feat")

        target = CloseTarget(
            repo=repo, branch="issue-1-feat", base_branch="main",
            transport="direct", canonical=None,
            push_target="origin", mirror_target="",
            is_workspace=False,
        )
        result = preflight([target])
        assert any("no main branch" in e for e in result["errors"])

    def test_preflight_rescues_local_only_commits(self, tmp_path: Path) -> None:
        from close import preflight, CloseTarget

        origin = tmp_path / "origin"
        _init_repo(origin)

        repo = tmp_path / "project"
        subprocess.run(["git", "clone", "--template=", str(origin), str(repo)],
                       capture_output=True, check=True)

        (repo / "local-only.txt").write_text("local")
        subprocess.run(["git", "-C", str(repo), "add", "."],
                       capture_output=True, check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-m", "local only"],
                       capture_output=True, check=True)

        _create_branch_with_commit(repo, "issue-1-feat")

        target = CloseTarget(
            repo=repo, branch="issue-1-feat", base_branch="main",
            transport="direct", canonical=None,
            push_target="origin", mirror_target="",
            is_workspace=False,
        )
        result = preflight([target])
        assert "project" in result["rescued"]
        assert "ahead of" in result["rescued"]["project"]


# --- land tests ---

def _checkout(repo: Path, branch: str) -> None:
    subprocess.run(["git", "-C", str(repo), "checkout", branch],
                   capture_output=True, check=True)


def _commit_count(repo: Path, ref: str = "HEAD") -> int:
    result = subprocess.run(
        ["git", "-C", str(repo), "rev-list", "--count", ref],
        capture_output=True, text=True, check=True)
    return int(result.stdout.strip())


def _log_oneline(repo: Path, n: int = 10) -> list[str]:
    result = subprocess.run(
        ["git", "-C", str(repo), "log", "--oneline", f"-{n}"],
        capture_output=True, text=True, check=True)
    return result.stdout.strip().splitlines()


def _file_exists_on_branch(repo: Path, branch: str, filename: str) -> bool:
    result = subprocess.run(
        ["git", "-C", str(repo), "cat-file", "-e", f"{branch}:{filename}"],
        capture_output=True)
    return result.returncode == 0


class TestLand:
    def test_land_preserves_branch_commits(self, tmp_path: Path) -> None:
        from close import land, CloseTarget

        repo = tmp_path / "project"
        _init_repo(repo)
        _create_branch_with_commit(repo, "issue-1-feat")
        (repo / "second.txt").write_text("more work")
        subprocess.run(["git", "-C", str(repo), "add", "."],
                       capture_output=True, check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-m", "second commit"],
                       capture_output=True, check=True)

        _checkout(repo, "main")
        main_count_before = _commit_count(repo)

        target = CloseTarget(
            repo=repo, branch="issue-1-feat", base_branch="main",
            transport="direct", canonical=None,
            push_target="origin", mirror_target="",
            is_workspace=False,
        )
        sha = land(target)

        assert sha != ""
        main_count_after = _commit_count(repo)
        assert main_count_after == main_count_before + 2, \
            "both branch commits must reach main individually"
        assert _file_exists_on_branch(repo, "main", "issue-1-feat-file.txt")
        assert _file_exists_on_branch(repo, "main", "second.txt")

    def test_land_idempotent_already_landed(self, tmp_path: Path) -> None:
        from close import land, CloseTarget

        repo = tmp_path / "project"
        _init_repo(repo)
        _create_branch_with_commit(repo, "issue-1-feat")

        target = CloseTarget(
            repo=repo, branch="issue-1-feat", base_branch="main",
            transport="direct", canonical=None,
            push_target="origin", mirror_target="",
            is_workspace=False,
        )

        sha1 = land(target)
        _checkout(repo, "main")
        sha2 = land(target)
        assert sha2 == sha1

    def test_already_landed_sets_flag(self, tmp_path: Path) -> None:
        """Refs #614: second landing must set already_landed so the ceremony can report it."""
        from close import land_targets, CloseTarget

        repo = tmp_path / "project"
        _init_repo(repo)
        _create_branch_with_commit(repo, "issue-1-feat")

        target = CloseTarget(
            repo=repo, branch="issue-1-feat", base_branch="main",
            transport="direct", canonical=None,
            push_target="origin", mirror_target="",
            is_workspace=False,
        )

        results1 = land_targets([target])
        assert not results1[target].already_landed

        _checkout(repo, "main")
        results2 = land_targets([target])
        assert results2[target].already_landed
        assert results2[target].before_sha == results2[target].sha

    def test_land_workspace_is_linear(self, tmp_path: Path) -> None:
        """Workspace repos land like project repos: fast-forward, no merge commit."""
        from close import land, CloseTarget

        ws = tmp_path / "workspace"
        _init_repo(ws)
        _create_branch_with_commit(ws, "issue-1-feat")

        target = CloseTarget(
            repo=ws, branch="issue-1-feat", base_branch="main",
            transport="direct", canonical=None,
            push_target="origin", mirror_target="",
            is_workspace=True,
        )
        sha = land(target)

        main = subprocess.run(["git", "-C", str(ws), "rev-parse", "main"],
                              capture_output=True, text=True).stdout.strip()
        merges = subprocess.run(["git", "-C", str(ws), "rev-list", "--merges", "--count", "main"],
                                capture_output=True, text=True).stdout.strip()
        assert sha == main
        assert merges == "0"

    def test_land_slot_workspace_clone_reaches_its_canonical(self, tmp_path: Path) -> None:
        """A slot's workspace clone lands in the canonical workspace repo it names as `local`."""
        from close import land, CloseTarget

        canonical = tmp_path / "canonical"
        _init_repo(canonical)
        clone = tmp_path / "slot" / "workspace"
        subprocess.run(["git", "clone", "-q", "--template=", str(canonical), str(clone)],
                       capture_output=True, check=True)
        subprocess.run(["git", "-C", str(clone), "remote", "rename", "origin", "local"],
                       capture_output=True, check=True)
        _create_branch_with_commit(clone, "issue-1-feat")

        target = CloseTarget(
            repo=clone, branch="issue-1-feat", base_branch="main",
            transport="two-hop", canonical=canonical,
            push_target="origin", mirror_target="",
            is_workspace=True,
        )
        sha = land(target)

        tip = subprocess.run(["git", "-C", str(clone), "rev-parse", "issue-1-feat"],
                             capture_output=True, text=True).stdout.strip()
        canonical_main = subprocess.run(["git", "-C", str(canonical), "rev-parse", "main"],
                                        capture_output=True, text=True).stdout.strip()
        assert sha == tip == canonical_main

    def test_land_strips_lifecycle_files(self, tmp_path: Path) -> None:
        from close import land, CloseTarget

        repo = tmp_path / "project"
        _init_repo(repo)
        subprocess.run(["git", "-C", str(repo), "checkout", "-b", "issue-1-feat"],
                       capture_output=True, check=True)
        (repo / "real-code.py").write_text("code")
        (repo / ".close-progress").write_text("ephemeral")
        (repo / "JOURNAL.md").write_text("journal")
        subprocess.run(["git", "-C", str(repo), "add", "."],
                       capture_output=True, check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-m", "work with lifecycle files"],
                       capture_output=True, check=True)

        target = CloseTarget(
            repo=repo, branch="issue-1-feat", base_branch="main",
            transport="direct", canonical=None,
            push_target="origin", mirror_target="",
            is_workspace=False,
        )
        land(target)

        assert _file_exists_on_branch(repo, "main", "real-code.py")
        assert not _file_exists_on_branch(repo, "main", ".close-progress")
        assert not _file_exists_on_branch(repo, "main", "JOURNAL.md")


# --- stamp tests ---

def _last_commit_msg(repo: Path) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), "log", "-1", "--format=%s"],
        capture_output=True, text=True, check=True)
    return result.stdout.strip()


class TestStamp:
    def test_stamp_creates_empty_commit(self, tmp_path: Path) -> None:
        from close import stamp, CloseTarget

        repo = tmp_path / "project"
        _init_repo(repo)
        _create_branch_with_commit(repo, "issue-1-feat")
        _checkout(repo, "main")
        subprocess.run(
            ["git", "-C", str(repo), "merge", "--ff-only", "issue-1-feat"],
            capture_output=True, check=True)
        landed_sha = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "main"],
            capture_output=True, text=True, check=True).stdout.strip()

        target = CloseTarget(
            repo=repo, branch="issue-1-feat", base_branch="main",
            transport="direct", canonical=None,
            push_target="origin", mirror_target="",
            is_workspace=False,
        )
        stamp(target, landed_sha)

        _checkout(repo, "issue-1-feat")
        msg = _last_commit_msg(repo)
        assert msg.startswith("chore: branch closed")
        assert landed_sha in msg
        assert "main" in msg

    def test_stamp_idempotent(self, tmp_path: Path) -> None:
        from close import stamp, CloseTarget

        repo = tmp_path / "project"
        _init_repo(repo)
        _create_branch_with_commit(repo, "issue-1-feat")
        _checkout(repo, "main")
        subprocess.run(
            ["git", "-C", str(repo), "merge", "--ff-only", "issue-1-feat"],
            capture_output=True, check=True)
        landed_sha = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "main"],
            capture_output=True, text=True, check=True).stdout.strip()

        target = CloseTarget(
            repo=repo, branch="issue-1-feat", base_branch="main",
            transport="direct", canonical=None,
            push_target="origin", mirror_target="",
            is_workspace=False,
        )
        stamp(target, landed_sha)
        count_after_first = _commit_count(repo, "issue-1-feat")

        stamp(target, landed_sha)
        count_after_second = _commit_count(repo, "issue-1-feat")
        assert count_after_second == count_after_first

    def test_stamp_refuses_when_content_not_on_base(self, tmp_path: Path) -> None:
        """#679: stamp must verify content is on the base branch before stamping."""
        from close import stamp, CloseTarget

        repo = tmp_path / "project"
        _init_repo(repo)
        _create_branch_with_commit(repo, "issue-1-feat")
        _checkout(repo, "main")

        target = CloseTarget(
            repo=repo, branch="issue-1-feat", base_branch="main",
            transport="direct", canonical=None,
            push_target="origin", mirror_target="",
            is_workspace=False,
        )
        main_sha = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "main"],
            capture_output=True, text=True, check=True).stdout.strip()

        with pytest.raises(RuntimeError, match="not on.*main"):
            stamp(target, main_sha)

        result = subprocess.run(
            ["git", "-C", str(repo), "log", "-1", "--format=%s", "issue-1-feat"],
            capture_output=True, text=True, check=True)
        assert not result.stdout.strip().startswith("chore: branch closed"), (
            "stamp was written even though content is not on main")

    def test_stamp_succeeds_when_content_is_on_base(self, tmp_path: Path) -> None:
        """#679: stamp accepts when content has been landed on the base branch."""
        from close import stamp, CloseTarget

        repo = tmp_path / "project"
        _init_repo(repo)
        _create_branch_with_commit(repo, "issue-1-feat")
        _checkout(repo, "main")
        subprocess.run(
            ["git", "-C", str(repo), "merge", "--ff-only", "issue-1-feat"],
            capture_output=True, check=True)
        landed_sha = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "main"],
            capture_output=True, text=True, check=True).stdout.strip()

        target = CloseTarget(
            repo=repo, branch="issue-1-feat", base_branch="main",
            transport="direct", canonical=None,
            push_target="origin", mirror_target="",
            is_workspace=False,
        )
        stamp(target, landed_sha)

        result = subprocess.run(
            ["git", "-C", str(repo), "log", "-1", "--format=%s", "issue-1-feat"],
            capture_output=True, text=True, check=True)
        assert result.stdout.strip().startswith("chore: branch closed")


class TestStampVerification:
    """#679: hand-made stamps and stamps naming unrelated commits must not be
    trusted by _branch_landed or reconcile_stamps."""

    def test_commits_after_an_honest_stamp_raise_no_warning(self, tmp_path: Path) -> None:
        """A handoff written on a closed branch was never part of what landed (#706)."""
        import closure_refs
        from close import reconcile_stamps
        repo = tmp_path / "project"
        _init_repo(repo)
        _create_branch_with_commit(repo, "issue-1-feat")
        git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], capture_output=True,
                                        text=True, check=True).stdout.strip()
        git("checkout", "-q", "main")
        git("merge", "-q", "--ff-only", "issue-1-feat")
        landed = git("rev-parse", "main")
        git("checkout", "-q", "issue-1-feat")
        git("commit", "-q", "--allow-empty", "-m", f"chore: branch closed — landed as {landed} on main")
        (repo / "HANDOFF.md").write_text("later")
        git("add", "HANDOFF.md")
        git("commit", "-q", "-m", "docs: handoff")
        git("checkout", "-q", "main")
        closure_refs.record(repo, "issue-1-feat", landed_sha=landed, base_branch="main")

        assert reconcile_stamps(repo) == []

    def test_hand_made_stamp_on_unlanded_branch(self, tmp_path: Path) -> None:
        """A branch stamped by hand whose content is not on main must not
        be accepted as landed by reconcile_stamps."""
        from close import reconcile_stamps

        repo = tmp_path / "project"
        _init_repo(repo)
        _create_branch_with_commit(repo, "issue-1-feat")
        subprocess.run(
            ["git", "-C", str(repo), "commit", "--allow-empty",
             "-m", "chore: branch closed — landed as fake on main"],
            capture_output=True, check=True)
        _checkout(repo, "main")

        main_sha = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "main"],
            capture_output=True, text=True, check=True).stdout.strip()

        import closure_refs
        closure_refs.record(repo, "issue-1-feat",
                            landed_sha=main_sha, base_branch="main")

        warnings = reconcile_stamps(repo)
        assert any("issue-1-feat" in w for w in warnings), (
            f"expected warning for hand-stamped branch, got: {warnings}")


# --- advance tests ---

class TestAdvance:
    def test_advance_marks_done_and_activates_next(self, tmp_path: Path) -> None:
        from close import advance

        ws = tmp_path / "workspace"
        ws.mkdir()
        write_queue(ws, Queue(
            items=[
                QueueItem(ref="test/repo#1", title="First", completed=False, active=True),
                QueueItem(ref="test/repo#2", title="Second", completed=False, active=False),
            ],
            state={"branch": "b", "issue-repo": "test/repo", "status": "active"},
        ))

        next_item = advance(ws, "test/repo#1")
        assert next_item is not None
        assert str(next_item.ref) == "test/repo#2"
        assert next_item.active is True

        q = read_queue(ws)
        leaves = flatten_leaves(q)
        assert leaves[0].completed is True
        assert leaves[0].active is False
        assert leaves[1].active is True
        assert q.state.get("status", "") == "active"
        assert q.state.get("branch", "") == "", \
            "branch must be cleared when advancing — the new item has no branch yet"

    def test_settle_queue_clears_branch_when_activating_next(self, tmp_path: Path) -> None:
        from close import settle_queue

        ws = tmp_path / "workspace"
        ws.mkdir()
        write_queue(ws, Queue(
            items=[
                QueueItem(ref="test/repo#1", title="First", completed=True, active=False),
                QueueItem(ref="test/repo#2", title="Second", completed=False, active=False),
            ],
            state={"branch": "old-branch", "issue-repo": "test/repo", "status": "active",
                             "covers": "test/repo#1"},
        ))

        next_item = settle_queue(ws)
        assert next_item is not None
        assert str(next_item.ref) == "test/repo#2"

        q = read_queue(ws)
        assert q.state.get("status", "") == "active"
        assert q.state.get("branch", "") == "", \
            "branch must be cleared when activating next — the new item has no branch yet"

    def test_advance_last_item_drains(self, tmp_path: Path) -> None:
        from close import advance

        ws = tmp_path / "workspace"
        ws.mkdir()
        write_queue(ws, Queue(
            items=[
                QueueItem(ref="test/repo#1", title="Only", completed=False, active=True),
            ],
            state={"branch": "b", "issue-repo": "test/repo", "status": "active"},
        ))

        next_item = advance(ws, "test/repo#1")
        assert next_item is None

        q = read_queue(ws)
        leaves = flatten_leaves(q)
        assert leaves[0].completed is True
        assert q.state.get("status", "") == "drained"
        assert q.state.get("branch", "") == ""
        assert "Current" not in q.state or q.state["Current"] == ""

    def test_settle_queue_clears_state_on_drain(self, tmp_path: Path) -> None:
        from close import settle_queue

        ws = tmp_path / "workspace"
        ws.mkdir()
        write_queue(ws, Queue(
            items=[
                QueueItem(ref="test/repo#1", title="First", completed=True, active=False),
                QueueItem(ref="test/repo#2", title="Second", completed=True, active=False),
            ],
            state={"branch": "old-branch", "issue-repo": "test/repo", "status": "active",
                             "covers": "test/repo#1"},
        ))

        next_item = settle_queue(ws)
        assert next_item is None

        q = read_queue(ws)
        assert q.state.get("status", "") == "drained"
        assert q.state.get("branch", "") == ""
        assert "Current" not in q.state or q.state["Current"] == ""

    def test_advance_idempotent_wrong_issue(self, tmp_path: Path) -> None:
        from close import advance

        ws = tmp_path / "workspace"
        ws.mkdir()
        write_queue(ws, Queue(
            items=[
                QueueItem(ref="test/repo#1", title="First", completed=False, active=True),
                QueueItem(ref="test/repo#2", title="Second", completed=False, active=False),
            ],
            state={"branch": "b", "issue-repo": "test/repo", "status": "active"},
        ))

        advance(ws, "test/repo#1")
        next_item = advance(ws, "test/repo#1")
        assert next_item is not None
        assert str(next_item.ref) == "test/repo#2"

        q = read_queue(ws)
        leaves = flatten_leaves(q)
        assert leaves[1].active is True
        assert not leaves[1].completed


# --- close orchestration integration test ---

class TestCloseIntegration:
    def test_full_ceremony_single_repo(self, tmp_path: Path) -> None:
        """End-to-end: create repos, branch, queue, run close(), verify result."""
        from close import close, CloseTarget

        proj = tmp_path / "project"
        _init_repo(proj)
        _create_branch_with_commit(proj, "issue-1-feat")

        ws = tmp_path / "workspace"
        _init_repo(ws)
        _create_branch_with_commit(ws, "issue-1-feat")

        write_queue(ws, Queue(
            items=[
                QueueItem(ref="test/repo#1", title="First", completed=False, active=True),
                QueueItem(ref="test/repo#2", title="Second", completed=False, active=False),
            ],
            state={"branch": "issue-1-feat", "issue-repo": "test/repo", "status": "active"},
        ))
        subprocess.run(["git", "-C", str(ws), "add", ".plan"],
                       capture_output=True, check=True)
        subprocess.run(["git", "-C", str(ws), "commit", "-m", "add queue"],
                       capture_output=True, check=True)
        _checkout(ws, "issue-1-feat")
        subprocess.run(["git", "-C", str(ws), "merge", "main", "--no-edit"],
                       capture_output=True, check=True)

        from unittest.mock import patch
        with patch("close.discover_repo_topology") as mock_topo, \
             patch("close._detect_slot_root", return_value=None):
            mock_topo.return_value = [
                (proj, "main", "direct", None, "origin", ""),
                (ws, "main", "direct", None, "origin", ""),
            ]
            result = close(ws)

        assert result.success is True
        assert result.next_item is not None
        assert str(result.next_item.ref) == "test/repo#2"

        assert _file_exists_on_branch(proj, "main", "issue-1-feat-file.txt")
        assert _file_exists_on_branch(ws, "main", "issue-1-feat-file.txt")

        current_proj = subprocess.run(
            ["git", "-C", str(proj), "branch", "--show-current"],
            capture_output=True, text=True).stdout.strip()
        current_ws = subprocess.run(
            ["git", "-C", str(ws), "branch", "--show-current"],
            capture_output=True, text=True).stdout.strip()
        assert current_proj == "main"
        assert current_ws == "main"

    def test_stamp_sha_is_verifiable(self, tmp_path: Path) -> None:
        """The stamp commit's SHA reference must be verifiable via git cat-file."""
        from close import close

        proj = tmp_path / "project"
        _init_repo(proj)
        _create_branch_with_commit(proj, "issue-1-feat")

        ws = tmp_path / "workspace"
        _init_repo(ws)
        _create_branch_with_commit(ws, "issue-1-feat")

        write_queue(ws, Queue(
            items=[QueueItem(ref="test/repo#1", title="Feat", completed=False, active=True)],
            state={"branch": "issue-1-feat", "issue-repo": "test/repo", "status": "active"},
        ))
        subprocess.run(["git", "-C", str(ws), "add", ".plan"],
                       capture_output=True, check=True)
        subprocess.run(["git", "-C", str(ws), "commit", "-m", "add queue"],
                       capture_output=True, check=True)
        _checkout(ws, "issue-1-feat")
        subprocess.run(["git", "-C", str(ws), "merge", "main", "--no-edit"],
                       capture_output=True, check=True)

        with patch("close.discover_repo_topology") as mock_topo, \
             patch("close._detect_slot_root", return_value=None):
            mock_topo.return_value = [
                (proj, "main", "direct", None, "origin", ""),
                (ws, "main", "direct", None, "origin", ""),
            ]
            result = close(ws)

        assert result.success is True

        stamp_msg = subprocess.run(
            ["git", "-C", str(proj), "log", "-1", "--format=%s", "issue-1-feat"],
            capture_output=True, text=True).stdout.strip()
        assert "branch closed" in stamp_msg
        assert "landed as" in stamp_msg
        landed_sha = stamp_msg.split("landed as ")[1].split(" on ")[0]
        cat = subprocess.run(
            ["git", "-C", str(proj), "cat-file", "-e", landed_sha],
            capture_output=True)
        assert cat.returncode == 0, f"stamp SHA {landed_sha} must be verifiable"

    def test_landed_sha_exists_and_matches_main(self, tmp_path: Path) -> None:
        """Issue #501: reported LANDED_* SHA must exist and match main HEAD."""
        from close import close

        proj = tmp_path / "project"
        _init_repo(proj)
        _multi_commit_branch(proj, "issue-1-feat", 4)
        import squash_marker
        squash_marker.mark(proj, "issue-1-feat")

        ws = tmp_path / "workspace"
        _init_repo(ws)
        _create_branch_with_commit(ws, "issue-1-feat")

        write_queue(ws, Queue(
            items=[QueueItem(ref="test/repo#1", title="Feat", completed=False, active=True)],
            state={"branch": "issue-1-feat", "issue-repo": "test/repo", "status": "active"},
        ))
        subprocess.run(["git", "-C", str(ws), "add", ".plan"],
                       capture_output=True, check=True)
        subprocess.run(["git", "-C", str(ws), "commit", "-m", "add queue"],
                       capture_output=True, check=True)
        _checkout(ws, "issue-1-feat")
        subprocess.run(["git", "-C", str(ws), "merge", "main", "--no-edit"],
                       capture_output=True, check=True)

        with patch("close.discover_repo_topology") as mock_topo, \
             patch("close._detect_slot_root", return_value=None):
            mock_topo.return_value = [
                (proj, "main", "direct", None, "origin", ""),
                (ws, "main", "direct", None, "origin", ""),
            ]
            result = close(ws)

        assert result.success is True

        for repo_name, sha in result.landed.items():
            if not sha:
                continue
            cat = subprocess.run(
                ["git", "-C", str(proj if repo_name == "project" else ws),
                 "cat-file", "-e", sha], capture_output=True)
            assert cat.returncode == 0, f"LANDED_{repo_name}={sha} must exist"

        proj_head = subprocess.run(
            ["git", "-C", str(proj), "rev-parse", "HEAD"],
            capture_output=True, text=True).stdout.strip()
        assert proj_head == result.landed.get("project", ""), \
            f"project main HEAD ({proj_head}) must match reported SHA"

        for repo in [proj, ws]:
            status = subprocess.run(
                ["git", "-C", str(repo), "status", "--porcelain"],
                capture_output=True, text=True).stdout.strip()
            assert status == "", f"{repo.name}: working tree must be clean, got: {status}"

    def test_close_no_targets_returns_error(self, tmp_path: Path) -> None:
        from close import close

        ws = tmp_path / "workspace"
        ws.mkdir()
        write_queue(ws, Queue(
            items=[QueueItem(ref="test/repo#1", title="Feat", completed=False, active=True)],
            state={"branch": "nonexistent", "issue-repo": "test/repo", "status": "active"},
        ))

        from unittest.mock import patch
        with patch("close.discover_repo_topology") as mock_topo:
            mock_topo.return_value = []
            result = close(ws)

        assert result.success is False
        assert len(result.errors) > 0


def _multi_commit_branch(repo: Path, branch: str, num_commits: int = 3) -> None:
    subprocess.run(["git", "-C", str(repo), "checkout", "-b", branch],
                   capture_output=True, check=True)
    for i in range(num_commits):
        (repo / f"file{i}.txt").write_text(f"content {i}")
        subprocess.run(["git", "-C", str(repo), "add", "."],
                       capture_output=True, check=True)
        subprocess.run(["git", "-C", str(repo), "commit",
                        "-m", f"feat: change {i} Refs #1"],
                       capture_output=True, check=True)


class TestPreflightAndOutput:
    """Preflight must not rewrite main (#502); rescued output is one line per repo."""

    def test_preflight_rescue_does_not_reset_main(self, tmp_path):
        """Issue #502: preflight must not reset main when local-only commits exist."""
        from close import preflight, CloseTarget
        bare = tmp_path / "bare"
        subprocess.run(["git", "init", "--bare", "--template=", str(bare)],
                       capture_output=True, check=True)
        repo = tmp_path / "repo"
        subprocess.run(["git", "clone", "--template=", str(bare), str(repo)],
                       capture_output=True, check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "--allow-empty", "-m", "init"],
                       capture_output=True, check=True)
        subprocess.run(["git", "-C", str(repo), "push", "origin", "main"],
                       capture_output=True, check=True)
        (repo / "landed.txt").write_text("landed content from issue 725")
        subprocess.run(["git", "-C", str(repo), "add", "."], capture_output=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-m", "feat: landed #725"],
                       capture_output=True, check=True)
        main_sha = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
            capture_output=True, text=True).stdout.strip()
        _multi_commit_branch(repo, "feat", 2)
        subprocess.run(["git", "-C", str(repo), "checkout", "main"],
                       capture_output=True)
        target = CloseTarget(repo=repo, branch="feat", base_branch="main",
                             transport="direct", canonical=None,
                             push_target="origin", mirror_target="",
                             is_workspace=False)
        result = preflight([target])
        assert result["errors"] == []
        post_sha = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "main"],
            capture_output=True, text=True).stdout.strip()
        assert post_sha == main_sha, \
            f"preflight must not reset main: was {main_sha}, now {post_sha}"

    def test_rescued_output_format(self, tmp_path):
        """Issue #502: RESCUED output must not iterate string character-by-character."""
        from close import CloseResult
        from queue_io import QueueItem
        result = CloseResult(
            success=True,
            landed={"project": "abc123"},
            rescued={"platform": "rescue-platform"},
        )
        lines = []
        for repo, branch_name in result.rescued.items():
            lines.append(f"RESCUED_{repo}={branch_name}")
        assert lines == ["RESCUED_platform=rescue-platform"]


class TestStaleRecordWithLandedParent:
    """Refs #638: stale branch_base record should not block landing when
    the parent branch has already landed (squash artifact)."""

    def test_stale_record_cleared_when_parent_landed(self, tmp_path: Path) -> None:
        """B stacked on A. A is squashed (commits rewritten to new SHAs), then
        landed on main. B is rebased onto squashed A — its base record (A's
        pre-squash tip) is now stale. But A's content is on main via the
        squashed commits. The stale record should be cleared."""
        import branch_base
        from close import order_entries, BatchEntry, CloseTarget

        repo = tmp_path / "project"
        _init_repo(repo)
        main_sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "main"],
                                  capture_output=True, text=True).stdout.strip()

        # Branch A: two commits (so squashing is meaningful)
        ok, _ = branch_base.cut(repo, "issue-1-a", "main")
        assert ok
        (repo / "a1.txt").write_text("a1")
        subprocess.run(["git", "-C", str(repo), "add", "."], capture_output=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-m", "A commit 1"], capture_output=True)
        (repo / "a2.txt").write_text("a2")
        subprocess.run(["git", "-C", str(repo), "add", "."], capture_output=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-m", "A commit 2"], capture_output=True)

        # Branch B stacked on A
        ok, origin = branch_base.cut(repo, "issue-2-b", "main", "issue-1-a")
        assert ok and origin == "issue-1-a"
        (repo / "b.txt").write_text("b")
        subprocess.run(["git", "-C", str(repo), "add", "."], capture_output=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-m", "B work"], capture_output=True)

        # Squash A: reset --soft to main, recommit (rewrites A's SHAs)
        _checkout(repo, "issue-1-a")
        subprocess.run(["git", "-C", str(repo), "reset", "--soft", main_sha],
                       capture_output=True, check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-m", "A squashed"],
                       capture_output=True, check=True)

        # Land squashed A onto main
        _checkout(repo, "main")
        subprocess.run(["git", "-C", str(repo), "merge", "--ff-only", "issue-1-a"],
                       capture_output=True, check=True)
        # Stamp A
        _checkout(repo, "issue-1-a")
        subprocess.run(["git", "-C", str(repo), "commit", "--allow-empty",
                        "-m", "chore: branch closed"], capture_output=True)

        # Rebase B onto squashed A — B's recorded base (A's pre-squash tip)
        # is NOT an ancestor of B after this rebase
        _checkout(repo, "issue-2-b")
        subprocess.run(["git", "-C", str(repo), "rebase", "issue-1-a"],
                       capture_output=True, check=True)

        assert branch_base.record_is_stale(repo, "issue-2-b"), "B's base should be stale"
        assert branch_base.parent_of(repo, "issue-2-b") == "issue-1-a"

        target_b = CloseTarget(
            repo=repo, branch="issue-2-b", base_branch="main",
            transport="direct", canonical=None,
            push_target="origin", mirror_target="",
            is_workspace=False,
        )
        entry_b = BatchEntry(
            targets=[target_b], issue="R#2",
            done=True, branches=["issue-2-b"],
        )

        ordered, errors = order_entries([entry_b])
        assert not errors, f"should not error when parent landed: {errors}"
        assert len(ordered) == 1


class TestCheckoutWarnsOnFailure:
    """Refs #664: _checkout failure must produce a warning, not be silently swallowed."""

    def test_dirty_worktree_produces_warning(self, tmp_path: Path) -> None:
        from close import checkout_all, CloseTarget

        repo = tmp_path / "project"
        _init_repo(repo)
        _create_branch_with_commit(repo, "issue-1-feat")
        # Make worktree dirty so checkout fails
        (repo / "issue-1-feat-file.txt").write_text("dirty change")

        target = CloseTarget(
            repo=repo, branch="issue-1-feat", base_branch="main",
            transport="direct", canonical=None,
            push_target="origin", mirror_target="",
            is_workspace=False,
        )
        warnings = checkout_all([target])
        assert len(warnings) == 1
        assert "checkout to main failed" in warnings[0]


class TestCheckoutAllCoversNonTargetRepos:
    """Refs #634: workspace on working branch with no commits ahead is not in
    targets — checkout_all must still move it to the base branch."""

    def test_workspace_on_branch_no_commits_checked_out_to_main(self, tmp_path: Path) -> None:
        """Project has commits on the branch (lands normally). Workspace is on
        the same branch but has NO commits ahead of main — the queue was
        committed on main before the branch was created, so the branch point
        is identical to main. After close(), both repos should be on main."""
        from close import close

        proj = tmp_path / "project"
        _init_repo(proj)
        _create_branch_with_commit(proj, "issue-1-feat")

        ws = tmp_path / "workspace"
        _init_repo(ws)
        # Queue committed on main BEFORE the branch is created
        write_queue(ws, Queue(
            items=[
                QueueItem(ref="test/repo#1", title="First", completed=False, active=True),
            ],
            state=QueueState(branch="issue-1-feat", issue_repo="test/repo", status="active"),
        ))
        subprocess.run(["git", "-C", str(ws), "add", ".plan"],
                       capture_output=True, check=True)
        subprocess.run(["git", "-C", str(ws), "commit", "-m", "add queue"],
                       capture_output=True, check=True)
        # Branch created at same point as main — zero commits ahead
        subprocess.run(["git", "-C", str(ws), "checkout", "-b", "issue-1-feat"],
                       capture_output=True, check=True)

        with patch("close.discover_repo_topology") as mock_topo, \
             patch("close._detect_slot_root", return_value=None):
            mock_topo.return_value = [
                (proj, "main", "direct", None, "origin", ""),
                (ws, "main", "direct", None, "origin", ""),
            ]
            result = close(ws)

        assert result.success is True

        current_proj = subprocess.run(
            ["git", "-C", str(proj), "branch", "--show-current"],
            capture_output=True, text=True).stdout.strip()
        current_ws = subprocess.run(
            ["git", "-C", str(ws), "branch", "--show-current"],
            capture_output=True, text=True).stdout.strip()
        assert current_proj == "main", f"project should be on main, got {current_proj}"
        assert current_ws == "main", f"workspace should be on main, got {current_ws}"


class TestSilentCloseGuard:
    """Refs #673: done items with no landable targets must error, not silently close."""

    def test_done_item_with_no_targets_errors(self, tmp_path: Path) -> None:
        """When topology returns no repos, a done item should not silently close."""
        from close import close

        ws = tmp_path / "workspace"
        _init_repo(ws)
        _create_branch_with_commit(ws, "issue-1-feat")

        write_queue(ws, Queue(
            items=[
                QueueItem(ref="test/repo#1", title="Done task", completed=True, active=False,
                          done_branch="issue-1-feat"),
            ],
            state={"branch": "issue-1-feat", "issue-repo": "test/repo", "status": "active"},
        ))
        subprocess.run(["git", "-C", str(ws), "add", ".plan"],
                       capture_output=True, check=True)
        subprocess.run(["git", "-C", str(ws), "commit", "-m", "add queue"],
                       capture_output=True, check=True)
        _checkout(ws, "issue-1-feat")

        with patch("close.discover_repo_topology") as mock_topo, \
             patch("close._detect_slot_root", return_value=None):
            mock_topo.return_value = []
            result = close(ws)

        assert result.success is False
        assert result.errors

    def test_done_item_branch_exists_but_resolve_finds_no_targets_errors(self, tmp_path: Path) -> None:
        """Done item (done_branch set) but resolve returns no targets — the
        branch exists somewhere so the existing guard passes, but no repo in
        topology has commits ahead of base on that branch.
        This is the casehub slot 236 failure: .slot missing, topology only
        sees the slot root (a git repo for queue management), branch exists
        there but with no code commits ahead."""
        from close import close

        # Slot root is a git repo (for queue management)
        slot_root = tmp_path / "slot"
        _init_repo(slot_root)
        # Branch exists in slot root but with no code commits
        subprocess.run(["git", "-C", str(slot_root), "branch", "issue-1-feat"],
                       capture_output=True, check=True)

        # Project repo has the actual work
        proj = slot_root / "platform"
        _init_repo(proj)
        _create_branch_with_commit(proj, "issue-1-feat")

        ws = slot_root
        write_queue(ws, Queue(
            items=[
                QueueItem(ref="test/repo#1", title="Done task", completed=False, active=False,
                          done_branch="issue-1-feat"),
            ],
            state={"branch": "issue-1-feat", "issue-repo": "test/repo", "status": "active"},
        ))
        subprocess.run(["git", "-C", str(ws), "add", ".plan"],
                       capture_output=True, check=True)
        subprocess.run(["git", "-C", str(ws), "commit", "-m", "add queue"],
                       capture_output=True, check=True)

        # Topology only sees slot root (because .slot is missing, so project
        # repos are invisible). Branch exists there but has no commits ahead.
        with patch("close.discover_repo_topology") as mock_topo, \
             patch("close._detect_slot_root", return_value=None):
            mock_topo.return_value = [(slot_root, "main", "direct", None, "origin", "")]
            result = close(ws)

        assert result.success is False, (
            f"ceremony should have refused: done item with no landable targets "
            f"but closed_items={result.closed_items}")
        assert not result.closed_items

    def test_slot_missing_slot_file_errors_in_preflight(self, tmp_path: Path) -> None:
        """When workspace is under a slots/ parent with no .slot file, error early."""
        from close import close

        slots_dir = tmp_path / "slots"
        slot = slots_dir / "236"
        slot.mkdir(parents=True)
        # No .slot file — this is the bug scenario

        proj = slot / "platform"
        _init_repo(proj)
        _create_branch_with_commit(proj, "issue-1-feat")

        ws = proj
        write_queue(ws, Queue(
            items=[
                QueueItem(ref="test/repo#1", title="Feat", completed=False, active=True),
            ],
            state={"branch": "issue-1-feat", "issue-repo": "test/repo", "status": "active"},
        ))
        subprocess.run(["git", "-C", str(ws), "add", ".plan"],
                       capture_output=True, check=True)
        subprocess.run(["git", "-C", str(ws), "commit", "-m", "add queue"],
                       capture_output=True, check=True)
        _checkout(ws, "issue-1-feat")

        with patch("close.discover_repo_topology") as mock_topo, \
             patch("close._detect_slot_root", return_value=None):
            mock_topo.return_value = [(proj, "main", "direct", None, "origin", "")]
            result = close(ws)

        assert result.success is False
        assert any(".slot" in e for e in result.errors)

    def test_stamped_done_item_is_skipped_not_blocked(self, tmp_path: Path) -> None:
        """When a done item's branch is already stamped closed (landed by a
        prior session), the ceremony should skip it gracefully and continue
        to land the remaining items."""
        from close import close

        proj = tmp_path / "project"
        _init_repo(proj)
        # Old branch: already landed and stamped
        _create_branch_with_commit(proj, "issue-1-old")
        subprocess.run(["git", "-C", str(proj), "checkout", "main"],
                       capture_output=True, check=True)
        subprocess.run(["git", "-C", str(proj), "merge", "--ff-only", "issue-1-old"],
                       capture_output=True, check=True)
        subprocess.run(["git", "-C", str(proj), "checkout", "issue-1-old"],
                       capture_output=True, check=True)
        subprocess.run(["git", "-C", str(proj), "commit", "--allow-empty",
                        "-m", "chore: branch closed — landed as abc on main"],
                       capture_output=True, check=True)

        # New branch: has real work to land
        subprocess.run(["git", "-C", str(proj), "checkout", "main"],
                       capture_output=True, check=True)
        _create_branch_with_commit(proj, "issue-2-new")

        ws = tmp_path / "workspace"
        _init_repo(ws)
        _create_branch_with_commit(ws, "issue-2-new")

        write_queue(ws, Queue(
            items=[
                QueueItem(ref="test/repo#1", title="Old done", completed=False, active=False,
                          done_branch="issue-1-old"),
                QueueItem(ref="test/repo#2", title="New work", completed=False, active=True),
            ],
            state={"branch": "issue-2-new", "issue-repo": "test/repo", "status": "active"},
        ))
        subprocess.run(["git", "-C", str(ws), "add", ".plan"],
                       capture_output=True, check=True)
        subprocess.run(["git", "-C", str(ws), "commit", "-m", "add queue"],
                       capture_output=True, check=True)
        _checkout(ws, "issue-2-new")
        subprocess.run(["git", "-C", str(ws), "merge", "main", "--no-edit"],
                       capture_output=True, check=True)

        with patch("close.discover_repo_topology") as mock_topo, \
             patch("close._detect_slot_root", return_value=None):
            mock_topo.return_value = [
                (proj, "main", "direct", None, "origin", ""),
                (ws, "main", "direct", None, "origin", ""),
            ]
            result = close(ws)

        assert result.success is True
        assert "test/repo#1" in result.closed_items
        assert any("already stamped" in w for w in result.warnings)

