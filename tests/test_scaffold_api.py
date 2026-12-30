"""Tests for work-start/scaffold.py library API — scaffold() function."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "work-start"))
sys.path.insert(0, str(Path(__file__).parent.parent / "work-slot"))

from scaffold import scaffold, ScaffoldResult
import plan_manager


def test_scaffold_creates_unified_plan_and_journal():
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        result = scaffold(ws, branch="issue-42-fix", project_sha="abc123",
                         issue="42", issue_repo="Hortora/soredium")
        assert isinstance(result, ScaffoldResult)
        assert result.created is True
        plan = Path(result.plan_path)
        assert plan.exists()
        content = plan.read_text()
        assert "## State" in content
        assert "state: scaffolded" in content
        assert "issue-repo: Hortora/soredium" in content
        assert "covers: 42" in content
        assert "## Queue" in content
        assert "#42" in content
        assert "← active" in content
        assert not (ws / "design" / ".meta").exists()


def test_scaffold_creates_journal():
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        result = scaffold(ws, branch="issue-42-fix", project_sha="abc123")
        journal = Path(result.journal_path)
        assert journal.exists()
        assert "Design Journal" in journal.read_text()


def test_scaffold_does_not_overwrite_existing():
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        (ws / "design").mkdir(parents=True)
        (ws / ".plan").write_text("existing plan\n")
        (ws / "JOURNAL.md").write_text("existing journal\n")
        result = scaffold(ws, branch="issue-42", project_sha="abc123")
        assert result.created is False
        content = (ws / ".plan").read_text()
        assert "existing plan" in content
        assert "branch: issue-42" in content


def test_scaffold_force_overwrites():
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        (ws / "design").mkdir(parents=True)
        (ws / ".plan").write_text("old plan\n")
        (ws / "JOURNAL.md").write_text("old journal\n")
        result = scaffold(ws, branch="issue-42", project_sha="abc123", force=True)
        assert result.created is True
        content = (ws / ".plan").read_text()
        assert "state: scaffolded" in content


def test_scaffold_with_plan_content():
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        content = "# Custom Plan\n\n## State\nstate: scaffolded\nbranch: issue-42\n\n## Queue\n(empty)\n"
        result = scaffold(ws, branch="issue-42", project_sha="abc123",
                         plan_content=content)
        plan = Path(result.plan_path)
        assert plan.read_text() == content


def test_scaffold_covers_defaults_to_issue():
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        result = scaffold(ws, branch="issue-42", project_sha="abc123",
                         issue="42", issue_repo="test/repo")
        content = Path(result.plan_path).read_text()
        assert "covers: 42" in content


def test_scaffold_explicit_covers():
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        result = scaffold(ws, branch="issue-42", project_sha="abc123",
                         issue="42", issue_repo="test/repo", covers="42,43,44")
        content = Path(result.plan_path).read_text()
        assert "covers: 42,43,44" in content


def test_scaffold_without_issue_creates_empty_queue():
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        result = scaffold(ws, branch="spike-explore", project_sha="abc123",
                         today="2026-08-14")
        plan = Path(result.plan_path)
        content = plan.read_text()
        assert "## State" in content
        assert "branch: spike-explore" in content
        assert "(empty" in content


def test_scaffold_plan_is_parseable():
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        result = scaffold(ws, branch="issue-42-fix", project_sha="abc123",
                         issue="42", issue_repo="Hortora/soredium",
                         today="2026-08-14")
        tree = plan_manager.parse_plan(Path(result.plan_path))
        assert tree.state["branch"] == "issue-42-fix"
        assert tree.state["state"] == "scaffolded"
        assert len(tree.queue) == 1
        assert tree.queue[0].ref.number == 42
        assert tree.queue[0].active is True


def test_scaffold_result_has_no_meta_path():
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        result = scaffold(ws, branch="issue-42", project_sha="abc123")
        assert not hasattr(result, 'meta_path')
        assert result.plan_path is not None


class TestNotesStoreQueue:
    """#619 regression: scaffold must not overwrite an existing .plan in a
    notes-store layout where queue_dir returns a directory other than workspace."""

    def _notes_layout(self, tmp):
        """Set up a workspace with a .notes/ directory holding the queue as .plan."""
        ws = Path(tmp)
        notes = ws / ".notes"
        notes.mkdir()
        (notes / ".git").mkdir()  # marks it as a notes store
        return ws, notes

    def test_existing_plan_in_notes_dir_is_preserved(self, monkeypatch):
        import tempfile
        import queue_path as _qp
        import queue_io as _qio
        with tempfile.TemporaryDirectory() as tmp:
            ws, notes = self._notes_layout(tmp)
            existing = (
                "# Work Plan — existing\n\n"
                "## State\nbranch: old-branch\nissue-repo: org/repo\n"
                "status: active\ncovers: org/repo#1\nstate: active\n\n"
                "## Queue\n"
                "- [x] org/repo#1 — First item\n"
                "- [ ] org/repo#2 — Second item ← active\n"
                "- [ ] org/repo#3 — Third item\n"
            )
            (notes / ".plan").write_text(existing)

            monkeypatch.setattr(_qp, "queue_dir_ensure", lambda ws: notes)
            monkeypatch.setattr(_qp, "queue_dir", lambda ws: notes)
            monkeypatch.setattr(_qio, "queue_dir", lambda ws: notes)

            result = scaffold(ws, branch="new-branch", project_sha="abc123",
                              issue="2", issue_repo="org/repo",
                              covers="org/repo#2")

            assert result.created is False
            content = (notes / ".plan").read_text()
            assert "org/repo#1" in content
            assert "org/repo#2" in content
            assert "org/repo#3" in content
            assert "new-branch" in content


class TestSlugDirectories:
    """#707: scaffold creates queue/<slug>/ directories and sets the active slug pointer."""

    def _notes_layout(self, tmp):
        ws = Path(tmp)
        notes = ws / ".notes"
        notes.mkdir()
        (notes / ".git").mkdir()
        return ws, notes

    def test_new_plan_created_in_slug_dir(self, monkeypatch):
        import queue_path as _qp
        import queue_io as _qio
        with tempfile.TemporaryDirectory() as tmp:
            ws, notes = self._notes_layout(tmp)
            monkeypatch.setattr(_qp, "queue_dir_ensure", lambda ws: notes)
            monkeypatch.setattr(_qp, "queue_dir", lambda ws: notes)
            monkeypatch.setattr(_qio, "queue_dir", lambda ws: notes)
            monkeypatch.setattr(_qp, "_has_notes_store", lambda ws: True)

            result = scaffold(ws, branch="issue-42-fix", project_sha="abc123",
                              issue="42", issue_repo="org/repo")

            slug_dir = notes / "queue" / "issue-42-fix"
            assert slug_dir.is_dir(), "slug directory should be created"
            assert (slug_dir / ".plan").is_file(), ".plan should be in slug dir"
            assert result.plan_path == str(slug_dir / ".plan")
            assert not (notes / ".plan").exists(), "flat .plan should not exist"

            from queue_path import active_slug
            assert active_slug(ws) == "issue-42-fix"

    def test_existing_slug_plan_is_preserved(self, monkeypatch):
        import queue_path as _qp
        import queue_io as _qio
        with tempfile.TemporaryDirectory() as tmp:
            ws, notes = self._notes_layout(tmp)
            slug_dir = notes / "queue" / "issue-42-fix"
            slug_dir.mkdir(parents=True)
            existing = (
                "# Work Plan — issue-42-fix\n\n"
                "## State\nbranch: issue-42-fix\nissue-repo: org/repo\n"
                "status: active\ncovers: org/repo#42\nstate: active\n\n"
                "## Queue\n"
                "- [ ] org/repo#42 — Fix the bug ← active\n"
            )
            (slug_dir / ".plan").write_text(existing)
            _qp.set_active_slug(ws, "issue-42-fix")

            monkeypatch.setattr(_qp, "queue_dir_ensure", lambda ws: slug_dir)
            monkeypatch.setattr(_qp, "queue_dir", lambda ws: slug_dir)
            monkeypatch.setattr(_qio, "queue_dir", lambda ws: slug_dir)

            result = scaffold(ws, branch="issue-42-fix", project_sha="abc123",
                              issue="42", issue_repo="org/repo",
                              covers="org/repo#42")

            assert result.created is False
            content = (slug_dir / ".plan").read_text()
            assert "org/repo#42" in content


