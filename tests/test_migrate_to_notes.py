"""Tests for project/migrate_to_notes.py — permanent clone migration."""

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "project" / "migrate_to_notes.py"
PROJECT_DIR = SCRIPT.parent


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True,
    )


@pytest.fixture(autouse=True)
def _setup_path():
    if str(PROJECT_DIR) not in sys.path:
        sys.path.insert(0, str(PROJECT_DIR))


def _make_clone(tmp_path):
    """Create a minimal permanent clone layout."""
    family = tmp_path / "family"
    family.mkdir()
    (family / "slots").mkdir()

    canonical = family / "myrepo"
    canonical.mkdir()
    _git(canonical, "init", "-b", "main")
    _git(canonical, "config", "user.email", "test@test.com")
    _git(canonical, "config", "user.name", "Test")
    _git(canonical, "commit", "--allow-empty", "-m", "init")

    clone_root = family / "clone" / "myrepo"
    clone_root.mkdir(parents=True)

    project = clone_root / "myrepo"
    subprocess.run(["git", "clone", str(canonical), str(project)],
                   capture_output=True, check=True)
    _git(project, "config", "user.email", "test@test.com")
    _git(project, "config", "user.name", "Test")

    workspace = clone_root / "wsp-myrepo"
    workspace.mkdir()
    _git(workspace, "init", "-b", "main")
    _git(workspace, "config", "user.email", "test@test.com")
    _git(workspace, "config", "user.name", "Test")
    _git(workspace, "commit", "--allow-empty", "-m", "init workspace")

    (project / "wksp").symlink_to("../wsp-myrepo")

    (clone_root / ".slot").write_text("# Slot\n\n## Repos\n- myrepo (primary)\n")
    (clone_root / ".permanent").touch()
    (clone_root / ".queue-root").write_text("# queue at root\n")
    (clone_root / ".queue").write_text("- [ ] hortora/myrepo#1 — first issue\n\n## State\nbranch: main\nissue-repo: hortora/myrepo\nstatus: active\n")

    return clone_root, project, workspace


class TestMigrate:
    def test_dry_run_changes_nothing(self, tmp_path):
        clone_root, project, workspace = _make_clone(tmp_path)
        from migrate_to_notes import migrate
        actions = migrate(project, dry_run=True)
        assert any("WOULD" in a for a in actions)
        assert not (project / ".notes").exists()
        assert (project / "wksp").is_symlink()
        assert (clone_root / ".queue-root").exists()

    def test_full_migration(self, tmp_path):
        clone_root, project, workspace = _make_clone(tmp_path)
        from migrate_to_notes import migrate
        actions = migrate(project)
        assert not any("ERROR" in a for a in actions)

        from notes_store import NotesStore
        store = NotesStore(project)
        assert store.available
        assert (store.path / ".queue").exists()

        content = store.read(".queue")
        assert "hortora/myrepo#1" in content

        assert not (project / "wksp").exists()
        assert not (clone_root / ".queue-root").exists()

        # original queue stays at clone root
        assert (clone_root / ".queue").exists()
        # workspace clone stays on disk
        assert workspace.is_dir()

    def test_idempotent(self, tmp_path):
        clone_root, project, workspace = _make_clone(tmp_path)
        from migrate_to_notes import migrate
        migrate(project)
        actions = migrate(project)
        assert any("already active" in a for a in actions)
        assert any("already in notes" in a for a in actions)

    def test_no_queue_to_migrate(self, tmp_path):
        clone_root, project, workspace = _make_clone(tmp_path)
        (clone_root / ".queue").unlink()
        (clone_root / ".queue-root").unlink()
        from migrate_to_notes import migrate
        actions = migrate(project)
        assert any("no queue found" in a for a in actions)

    def test_topology_resolves_after_migration(self, tmp_path):
        clone_root, project, workspace = _make_clone(tmp_path)
        from migrate_to_notes import migrate
        migrate(project)

        import importlib
        import topology
        importlib.reload(topology)
        topo = topology.resolve(str(project))
        assert topo.notes_path == (project / ".notes").resolve()
        assert topo.workspace == topo.project

    def test_queue_io_routes_to_notes_after_migration(self, tmp_path):
        clone_root, project, workspace = _make_clone(tmp_path)
        from migrate_to_notes import migrate
        migrate(project)

        import importlib
        import queue_io
        importlib.reload(queue_io)
        qdir = queue_io.queue_dir(project)
        assert qdir == project / ".notes"


