"""Tests for project/topology.py — path resolution and layout detection."""

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "project" / "topology.py"
PROJECT_DIR = SCRIPT.parent


def init_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init"], cwd=str(path), capture_output=True, check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", "Test"], capture_output=True)
    subprocess.run(["git", "-C", str(path), "config", "user.email", "t@t.com"], capture_output=True)
    subprocess.run(
        ["git", "commit", "--allow-empty", "-m", "init"],
        cwd=str(path), capture_output=True, check=True,
    )
    return path


@pytest.fixture(autouse=True)
def _setup_path():
    if str(PROJECT_DIR) not in sys.path:
        sys.path.insert(0, str(PROJECT_DIR))
    slot_dir = PROJECT_DIR.parent / "work-slot"
    if str(slot_dir) not in sys.path:
        sys.path.insert(0, str(slot_dir))


def _resolve(cwd: str):
    import importlib
    import topology
    importlib.reload(topology)
    return topology.resolve(cwd)


class TestTopologyResolve:

    def test_single_repo_no_symlinks(self, tmp_path):
        repo = init_repo(tmp_path / "repo")
        topo = _resolve(str(repo))
        assert topo.layout == "single"
        assert topo.project == repo.resolve()
        assert topo.workspace == topo.project
        assert topo.workspace_root == topo.project
        assert topo.slot_dir is None
        assert topo.primary_repo is None

    def test_dual_repo_wksp_to_git_root(self, tmp_path):
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (project / "wksp").symlink_to(workspace)
        topo = _resolve(str(project))
        assert topo.layout == "dual"
        assert topo.workspace == workspace.resolve()
        assert topo.workspace_root == workspace.resolve()

    def test_dual_repo_wksp_to_subdir(self, tmp_path):
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "work")
        subdir = workspace / "engine"
        subdir.mkdir()
        (project / "wksp").symlink_to("../work/engine")
        topo = _resolve(str(project))
        assert topo.layout == "dual"
        assert topo.workspace == subdir.resolve()
        assert topo.workspace_root == workspace.resolve()

    def test_dual_repo_proj_symlink(self, tmp_path):
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (workspace / "proj").symlink_to(project)
        topo = _resolve(str(workspace))
        assert topo.layout == "dual"
        assert topo.project == project.resolve()
        assert topo.workspace == workspace.resolve()

    def test_slot_detected_via_dot_slot_file(self, tmp_path):
        slot_dir = tmp_path / "slots" / "110"
        slot_dir.mkdir(parents=True)
        (slot_dir / ".slot").write_text(
            "# Slot 110 — test\n\n## Repos\n- engine (primary)\n- platform\n"
        )
        project = init_repo(slot_dir / "engine")
        workspace = init_repo(slot_dir / "work")
        subdir = workspace / "engine"
        subdir.mkdir()
        (project / "wksp").symlink_to("../work/engine")
        topo = _resolve(str(project))
        assert topo.layout == "slot"
        assert topo.slot_dir == slot_dir
        assert topo.primary_repo == "engine"

    def test_slot_active_overrides_project(self, tmp_path):
        slot_dir = tmp_path / "slots" / "110"
        slot_dir.mkdir(parents=True)
        (slot_dir / ".slot").write_text(
            "# Slot 110\n\n## Repos\n- engine (primary)\n- neocortex\n"
        )
        engine = init_repo(slot_dir / "engine")
        neocortex = init_repo(slot_dir / "neocortex")
        neo_wksp = init_repo(slot_dir / "work-neocortex")
        (neocortex / "wksp").symlink_to("../work-neocortex")
        (slot_dir / ".slot-active").write_text("neocortex\n")

        topo = _resolve(str(engine))
        assert topo.layout == "slot"
        assert topo.project == neocortex.resolve()
        assert topo.workspace == neo_wksp.resolve()

    def test_no_slot_active_uses_cwd_repo(self, tmp_path):
        slot_dir = tmp_path / "slots" / "110"
        slot_dir.mkdir(parents=True)
        (slot_dir / ".slot").write_text(
            "# Slot 110\n\n## Repos\n- engine (primary)\n- neocortex\n"
        )
        engine = init_repo(slot_dir / "engine")
        init_repo(slot_dir / "neocortex")
        topo = _resolve(str(engine))
        assert topo.layout == "slot"
        assert topo.project == engine.resolve()

    def test_slot_active_unknown_repo_falls_back(self, tmp_path):
        slot_dir = tmp_path / "slots" / "110"
        slot_dir.mkdir(parents=True)
        (slot_dir / ".slot").write_text(
            "# Slot 110\n\n## Repos\n- engine (primary)\n"
        )
        engine = init_repo(slot_dir / "engine")
        (slot_dir / ".slot-active").write_text("nonexistent\n")
        topo = _resolve(str(engine))
        assert topo.layout == "slot"
        assert topo.project == engine.resolve()

    def test_slot_active_no_wksp_symlink(self, tmp_path):
        slot_dir = tmp_path / "slots" / "110"
        slot_dir.mkdir(parents=True)
        (slot_dir / ".slot").write_text(
            "# Slot 110\n\n## Repos\n- engine (primary)\n- neocortex\n"
        )
        engine = init_repo(slot_dir / "engine")
        neocortex = init_repo(slot_dir / "neocortex")
        (slot_dir / ".slot-active").write_text("neocortex\n")
        topo = _resolve(str(engine))
        assert topo.project == neocortex.resolve()
        assert topo.workspace == neocortex.resolve()

    def test_slot_detected_when_cwd_is_slot_root(self, tmp_path):
        """When CWD is the slot root itself (a git repo), .slot is still found."""
        slot_dir = tmp_path / "slots" / "2"
        slot_dir.mkdir(parents=True)
        (slot_dir / ".slot").write_text(
            "# Slot 2 — test\n\n## Repos\n- mvel (primary)\n- engine\n"
        )
        init_repo(slot_dir)
        init_repo(slot_dir / "mvel")
        topo = _resolve(str(slot_dir))
        assert topo.layout == "slot"
        assert topo.slot_dir == slot_dir.resolve()
        assert topo.primary_repo == "mvel"

    def test_slot_root_falls_back_to_primary_repo(self, tmp_path):
        """When CWD is slot root and .slot-active is absent, fall back to primary_repo."""
        slot_dir = tmp_path / "slots" / "2"
        slot_dir.mkdir(parents=True)
        (slot_dir / ".slot").write_text(
            "# Slot 2 — test\n\n## Repos\n- mvel (primary)\n- engine\n"
        )
        init_repo(slot_dir)
        mvel = init_repo(slot_dir / "mvel")
        init_repo(slot_dir / "engine")
        topo = _resolve(str(slot_dir))
        assert topo.layout == "slot"
        assert topo.project == mvel.resolve()

    def test_subrepo_cwd_not_redirected_by_primary(self, tmp_path):
        """When CWD is inside a subrepo (not slot root), primary_repo does NOT redirect."""
        slot_dir = tmp_path / "slots" / "2"
        slot_dir.mkdir(parents=True)
        (slot_dir / ".slot").write_text(
            "# Slot 2 — test\n\n## Repos\n- mvel (primary)\n- engine\n"
        )
        mvel = init_repo(slot_dir / "mvel")
        engine = init_repo(slot_dir / "engine")
        # CWD is engine, primary is mvel — project should stay as engine
        topo = _resolve(str(engine))
        assert topo.layout == "slot"
        assert topo.project == engine.resolve()

    def test_no_slot_without_dot_slot_file(self, tmp_path):
        """Substring /slots/ in path is not enough — .slot file required."""
        slot_dir = tmp_path / "slots" / "110"
        slot_dir.mkdir(parents=True)
        project = init_repo(slot_dir / "engine")
        topo = _resolve(str(project))
        assert topo.layout == "single"
        assert topo.slot_dir is None

    def test_worktree_falls_back_to_main_when_no_local_wksp(self, tmp_path):
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (project / "wksp").symlink_to(workspace)
        wt = tmp_path / "wt" / "feat"
        wt.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["git", "-C", str(project), "worktree", "add", str(wt), "-b", "feat"],
            capture_output=True, check=True,
        )
        topo = _resolve(str(wt))
        assert topo.in_worktree is True
        assert topo.workspace == workspace.resolve()

    def test_worktree_uses_own_wksp_when_present(self, tmp_path):
        project = init_repo(tmp_path / "project")
        main_workspace = init_repo(tmp_path / "main-workspace")
        slot_workspace = init_repo(tmp_path / "slot-workspace")
        (project / "wksp").symlink_to(main_workspace)
        wt = tmp_path / "wt" / "feat"
        wt.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["git", "-C", str(project), "worktree", "add", str(wt), "-b", "feat"],
            capture_output=True, check=True,
        )
        (wt / "wksp").symlink_to(slot_workspace)
        topo = _resolve(str(wt))
        assert topo.in_worktree is True
        assert topo.workspace == slot_workspace.resolve()

    def test_worktree_falls_back_when_local_wksp_dangling(self, tmp_path):
        project = init_repo(tmp_path / "project")
        main_workspace = init_repo(tmp_path / "main-workspace")
        (project / "wksp").symlink_to(main_workspace)
        wt = tmp_path / "wt" / "feat"
        wt.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["git", "-C", str(project), "worktree", "add", str(wt), "-b", "feat"],
            capture_output=True, check=True,
        )
        (wt / "wksp").symlink_to("/nonexistent/workspace")
        topo = _resolve(str(wt))
        assert topo.in_worktree is True
        assert topo.workspace == main_workspace.resolve()

    def test_broken_symlink_outside_git_returns_single(self, tmp_path):
        project = init_repo(tmp_path / "project")
        (project / "wksp").symlink_to("/nonexistent/path")
        topo = _resolve(str(project))
        assert topo.layout == "single"

    def test_dangling_symlink_walks_up_to_git_root(self, tmp_path):
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (project / "wksp").symlink_to("../workspace/nonexistent")
        topo = _resolve(str(project))
        assert topo.layout == "dual"
        assert topo.workspace == workspace.resolve()

    # -- git_root field and computed properties --

    def test_single_repo_git_root_equals_project(self, tmp_path):
        repo = init_repo(tmp_path / "repo")
        topo = _resolve(str(repo))
        assert topo.git_root == repo.resolve()
        assert topo.git_root == topo.project
        assert topo.is_scoped is False
        assert topo.scope_rel == ""

    def test_dual_repo_git_root_equals_project(self, tmp_path):
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (project / "wksp").symlink_to(workspace)
        topo = _resolve(str(project))
        assert topo.git_root == project.resolve()
        assert topo.git_root == topo.project
        assert topo.is_scoped is False

    def test_slot_has_git_root(self, tmp_path):
        slot_dir = tmp_path / "slots" / "110"
        slot_dir.mkdir(parents=True)
        (slot_dir / ".slot").write_text(
            "# Slot 110 — test\n\n## Repos\n- engine (primary)\n- platform\n"
        )
        project = init_repo(slot_dir / "engine")
        workspace = init_repo(slot_dir / "work")
        subdir = workspace / "engine"
        subdir.mkdir()
        (project / "wksp").symlink_to("../work/engine")
        topo = _resolve(str(project))
        assert topo.git_root == project.resolve()

    # -- Subfolder scoping --

    def test_wksp_at_subfolder_resolves_project_to_subfolder(self, tmp_path):
        repo = init_repo(tmp_path / "quarkmind")
        app = repo / "apps" / "foo"
        app.mkdir(parents=True)
        workspace = init_repo(tmp_path / "quarkmind-foo")
        (app / "wksp").symlink_to(workspace)
        topo = _resolve(str(app))
        assert topo.project == app.resolve()
        assert topo.git_root == repo.resolve()
        assert topo.workspace == workspace.resolve()
        assert topo.layout == "dual"
        assert topo.is_scoped is True
        assert topo.scope_rel == "apps/foo"

    def test_walkup_finds_wksp_from_nested_cwd(self, tmp_path):
        repo = init_repo(tmp_path / "quarkmind")
        app = repo / "apps" / "foo"
        deep = app / "src" / "main"
        deep.mkdir(parents=True)
        workspace = init_repo(tmp_path / "quarkmind-foo")
        (app / "wksp").symlink_to(workspace)
        topo = _resolve(str(deep))
        assert topo.project == app.resolve()
        assert topo.git_root == repo.resolve()
        assert topo.workspace == workspace.resolve()

    def test_walkup_stops_at_git_root(self, tmp_path):
        outer = init_repo(tmp_path / "outer")
        inner_dir = outer / "inner"
        inner_dir.mkdir()
        topo = _resolve(str(inner_dir))
        assert topo.project == outer.resolve()
        assert topo.git_root == outer.resolve()
        assert topo.layout == "single"

    def test_subfolder_wksp_takes_precedence_over_root_wksp(self, tmp_path):
        repo = init_repo(tmp_path / "quarkmind")
        app = repo / "apps" / "foo"
        app.mkdir(parents=True)
        root_workspace = init_repo(tmp_path / "root-ws")
        app_workspace = init_repo(tmp_path / "app-ws")
        (repo / "wksp").symlink_to(root_workspace)
        (app / "wksp").symlink_to(app_workspace)
        topo = _resolve(str(app))
        assert topo.project == app.resolve()
        assert topo.workspace == app_workspace.resolve()

    def test_proj_symlink_to_subfolder_preserves_scope(self, tmp_path):
        repo = init_repo(tmp_path / "quarkmind")
        app = repo / "apps" / "foo"
        app.mkdir(parents=True)
        workspace = init_repo(tmp_path / "quarkmind-foo")
        (workspace / "proj").symlink_to(app)
        topo = _resolve(str(workspace))
        assert topo.project == app.resolve()
        assert topo.git_root == repo.resolve()
        assert topo.workspace == workspace.resolve()
        assert topo.is_scoped is True


