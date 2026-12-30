"""Verify queue_path extraction preserves queue_io behavior."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "project"))


def test_root_queue_marker():
    from queue_path import ROOT_QUEUE_MARKER
    assert ROOT_QUEUE_MARKER == ".plan-root"


def test_area_root_finds_slot(tmp_path):
    from queue_path import area_root
    slot = tmp_path / "slot-1"
    slot.mkdir()
    (slot / ".slot").write_text("state: active\n")
    repo = slot / "myrepo"
    repo.mkdir()
    assert area_root(repo) == slot


def test_area_root_at_slot_level(tmp_path):
    from queue_path import area_root
    slot = tmp_path / "slot-1"
    slot.mkdir()
    (slot / ".slot").write_text("state: active\n")
    assert area_root(slot) == slot


def test_area_root_returns_none_when_not_in_slot(tmp_path):
    from queue_path import area_root
    assert area_root(tmp_path) is None


def test_root_queue_area_with_marker(tmp_path):
    from queue_path import root_queue_area, ROOT_QUEUE_MARKER
    slot = tmp_path / "slot-1"
    slot.mkdir()
    (slot / ".slot").write_text("state: active\n")
    (slot / ROOT_QUEUE_MARKER).touch()
    repo = slot / "myrepo"
    repo.mkdir()
    assert root_queue_area(repo) == slot


def test_root_queue_area_without_marker(tmp_path):
    from queue_path import root_queue_area
    slot = tmp_path / "slot-1"
    slot.mkdir()
    (slot / ".slot").write_text("state: active\n")
    repo = slot / "myrepo"
    repo.mkdir()
    assert root_queue_area(repo) is None


def test_queue_dir_in_plan_root_slot(tmp_path):
    from queue_path import queue_dir, ROOT_QUEUE_MARKER
    slot = tmp_path / "slot-1"
    slot.mkdir()
    (slot / ".slot").write_text("state: active\n")
    (slot / ROOT_QUEUE_MARKER).touch()
    repo = slot / "myrepo"
    repo.mkdir()
    assert queue_dir(repo) == slot


def test_queue_dir_in_plan_root_slot_prefers_notes(tmp_path):
    """#676: when .plan-root slot has .notes with a queue, prefer .notes."""
    from queue_path import queue_dir, ROOT_QUEUE_MARKER
    from unittest.mock import patch
    slot = tmp_path / "slot-1"
    slot.mkdir()
    (slot / ".slot").write_text("state: active\n")
    (slot / ROOT_QUEUE_MARKER).touch()
    (slot / ".plan").write_text("# corrupted plan\n## State\nstatus: drained\n")
    notes = slot / ".notes"
    notes.mkdir()
    (notes / ".plan").write_text("# real plan\n## State\nstatus: active\n")
    repo = slot / "myrepo"
    repo.mkdir()
    with patch("queue_path._has_notes_store", return_value=True):
        assert queue_dir(repo) == notes


def test_queue_dir_fallback_to_workspace(tmp_path):
    from queue_path import queue_dir
    assert queue_dir(tmp_path) == tmp_path


def test_queue_dir_with_plan_in_workspace(tmp_path):
    from queue_path import queue_dir
    (tmp_path / ".plan").write_text("# plan\n## State\nstatus: active\n")
    assert queue_dir(tmp_path) == tmp_path


def test_queue_dir_follows_wksp_symlink(tmp_path):
    """#658: queue_dir on a project with wksp symlink discovers the workspace queue."""
    from queue_path import queue_dir
    from unittest.mock import patch
    project = tmp_path / "project"
    project.mkdir()
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (project / "wksp").symlink_to(workspace)
    notes = workspace / ".notes"
    notes.mkdir()
    (notes / ".plan").write_text("# plan\n## State\nstatus: active\n")
    with patch("queue_path._has_notes_store", return_value=True):
        result = queue_dir(project)
    assert result == notes, f"expected {notes}, got {result}"


def test_queue_dir_project_without_wksp_unaffected(tmp_path):
    """A project with no wksp symlink still falls back to itself."""
    from queue_path import queue_dir
    assert queue_dir(tmp_path) == tmp_path


def test_re_export_from_queue_io():
    """Backward compat — importing from queue_io still works."""
    from queue_io import queue_dir, area_root, root_queue_area, ROOT_QUEUE_MARKER
    assert ROOT_QUEUE_MARKER == ".plan-root"
    assert callable(queue_dir)
    assert callable(area_root)
    assert callable(root_queue_area)


# --- Slug-based queue directory resolution (#707) ---

def test_active_slug_returns_none_when_no_pointer(tmp_path):
    from queue_path import active_slug
    assert active_slug(tmp_path) is None


def test_active_slug_reads_pointer_file(tmp_path):
    from queue_path import active_slug, ACTIVE_SLUG_FILE
    notes = tmp_path / ".notes"
    notes.mkdir()
    (notes / ACTIVE_SLUG_FILE).write_text("issue-42-fix-bug\n")
    assert active_slug(tmp_path) == "issue-42-fix-bug"


def test_set_active_slug_writes_pointer(tmp_path):
    from queue_path import set_active_slug, active_slug, ACTIVE_SLUG_FILE
    notes = tmp_path / ".notes"
    notes.mkdir()
    set_active_slug(tmp_path, "issue-99-new-feature")
    assert active_slug(tmp_path) == "issue-99-new-feature"
    assert (notes / ACTIVE_SLUG_FILE).read_text().strip() == "issue-99-new-feature"