class TestBypassClosure:
    """scaffold must route .plan writes through plan_io."""

    def test_new_plan_uses_plan_io_write_plan(self, monkeypatch):
        import scaffold as _scaffold
        calls = []
        original_write_plan = _scaffold.write_plan

        def tracking(path, content):
            calls.append(str(path))
            return original_write_plan(path, content)

        monkeypatch.setattr(_scaffold, "write_plan", tracking)

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            scaffold(ws, branch="issue-42", project_sha="abc123",
                     issue="42", issue_repo="org/repo")
            assert len(calls) == 1

    def test_raw_content_uses_plan_io_write_plan(self, monkeypatch):
        import scaffold as _scaffold
        calls = []
        original_write_plan = _scaffold.write_plan

        def tracking(path, content):
            calls.append(str(path))
            return original_write_plan(path, content)

        monkeypatch.setattr(_scaffold, "write_plan", tracking)

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            scaffold(ws, branch="issue-42", project_sha="abc123",
                     plan_content="## State\nstate: scaffolded\n\n## Queue\n")
            assert len(calls) == 1

    def test_state_patch_uses_plan_io_write_field(self, monkeypatch):
        import scaffold as _scaffold
        calls = []
        original_write_field = _scaffold.write_field

        def tracking(path, field, value):
            calls.append((field, value))
            return original_write_field(path, field, value)

        monkeypatch.setattr(_scaffold, "write_field", tracking)

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / ".plan").write_text("## State\nbranch: test\n\n## Queue\n")
            (ws / "JOURNAL.md").write_text("# Journal\n")
            scaffold(ws, branch="test", project_sha="abc123")
            assert ("state", "active") in calls