class TestFindDesignFile:

    def test_finds_in_workspace_design_subdir(self, tmp_path):
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (project / "wksp").symlink_to(workspace)
        (workspace / "design").mkdir()
        (workspace / "design" / ".meta").write_text("branch: test\n")
        import importlib, topology
        importlib.reload(topology)
        topo = topology.resolve(str(project))
        result = topology.find_design_file(".meta", topo)
        assert result == workspace / "design" / ".meta"

    def test_finds_at_workspace_root(self, tmp_path):
        """Slot root .plan — no design/ subdir."""
        slot_dir = tmp_path / "slots" / "1"
        slot_dir.mkdir(parents=True)
        (slot_dir / ".slot").write_text("# Slot\n\n## Repos\n- engine (primary)\n")
        project = init_repo(slot_dir / "engine")
        workspace = init_repo(slot_dir / "work")
        (project / "wksp").symlink_to("../work")
        (slot_dir / ".plan").write_text("# Plan\n")
        import importlib, topology
        importlib.reload(topology)
        topo = topology.resolve(str(project))
        result = topology.find_design_file(".plan", topo)
        assert result == slot_dir / ".plan"

    def test_finds_at_workspace_git_root(self, tmp_path):
        """wksp → subdir, file at git root's design/."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "work")
        subdir = workspace / "engine"
        subdir.mkdir()
        (workspace / "design").mkdir()
        (workspace / "design" / ".meta").write_text("branch: test\n")
        (project / "wksp").symlink_to("../work/engine")
        import importlib, topology
        importlib.reload(topology)
        topo = topology.resolve(str(project))
        result = topology.find_design_file(".meta", topo)
        assert result == workspace / "design" / ".meta"

    def test_finds_via_primary_repo_workspace(self, tmp_path):
        """Secondary repo in slot finds .plan at primary's workspace."""
        slot_dir = tmp_path / "slots" / "110"
        slot_dir.mkdir(parents=True)
        (slot_dir / ".slot").write_text(
            "# Slot\n\n## Repos\n- parent (primary)\n- engine\n"
        )
        primary = init_repo(slot_dir / "parent")
        secondary = init_repo(slot_dir / "engine")
        ws_primary = init_repo(slot_dir / "work-main")
        ws_secondary = init_repo(slot_dir / "work-eng")
        (primary / "wksp").symlink_to("../work-main")
        (secondary / "wksp").symlink_to("../work-eng")
        (ws_primary / "design").mkdir()
        (ws_primary / "design" / ".plan").write_text("# Plan\n")
        import importlib, topology
        importlib.reload(topology)
        topo = topology.resolve(str(secondary))
        result = topology.find_design_file(".plan", topo)
        assert result == ws_primary / "design" / ".plan"

    def test_returns_none_when_not_found(self, tmp_path):
        project = init_repo(tmp_path / "project")
        import importlib, topology
        importlib.reload(topology)
        topo = topology.resolve(str(project))
        result = topology.find_design_file(".plan", topo)
        assert result is None

    def test_root_meta_takes_precedence_over_design_subdir(self, tmp_path):
        """Root .meta is returned even when design/.meta exists."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (project / "wksp").symlink_to(workspace)
        (workspace / "design").mkdir()
        (workspace / "design" / ".meta").write_text("in_design: yes\n")
        (workspace / ".meta").write_text("at_root: yes\n")
        import importlib, topology
        importlib.reload(topology)
        topo = topology.resolve(str(project))
        result = topology.find_design_file(".meta", topo)
        assert result == workspace / ".meta"


class TestNotesDiscovery:
    """Workspace discovery via .notes/ worktree (#573 Phase 1)."""

    def test_notes_worktree_detected(self, tmp_path):
        """Project with .notes/ worktree: notes_path is set."""
        project = init_repo(tmp_path / "project")
        from notes_store import NotesStore
        NotesStore(project).ensure()
        topo = _resolve(str(project))
        assert topo.notes_path == (project / ".notes").resolve()
        assert topo.layout == "single"

    def test_no_notes_worktree(self, tmp_path):
        """Project without .notes/: notes_path is None."""
        project = init_repo(tmp_path / "project")
        topo = _resolve(str(project))
        assert topo.notes_path is None

    def test_plain_notes_dir_not_detected(self, tmp_path):
        """A plain .notes/ directory (not a worktree) is not detected."""
        project = init_repo(tmp_path / "project")
        (project / ".notes").mkdir()
        (project / ".notes" / "NOTES.md").write_text("plain notes\n")
        topo = _resolve(str(project))
        assert topo.notes_path is None

    def test_notes_coexists_with_wksp_symlink(self, tmp_path):
        """When both .notes/ and wksp symlink exist, both are reported."""
        project = init_repo(tmp_path / "project")
        workspace = init_repo(tmp_path / "workspace")
        (project / "wksp").symlink_to(workspace)
        from notes_store import NotesStore
        NotesStore(project).ensure()
        topo = _resolve(str(project))
        assert topo.notes_path == (project / ".notes").resolve()
        assert topo.layout == "dual"
        assert topo.workspace == workspace.resolve()

    def test_clone_with_notes_worktree(self, tmp_path):
        """Permanent clone with .notes/ worktree: notes_path detected."""
        family = tmp_path / "casehub"
        family.mkdir()
        (family / "slots").mkdir()
        clone_dir = family / "clone"
        clone_dir.mkdir()
        project = init_repo(clone_dir / "engine")
        from notes_store import NotesStore
        NotesStore(project).ensure()
        topo = _resolve(str(project))
        assert topo.notes_path == (project / ".notes").resolve()
        assert topo.in_clone is True


class TestCloneDetection:
    """Clone directory detection for family repos (#378)."""

    def test_in_clone_detected(self, tmp_path):
        """Project inside clone/ with grandparent having slots/ is detected."""
        family = tmp_path / "casehub"
        family.mkdir()
        (family / "slots").mkdir()
        clone_dir = family / "clone"
        clone_dir.mkdir()
        project = init_repo(clone_dir / "engine")
        topo = _resolve(str(project))
        assert topo.in_clone is True
        assert topo.clone_dir == clone_dir
        assert topo.family_root == family
        assert topo.in_canonical_family is False

    def test_canonical_in_family_detected(self, tmp_path):
        """Project directly under family root (with slots/) is canonical."""
        family = tmp_path / "casehub"
        family.mkdir()
        (family / "slots").mkdir()
        project = init_repo(family / "engine")
        topo = _resolve(str(project))
        assert topo.in_canonical_family is True
        assert topo.clone_path == family / "clone" / "engine"
        assert topo.family_root == family
        assert topo.in_clone is False

    def test_not_in_family_without_slots(self, tmp_path):
        """Project in a dir without slots/ is not detected as family."""
        parent = tmp_path / "projects"
        parent.mkdir()
        project = init_repo(parent / "engine")
        topo = _resolve(str(project))
        assert topo.in_clone is False
        assert topo.in_canonical_family is False
        assert topo.family_root is None

    def test_slot_repo_not_detected_as_canonical(self, tmp_path):
        """Project inside slots/ is a slot, not a canonical."""
        family = tmp_path / "casehub"
        family.mkdir()
        (family / "slots").mkdir()
        slot_dir = family / "slots" / "195"
        slot_dir.mkdir()
        (slot_dir / ".slot").write_text(
            "# Slot 195\n\n## Repos\n- engine (primary)\n"
        )
        project = init_repo(slot_dir / "engine")
        topo = _resolve(str(project))
        assert topo.layout == "slot"
        assert topo.in_clone is False
        assert topo.in_canonical_family is False

    def test_clone_dir_not_detected_without_slots(self, tmp_path):
        """clone/ dir without sibling slots/ is not a family clone."""
        parent = tmp_path / "projects"
        parent.mkdir()
        (parent / "clone").mkdir()
        project = init_repo(parent / "clone" / "engine")
        topo = _resolve(str(project))
        assert topo.in_clone is False

    def test_canonical_clone_path_points_to_clone_dir(self, tmp_path):
        """CLONE_PATH for a canonical repo points to clone/<repo-name>."""
        family = tmp_path / "casehub"
        family.mkdir()
        (family / "slots").mkdir()
        project = init_repo(family / "platform")
        topo = _resolve(str(project))
        assert topo.clone_path == family / "clone" / "platform"