def test_queue_dir_resolves_slug_when_pointer_exists(tmp_path):
    """#707: queue_dir returns queue/<slug>/ when active slug is set."""
    from queue_path import queue_dir, set_active_slug
    from unittest.mock import patch
    notes = tmp_path / ".notes"
    notes.mkdir()
    slug_dir = notes / "queue" / "issue-42-fix"
    slug_dir.mkdir(parents=True)
    (slug_dir / ".plan").write_text("# plan\n## State\nstatus: active\n")
    set_active_slug(tmp_path, "issue-42-fix")
    with patch("queue_path._has_notes_store", return_value=True):
        result = queue_dir(tmp_path)
    assert result == slug_dir


def test_queue_dir_falls_back_to_flat_plan_when_no_slug(tmp_path):
    """#707: without an active slug, queue_dir still returns .notes/ (flat .plan)."""
    from queue_path import queue_dir
    from unittest.mock import patch
    notes = tmp_path / ".notes"
    notes.mkdir()
    (notes / ".plan").write_text("# plan\n## State\nstatus: active\n")
    with patch("queue_path._has_notes_store", return_value=True):
        result = queue_dir(tmp_path)
    assert result == notes


def test_queue_dir_ignores_slug_pointer_when_slug_dir_missing(tmp_path):
    """Stale pointer — slug dir was deleted. Fall back to flat .notes/.plan."""
    from queue_path import queue_dir, set_active_slug
    from unittest.mock import patch
    notes = tmp_path / ".notes"
    notes.mkdir()
    (notes / ".plan").write_text("# plan\n## State\nstatus: active\n")
    set_active_slug(tmp_path, "deleted-slug")
    with patch("queue_path._has_notes_store", return_value=True):
        result = queue_dir(tmp_path)
    assert result == notes


def test_queue_dir_slug_resolution_in_plan_root_slot(tmp_path):
    """#707: slug resolution works through .plan-root slots too."""
    from queue_path import queue_dir, set_active_slug, ROOT_QUEUE_MARKER
    from unittest.mock import patch
    slot = tmp_path / "slot-1"
    slot.mkdir()
    (slot / ".slot").write_text("state: active\n")
    (slot / ROOT_QUEUE_MARKER).touch()
    notes = slot / ".notes"
    notes.mkdir()
    slug_dir = notes / "queue" / "issue-10-work"
    slug_dir.mkdir(parents=True)
    (slug_dir / ".plan").write_text("# plan\n## State\nstatus: active\n")
    set_active_slug(slot, "issue-10-work")
    repo = slot / "myrepo"
    repo.mkdir()
    with patch("queue_path._has_notes_store", return_value=True):
        result = queue_dir(repo)
    assert result == slug_dir


# --- Migration: flat .notes/.plan → queue/<slug>/.plan (#707) ---

def test_migrate_flat_plan_to_slug(tmp_path):
    """#707: flat .notes/.plan migrated into queue/<slug>/ on first access."""
    from queue_path import migrate_flat_plan_to_slug, active_slug
    notes = tmp_path / ".notes"
    notes.mkdir()
    plan_content = "# Work Plan — issue-99-thing\n\n## State\nbranch: issue-99-thing\nstatus: active\n\n## Queue\n- [ ] repo#99 — Do thing ← active\n"
    (notes / ".plan").write_text(plan_content)
    result = migrate_flat_plan_to_slug(tmp_path)
    assert result is True
    assert not (notes / ".plan").exists(), "flat .plan should be removed"
    slug_dir = notes / "queue" / "issue-99-thing"
    assert slug_dir.is_dir()
    assert (slug_dir / ".plan").read_text() == plan_content
    assert active_slug(tmp_path) == "issue-99-thing"


def test_migrate_flat_plan_derives_slug_from_branch_field(tmp_path):
    """Slug is derived from the branch: field in ## State."""
    from queue_path import migrate_flat_plan_to_slug, active_slug
    notes = tmp_path / ".notes"
    notes.mkdir()
    (notes / ".plan").write_text("# Work Plan — epic-work\n\n## State\nbranch: fix/epic-work\nstatus: active\n\n## Queue\n")
    migrate_flat_plan_to_slug(tmp_path)
    assert active_slug(tmp_path) == "fix/epic-work"
    assert (notes / "queue" / "fix/epic-work" / ".plan").is_file()


def test_migrate_noop_when_no_flat_plan(tmp_path):
    """No flat .plan → migration returns False."""
    from queue_path import migrate_flat_plan_to_slug
    notes = tmp_path / ".notes"
    notes.mkdir()
    assert migrate_flat_plan_to_slug(tmp_path) is False


def test_migrate_noop_when_slug_already_active(tmp_path):
    """Already have an active slug → don't migrate."""
    from queue_path import migrate_flat_plan_to_slug, set_active_slug
    notes = tmp_path / ".notes"
    notes.mkdir()
    slug_dir = notes / "queue" / "existing"
    slug_dir.mkdir(parents=True)
    (slug_dir / ".plan").write_text("# plan\n## State\nstatus: active\n")
    set_active_slug(tmp_path, "existing")
    (notes / ".plan").write_text("# stale\n## State\n")
    assert migrate_flat_plan_to_slug(tmp_path) is False
