"""Tests for project/stack.py library API — StackEntry, read/push/pop."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "project"))

from stack import StackEntry, read_entries, push_entry, pop_entry, purge_branches


def test_read_empty_stack():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / ".pause-stack"
        assert read_entries(path) == []


def test_push_and_read():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / ".pause-stack"
        entry = StackEntry("issue-42", 42, "2026-08-11T00:00:00Z", True, False)
        depth = push_entry(path, entry)
        assert depth == 1
        entries = read_entries(path)
        assert len(entries) == 1
        assert entries[0].branch == "issue-42"
        assert entries[0].wip_project is True
        assert entries[0].wip_workspace is False


def test_push_appends():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / ".pause-stack"
        push_entry(path, StackEntry("issue-1", 1, "t1", True, True))
        push_entry(path, StackEntry("issue-2", 2, "t2", False, False))
        entries = read_entries(path)
        assert len(entries) == 2
        assert entries[0].branch == "issue-1"
        assert entries[1].branch == "issue-2"


def test_push_idempotent():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / ".pause-stack"
        push_entry(path, StackEntry("issue-1", 1, "t1", True, True))
        push_entry(path, StackEntry("issue-1", 1, "t2", False, False))
        entries = read_entries(path)
        assert len(entries) == 1
        assert entries[0].paused == "t2"


def test_pop_entry():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / ".pause-stack"
        push_entry(path, StackEntry("issue-1", 1, "t1", True, True))
        push_entry(path, StackEntry("issue-2", 2, "t2", True, True))
        removed, depth = pop_entry(path, "issue-1")
        assert removed is True
        assert depth == 1
        entries = read_entries(path)
        assert entries[0].branch == "issue-2"


def test_pop_nonexistent():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / ".pause-stack"
        push_entry(path, StackEntry("issue-1", 1, "t1", True, True))
        removed, depth = pop_entry(path, "issue-99")
        assert removed is False
        assert depth == 1


def test_pop_from_empty():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / ".pause-stack"
        removed, depth = pop_entry(path, "issue-1")
        assert removed is False
        assert depth == 0


def test_existing_cli_cmd_depth_still_works():
    """Verify the existing CLI functions still work alongside new API."""
    from stack import cmd_depth, _read_entries
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / ".pause-stack"
        push_entry(path, StackEntry("issue-1", 1, "t1", True, True))
        raw = _read_entries(path)
        assert len(raw) == 1
        assert raw[0]["branch"] == "issue-1"


def test_purge_branches_removes_matching():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / ".pause-stack"
        push_entry(path, StackEntry("issue-1", 1, "t1", True, True))
        push_entry(path, StackEntry("issue-2", 2, "t2", True, True))
        push_entry(path, StackEntry("issue-3", 3, "t3", True, True))
        removed = purge_branches(path, {"issue-1", "issue-3"})
        assert sorted(removed) == ["issue-1", "issue-3"]
        entries = read_entries(path)
        assert len(entries) == 1
        assert entries[0].branch == "issue-2"


def test_purge_branches_no_matches():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / ".pause-stack"
        push_entry(path, StackEntry("issue-1", 1, "t1", True, True))
        removed = purge_branches(path, {"issue-99"})
        assert removed == []
        assert len(read_entries(path)) == 1


def test_purge_branches_missing_file():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / ".pause-stack"
        removed = purge_branches(path, {"issue-1"})
        assert removed == []


def test_purge_branches_empty_set():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / ".pause-stack"
        push_entry(path, StackEntry("issue-1", 1, "t1", True, True))
        removed = purge_branches(path, set())
        assert removed == []
        assert len(read_entries(path)) == 1


def test_push_and_read_with_active_slug():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / ".pause-stack"
        entry = StackEntry("issue-42", 42, "2026-08-11T00:00:00Z", True, False,
                           active_slug="issue-42-auth-flow")
        push_entry(path, entry)
        entries = read_entries(path)
        assert len(entries) == 1
        assert entries[0].active_slug == "issue-42-auth-flow"


def test_push_without_active_slug_reads_none():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / ".pause-stack"
        entry = StackEntry("issue-42", 42, "2026-08-11T00:00:00Z", True, False)
        push_entry(path, entry)
        entries = read_entries(path)
        assert len(entries) == 1
        assert entries[0].active_slug is None


def test_active_slug_roundtrip():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / ".pause-stack"
        push_entry(path, StackEntry("issue-1", 1, "t1", True, True,
                                    active_slug="slug-a"))
        push_entry(path, StackEntry("issue-2", 2, "t2", False, False,
                                    active_slug="slug-b"))
        entries = read_entries(path)
        assert entries[0].active_slug == "slug-a"
        assert entries[1].active_slug == "slug-b"
        pop_entry(path, "issue-1")
        entries = read_entries(path)
        assert len(entries) == 1
        assert entries[0].active_slug == "slug-b"