class TestUntrackPlan:
    """migrate_to_notes must untrack .plan from git (#676)."""

    def _make_repo_with_tracked_plan(self, tmp_path):
        repo = tmp_path / "repo"
        repo.mkdir()
        _git(repo, "init", "-b", "main")
        _git(repo, "config", "user.email", "test@test.com")
        _git(repo, "config", "user.name", "Test")
        (repo / ".plan").write_text("branch: main\nstatus: active\n")
        _git(repo, "add", ".plan")
        _git(repo, "commit", "-m", "init with .plan")
        return repo

    def test_untrack_plan_removes_from_index(self, tmp_path):
        repo = self._make_repo_with_tracked_plan(tmp_path)
        from migrate_to_notes import _untrack_plan
        actions = _untrack_plan(repo, dry_run=False)
        tracked = _git(repo, "ls-files", ".plan").stdout.strip()
        assert tracked == "", "should be untracked"
        assert any("untracked" in a for a in actions)

    def test_untrack_plan_adds_gitignore(self, tmp_path):
        repo = self._make_repo_with_tracked_plan(tmp_path)
        from migrate_to_notes import _untrack_plan
        _untrack_plan(repo, dry_run=False)
        assert (repo / ".gitignore").exists()
        assert ".plan" in (repo / ".gitignore").read_text()

    def test_untrack_plan_preserves_existing_gitignore(self, tmp_path):
        repo = self._make_repo_with_tracked_plan(tmp_path)
        (repo / ".gitignore").write_text("*.log\n")
        from migrate_to_notes import _untrack_plan
        _untrack_plan(repo, dry_run=False)
        content = (repo / ".gitignore").read_text()
        assert "*.log" in content
        assert ".plan" in content

    def test_untrack_plan_idempotent(self, tmp_path):
        repo = self._make_repo_with_tracked_plan(tmp_path)
        from migrate_to_notes import _untrack_plan
        _untrack_plan(repo, dry_run=False)
        actions = _untrack_plan(repo, dry_run=False)
        assert any("not tracked" in a or "already clean" in a for a in actions)
        assert any("already in .gitignore" in a for a in actions)

    def test_untrack_plan_dry_run(self, tmp_path):
        repo = self._make_repo_with_tracked_plan(tmp_path)
        from migrate_to_notes import _untrack_plan
        actions = _untrack_plan(repo, dry_run=True)
        tracked = _git(repo, "ls-files", ".plan").stdout.strip()
        assert tracked == ".plan", "dry run should not change anything"
        assert any("WOULD" in a for a in actions)

    def test_untrack_plan_commits_gitignore(self, tmp_path):
        repo = self._make_repo_with_tracked_plan(tmp_path)
        from migrate_to_notes import _untrack_plan
        _untrack_plan(repo, dry_run=False)
        status = _git(repo, "status", "--porcelain", "--", ".gitignore").stdout.strip()
        assert status == "", ".gitignore should be committed, not left dirty"

    def test_untrack_plan_file_stays_on_disk(self, tmp_path):
        repo = self._make_repo_with_tracked_plan(tmp_path)
        from migrate_to_notes import _untrack_plan
        _untrack_plan(repo, dry_run=False)
        assert (repo / ".plan").exists(), "file should remain on disk"

    def test_full_migration_untracks_plan(self, tmp_path):
        """End-to-end: migrate() with a tracked .plan leaves it untracked."""
        clone_root, project, workspace = _make_clone(tmp_path)
        (project / ".plan").write_text("branch: main\nstatus: active\n")
        _git(project, "add", ".plan")
        _git(project, "commit", "-m", "add tracked .plan")

        from migrate_to_notes import migrate
        migrate(project)

        tracked = _git(project, "ls-files", ".plan").stdout.strip()
        assert tracked == "", ".plan should be untracked after migration"
