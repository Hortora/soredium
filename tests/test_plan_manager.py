"""Tests for plan_manager — .plan tree parser, writer, flatten, detect, worklog emission."""

import pytest
import subprocess
import sys
import unittest.mock
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "work-slot"))
import plan_manager
from plan_manager import IssueRef


SINGLE_ISSUE_PLAN = """\
# Work Plan — issue-42-fix-login

## Queue
- [ ] test/repo#42 — Fix login validation ← active

## Session State
Current: test/repo#42 — Fix login validation
Started: 2026-08-04
"""

MULTI_ISSUE_PLAN = """\
# Work Plan — issue-42-batch-work

## Queue
- [x] test/repo#42 — Fix login validation
- [ ] test/repo#50 — Weighted profiles (epic)
  - [x] test/repo#108 — Add weight field
  - [ ] test/repo#109 — Update scoring ← active
  - [ ] test/repo#110 — Migration script
- [ ] test/repo#32 — Update API docs

## Session State
Current: test/repo#109 — Update scoring
Started: 2026-08-04
"""

NESTED_EPIC_PLAN = """\
# Work Plan — issue-42-nested

## Queue
- [ ] test/repo#42 — Fix login ← active
- [ ] test/repo#50 — Weighted profiles (epic)
  - [ ] test/repo#51 — Add weight field
  - [ ] test/repo#52 — Scoring subsystem (epic)
    - [ ] test/repo#60 — Score calculator
    - [ ] test/repo#61 — Score migration
  - [ ] test/repo#53 — API endpoints
- [ ] test/repo#32 — Update API docs

## Session State
Current: test/repo#42 — Fix login
Started: 2026-08-04
"""

BATCH_PLAN = """\
# Work Plan — issue-50-weighted

## Queue
- [ ] test/repo#50 — Weighted profiles (epic)
  ### Batch 1 — Data model ← current
  - [ ] test/repo#108 — Add weight field ← active
  - [ ] test/repo#109 — Migration script
  ### Batch 2 — Scoring logic
  - [ ] test/repo#110 — Update scoring algorithm
  - [ ] test/repo#111 — Recalculate existing scores

## Session State
Current: test/repo#108 — Add weight field
Started: 2026-08-04
"""

EMPTY_PLAN = """\
# Work Plan — improve-scoring-engine

## Queue
(empty — issues created during design)

## Session State
Started: 2026-08-04
"""

PHASE_PLAN = """\
# Work Plan — issue-249-goal-playbook

## State
branch: issue-249-goal-playbook
state: active
issue-repo: test/repo
covers: test/repo#1

## Queue
### Phase 1: Foundation
- [x] test/repo#1 — Schema migration
- [x] test/repo#2 — Core types

### Phase 2: Integration
- [ ] test/repo#3 — Connector wiring ← active
- [ ] test/repo#4 — End-to-end tests
"""

UNIFIED_PLAN = """\
# Work Plan — issue-42-fix-login

## State
branch: issue-42-fix-login
state: active
project-sha: abc123
date: 2026-08-04
issue-repo: Hortora/soredium
covers: hortora/soredium#42
design-repo: workspace
flyway-next-v: unknown

## Queue
- [ ] Hortora/soredium#42 — Fix login validation ← active

## Deferred
- [ ] Follow-up refactor (S / Low) [soredium]
"""

UNIFIED_PLAN_MULTI = """\
# Work Plan — issue-42-batch

## State
branch: issue-42-batch
state: active
date: 2026-08-04
covers: hortora/soredium#42,hortora/soredium#43,hortora/soredium#44
issue-repo: Hortora/soredium

## Queue
- [x] Hortora/soredium#42 — Fix login
- [ ] Hortora/soredium#43 — Add tests ← active
- [ ] Hortora/soredium#44 — Update docs
"""


class TestIssueRef:
    def test_construction_valid(self):
        ref = IssueRef("hortora/soredium", 42)
        assert ref.repo == "hortora/soredium"
        assert ref.number == 42

    def test_str(self):
        ref = IssueRef("hortora/soredium", 42)
        assert str(ref) == "hortora/soredium#42"

    def test_case_normalization(self):
        ref = IssueRef("Hortora/Soredium", 42)
        assert ref.repo == "hortora/soredium"
        assert IssueRef("Hortora/Soredium", 42) == IssueRef("hortora/soredium", 42)

    def test_frozen(self):
        ref = IssueRef("hortora/soredium", 42)
        with pytest.raises(AttributeError):
            ref.number = 99

    def test_hashable(self):
        r1 = IssueRef("hortora/soredium", 42)
        r2 = IssueRef("Hortora/Soredium", 42)
        assert hash(r1) == hash(r2)
        assert len({r1, r2}) == 1

    def test_empty_repo_raises(self):
        with pytest.raises(ValueError, match="repo-qualified"):
            IssueRef("", 42)

    def test_no_slash_raises(self):
        with pytest.raises(ValueError, match="repo-qualified"):
            IssueRef("soredium", 42)

    def test_parse_valid(self):
        ref = IssueRef.parse("hortora/soredium#42")
        assert ref.repo == "hortora/soredium"
        assert ref.number == 42

    def test_parse_bare_number_raises(self):
        with pytest.raises(ValueError, match="must be owner/repo#N"):
            IssueRef.parse("#42")

    def test_parse_malformed_raises(self):
        with pytest.raises(ValueError, match="must be owner/repo#N"):
            IssueRef.parse("not-valid")

    def test_parse_case_normalizes(self):
        ref = IssueRef.parse("Hortora/Soredium#42")
        assert ref.repo == "hortora/soredium"


class TestParsePlan:
    def test_single_issue(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(SINGLE_ISSUE_PLAN)
        tree = plan_manager.parse_plan(plan_file)
        assert len(tree.queue) == 1
        assert tree.queue[0].ref.number == 42
        assert tree.queue[0].active is True
        assert tree.queue[0].is_epic is False
        assert tree.current_issue == IssueRef("test/repo", 42)

    def test_multi_issue_with_epic(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(MULTI_ISSUE_PLAN)
        tree = plan_manager.parse_plan(plan_file)
        assert len(tree.queue) == 3
        assert tree.queue[0].completed is True
        assert tree.queue[1].is_epic is True
        assert len(tree.queue[1].children) == 3
        assert tree.queue[1].children[1].active is True
        assert tree.current_issue == IssueRef("test/repo", 109)

    def test_nested_epics(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(NESTED_EPIC_PLAN)
        tree = plan_manager.parse_plan(plan_file)
        epic50 = tree.queue[1]
        assert epic50.children[1].is_epic is True
        assert len(epic50.children[1].children) == 2
        assert epic50.children[1].children[0].ref.number == 60

    def test_batch_planning(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(BATCH_PLAN)
        tree = plan_manager.parse_plan(plan_file)
        epic = tree.queue[0]
        assert len(epic.children) == 4
        assert epic.children[0].batch == "Batch 1 — Data model"
        assert epic.children[1].batch == "Batch 1 — Data model"
        assert epic.children[2].batch == "Batch 2 — Scoring logic"
        assert epic.children[3].batch == "Batch 2 — Scoring logic"

    def test_empty_queue(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(EMPTY_PLAN)
        tree = plan_manager.parse_plan(plan_file)
        assert len(tree.queue) == 0
        assert tree.current_issue is None

    def test_heading_parsed(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(SINGLE_ISSUE_PLAN)
        tree = plan_manager.parse_plan(plan_file)
        assert tree.heading == "Work Plan — issue-42-fix-login"

    def test_session_state_parsed(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(SINGLE_ISSUE_PLAN)
        tree = plan_manager.parse_plan(plan_file)
        assert tree.started == "2026-08-04"


class TestFlattenLeaves:
    def test_nested_epics_flatten(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(NESTED_EPIC_PLAN)
        tree = plan_manager.parse_plan(plan_file)
        leaves = plan_manager.flatten_leaves(tree)
        assert [l.ref.number for l in leaves] == [42, 51, 60, 61, 53, 32]

    def test_single_issue_flatten(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(SINGLE_ISSUE_PLAN)
        tree = plan_manager.parse_plan(plan_file)
        leaves = plan_manager.flatten_leaves(tree)
        assert len(leaves) == 1
        assert leaves[0].ref.number == 42

    def test_empty_queue_flatten(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(EMPTY_PLAN)
        tree = plan_manager.parse_plan(plan_file)
        leaves = plan_manager.flatten_leaves(tree)
        assert leaves == []

    def test_multi_issue_flatten(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(MULTI_ISSUE_PLAN)
        tree = plan_manager.parse_plan(plan_file)
        leaves = plan_manager.flatten_leaves(tree)
        assert [l.ref.number for l in leaves] == [42, 108, 109, 110, 32]

    def test_batch_plan_flatten(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(BATCH_PLAN)
        tree = plan_manager.parse_plan(plan_file)
        leaves = plan_manager.flatten_leaves(tree)
        assert [l.ref.number for l in leaves] == [108, 109, 110, 111]

    def test_leaves_have_parent_epic(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(NESTED_EPIC_PLAN)
        tree = plan_manager.parse_plan(plan_file)
        leaves = plan_manager.flatten_leaves(tree)
        assert leaves[0].parent_epic is None  # #42 is top-level
        assert leaves[1].parent_epic == IssueRef("test/repo", 50)  # #51 is child of #50
        assert leaves[2].parent_epic == IssueRef("test/repo", 52)  # #60 is child of #52
        assert leaves[5].parent_epic is None  # #32 is top-level

    def test_leaves_have_batch(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(BATCH_PLAN)
        tree = plan_manager.parse_plan(plan_file)
        leaves = plan_manager.flatten_leaves(tree)
        assert leaves[0].batch == "Batch 1 — Data model"
        assert leaves[2].batch == "Batch 2 — Scoring logic"

    def test_leaves_have_scale_complexity(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text("""\
# Work Plan — test

## Queue
- [ ] test/repo#100 — Build feature (S/Med) ← active
- [ ] test/repo#101 — Another task (L/High)

## State
branch: test
issue-repo: test/repo
status: active
covers: 100
""")
        tree = plan_manager.parse_plan(plan_file)
        leaves = plan_manager.flatten_leaves(tree)
        assert len(leaves) == 2
        assert leaves[0].scale == "S"
        assert leaves[0].complexity == "Med"
        assert leaves[1].scale == "L"
        assert leaves[1].complexity == "High"

    def test_leaves_scale_complexity_from_epic_children(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text("""\
# Work Plan — test

## Queue
- [ ] test/repo#10 — Epic item (epic)
  - [ ] test/repo#11 — Child one (S/Low) ← active
  - [ ] test/repo#12 — Child two (M/Med)

## State
branch: test
issue-repo: test/repo
status: active
covers: 10
""")
        tree = plan_manager.parse_plan(plan_file)
        leaves = plan_manager.flatten_leaves(tree)
        assert len(leaves) == 2
        assert leaves[0].scale == "S"
        assert leaves[0].complexity == "Low"
        assert leaves[1].scale == "M"
        assert leaves[1].complexity == "Med"


class TestWritePlan:
    @pytest.mark.parametrize("content", [
        SINGLE_ISSUE_PLAN,
        MULTI_ISSUE_PLAN,
        NESTED_EPIC_PLAN,
        BATCH_PLAN,
        EMPTY_PLAN,
        PHASE_PLAN,
    ])
    def test_round_trip(self, tmp_path, content):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(content)
        tree = plan_manager.parse_plan(plan_file)
        plan_manager.rewrite_plan(plan_file, tree)
        tree2 = plan_manager.parse_plan(plan_file)
        leaves1 = plan_manager.flatten_leaves(tree)
        leaves2 = plan_manager.flatten_leaves(tree2)
        assert [l.ref.number for l in leaves1] == [l.ref.number for l in leaves2]
        assert [l.completed for l in leaves1] == [l.completed for l in leaves2]
        assert [l.active for l in leaves1] == [l.active for l in leaves2]


class TestBuildPlanContent:
    def test_builds_single_issue(self):
        items = [plan_manager.QueueItem(ref=IssueRef("test/repo", 42), title="Fix login", active=True)]
        content = plan_manager.build_plan_content("issue-42-fix-login", items, "2026-08-04")
        assert "# Work Plan — issue-42-fix-login" in content
        assert "- [ ] test/repo#42 — Fix login ← active" in content
        assert "Current: test/repo#42 — Fix login" in content

    def test_builds_epic_with_children(self):
        children = [
            plan_manager.QueueItem(ref=IssueRef("test/repo", 108), title="Add weight field", active=True),
            plan_manager.QueueItem(ref=IssueRef("test/repo", 109), title="Update scoring"),
        ]
        items = [plan_manager.QueueItem(ref=IssueRef("test/repo", 50), title="Weighted profiles", is_epic=True, children=children)]
        content = plan_manager.build_plan_content("issue-50-weighted", items, "2026-08-04")
        assert "(epic)" in content
        assert "  - [ ] test/repo#108 — Add weight field ← active" in content
        assert "  - [ ] test/repo#109 — Update scoring" in content

    def test_builds_empty_queue(self):
        content = plan_manager.build_plan_content("improve-scoring", [], "2026-08-04")
        assert "(empty" in content

    def test_builds_nested_epic(self):
        inner = [plan_manager.QueueItem(ref=IssueRef("test/repo", 60), title="Calculator"), plan_manager.QueueItem(ref=IssueRef("test/repo", 61), title="Migration")]
        children = [
            plan_manager.QueueItem(ref=IssueRef("test/repo", 51), title="Weight field", active=True),
            plan_manager.QueueItem(ref=IssueRef("test/repo", 52), title="Scoring subsystem", is_epic=True, children=inner),
        ]
        items = [plan_manager.QueueItem(ref=IssueRef("test/repo", 50), title="Weighted profiles", is_epic=True, children=children)]
        content = plan_manager.build_plan_content("issue-50-test", items, "2026-08-04")
        assert "    - [ ] test/repo#60 — Calculator" in content  # double-indented


class TestAppendToQueue:
    def test_appends_to_existing(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(SINGLE_ISSUE_PLAN)
        plan_manager.append_to_queue(plan_file, [plan_manager.QueueItem(ref=IssueRef("test/repo", 99), title="New issue")])
        tree = plan_manager.parse_plan(plan_file)
        assert len(tree.queue) == 2
        assert tree.queue[1].ref.number == 99

    def test_appends_to_empty(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(EMPTY_PLAN)
        plan_manager.append_to_queue(plan_file, [plan_manager.QueueItem(ref=IssueRef("test/repo", 42), title="First issue", active=True)])
        tree = plan_manager.parse_plan(plan_file)
        assert len(tree.queue) == 1
        assert tree.queue[0].active is True

    def test_appends_multiple(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(SINGLE_ISSUE_PLAN)
        plan_manager.append_to_queue(plan_file, [
            plan_manager.QueueItem(ref=IssueRef("test/repo", 99), title="Issue A"),
            plan_manager.QueueItem(ref=IssueRef("test/repo", 100), title="Issue B"),
        ])
        tree = plan_manager.parse_plan(plan_file)
        assert len(tree.queue) == 3


PLAN_WITH_ISSUE_REPO = """\
# Work Plan — issue-42-fix-login

## Queue
- [ ] test/repo#42 — Fix login validation ← active

## State
branch: issue-42-fix-login
issue-repo: test/repo
status: active
"""


class TestAppendRejectsWrongRepo:
    """Cross-queue contamination guard: reject issues from a different repo."""

    def test_wrong_repo_rejected(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(PLAN_WITH_ISSUE_REPO)
        wrong = [plan_manager.QueueItem(ref=IssueRef("other/project", 99), title="Wrong repo")]
        result = plan_manager.append_to_queue(plan_file, wrong, skip_state_check=True)
        assert result == []
        tree = plan_manager.parse_plan(plan_file)
        assert len(tree.queue) == 1

    def test_mixed_repos_keeps_correct_rejects_wrong(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(PLAN_WITH_ISSUE_REPO)
        items = [
            plan_manager.QueueItem(ref=IssueRef("test/repo", 99), title="Same repo"),
            plan_manager.QueueItem(ref=IssueRef("other/project", 100), title="Wrong repo"),
        ]
        result = plan_manager.append_to_queue(plan_file, items, skip_state_check=True)
        assert len(result) == 1
        assert result[0].ref.number == 99
        tree = plan_manager.parse_plan(plan_file)
        assert len(tree.queue) == 2

    def test_same_repo_accepted(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(PLAN_WITH_ISSUE_REPO)
        items = [plan_manager.QueueItem(ref=IssueRef("test/repo", 99), title="Same")]
        result = plan_manager.append_to_queue(plan_file, items, skip_state_check=True)
        assert len(result) == 1

    def test_no_issue_repo_allows_anything(self, tmp_path):
        """Queues without issue-repo can accept any repo (legacy compat)."""
        plan_file = tmp_path / ".plan"
        plan_file.write_text(SINGLE_ISSUE_PLAN)
        items = [plan_manager.QueueItem(ref=IssueRef("any/repo", 99), title="Anything")]
        result = plan_manager.append_to_queue(plan_file, items, skip_state_check=True)
        assert len(result) == 1


class TestAppendRejectsClosedIssues:
    """#363: append_to_queue must validate GitHub issue state."""

    def _make_plan(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(SINGLE_ISSUE_PLAN)
        return plan_file

    def test_rejects_closed_issue(self, tmp_path, monkeypatch):
        """append must reject issues that are CLOSED on GitHub."""
        plan_file = self._make_plan(tmp_path)
        monkeypatch.setattr("plan_manager._check_issue_state", lambda repo, num: "CLOSED")
        items = [plan_manager.QueueItem(ref=IssueRef("test/repo", 99), title="closed issue")]
        result = plan_manager.append_to_queue(plan_file, items)
        assert len(result) == 0
        tree = plan_manager.parse_plan(plan_file)
        assert len(tree.queue) == 1

    def test_allows_open_issue(self, tmp_path, monkeypatch):
        """append must accept issues that are OPEN on GitHub."""
        plan_file = self._make_plan(tmp_path)
        monkeypatch.setattr("plan_manager._check_issue_state", lambda repo, num: "OPEN")
        items = [plan_manager.QueueItem(ref=IssueRef("test/repo", 99), title="open issue")]
        result = plan_manager.append_to_queue(plan_file, items)
        assert len(result) == 1

    def test_skip_state_check_allows_closed(self, tmp_path, monkeypatch):
        """skip_state_check=True bypasses the closed-issue guard."""
        plan_file = self._make_plan(tmp_path)
        monkeypatch.setattr("plan_manager._check_issue_state", lambda repo, num: "CLOSED")
        items = [plan_manager.QueueItem(ref=IssueRef("test/repo", 99), title="closed issue")]
        result = plan_manager.append_to_queue(plan_file, items, skip_state_check=True)
        assert len(result) == 1

    def test_github_unreachable_warns_but_allows(self, tmp_path, monkeypatch, capsys):
        """If gh CLI fails, warn but allow — don't block offline work."""
        plan_file = self._make_plan(tmp_path)
        monkeypatch.setattr("plan_manager._check_issue_state", lambda repo, num: None)
        items = [plan_manager.QueueItem(ref=IssueRef("test/repo", 99), title="unknown state")]
        result = plan_manager.append_to_queue(plan_file, items)
        assert len(result) == 1
        captured = capsys.readouterr()
        assert "WARN=" in captured.out


class TestAdvance:
    def _setup(self, tmp_path, plan_content, covers="42"):
        design = tmp_path / "design"
        design.mkdir(exist_ok=True)
        plan_file = design / ".plan"
        plan_file.write_text(plan_content)
        meta = design / ".meta"
        meta.write_text(f"branch: test\nissue: 42\ncovers: {covers}\n")
        return plan_file, meta

    def test_linear_advance(self, tmp_path):
        plan = "# Work Plan — test\n\n## Queue\n- [ ] test/repo#42 — A ← active\n- [ ] test/repo#43 — B\n\n## Session State\nCurrent: test/repo#42 — A\nStarted: 2026-08-04\n"
        plan_file, meta = self._setup(tmp_path, plan)
        result = plan_manager.advance(plan_file)
        assert result.completed == IssueRef("test/repo", 42)
        assert result.next_issue == IssueRef("test/repo", 43)
        assert result.epic_complete is False
        tree = plan_manager.parse_plan(plan_file)
        assert tree.queue[0].completed is True
        assert tree.queue[1].active is True
        assert "42" in meta.read_text()

    def test_epic_child_advance(self, tmp_path):
        plan_file, meta = self._setup(tmp_path, MULTI_ISSUE_PLAN, covers="42")
        result = plan_manager.advance(plan_file)
        assert result.completed == IssueRef("test/repo", 109)
        assert result.next_issue == IssueRef("test/repo", 110)
        assert result.batch_complete is False

    def test_epic_last_child_completes_parent(self, tmp_path):
        plan = "# Work Plan — test\n\n## Queue\n- [ ] test/repo#50 — Epic (epic)\n  - [x] test/repo#108 — A\n  - [ ] test/repo#109 — B ← active\n- [ ] test/repo#32 — C\n\n## Session State\nCurrent: test/repo#109 — B\nStarted: 2026-08-04\n"
        plan_file, meta = self._setup(tmp_path, plan)
        result = plan_manager.advance(plan_file)
        assert result.completed == IssueRef("test/repo", 109)
        assert result.next_issue == IssueRef("test/repo", 32)
        tree = plan_manager.parse_plan(plan_file)
        assert tree.queue[0].completed is True

    def test_nested_epic_completes(self, tmp_path):
        plan = "# Work Plan — test\n\n## Queue\n- [ ] test/repo#50 — Epic (epic)\n  - [ ] test/repo#52 — Nested (epic)\n    - [x] test/repo#60 — A\n    - [ ] test/repo#61 — B ← active\n  - [ ] test/repo#53 — C\n\n## Session State\nCurrent: test/repo#61 — B\nStarted: 2026-08-04\n"
        plan_file, meta = self._setup(tmp_path, plan)
        result = plan_manager.advance(plan_file)
        assert result.completed == IssueRef("test/repo", 61)
        assert result.next_issue == IssueRef("test/repo", 53)
        tree = plan_manager.parse_plan(plan_file)
        assert tree.queue[0].children[0].completed is True

    def test_queue_exhausted(self, tmp_path):
        plan = "# Work Plan — test\n\n## Queue\n- [x] test/repo#42 — A\n- [ ] test/repo#43 — B ← active\n\n## Session State\nCurrent: test/repo#43 — B\nStarted: 2026-08-04\n"
        plan_file, meta = self._setup(tmp_path, plan)
        result = plan_manager.advance(plan_file)
        assert result.completed == IssueRef("test/repo", 43)
        assert result.next_issue is None
        assert result.epic_complete is True

    def test_batch_boundary_safe_exit(self, tmp_path):
        plan = "# Work Plan — test\n\n## Queue\n- [ ] test/repo#50 — Epic (epic)\n  ### Batch 1 — Model\n  - [x] test/repo#108 — A\n  - [ ] test/repo#109 — B ← active\n  ### Batch 2 — Logic\n  - [ ] test/repo#110 — C\n\n## Session State\nCurrent: test/repo#109 — B\nStarted: 2026-08-04\n"
        plan_file, meta = self._setup(tmp_path, plan)
        result = plan_manager.advance(plan_file)
        assert result.batch_complete is True
        assert result.safe_exit is True
        assert result.next_issue == IssueRef("test/repo", 110)

    def test_advance_does_not_write_landed(self, tmp_path):
        """advance() must not write .landed — SHAs are only known at land time."""
        slot_dir = tmp_path
        (slot_dir / ".slot").write_text("slot 1\n")
        design = slot_dir / "design"
        design.mkdir()
        plan_file = design / ".plan"
        plan_file.write_text(
            "# Work Plan — test\n\n"
            "## State\nbranch: test\nissue-repo: Org/repo\ncovers: org/repo#42\n\n"
            "## Queue\n- [ ] Org/repo#42 — A ← active\n- [ ] Org/repo#43 — B\n"
        )
        plan_manager.advance(plan_file)
        assert not (slot_dir / ".landed").exists()

    def test_advance_closes_github_issue_at_done_time(self, tmp_path, monkeypatch):
        """#680: advance() closes the GitHub issue immediately at done time."""
        closed_refs = []

        def fake_run(cmd, **kwargs):
            closed_refs.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        monkeypatch.setattr(plan_manager, "_run_gh_issue_close", fake_run)
        design = tmp_path / "design"
        design.mkdir()
        plan_file = design / ".plan"
        plan_file.write_text(
            "# Work Plan — test\n\n"
            "## State\nbranch: test\nissue-repo: Org/repo\ncovers: org/repo#42\n\n"
            "## Queue\n- [ ] Org/repo#42 — A ← active\n- [ ] Org/repo#43 — B\n"
        )
        plan_manager.advance(plan_file)
        assert len(closed_refs) == 1
        assert closed_refs[0] == ["gh", "issue", "close", "--repo", "org/repo", "--reason", "completed", "42"]

    def test_dispatches_to_plan(self, tmp_path):
        design = tmp_path / "design"
        design.mkdir()
        plan_file = design / ".plan"
        plan_file.write_text("# Work Plan — test\n\n## Queue\n- [ ] test/repo#42 — A ← active\n- [ ] test/repo#43 — B\n\n## Session State\nCurrent: test/repo#42 — A\nStarted: 2026-08-04\n")
        result = plan_manager.advance_issue(plan_file)
        assert result.completed == IssueRef("test/repo", 42)

    def test_raises_when_no_files(self, tmp_path):
        with pytest.raises(plan_manager.NoQueueFile):
            plan_manager.advance_issue(tmp_path / "nope.plan")


class TestAdvanceClearsBranch:
    def test_advance_clears_branch_field(self, tmp_path):
        """advance() should clear the branch field so the next session creates a new branch."""
        plan = tmp_path / ".plan"
        plan.write_text(
            "# Work Plan\n\n## State\nbranch: issue-100-old\nstate: active\n"
            "issue-repo: Org/repo\ncovers: 100\n\n## Queue\n"
            "- [ ] org/repo#100 — Old issue ← active\n"
            "- [ ] org/repo#101 — Next issue\n"
        )
        plan_manager.advance(plan)
        assert plan_manager.parse_plan(plan).state.get("branch", "") == ""

    def test_advance_clears_branch_and_drains_on_epic_complete(self, tmp_path):
        """When the queue is exhausted, branch is cleared and status is drained."""
        plan = tmp_path / ".plan"
        plan.write_text(
            "# Work Plan\n\n## State\nbranch: issue-100-old\nstatus: active\n"
            "issue-repo: Org/repo\ncovers: 100\n\n## Queue\n"
            "- [ ] org/repo#100 — Last issue ← active\n"
        )
        plan_manager.advance(plan)
        tree = plan_manager.parse_plan(plan)
        assert tree.state.get("branch", "") == ""
        assert tree.state.get("status", "") == "drained"


class TestAPlanThatAWriteMoves:
    """In a git repo the first write moves a root .plan into the notes store. The same
    command then read the old path, and `work end` stopped with "no plan" (#725)."""

    PLAN = ("# Work Plan\n\n## State\nbranch: issue-1-x\nstatus: active\nissue-repo: o/r\n"
            "covers: o/r#1\n\n## Queue\n- [ ] o/r#1 — One ← active\n- [ ] o/r#2 — Two\n")

    def _repo(self, tmp_path):
        for command in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "init"]):
            subprocess.run(["git", "-C", str(tmp_path), *command], check=True)
        plan = tmp_path / ".plan"
        plan.write_text(self.PLAN)
        return plan

    def test_mark_done_completes(self, tmp_path):
        plan = self._repo(tmp_path)
        result = plan_manager.mark_done(plan, branch="issue-1-x")
        assert (str(result["next"]), result["pending"]) == ("o/r#2", 1)
        assert not plan.exists() and (tmp_path / ".notes" / ".plan").is_file()

    def test_a_second_write_through_the_old_path_reaches_the_same_plan(self, tmp_path):
        plan = self._repo(tmp_path)
        plan_manager.mark_done(plan, branch="issue-1-x")
        plan_manager.append_to_queue(
            plan, [plan_manager.QueueItem(ref=plan_manager.IssueRef("o/r", 3), title="Three")],
            skip_state_check=True)
        assert not plan.exists()
        assert "o/r#3" in (tmp_path / ".notes" / ".plan").read_text()


    def test_a_whole_new_plan_through_the_old_path_is_refused(self, tmp_path):
        """It would replace a queue its caller never read."""
        import plan_io
        from queue_path import WrongPlanError
        plan = self._repo(tmp_path)
        plan_manager.mark_done(plan, branch="issue-1-x")
        live = tmp_path / ".notes" / ".plan"
        before = live.read_text()
        with pytest.raises(WrongPlanError):
            plan_io.write_plan(plan, "# Work Plan\n\n## State\nbranch: x\n\n## Queue\n")
        assert live.read_text() == before

    def test_a_leftover_plan_that_is_not_in_use_is_not_followed(self, tmp_path):
        """In a slot with a root queue, a clone's own notes can hold an old plan."""
        slot, clone = tmp_path, tmp_path / "engine"
        clone.mkdir()
        self._repo(clone)
        plan_manager.mark_done(clone / ".plan", branch="issue-1-x")
        (slot / ".slot").write_text("# Slot\n")
        (slot / ".plan-root").write_text("")
        (slot / ".plan").write_text(self.PLAN)
        with pytest.raises(FileNotFoundError):
            plan_manager.parse_plan(clone / ".plan")


class TestMarkDoneHardening:
    """#668: mark_done validates branch state and sets drained on queue drain."""

    def test_mark_done_sets_drained_when_last_item(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(
            "# Work Plan\n\n## State\nbranch: issue-1-x\nstatus: active\n"
            "issue-repo: o/r\ncovers: o/r#1\n\n## Queue\n"
            "- [ ] o/r#1 — Only item ← active\n"
        )
        result = plan_manager.mark_done(plan, branch="issue-1-x")
        tree = plan_manager.parse_plan(plan)
        assert tree.state.get("status") == "drained"
        assert tree.state.get("branch") == ""
        assert result["next"] is None

    def test_mark_done_does_not_drain_when_next_item_exists(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(
            "# Work Plan\n\n## State\nbranch: issue-1-x\nstatus: active\n"
            "issue-repo: o/r\ncovers: o/r#1\n\n## Queue\n"
            "- [ ] o/r#1 — First ← active\n- [ ] o/r#2 — Second\n"
        )
        result = plan_manager.mark_done(plan, branch="issue-1-x")
        tree = plan_manager.parse_plan(plan)
        assert tree.state.get("status") == "active"
        assert result["next"] is not None

    def test_mark_done_rejects_nonexistent_branch(self, tmp_path):
        import subprocess
        repo = tmp_path / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", str(repo)], capture_output=True)
        subprocess.run(["git", "-C", str(repo), "commit", "--allow-empty",
                        "-m", "init"], capture_output=True)
        plan = tmp_path / ".plan"
        plan.write_text(
            "# Work Plan\n\n## State\nbranch: ghost-branch\nstatus: active\n"
            "issue-repo: o/r\ncovers: o/r#1\n\n## Queue\n"
            "- [ ] o/r#1 — Item ← active\n"
        )
        with pytest.raises(plan_manager.MarkDoneError, match="does not exist") as exc_info:
            plan_manager.mark_done(plan, branch="ghost-branch", repo_path=str(repo))
        assert exc_info.value.code == "branch_not_found"

    def test_mark_done_rejects_stamped_branch(self, tmp_path):
        import subprocess
        repo = tmp_path / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", str(repo)], capture_output=True)
        subprocess.run(["git", "-C", str(repo), "commit", "--allow-empty",
                        "-m", "init"], capture_output=True)
        subprocess.run(["git", "-C", str(repo), "checkout", "-b", "issue-1-x"],
                        capture_output=True)
        subprocess.run(["git", "-C", str(repo), "commit", "--allow-empty",
                        "-m", "chore: branch closed — landed as abc123 on main"],
                        capture_output=True)
        plan = tmp_path / ".plan"
        plan.write_text(
            "# Work Plan\n\n## State\nbranch: issue-1-x\nstatus: active\n"
            "issue-repo: o/r\ncovers: o/r#1\n\n## Queue\n"
            "- [ ] o/r#1 — Item ← active\n"
        )
        with pytest.raises(plan_manager.MarkDoneError, match="stamped closed") as exc_info:
            plan_manager.mark_done(plan, branch="issue-1-x", repo_path=str(repo))
        assert exc_info.value.code == "branch_stamped"

    def test_mark_done_succeeds_with_valid_branch(self, tmp_path):
        import subprocess
        repo = tmp_path / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", str(repo)], capture_output=True)
        subprocess.run(["git", "-C", str(repo), "commit", "--allow-empty",
                        "-m", "init"], capture_output=True)
        subprocess.run(["git", "-C", str(repo), "checkout", "-b", "issue-1-x"],
                        capture_output=True)
        subprocess.run(["git", "-C", str(repo), "commit", "--allow-empty",
                        "-m", "feat: some work"], capture_output=True)
        plan = tmp_path / ".plan"
        plan.write_text(
            "# Work Plan\n\n## State\nbranch: issue-1-x\nstatus: active\n"
            "issue-repo: o/r\ncovers: o/r#1\n\n## Queue\n"
            "- [ ] o/r#1 — Item ← active\n"
        )
        result = plan_manager.mark_done(plan, branch="issue-1-x", repo_path=str(repo))
        assert str(result["done"]) == "o/r#1"

    def test_mark_done_closes_github_issue(self, tmp_path, monkeypatch):
        """#680: mark_done closes the GitHub issue immediately."""
        closed_calls = []

        def fake_run(cmd, **kwargs):
            if cmd[0] == "gh" and cmd[1] == "issue" and cmd[2] == "close":
                closed_calls.append(cmd)
                return subprocess.CompletedProcess(cmd, 0, "", "")
            return subprocess.run(cmd, **kwargs)

        monkeypatch.setattr(plan_manager, "_run_gh_issue_close", fake_run)
        plan = tmp_path / ".plan"
        plan.write_text(
            "# Work Plan\n\n## State\nbranch: issue-1-x\nstatus: active\n"
            "issue-repo: o/r\ncovers: o/r#1\n\n## Queue\n"
            "- [ ] o/r#1 — Item ← active\n"
        )
        result = plan_manager.mark_done(plan, branch="issue-1-x")
        assert str(result["done"]) == "o/r#1"
        assert result["gh_closed"] is True
        assert len(closed_calls) == 1
        assert closed_calls[0] == ["gh", "issue", "close", "--repo", "o/r", "--reason", "completed", "1"]

    def test_mark_done_gh_failure_warns_but_succeeds(self, tmp_path, monkeypatch):
        """#680: gh issue close failure must not fail the mark-done operation."""
        def fake_run(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 1, "", "network error")

        monkeypatch.setattr(plan_manager, "_run_gh_issue_close", fake_run)
        plan = tmp_path / ".plan"
        plan.write_text(
            "# Work Plan\n\n## State\nbranch: issue-1-x\nstatus: active\n"
            "issue-repo: o/r\ncovers: o/r#1\n\n## Queue\n"
            "- [ ] o/r#1 — Item ← active\n"
        )
        result = plan_manager.mark_done(plan, branch="issue-1-x")
        assert str(result["done"]) == "o/r#1"
        assert result["gh_closed"] is False
        assert "network error" in result["gh_close_warn"]

    def test_mark_done_on_main_closes_github_issue(self, tmp_path, monkeypatch):
        """#680: on_main=True also closes the GitHub issue."""
        closed_calls = []

        def fake_run(cmd, **kwargs):
            closed_calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        monkeypatch.setattr(plan_manager, "_run_gh_issue_close", fake_run)
        plan = tmp_path / ".plan"
        plan.write_text(
            "# Work Plan\n\n## State\nbranch: \nstatus: active\n"
            "issue-repo: o/r\ncovers: o/r#1\n\n## Queue\n"
            "- [ ] o/r#1 — Item ← active\n"
        )
        result = plan_manager.mark_done(plan, on_main=True)
        assert str(result["done"]) == "o/r#1"
        assert result["gh_closed"] is True
        assert len(closed_calls) == 1


class TestStatusValidation:
    """#668: rewrite_plan validates status values."""

    def test_rewrite_plan_rejects_invalid_status(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(
            "# Work Plan\n\n## State\nbranch: x\nstatus: active\n\n"
            "## Queue\n- [ ] o/r#1 — Item ← active\n"
        )
        tree = plan_manager.parse_plan(plan)
        tree.state["status"] = "closing:review"
        with pytest.raises(ValueError, match="invalid status"):
            plan_manager.rewrite_plan(plan, tree)

    def test_rewrite_plan_accepts_valid_statuses(self, tmp_path):
        for status in ("idle", "scaffolded", "active", "transitioning", "paused", "drained"):
            plan = tmp_path / ".plan"
            plan.write_text(
                "# Work Plan\n\n## State\nbranch: x\nstatus: active\n\n"
                "## Queue\n- [ ] o/r#1 — Item ← active\n"
            )
            tree = plan_manager.parse_plan(plan)
            tree.state["status"] = status
            plan_manager.rewrite_plan(plan, tree)
            assert plan_manager.parse_plan(plan).state["status"] == status


class TestDetectEpic:
    def test_detects_epic(self):
        body = "## Scope\n- [ ] #108 — Add weight\n- [ ] #109 — Update scoring\n"
        with unittest.mock.patch.object(plan_manager, '_gh_issue_body', return_value=body):
            with unittest.mock.patch.object(plan_manager, '_gh_issue_title', return_value="Weighted profiles"):
                result = plan_manager.detect_epic(IssueRef("org/repo", 50))
        assert result.is_epic is True
        assert len(result.children) == 2
        assert result.children[0].ref.number == 108
        assert result.children[1].ref.number == 109

    def test_detects_leaf(self):
        with unittest.mock.patch.object(plan_manager, '_gh_issue_body', return_value="Just a regular issue"):
            with unittest.mock.patch.object(plan_manager, '_gh_issue_title', return_value="Fix login"):
                result = plan_manager.detect_epic(IssueRef("org/repo", 42))
        assert result.is_epic is False
        assert result.children == []

    def test_skips_closed_children(self):
        body = "## Scope\n- [x] #108 — Done\n- [ ] #109 — Todo\n"
        with unittest.mock.patch.object(plan_manager, '_gh_issue_body', return_value=body):
            with unittest.mock.patch.object(plan_manager, '_gh_issue_title', return_value="Epic"):
                result = plan_manager.detect_epic(IssueRef("org/repo", 50))
        assert len(result.children) == 1
        assert result.children[0].ref.number == 109

    def test_no_scope_section_is_leaf(self):
        body = "## Description\nSome text\n## Tasks\n- [ ] #108 — Something\n"
        with unittest.mock.patch.object(plan_manager, '_gh_issue_body', return_value=body):
            with unittest.mock.patch.object(plan_manager, '_gh_issue_title', return_value="Not epic"):
                result = plan_manager.detect_epic(IssueRef("org/repo", 42))
        assert result.is_epic is False


class TestBuildQueue:
    def _mock_detect(self, epics):
        """Helper: epics is a dict of issue_number -> list of child numbers (or None for leaf)."""
        def fake_detect(ref):
            if ref.number in epics and epics[ref.number] is not None:
                children = [plan_manager.QueueItem(ref=IssueRef(ref.repo, c), title=f"Child {c}") for c in epics[ref.number]]
                return plan_manager.QueueItem(ref=ref, title=f"Epic {ref.number}", is_epic=True, children=children)
            return plan_manager.QueueItem(ref=ref, title=f"Issue {ref.number}")
        return fake_detect

    def test_flat_list(self):
        refs = [IssueRef("org/repo", n) for n in [42, 43, 44]]
        with unittest.mock.patch.object(plan_manager, 'detect_epic', side_effect=self._mock_detect({})):
            queue = plan_manager.build_queue(refs)
        assert len(queue) == 3
        assert all(not item.is_epic for item in queue)

    def test_epic_expansion(self):
        refs = [IssueRef("org/repo", n) for n in [42, 50, 32]]
        with unittest.mock.patch.object(plan_manager, 'detect_epic', side_effect=self._mock_detect({50: [108, 109]})):
            queue = plan_manager.build_queue(refs)
        assert len(queue) == 3
        assert queue[1].is_epic is True
        assert len(queue[1].children) == 2

    def test_cycle_detection(self):
        def cyclic_detect(ref):
            if ref.number == 50:
                return plan_manager.QueueItem(ref=IssueRef(ref.repo, 50), title="Epic 50", is_epic=True,
                    children=[plan_manager.QueueItem(ref=IssueRef(ref.repo, 99), title="Child 99")])
            if ref.number == 99:
                return plan_manager.QueueItem(ref=IssueRef(ref.repo, 99), title="Epic 99", is_epic=True,
                    children=[plan_manager.QueueItem(ref=IssueRef(ref.repo, 50), title="Cycle back")])
            return plan_manager.QueueItem(ref=ref, title=f"Issue {ref.number}")

        with unittest.mock.patch.object(plan_manager, 'detect_epic', side_effect=cyclic_detect):
            queue = plan_manager.build_queue([IssueRef("org/repo", 50)])
        # Should not infinite loop — cycle on 50 is caught
        assert len(queue) == 1

    def test_sets_first_leaf_active(self):
        refs = [IssueRef("org/repo", n) for n in [50, 32]]
        with unittest.mock.patch.object(plan_manager, 'detect_epic', side_effect=self._mock_detect({50: [108, 109]})):
            queue = plan_manager.build_queue(refs)
        # First leaf is #108 (child of epic #50)
        leaves = []
        def collect(items):
            for item in items:
                if item.children:
                    collect(item.children)
                else:
                    leaves.append(item)
        collect(queue)
        assert leaves[0].active is True
        assert leaves[0].ref.number == 108


class TestDetect:
    def test_detects_plan(self, tmp_path):
        design = tmp_path / "design"
        design.mkdir()
        (design / ".plan").write_text(SINGLE_ISSUE_PLAN)
        result = plan_manager.detect(tmp_path)
        assert result is not None
        assert result["has_plan"] is True
        assert result["active_issue"] == "test/repo#42"
        assert result["plan_path"] == str(design / ".plan")

    def test_no_plan(self, tmp_path):
        result = plan_manager.detect(tmp_path)
        assert result is None

    def test_detects_with_position(self, tmp_path):
        design = tmp_path / "design"
        design.mkdir()
        (design / ".plan").write_text(MULTI_ISSUE_PLAN)
        result = plan_manager.detect(tmp_path)
        assert result["active_issue"] == "test/repo#109"
        assert result["completed_count"] == 2
        assert result["total_count"] == 5


class TestDetectRootLevelPlan:
    def test_detect_finds_plan_at_root_not_just_design(self, tmp_path):
        """Slot-root .plan lives at <path>/.plan, not <path>/design/.plan."""
        (tmp_path / ".plan").write_text(SINGLE_ISSUE_PLAN)
        result = plan_manager.detect(tmp_path)
        assert result is not None, "detect() must find .plan at the given path root, not only design/"
        assert result["active_issue"] == "test/repo#42"

    def test_root_takes_precedence_over_design_subdir(self, tmp_path):
        """If both <path>/.plan and <path>/design/.plan exist, prefer root."""
        design = tmp_path / "design"
        design.mkdir()
        (design / ".plan").write_text(MULTI_ISSUE_PLAN)
        (tmp_path / ".plan").write_text(SINGLE_ISSUE_PLAN)
        result = plan_manager.detect(tmp_path)
        assert result is not None
        assert result["active_issue"] == "test/repo#42", "root .plan should take precedence"


class TestDetectCLI:
    def test_detect_cli_with_directory_arg(self, tmp_path):
        """plan_manager.py detect <workspace-dir> should find .plan in that directory."""
        (tmp_path / ".plan").write_text(SINGLE_ISSUE_PLAN)
        result = subprocess.run(
            [sys.executable, str(Path(__file__).parent.parent / "work-slot" / "plan_manager.py"),
             "detect", str(tmp_path)],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        assert "HAS_PLAN=True" in result.stdout
        assert "PLAN_PATH=" in result.stdout

    def test_detect_cli_with_missing_plan(self, tmp_path):
        """plan_manager.py detect <empty-dir> should report HAS_PLAN=no."""
        result = subprocess.run(
            [sys.executable, str(Path(__file__).parent.parent / "work-slot" / "plan_manager.py"),
             "detect", str(tmp_path)],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        assert "HAS_PLAN=no" in result.stdout


class TestDetectSlotMode:
    def test_detect_finds_plan_in_slot_workspace(self, tmp_path):
        """In slot mode, workspace is a clone inside the slot.
        detect() should find design/.plan there just like branch mode."""
        slot_dir = tmp_path / "slots" / "38"
        slot_dir.mkdir(parents=True)
        workspace_clone = slot_dir / "cc-praxis"
        workspace_clone.mkdir()
        design = workspace_clone / "design"
        design.mkdir()
        (design / ".plan").write_text(SINGLE_ISSUE_PLAN)
        result = plan_manager.detect(workspace_clone)
        assert result is not None
        assert result["active_issue"] == "test/repo#42"

    def test_advance_works_with_slot_paths(self, tmp_path):
        """advance() should work with slot-mode paths for plan and meta."""
        slot_dir = tmp_path / "slots" / "38"
        slot_dir.mkdir(parents=True)
        workspace_clone = slot_dir / "cc-praxis"
        workspace_clone.mkdir()
        design = workspace_clone / "design"
        design.mkdir()
        plan_file = design / ".plan"
        plan_file.write_text(
            "# Work Plan — test\n\n"
            "## State\nbranch: test\nissue-repo: Org/repo\ncovers: org/repo#42\n\n"
            "## Queue\n"
            "- [ ] Org/repo#42 — A ← active\n"
            "- [ ] Org/repo#43 — B\n"
        )
        slot_project = slot_dir / "soredium"
        slot_project.mkdir()
        with patch.object(plan_manager, '_emit_issue_events') as mock_emit:
            result = plan_manager.advance(plan_file, repo_path=str(slot_project))
        assert result.completed == IssueRef("org/repo", 42)
        assert result.next_issue == IssueRef("org/repo", 43)
        mock_emit.assert_called_once_with(plan_file, str(slot_project), IssueRef("org/repo", 42), IssueRef("org/repo", 43))


class TestReadPlanState:
    def test_reads_branch_and_issue_repo(self, tmp_path):
        meta = tmp_path / ".meta"
        meta.write_text("branch: issue-42-fix\nstate: active\nissue: 42\nissue-repo: Hortora/soredium\n")
        fields = plan_manager._read_plan_state(meta)
        assert fields["branch"] == "issue-42-fix"
        assert fields["issue-repo"] == "Hortora/soredium"

    def test_handles_empty_values(self, tmp_path):
        meta = tmp_path / ".meta"
        meta.write_text("branch: test\nissue:\nissue-repo:\n")
        fields = plan_manager._read_plan_state(meta)
        assert fields["branch"] == "test"
        assert fields["issue"] == ""


class TestEmitIssueEvents:
    def _setup_meta(self, tmp_path):
        meta = tmp_path / ".meta"
        meta.write_text("branch: issue-42-fix\nissue: 42\nissue-repo: Hortora/soredium\ncovers: 42\n")
        return meta

    def test_emits_complete_and_activate(self, tmp_path):
        meta = self._setup_meta(tmp_path)
        mock_wl = MagicMock()
        mock_conn = MagicMock()
        mock_wl.connect.return_value = mock_conn
        ref42 = IssueRef("hortora/soredium", 42)
        ref43 = IssueRef("hortora/soredium", 43)
        with patch.dict('sys.modules', {'worklog': mock_wl}):
            plan_manager._emit_issue_events(meta, "/repo", ref42, ref43)
        mock_wl.record_issue_complete.assert_called_once_with(
            mock_conn, "issue-42-fix", "/repo", 42, "hortora/soredium")
        mock_wl.record_issue_activate.assert_called_once_with(
            mock_conn, "issue-42-fix", "/repo", 43, "hortora/soredium")

    def test_emits_only_complete_when_no_next(self, tmp_path):
        meta = self._setup_meta(tmp_path)
        mock_wl = MagicMock()
        mock_conn = MagicMock()
        mock_wl.connect.return_value = mock_conn
        ref42 = IssueRef("hortora/soredium", 42)
        with patch.dict('sys.modules', {'worklog': mock_wl}):
            plan_manager._emit_issue_events(meta, "/repo", ref42, None)
        mock_wl.record_issue_complete.assert_called_once()
        mock_wl.record_issue_activate.assert_not_called()

    def test_swallows_errors(self, tmp_path):
        meta = self._setup_meta(tmp_path)
        mock_wl = MagicMock()
        mock_wl.connect.side_effect = Exception("db locked")
        ref42 = IssueRef("hortora/soredium", 42)
        ref43 = IssueRef("hortora/soredium", 43)
        with patch.dict('sys.modules', {'worklog': mock_wl}):
            plan_manager._emit_issue_events(meta, "/repo", ref42, ref43)


class TestAdvanceWorklog:
    def _setup(self, tmp_path, plan_content, covers="org/repo#42"):
        design = tmp_path / "design"
        design.mkdir(exist_ok=True)
        plan_file = design / ".plan"
        state_block = (
            f"## State\n"
            f"branch: test-branch\n"
            f"issue-repo: Org/repo\n"
            f"covers: {covers}\n\n"
        )
        enriched = plan_content.replace("## Queue", state_block + "## Queue")
        plan_file.write_text(enriched)
        return plan_file

    def test_advance_emits_events_when_repo_path_provided(self, tmp_path):
        plan = "# Work Plan — test\n\n## Queue\n- [ ] Org/repo#42 — A ← active\n- [ ] Org/repo#43 — B\n\n## Session State\nCurrent: Org/repo#42 — A\nStarted: 2026-08-04\n"
        plan_file = self._setup(tmp_path, plan)
        with patch.object(plan_manager, '_emit_issue_events') as mock_emit:
            result = plan_manager.advance(plan_file, repo_path="/project")
            mock_emit.assert_called_once_with(plan_file, "/project", IssueRef("org/repo", 42), IssueRef("org/repo", 43))

    def test_advance_skips_worklog_when_no_repo_path(self, tmp_path):
        plan = "# Work Plan — test\n\n## Queue\n- [ ] Org/repo#42 — A ← active\n- [ ] Org/repo#43 — B\n\n## Session State\nCurrent: Org/repo#42 — A\nStarted: 2026-08-04\n"
        plan_file = self._setup(tmp_path, plan)
        with patch.object(plan_manager, '_emit_issue_events') as mock_emit:
            plan_manager.advance(plan_file)
            mock_emit.assert_not_called()

    def test_advance_emits_none_next_on_queue_exhausted(self, tmp_path):
        plan = "# Work Plan — test\n\n## Queue\n- [x] Org/repo#42 — A\n- [ ] Org/repo#43 — B ← active\n\n## Session State\nCurrent: Org/repo#43 — B\nStarted: 2026-08-04\n"
        plan_file = self._setup(tmp_path, plan)
        with patch.object(plan_manager, '_emit_issue_events') as mock_emit:
            plan_manager.advance(plan_file, repo_path="/project")
            mock_emit.assert_called_once_with(plan_file, "/project", IssueRef("org/repo", 43), None)

    def test_advance_worklog_error_does_not_break_advance(self, tmp_path):
        plan = "# Work Plan — test\n\n## Queue\n- [ ] Org/repo#42 — A ← active\n- [ ] Org/repo#43 — B\n\n## Session State\nCurrent: Org/repo#42 — A\nStarted: 2026-08-04\n"
        plan_file = self._setup(tmp_path, plan)
        with patch.object(plan_manager, '_emit_issue_events', side_effect=Exception("boom")):
            result = plan_manager.advance(plan_file, repo_path="/project")
            assert result.completed == IssueRef("org/repo", 42)
            assert result.next_issue == IssueRef("org/repo", 43)
            tree = plan_manager.parse_plan(plan_file)
            assert tree.queue[0].completed is True


class TestAdvanceIssueWorklog:
    def test_passes_repo_path_to_plan_advance(self, tmp_path):
        design = tmp_path / "design"
        design.mkdir()
        plan_file = design / ".plan"
        plan_file.write_text("# Work Plan — test\n\n## State\nbranch: test\nissue-repo: Org/repo\ncovers: org/repo#42\n\n## Queue\n- [ ] Org/repo#42 — A ← active\n- [ ] Org/repo#43 — B\n")
        with patch.object(plan_manager, '_emit_issue_events') as mock_emit:
            result = plan_manager.advance_issue(plan_file, repo_path="/project")
            mock_emit.assert_called_once_with(plan_file, "/project", IssueRef("org/repo", 42), IssueRef("org/repo", 43))


class TestCompleteActiveIssue:
    def _setup(self, tmp_path, plan_content):
        design = tmp_path / "design"
        design.mkdir(exist_ok=True)
        plan_file = design / ".plan"
        state_block = "## State\nbranch: test-branch\nissue-repo: Org/repo\ncovers: org/repo#42\n\n"
        enriched = plan_content.replace("## Queue", state_block + "## Queue")
        plan_file.write_text(enriched)
        return plan_file

    def test_emits_complete_for_active_issue(self, tmp_path):
        plan = "# Work Plan — test\n\n## Queue\n- [ ] Org/repo#42 — A ← active\n- [ ] Org/repo#43 — B\n\n## Session State\nCurrent: Org/repo#42 — A\nStarted: 2026-08-04\n"
        plan_file = self._setup(tmp_path, plan)
        with patch.object(plan_manager, '_emit_issue_events') as mock_emit:
            result = plan_manager.complete_active_issue(plan_file, "/project")
            assert result == IssueRef("org/repo", 42)
            mock_emit.assert_called_once_with(plan_file, "/project", IssueRef("org/repo", 42), next_issue=None)

    def test_returns_none_when_no_active_issue(self, tmp_path):
        plan = "# Work Plan — test\n\n## Queue\n- [x] Org/repo#42 — A\n- [x] Org/repo#43 — B\n\n## Session State\nCurrent: none\nStarted: 2026-08-04\n"
        plan_file = self._setup(tmp_path, plan)
        with patch.object(plan_manager, '_emit_issue_events') as mock_emit:
            result = plan_manager.complete_active_issue(plan_file, "/project")
            assert result is None
            mock_emit.assert_not_called()

    def test_does_not_modify_plan_file(self, tmp_path):
        plan = "# Work Plan — test\n\n## Queue\n- [ ] Org/repo#42 — A ← active\n- [ ] Org/repo#43 — B\n\n## Session State\nCurrent: Org/repo#42 — A\nStarted: 2026-08-04\n"
        plan_file = self._setup(tmp_path, plan)
        original_content = plan_file.read_text()
        with patch.object(plan_manager, '_emit_issue_events'):
            plan_manager.complete_active_issue(plan_file, "/project")
        assert plan_file.read_text() == original_content


class TestCreateMainPlan:

    def test_creates_plan_with_items(self, tmp_path):
        workspace = tmp_path / "wksp"
        workspace.mkdir()
        items = [
            {"number": 170, "title": "pre-merge hook"},
            {"number": 95, "title": "mechanize LLM ops"},
        ]
        plan_path = plan_manager.create_main_plan(workspace, items, "soredium", issue_repo="test/repo")
        assert plan_path.exists()
        content = plan_path.read_text()
        assert "test/repo#170" in content
        assert "test/repo#95" in content
        assert "← active" in content
        assert "Work Plan — soredium" in content

    def test_first_item_is_active(self, tmp_path):
        workspace = tmp_path / "wksp"
        workspace.mkdir()
        items = [
            {"number": 10, "title": "first"},
            {"number": 20, "title": "second"},
        ]
        plan_manager.create_main_plan(workspace, items, "test", issue_repo="test/repo")
        tree = plan_manager.parse_plan(workspace / ".plan")
        leaves = plan_manager.flatten_leaves(tree)
        assert leaves[0].active is True
        assert leaves[1].active is False

    def test_detect_finds_main_plan(self, tmp_path):
        workspace = tmp_path / "wksp"
        workspace.mkdir()
        items = [{"number": 42, "title": "some issue"}]
        plan_manager.create_main_plan(workspace, items, "test", issue_repo="test/repo")
        result = plan_manager.detect(workspace)
        assert result is not None
        assert result["active_issue"] == "test/repo#42"

    def test_creates_plan_at_root(self, tmp_path):
        workspace = tmp_path / "wksp"
        workspace.mkdir()
        items = [{"number": 1, "title": "test"}]
        plan_manager.create_main_plan(workspace, items, issue_repo="test/repo")
        assert (workspace / ".plan").exists()


# ---------------------------------------------------------------------------
# Deferred items
# ---------------------------------------------------------------------------

PLAN_WITH_DEFERRED = """\
# Work Plan — issue-95-mechanize

## State
issue-repo: test/repo

## Queue
- [x] test/repo#95 — Mechanize inline operations
- [ ] test/repo#83 — Delegate handover subagents ← active

## Deferred
- [ ] Extract push retry logic (S / Low) [soredium]
- [ ] Add restore-slot command (M / Med) [soredium]
- [ ] Fix portal resolutions in blocks-ui (S / Low) [blocks-ui]
"""

PLAN_NO_DEFERRED = """\
# Work Plan — issue-42-fix

## Queue
- [ ] test/repo#42 — Fix login ← active

## Session State
Current: test/repo#42 — Fix login
Started: 2026-08-06
"""


class TestDeferredParsing:
    def test_parses_deferred_items(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_DEFERRED)
        tree = plan_manager.parse_plan(plan)
        assert len(tree.deferred) == 3
        assert tree.deferred[0].title == "Extract push retry logic"
        assert tree.deferred[0].scale == "S"
        assert tree.deferred[0].complexity == "Low"
        assert tree.deferred[0].repos == ["soredium"]

    def test_parses_plan_without_deferred(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_NO_DEFERRED)
        tree = plan_manager.parse_plan(plan)
        assert tree.deferred == []

    def test_deferred_with_multiple_repos(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(
            "# Work Plan — test\n\n## Queue\n- [ ] test/repo#1 — Work ← active\n\n"
            "## Deferred\n- [ ] Cross-repo fix (M / High) [engine, iot]\n\n"
            "## Session State\nCurrent: test/repo#1 — Work\nStarted: 2026-08-06\n"
        )
        tree = plan_manager.parse_plan(plan)
        assert len(tree.deferred) == 1
        assert tree.deferred[0].repos == ["engine", "iot"]


class TestDeferredRoundTrip:
    def test_deferred_survives_rewrite(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_DEFERRED)
        tree = plan_manager.parse_plan(plan)
        plan_manager.rewrite_plan(plan, tree)
        tree2 = plan_manager.parse_plan(plan)
        assert len(tree2.deferred) == 3
        assert tree2.deferred[0].title == "Extract push retry logic"
        assert tree2.deferred[2].repos == ["blocks-ui"]

    def test_empty_deferred_not_written(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_NO_DEFERRED)
        tree = plan_manager.parse_plan(plan)
        plan_manager.rewrite_plan(plan, tree)
        content = plan.read_text()
        assert "## Deferred" not in content


class TestAppendDeferred:
    def test_appends_to_existing_deferred(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_DEFERRED)
        plan_manager.append_deferred(
            plan, "New follow-up task", "M", "Med", ["soredium"]
        )
        tree = plan_manager.parse_plan(plan)
        assert len(tree.deferred) == 4
        assert tree.deferred[3].title == "New follow-up task"

    def test_appends_to_plan_without_deferred(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_NO_DEFERRED)
        plan_manager.append_deferred(
            plan, "Discovered gap", "S", "Low", ["soredium"]
        )
        tree = plan_manager.parse_plan(plan)
        assert len(tree.deferred) == 1
        assert tree.deferred[0].title == "Discovered gap"
        assert tree.deferred[0].scale == "S"


class TestPromoteDeferred:
    def test_promotes_matching_repos(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_DEFERRED)
        tree = plan_manager.parse_plan(plan)
        # Complete the last agreed item so promote makes sense
        for item in tree.queue:
            item.completed = True
            item.active = False
        plan_manager.rewrite_plan(plan, tree)

        promoted = plan_manager.promote_deferred(plan, available_repos=["soredium"])
        assert len(promoted) == 2
        tree2 = plan_manager.parse_plan(plan)
        # 2 promoted items added to queue
        leaf_titles = [l.title for l in plan_manager.flatten_leaves(tree2)]
        assert "Extract push retry logic" in leaf_titles
        assert "Add restore-slot command" in leaf_titles
        # blocks-ui item stays in deferred
        assert len(tree2.deferred) == 1
        assert tree2.deferred[0].repos == ["blocks-ui"]

    def test_promotes_nothing_when_no_repo_match(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_DEFERRED)
        promoted = plan_manager.promote_deferred(plan, available_repos=["engine"])
        assert len(promoted) == 0
        tree = plan_manager.parse_plan(plan)
        assert len(tree.deferred) == 3

    def test_promotes_all_when_all_match(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_DEFERRED)
        promoted = plan_manager.promote_deferred(
            plan, available_repos=["soredium", "blocks-ui"]
        )
        assert len(promoted) == 3
        tree = plan_manager.parse_plan(plan)
        assert tree.deferred == []


class TestAdvanceWithDeferred:
    def test_advance_signals_deferred_when_queue_done(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(
            "# Work Plan — test\n\n## Queue\n- [x] test/repo#1 — First\n"
            "- [ ] test/repo#2 — Last ← active\n\n"
            "## Deferred\n- [ ] Follow-up (S / Low) [soredium]\n\n"
            "## Session State\nCurrent: test/repo#2 — Last\nStarted: 2026-08-06\n"
        )
        meta = tmp_path / ".meta"
        meta.write_text("branch: test\nissue: 1\n")
        result = plan_manager.advance(plan)
        assert result.has_deferred is True
        assert result.next_issue is None

    def test_advance_no_deferred_flag_when_queue_not_done(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(
            "# Work Plan — test\n\n## Queue\n"
            "- [ ] test/repo#1 — First ← active\n- [ ] test/repo#2 — Second\n\n"
            "## Deferred\n- [ ] Follow-up (S / Low) [soredium]\n\n"
            "## Session State\nCurrent: test/repo#1 — First\nStarted: 2026-08-06\n"
        )
        meta = tmp_path / ".meta"
        meta.write_text("branch: test\nissue: 1\n")
        result = plan_manager.advance(plan)
        assert result.has_deferred is False
        assert result.next_issue == IssueRef("test/repo", 2)


class TestDeferredReason:
    def test_parses_reason(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(
            "# Work Plan — test\n\n## Queue\n- [ ] test/repo#1 — Work ← active\n\n"
            "## Deferred\n"
            "- [ ] Schema migration (M / High) [engine] — blocked by #55 upstream release\n"
            "- [ ] Quick cleanup (XS / Low) [soredium]\n\n"
            "## Session State\nCurrent: test/repo#1 — Work\nStarted: 2026-08-06\n"
        )
        tree = plan_manager.parse_plan(plan)
        assert len(tree.deferred) == 2
        assert tree.deferred[0].reason == "blocked by #55 upstream release"
        assert tree.deferred[1].reason == ""

    def test_reason_survives_roundtrip(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(
            "# Work Plan — test\n\n## Queue\n- [ ] test/repo#1 — Work ← active\n\n"
            "## Deferred\n"
            "- [ ] Schema migration (M / High) [engine] — needs API v2 first\n\n"
            "## Session State\nCurrent: test/repo#1 — Work\nStarted: 2026-08-06\n"
        )
        tree = plan_manager.parse_plan(plan)
        plan_manager.rewrite_plan(plan, tree)
        tree2 = plan_manager.parse_plan(plan)
        assert tree2.deferred[0].reason == "needs API v2 first"

    def test_append_with_reason(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_NO_DEFERRED)
        plan_manager.append_deferred(
            plan, "Future work", "M", "Med", ["soredium"],
            reason="depends on platform release"
        )
        tree = plan_manager.parse_plan(plan)
        assert tree.deferred[0].reason == "depends on platform release"


class TestPromoteSelected:
    def test_promotes_by_index(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_DEFERRED)
        tree = plan_manager.parse_plan(plan)
        for item in tree.queue:
            item.completed = True
            item.active = False
        plan_manager.rewrite_plan(plan, tree)

        promoted = plan_manager.promote_selected(plan, [0, 2])
        assert len(promoted) == 2
        assert promoted[0].title == "Extract push retry logic"
        assert promoted[1].title == "Fix portal resolutions in blocks-ui"

        tree2 = plan_manager.parse_plan(plan)
        assert len(tree2.deferred) == 1
        assert tree2.deferred[0].title == "Add restore-slot command"

        leaf_titles = [l.title for l in plan_manager.flatten_leaves(tree2)]
        assert "Extract push retry logic" in leaf_titles
        assert "Fix portal resolutions in blocks-ui" in leaf_titles

    def test_promotes_nothing_for_empty_indices(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_DEFERRED)
        promoted = plan_manager.promote_selected(plan, [])
        assert len(promoted) == 0

    def test_out_of_range_indices_ignored(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_DEFERRED)
        promoted = plan_manager.promote_selected(plan, [99])
        assert len(promoted) == 0

    def test_sets_active_on_promoted_item(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_DEFERRED)
        tree = plan_manager.parse_plan(plan)
        for item in tree.queue:
            item.completed = True
            item.active = False
        plan_manager.rewrite_plan(plan, tree)

        plan_manager.promote_selected(plan, [0])
        tree2 = plan_manager.parse_plan(plan)
        active = plan_manager._find_active_leaf(tree2.queue)
        assert active is not None
        assert active.title == "Extract push retry logic"

    def test_issue_numbers_dont_collide(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(
            "# Work Plan — test\n\n## State\nissue-repo: test/repo\n\n## Queue\n"
            "- [x] test/repo#9000 — Previously promoted\n"
            "- [x] test/repo#9001 — Also promoted\n\n"
            "## Deferred\n- [ ] New item (S / Low) [soredium]\n"
        )
        promoted = plan_manager.promote_selected(plan, [0])
        tree = plan_manager.parse_plan(plan)
        new_item = [q for q in tree.queue if q.title == "New item"]
        assert len(new_item) == 1
        assert new_item[0].ref.number >= 9002


class TestStateSectionParsing:
    def test_parse_plan_reads_state_section(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(UNIFIED_PLAN)
        tree = plan_manager.parse_plan(plan_file)
        assert tree.state["branch"] == "issue-42-fix-login"
        assert tree.state["state"] == "active"
        assert tree.state["covers"] == "hortora/soredium#42"
        assert tree.state["project-sha"] == "abc123"
        assert tree.state["design-repo"] == "workspace"

    def test_parse_plan_state_and_queue_coexist(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(UNIFIED_PLAN)
        tree = plan_manager.parse_plan(plan_file)
        assert len(tree.queue) == 1
        assert tree.queue[0].ref.number == 42
        assert tree.queue[0].active is True
        assert tree.state["branch"] == "issue-42-fix-login"

    def test_parse_old_plan_without_state_section(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(SINGLE_ISSUE_PLAN)
        tree = plan_manager.parse_plan(plan_file)
        assert tree.state == {}
        assert tree.started == "2026-08-04"
        assert len(tree.queue) == 1

    def test_parse_unified_multi_issue(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(UNIFIED_PLAN_MULTI)
        tree = plan_manager.parse_plan(plan_file)
        assert tree.state["covers"] == "hortora/soredium#42,hortora/soredium#43,hortora/soredium#44"
        assert len(tree.queue) == 3
        assert tree.queue[0].completed is True
        assert tree.queue[1].active is True


class TestStateSectionWriting:
    def test_build_plan_content_with_state(self):
        state = {"branch": "issue-42", "state": "active", "date": "2026-08-14", "covers": "42"}
        items = [plan_manager.QueueItem(ref=IssueRef("test/repo", 42), title="Fix auth", active=True)]
        content = plan_manager.build_plan_content("issue-42", items, "2026-08-14", state=state)
        assert "## State" in content
        assert "branch: issue-42" in content
        assert "state: active" in content
        assert "## Queue" in content
        assert "← active" in content

    def test_build_plan_content_without_state_dict_still_writes_state(self):
        items = [plan_manager.QueueItem(ref=IssueRef("test/repo", 42), title="Fix auth", active=True)]
        content = plan_manager.build_plan_content("issue-42", items, "2026-08-14")
        assert "## State" in content
        assert "state: active" in content
        assert "branch: issue-42" in content
        assert "## Queue" in content

    def test_roundtrip_preserves_state(self, tmp_path):
        state = {"branch": "issue-42", "state": "active", "date": "2026-08-14", "covers": "42"}
        items = [plan_manager.QueueItem(ref=IssueRef("test/repo", 42), title="Fix auth", active=True)]
        content = plan_manager.build_plan_content("issue-42", items, "2026-08-14", state=state)
        plan_file = tmp_path / ".plan"
        plan_file.write_text(content)
        tree = plan_manager.parse_plan(plan_file)
        assert tree.state == state
        assert len(tree.queue) == 1
        assert tree.queue[0].active

    def test_rewrite_plan_preserves_state(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(UNIFIED_PLAN)
        tree = plan_manager.parse_plan(plan_file)
        plan_manager.rewrite_plan(plan_file, tree)
        tree2 = plan_manager.parse_plan(plan_file)
        assert tree2.state == tree.state
        assert len(tree2.queue) == len(tree.queue)

    def test_rewrite_plan_is_atomic(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(UNIFIED_PLAN)
        tree = plan_manager.parse_plan(plan_file)
        plan_manager.rewrite_plan(plan_file, tree)
        assert not (tmp_path / ".plan.tmp").exists()


class TestDetectWithState:
    def test_detect_returns_state_dict(self, tmp_path):
        design = tmp_path / "design"
        design.mkdir()
        plan_file = design / ".plan"
        plan_file.write_text(UNIFIED_PLAN)
        result = plan_manager.detect(tmp_path)
        assert result is not None
        assert result["state"]["branch"] == "issue-42-fix-login"
        assert result["state"]["state"] == "active"
        assert result["active_issue"] == "hortora/soredium#42"

    def test_detect_old_plan_returns_empty_state(self, tmp_path):
        design = tmp_path / "design"
        design.mkdir()
        plan_file = design / ".plan"
        plan_file.write_text(SINGLE_ISSUE_PLAN)
        result = plan_manager.detect(tmp_path)
        assert result is not None
        assert result["state"] == {}
        assert result["active_issue"] == "test/repo#42"


PLAN_WITH_COMPLETED_BATCH = """\
# Work Plan — issue-601-showcase

## Queue
- [ ] casehubio/casehub-pages#601 — Frontend showcase ← active
  - [x] Batch 1: Frontend Integration
    - [x] Task 1: Wire components
    - [x] Task 2: Add routing
  - [ ] Batch 2: Example Showcase
    - [ ] Task 3: Create examples
    - [ ] Task 4: Write docs

## Session State
Current: casehubio/casehub-pages#601 — Frontend showcase
Started: 2026-11-03
"""

PLAN_ALL_BATCHES_DONE = """\
# Work Plan — issue-601-showcase

## Queue
- [ ] casehubio/casehub-pages#601 — Frontend showcase ← active
  - [x] Batch 1: Frontend Integration
    - [x] Task 1: Wire components
  - [x] Batch 2: Example Showcase
    - [x] Task 2: Create examples

## Session State
Current: casehubio/casehub-pages#601 — Frontend showcase
Started: 2026-11-03
"""

PLAN_NO_BATCHES = """\
# Work Plan — issue-601-showcase

## Queue
- [ ] casehubio/casehub-pages#601 — Frontend showcase ← active

## Session State
Current: casehubio/casehub-pages#601 — Frontend showcase
Started: 2026-11-03
"""

PLAN_ALL_UNCHECKED_BATCHES = """\
# Work Plan — issue-601-showcase

## Queue
- [ ] casehubio/casehub-pages#601 — Frontend showcase ← active
  - [ ] Batch 1: Frontend Integration
    - [ ] Task 1: Wire components
  - [ ] Batch 2: Example Showcase
    - [ ] Task 2: Create examples

## Session State
Current: casehubio/casehub-pages#601 — Frontend showcase
Started: 2026-11-03
"""


class TestDetectBatchFromTasks:
    """#488: detect() should derive current_batch from task-level batch structure."""

    def test_completed_batch_shows_next_unchecked(self, tmp_path):
        (tmp_path / ".plan").write_text(PLAN_WITH_COMPLETED_BATCH)
        result = plan_manager.detect(tmp_path)
        assert result is not None
        assert result["current_batch"] == "Example Showcase"

    def test_all_batches_done_returns_empty(self, tmp_path):
        (tmp_path / ".plan").write_text(PLAN_ALL_BATCHES_DONE)
        result = plan_manager.detect(tmp_path)
        assert result is not None
        assert result["current_batch"] is None or result["current_batch"] == ""

    def test_no_batch_structure_returns_empty(self, tmp_path):
        (tmp_path / ".plan").write_text(PLAN_NO_BATCHES)
        result = plan_manager.detect(tmp_path)
        assert result is not None
        assert result["current_batch"] is None or result["current_batch"] == ""

    def test_all_unchecked_returns_first_batch(self, tmp_path):
        (tmp_path / ".plan").write_text(PLAN_ALL_UNCHECKED_BATCHES)
        result = plan_manager.detect(tmp_path)
        assert result is not None
        assert result["current_batch"] == "Frontend Integration"

    def test_existing_top_level_batch_still_works(self, tmp_path):
        """Top-level batch markers (### Batch N) should still take precedence."""
        design = tmp_path / "design"
        design.mkdir()
        (design / ".plan").write_text(BATCH_PLAN)
        result = plan_manager.detect(tmp_path)
        assert result is not None
        assert result["current_batch"] == "Batch 1 — Data model"


PLAN_WITH_TASKS = """\
# Work Plan — issue-242-merge-slot

## Queue
- [x] test/repo#240 — Previous work
- [ ] test/repo#242 — Merge slot workspace ← active
  - [ ] Batch 1: Detection
    - [ ] Task 1: Add is_workspace_clone
    - [ ] Task 2: Update get_slot_repos
  - [ ] Batch 2: Integration
    - [ ] Task 3: Change merge_slot
- [ ] test/repo#243 — Reconciliation

## Session State
Current: test/repo#242 — Merge slot workspace
Started: 2026-08-16
"""


class TestTaskParsing:
    def test_parses_tasks_under_active_issue(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_TASKS)
        tree = plan_manager.parse_plan(plan)
        issue_242 = tree.queue[1]
        assert issue_242.ref.number == 242
        assert len(issue_242.tasks) == 3
        assert issue_242.tasks[0].name == "Add is_workspace_clone"
        assert issue_242.tasks[0].batch == "Detection"
        assert issue_242.tasks[0].done is False
        assert issue_242.tasks[2].name == "Change merge_slot"
        assert issue_242.tasks[2].batch == "Integration"

    def test_completed_issue_has_no_tasks(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_TASKS)
        tree = plan_manager.parse_plan(plan)
        assert tree.queue[0].tasks == []

    def test_future_issue_has_no_tasks(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_TASKS)
        tree = plan_manager.parse_plan(plan)
        assert tree.queue[2].tasks == []

    def test_roundtrip_preserves_tasks(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_TASKS)
        tree = plan_manager.parse_plan(plan)
        plan_manager.rewrite_plan(plan, tree)
        tree2 = plan_manager.parse_plan(plan)
        assert len(tree2.queue[1].tasks) == 3
        assert tree2.queue[1].tasks[0].name == "Add is_workspace_clone"
        assert tree2.queue[1].tasks[2].batch == "Integration"


class TestInjectTasks:
    def test_injects_into_active_issue(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(SINGLE_ISSUE_PLAN)
        plan_manager.inject_tasks(plan, [
            {"batch": "Setup", "name": "Create config"},
            {"batch": "Setup", "name": "Add validation"},
            {"batch": "Wiring", "name": "Connect pipeline"},
        ])
        tree = plan_manager.parse_plan(plan)
        active = tree.queue[0]
        assert len(active.tasks) == 3
        assert active.tasks[0].batch == "Setup"
        assert active.tasks[2].batch == "Wiring"

    def test_replaces_existing_tasks(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_TASKS)
        plan_manager.inject_tasks(plan, [
            {"batch": "New", "name": "Only task"},
        ])
        tree = plan_manager.parse_plan(plan)
        assert len(tree.queue[1].tasks) == 1
        assert tree.queue[1].tasks[0].name == "Only task"


class TestCheckTask:
    def test_marks_task_done(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_TASKS)
        result = plan_manager.check_task(plan, "Add is_workspace_clone")
        assert result["checked"] == "Add is_workspace_clone"
        assert result["batch"] == "Detection"
        assert result["batch_done"] is False
        assert result["all_done"] is False
        tree = plan_manager.parse_plan(plan)
        assert tree.queue[1].tasks[0].done is True
        assert tree.queue[1].tasks[1].done is False

    def test_batch_done_when_all_tasks_in_batch_complete(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_TASKS)
        plan_manager.check_task(plan, "Add is_workspace_clone")
        result = plan_manager.check_task(plan, "Update get_slot_repos")
        assert result["batch_done"] is True
        assert result["all_done"] is False
        assert result["remaining_batches"] == 1

    def test_all_done_when_all_tasks_complete(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_TASKS)
        plan_manager.check_task(plan, "Add is_workspace_clone")
        plan_manager.check_task(plan, "Update get_slot_repos")
        result = plan_manager.check_task(plan, "Change merge_slot")
        assert result["all_done"] is True
        assert result["remaining_batches"] == 0

    def test_error_on_unknown_task(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_TASKS)
        result = plan_manager.check_task(plan, "Nonexistent task")
        assert "error" in result

    def test_error_on_no_active_issue(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text("# Work Plan — test\n\n## Queue\n- [x] test/repo#42 — Done\n")
        result = plan_manager.check_task(plan, "Some task")
        assert "error" in result


class TestAdvanceStripsTasks:
    @patch("plan_manager._emit_issue_events")
    def test_advance_removes_tasks_from_completed_issue(self, mock_emit, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_TASKS)
        plan_manager.advance(plan)
        tree = plan_manager.parse_plan(plan)
        issue_242 = next(i for i in tree.queue if i.ref.number == 242)
        assert issue_242.completed is True
        assert issue_242.tasks == []
        issue_243 = next(i for i in tree.queue if i.ref.number == 243)
        assert issue_243.active is True


class TestTaskWriteFormat:
    def test_writes_batch_and_task_checkboxes(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(SINGLE_ISSUE_PLAN)
        plan_manager.inject_tasks(plan, [
            {"batch": "Foundation", "name": "Parser"},
            {"batch": "Foundation", "name": "Validator"},
            {"batch": "Wiring", "name": "Pipeline"},
        ])
        content = plan.read_text()
        assert "- [ ] Batch 1: Foundation" in content
        assert "- [ ] Task 1: Parser" in content
        assert "- [ ] Task 2: Validator" in content
        assert "- [ ] Batch 2: Wiring" in content
        assert "- [ ] Task 3: Pipeline" in content

    def test_checked_task_shows_x(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_TASKS)
        plan_manager.check_task(plan, "Add is_workspace_clone")
        content = plan.read_text()
        assert "- [x] Task 1: Add is_workspace_clone" in content
        assert "- [ ] Task 2: Update get_slot_repos" in content

    def test_batch_checked_when_all_tasks_done(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_TASKS)
        plan_manager.check_task(plan, "Add is_workspace_clone")
        plan_manager.check_task(plan, "Update get_slot_repos")
        content = plan.read_text()
        assert "- [x] Batch 1: Detection" in content
        assert "- [ ] Batch 2: Integration" in content

    def test_completed_issue_no_tasks_in_output(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_TASKS)
        content = plan.read_text()
        assert "Task" not in content.split("#240")[0]


REORDER_PLAN = """\
# Work Plan — issue-99-multi

## State
branch: issue-99-multi
state: active

## Queue
- [x] test/repo#41 — First done
- [ ] test/repo#42 — Second ← active
- [ ] test/repo#43 — Third
- [ ] test/repo#44 — Fourth
"""


class TestAppendWithPosition:
    def test_append_at_position_0(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(REORDER_PLAN)
        new_item = plan_manager.QueueItem(ref=IssueRef("test/repo", 99), title="Urgent")
        plan_manager.append_to_queue(plan, [new_item], position=0)
        tree = plan_manager.parse_plan(plan)
        assert tree.queue[0].ref.number == 99

    def test_append_at_middle_position(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(REORDER_PLAN)
        new_item = plan_manager.QueueItem(ref=IssueRef("test/repo", 99), title="Middle")
        plan_manager.append_to_queue(plan, [new_item], position=2)
        tree = plan_manager.parse_plan(plan)
        assert tree.queue[2].ref.number == 99

    def test_append_without_position_goes_to_end(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(REORDER_PLAN)
        new_item = plan_manager.QueueItem(ref=IssueRef("test/repo", 99), title="Last")
        plan_manager.append_to_queue(plan, [new_item])
        tree = plan_manager.parse_plan(plan)
        assert tree.queue[-1].ref.number == 99

    def test_append_multiple_at_position(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(REORDER_PLAN)
        new_items = [
            plan_manager.QueueItem(ref=IssueRef("test/repo", 98), title="A"),
            plan_manager.QueueItem(ref=IssueRef("test/repo", 99), title="B"),
        ]
        plan_manager.append_to_queue(plan, new_items, position=1)
        tree = plan_manager.parse_plan(plan)
        assert tree.queue[1].ref.number == 98
        assert tree.queue[2].ref.number == 99


class TestReorderQueue:
    def _ref(self, n):
        return IssueRef("test/repo", n)

    def test_reorders_by_issue_number(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(REORDER_PLAN)
        result = plan_manager.reorder_queue(plan, [self._ref(44), self._ref(43), self._ref(42)])
        assert [r.number for r in result] == [44, 43, 42, 41]
        tree = plan_manager.parse_plan(plan)
        assert [i.ref.number for i in tree.queue] == [44, 43, 42, 41]

    def test_unmentioned_items_appended(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(REORDER_PLAN)
        result = plan_manager.reorder_queue(plan, [self._ref(44)])
        assert [r.number for r in result] == [44, 41, 42, 43]

    def test_active_moves_to_first_uncompleted(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(REORDER_PLAN)
        plan_manager.reorder_queue(plan, [self._ref(44), self._ref(43), self._ref(42)])
        tree = plan_manager.parse_plan(plan)
        active = [i for i in tree.queue if i.active]
        assert len(active) == 1
        assert active[0].ref.number == 44

    def test_completed_items_stay_completed(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(REORDER_PLAN)
        plan_manager.reorder_queue(plan, [self._ref(44), self._ref(41), self._ref(43), self._ref(42)])
        tree = plan_manager.parse_plan(plan)
        item_41 = [i for i in tree.queue if i.ref.number == 41][0]
        assert item_41.completed is True


class TestRemoveFromQueue:
    def _ref(self, n):
        return IssueRef("test/repo", n)

    def test_removes_item_by_number(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(REORDER_PLAN)
        removed = plan_manager.remove_from_queue(plan, [self._ref(43)])
        assert removed == [self._ref(43)]
        tree = plan_manager.parse_plan(plan)
        nums = [i.ref.number for i in tree.queue]
        assert 43 not in nums
        assert 42 in nums

    def test_refuses_to_remove_active_item(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(REORDER_PLAN)
        with pytest.raises(ValueError, match="active"):
            plan_manager.remove_from_queue(plan, [self._ref(42)])

    def test_removes_multiple_items(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(REORDER_PLAN)
        removed = plan_manager.remove_from_queue(plan, [self._ref(43), self._ref(44)])
        assert set(removed) == {self._ref(43), self._ref(44)}
        tree = plan_manager.parse_plan(plan)
        nums = [i.ref.number for i in tree.queue]
        assert nums == [41, 42]

    def test_ignores_nonexistent_items(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(REORDER_PLAN)
        removed = plan_manager.remove_from_queue(plan, [self._ref(999)])
        assert removed == []


class TestAppendDuplicateGate:
    """CLI append blocks when issue is already active in worklog."""

    PLAN_MANAGER_SCRIPT = str(Path(__file__).parent.parent / "work-slot" / "plan_manager.py")
    SCRIPTS_DIR = Path(__file__).parent.parent / "scripts"

    def test_append_blocks_when_issue_active(self, tmp_path):
        import subprocess, os
        plan = tmp_path / ".plan"
        plan.write_text(SINGLE_ISSUE_PLAN)
        db_path = str(tmp_path / "test-worklog.db")
        sys.path.insert(0, str(self.SCRIPTS_DIR))
        import worklog
        conn = worklog.connect(db_path)
        worklog.record_work_start(
            conn, "issue-99-other", str(tmp_path / "other-repo"),
            issue_number=99, issue_repo="test/repo",
        )
        conn.close()
        env = {**os.environ, "WORKLOG_DB": db_path}
        result = subprocess.run(
            [sys.executable, self.PLAN_MANAGER_SCRIPT, "append", str(plan),
             "issues=test/repo#99:New work"],
            capture_output=True, text=True, env=env,
        )
        assert result.returncode == 1
        assert "DUPLICATE=yes" in result.stdout

    def test_append_reports_when_the_check_cannot_run(self, tmp_path):
        """A broken worklog must be visible, not silently skip the duplicate gate."""
        import subprocess, os
        plan = tmp_path / ".plan"
        plan.write_text(SINGLE_ISSUE_PLAN)
        (tmp_path / "not-a-db").mkdir()
        env = {**os.environ, "WORKLOG_DB": str(tmp_path / "not-a-db")}
        result = subprocess.run(
            [sys.executable, self.PLAN_MANAGER_SCRIPT, "append", str(plan),
             "issues=test/repo#99:New work"],
            capture_output=True, text=True, env=env,
        )
        assert "WARN=duplicate_check_unavailable" in result.stdout

    def test_installed_worklog_copy_is_importable(self, tmp_path):
        """worklog.py is installed alone into ~/.claude/lib; it must still find plan_io."""
        import subprocess, os, shutil
        repo = Path(__file__).parent.parent
        home = tmp_path / "home"
        lib = home / ".claude" / "lib"
        lib.mkdir(parents=True)
        shutil.copy(repo / "scripts" / "worklog.py", lib / "worklog.py")
        skills_project = home / ".claude" / "skills" / "project"
        skills_project.parent.mkdir(parents=True)
        shutil.copytree(repo / "project", skills_project,
                        ignore=shutil.ignore_patterns("__pycache__"))
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        env["HOME"] = str(home)
        result = subprocess.run(
            [sys.executable, "-c",
             f"import sys; sys.path.insert(0, {str(lib)!r}); import worklog; print(worklog.__file__)"],
            capture_output=True, text=True, env=env, cwd=str(tmp_path),
        )
        assert result.returncode == 0, result.stderr
        assert str(lib) in result.stdout

    def test_append_allows_when_no_active_work(self, tmp_path):
        import subprocess, os
        plan = tmp_path / ".plan"
        plan.write_text(SINGLE_ISSUE_PLAN)
        db_path = str(tmp_path / "test-worklog.db")
        sys.path.insert(0, str(self.SCRIPTS_DIR))
        import worklog
        conn = worklog.connect(db_path)
        conn.close()
        env = {**os.environ, "WORKLOG_DB": db_path}
        result = subprocess.run(
            [sys.executable, self.PLAN_MANAGER_SCRIPT, "append", str(plan),
             "issues=test/repo#99:New work"],
            capture_output=True, text=True, env=env,
        )
        assert result.returncode == 0
        assert "APPENDED=" in result.stdout

    def test_append_override_skips_check(self, tmp_path):
        import subprocess, os
        plan = tmp_path / ".plan"
        plan.write_text(SINGLE_ISSUE_PLAN)
        db_path = str(tmp_path / "test-worklog.db")
        sys.path.insert(0, str(self.SCRIPTS_DIR))
        import worklog
        conn = worklog.connect(db_path)
        worklog.record_work_start(
            conn, "issue-99-other", str(tmp_path / "other-repo"),
            issue_number=99, issue_repo="test/repo",
        )
        conn.close()
        env = {**os.environ, "WORKLOG_DB": db_path}
        result = subprocess.run(
            [sys.executable, self.PLAN_MANAGER_SCRIPT, "append", str(plan),
             "issues=test/repo#99:New work", "skip-duplicate-check=yes"],
            capture_output=True, text=True, env=env,
        )
        assert result.returncode == 0
        assert "APPENDED=" in result.stdout


COMPLETED_EPIC_PLAN = """# Work Plan — issue-50-weighted

## Queue
- [x] test/repo#50 — Weighted profiles (epic)
  - [x] test/repo#51 — Add weight field
  - [x] test/repo#52 — Scoring subsystem
- [ ] test/repo#32 — Update API docs ← active

## Session State
Current: test/repo#32 — Update API docs
Started: 2026-08-04
"""

PARTIAL_EPIC_PLAN = """# Work Plan — issue-50-weighted

## Queue
- [ ] test/repo#50 — Weighted profiles (epic)
  - [x] test/repo#51 — Add weight field
  - [ ] test/repo#52 — Scoring subsystem ← active

## Session State
Current: test/repo#52 — Scoring subsystem
Started: 2026-08-04
"""


class TestGetCompletedEpicParents:
    def test_returns_completed_epic_parents(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(COMPLETED_EPIC_PLAN)
        result = plan_manager.get_completed_epic_parents(plan)
        assert IssueRef("test/repo", 50) in result

    def test_excludes_incomplete_epics(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PARTIAL_EPIC_PLAN)
        result = plan_manager.get_completed_epic_parents(plan)
        assert IssueRef("test/repo", 50) not in result

    def test_returns_empty_for_no_epics(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(SINGLE_ISSUE_PLAN)
        result = plan_manager.get_completed_epic_parents(plan)
        assert result == []


SAMPLE_SLOT = """\
# Slot 185
slug: issue-304-neocortex-garden-platform
title: Neocortex garden platform

## Issue
casehubio/neocortex#304
Covers: 304

## What to do
Build the garden platform integration

## Repos
- neocortex (primary)
- engine

## State
state: active

## Created
2026-09-08, branch: issue-304-neocortex-garden-platform
"""


class TestSlotFormatGuard:
    """Refs #355: plan_manager must refuse to operate on .slot files."""

    def test_set_state_rejects_slot_file(self, tmp_path):
        slot = tmp_path / ".slot"
        slot.write_text(SAMPLE_SLOT)
        import subprocess
        result = subprocess.run(
            [sys.executable, str(Path(__file__).parent.parent / "work-slot" / "plan_manager.py"),
             "set-state", str(slot), "key=branch", "value=new-branch"],
            capture_output=True, text=True,
        )
        assert result.returncode != 0
        assert "ERROR" in result.stdout or "ERROR" in result.stderr

    def test_set_state_preserves_slot_content(self, tmp_path):
        slot = tmp_path / ".slot"
        slot.write_text(SAMPLE_SLOT)
        import subprocess
        subprocess.run(
            [sys.executable, str(Path(__file__).parent.parent / "work-slot" / "plan_manager.py"),
             "set-state", str(slot), "key=branch", "value=new-branch"],
            capture_output=True, text=True,
        )
        content = slot.read_text()
        assert "## Repos" in content, ".slot format was destroyed by set-state"
        assert "neocortex (primary)" in content
        assert "slug:" in content

    def test_advance_rejects_slot_file(self, tmp_path):
        slot = tmp_path / ".slot"
        slot.write_text(SAMPLE_SLOT)
        import subprocess
        result = subprocess.run(
            [sys.executable, str(Path(__file__).parent.parent / "work-slot" / "plan_manager.py"),
             "advance", str(slot)],
            capture_output=True, text=True,
        )
        assert result.returncode != 0

    def test_set_state_blocks_state_field_on_plan(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(SINGLE_ISSUE_PLAN)
        import subprocess
        result = subprocess.run(
            [sys.executable, str(Path(__file__).parent.parent / "work-slot" / "plan_manager.py"),
             "set-state", str(plan), "key=state", "value=closing:review"],
            capture_output=True, text=True,
        )
        assert result.returncode != 0
        assert "lifecycle" in result.stdout.lower()


PLAN_WITH_EPIC = """\
# Work Plan — issue-469-test

## State
branch: issue-469-test
state: active

## Queue
- [ ] test/repo#469 — Big feature (epic) ← active
  - [ ] test/repo#470 — Subtask 1
  - [ ] test/repo#471 — Subtask 2
"""

PLAN_WITH_CHECKED_ITEM = """\
# Work Plan — issue-42-test

## State
branch: issue-42-test
state: active

## Queue
- [x] test/repo#42 — Done task
- [ ] test/repo#43 — Active task ← active
"""


class TestEpicGuard:
    """Refs #359: epics must not be queued as regular work items."""

    def test_append_rejects_epic_flagged_item(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(SINGLE_ISSUE_PLAN)
        from plan_manager import append_to_queue, QueueItem, IssueRef
        items = [QueueItem(ref=IssueRef("test/repo", 469), title="Big feature", is_epic=True)]
        added = append_to_queue(plan, items)
        assert len(added) == 0

    def test_append_allows_non_epic(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(SINGLE_ISSUE_PLAN)
        from plan_manager import append_to_queue, QueueItem, IssueRef
        items = [QueueItem(ref=IssueRef("test/repo", 99), title="Regular issue")]
        added = append_to_queue(plan, items)
        assert len(added) == 1

    def test_append_mixed_epic_and_regular(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(SINGLE_ISSUE_PLAN)
        from plan_manager import append_to_queue, QueueItem, IssueRef
        items = [
            QueueItem(ref=IssueRef("test/repo", 469), title="Epic", is_epic=True),
            QueueItem(ref=IssueRef("test/repo", 99), title="Regular"),
        ]
        added = append_to_queue(plan, items)
        assert len(added) == 1
        assert added[0].ref.number == 99


class TestUncheckCommand:
    """Refs #360: uncheck command marks queue items as incomplete."""

    def test_uncheck_marks_item_incomplete(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_CHECKED_ITEM)
        from plan_manager import uncheck_item, IssueRef
        result = uncheck_item(plan, IssueRef("test/repo", 42))
        assert result is True
        content = plan.read_text()
        assert "- [ ] test/repo#42" in content

    def test_uncheck_nonexistent_item_returns_false(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_CHECKED_ITEM)
        from plan_manager import uncheck_item, IssueRef
        result = uncheck_item(plan, IssueRef("test/repo", 999))
        assert result is False

    def test_uncheck_already_unchecked_returns_false(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_CHECKED_ITEM)
        from plan_manager import uncheck_item, IssueRef
        result = uncheck_item(plan, IssueRef("test/repo", 43))
        assert result is False

    def test_uncheck_cli(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_CHECKED_ITEM)
        import subprocess
        result = subprocess.run(
            [sys.executable, str(Path(__file__).parent.parent / "work-slot" / "plan_manager.py"),
             "uncheck", str(plan), "issues=test/repo#42",
             "reason=item was not actually completed"],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        assert "UNCHECKED=test/repo#42" in result.stdout
        content = plan.read_text()
        assert "- [ ] test/repo#42" in content


PLAN_WITH_ACTIVE_ITEM = """\
# Work Plan — issue-875-test

## State
branch: issue-875-test
state: active
status: active

## Queue
- [x] test/repo#841 — Completed task
- [ ] test/repo#875 — Active task ← active
- [ ] test/repo#900 — Waiting task
"""


class TestDeactivateCommand:
    """Refs #672: deactivate clears the active marker for queue repair."""

    def test_deactivate_clears_active_marker(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_ACTIVE_ITEM)
        from plan_manager import deactivate, IssueRef
        result = deactivate(plan, IssueRef("test/repo", 875), reason="wrongly active")
        assert result is True
        content = plan.read_text()
        assert "← active" not in content
        assert "- [ ] test/repo#875 — Active task" in content

    def test_deactivate_nonactive_item_returns_false(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_ACTIVE_ITEM)
        from plan_manager import deactivate, IssueRef
        result = deactivate(plan, IssueRef("test/repo", 900), reason="test")
        assert result is False

    def test_deactivate_nonexistent_item_returns_false(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_ACTIVE_ITEM)
        from plan_manager import deactivate, IssueRef
        result = deactivate(plan, IssueRef("test/repo", 999), reason="test")
        assert result is False

    def test_deactivate_requires_reason(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_ACTIVE_ITEM)
        from plan_manager import deactivate, IssueRef
        with pytest.raises(ValueError, match="reason"):
            deactivate(plan, IssueRef("test/repo", 875), reason="")

    def test_deactivate_cli(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_ACTIVE_ITEM)
        result = subprocess.run(
            [sys.executable, str(Path(__file__).parent.parent / "work-slot" / "plan_manager.py"),
             "deactivate", str(plan),
             "ref=test/repo#875", "reason=wrongly active after failed ceremony"],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        assert "DEACTIVATED=test/repo#875" in result.stdout
        assert "REASON=wrongly active" in result.stdout
        content = plan.read_text()
        assert "← active" not in content

    def test_deactivate_cli_requires_reason(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_ACTIVE_ITEM)
        result = subprocess.run(
            [sys.executable, str(Path(__file__).parent.parent / "work-slot" / "plan_manager.py"),
             "deactivate", str(plan), "ref=test/repo#875"],
            capture_output=True, text=True,
        )
        assert result.returncode == 1
        assert "reason is required" in result.stderr.lower()

    def test_uncheck_cli_requires_reason(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_ACTIVE_ITEM)
        result = subprocess.run(
            [sys.executable, str(Path(__file__).parent.parent / "work-slot" / "plan_manager.py"),
             "uncheck", str(plan), "issues=test/repo#841"],
            capture_output=True, text=True,
        )
        assert result.returncode == 1
        assert "reason is required" in result.stderr.lower()

    def test_uncheck_cli_with_reason_succeeds(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_ACTIVE_ITEM)
        result = subprocess.run(
            [sys.executable, str(Path(__file__).parent.parent / "work-slot" / "plan_manager.py"),
             "uncheck", str(plan), "issues=test/repo#841",
             "reason=was not actually completed"],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        assert "UNCHECKED=test/repo#841" in result.stdout
        assert "REASON=was not actually completed" in result.stdout


class TestAppendClearsLanded:
    """Tests for retroactive .landed cleanup in append_to_queue."""

    def test_append_clears_landed_file(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(SINGLE_ISSUE_PLAN)
        slot_dir = tmp_path / "slot-1"
        slot_dir.mkdir()
        (slot_dir / ".landed").write_text("landed_shas=abc\n")
        (slot_dir / ".slot").write_text("state: landed\n")
        plan_manager.append_to_queue(
            plan_file,
            [plan_manager.QueueItem(ref=IssueRef("test/repo", 99), title="New")],
            slot_path=slot_dir,
        )
        assert not (slot_dir / ".landed").exists()

    def test_append_transitions_slot_state(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(SINGLE_ISSUE_PLAN)
        slot_dir = tmp_path / "slot-1"
        slot_dir.mkdir()
        (slot_dir / ".landed").write_text("landed_shas=abc\n")
        (slot_dir / ".slot").write_text("state: landed\n")
        plan_manager.append_to_queue(
            plan_file,
            [plan_manager.QueueItem(ref=IssueRef("test/repo", 99), title="New")],
            slot_path=slot_dir,
        )
        content = (slot_dir / ".slot").read_text()
        assert "state: active" in content

    def test_append_no_slot_path_no_crash(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(SINGLE_ISSUE_PLAN)
        result = plan_manager.append_to_queue(
            plan_file,
            [plan_manager.QueueItem(ref=IssueRef("test/repo", 99), title="New")],
        )
        assert len(result) == 1

    def test_append_slot_path_no_landed_no_crash(self, tmp_path):
        plan_file = tmp_path / ".plan"
        plan_file.write_text(SINGLE_ISSUE_PLAN)
        slot_dir = tmp_path / "slot-1"
        slot_dir.mkdir()
        (slot_dir / ".slot").write_text("state: active\n")
        result = plan_manager.append_to_queue(
            plan_file,
            [plan_manager.QueueItem(ref=IssueRef("test/repo", 99), title="New")],
            slot_path=slot_dir,
        )
        assert len(result) == 1


PLAN_WITH_WRONGLY_CHECKED = """\
# Work Plan — issue-42-test

## State
branch: issue-43-next
state: active

## Queue
- [x] test/repo#42 — Done task
- [ ] test/repo#43 — Active task ← active
"""

PLAN_WITH_DONE_BRANCH = """\
# Work Plan — issue-42-test

## State
branch: issue-43-next
state: active

## Queue
- [ ] test/repo#42 — Done task ← done on issue-42-fix
- [ ] test/repo#43 — Active task ← active
"""


class TestAnnotateDone:
    """Refs #642: annotate-done retroactively marks items with their branch."""

    def test_annotate_checked_item(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_WRONGLY_CHECKED)
        result = plan_manager.annotate_done(
            plan, IssueRef("test/repo", 42), "issue-42-fix")
        assert result["unchecked"] is True
        assert result["ref"] == IssueRef("test/repo", 42)
        assert result["branch"] == "issue-42-fix"
        content = plan.read_text()
        assert "- [ ] test/repo#42 — Done task ← done on issue-42-fix" in content
        assert "[x]" not in content

    def test_annotate_unchecked_item(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_WRONGLY_CHECKED.replace("[x]", "[ ]"))
        result = plan_manager.annotate_done(
            plan, IssueRef("test/repo", 42), "issue-42-fix")
        assert result["unchecked"] is False
        content = plan.read_text()
        assert "- [ ] test/repo#42 — Done task ← done on issue-42-fix" in content

    def test_annotate_nonexistent_ref_raises(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_WRONGLY_CHECKED)
        with pytest.raises(ValueError, match="not found"):
            plan_manager.annotate_done(
                plan, IssueRef("test/repo", 999), "some-branch")

    def test_annotate_already_done_on_branch_raises(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_DONE_BRANCH)
        with pytest.raises(ValueError, match="already done on"):
            plan_manager.annotate_done(
                plan, IssueRef("test/repo", 42), "issue-42-other")

    def test_annotate_active_item_raises(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_WRONGLY_CHECKED)
        with pytest.raises(ValueError, match="active"):
            plan_manager.annotate_done(
                plan, IssueRef("test/repo", 43), "some-branch")

    def test_annotate_epic_item_raises(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text("""\
# Work Plan — test

## State
state: active

## Queue
- [ ] test/repo#50 — Profiles (epic)
  - [ ] test/repo#51 — Sub task ← active
""")
        with pytest.raises(ValueError, match="epic"):
            plan_manager.annotate_done(
                plan, IssueRef("test/repo", 50), "some-branch")

    def test_annotate_done_cli(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_WRONGLY_CHECKED)
        result = subprocess.run(
            [sys.executable,
             str(Path(__file__).parent.parent / "work-slot" / "plan_manager.py"),
             "annotate-done", str(plan),
             "ref=test/repo#42", "branch=issue-42-fix"],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        assert "ANNOTATED=test/repo#42" in result.stdout
        assert "BRANCH=issue-42-fix" in result.stdout
        assert "UNCHECKED=yes" in result.stdout
        content = plan.read_text()
        assert "← done on issue-42-fix" in content

    def test_annotate_done_cli_missing_ref(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_WRONGLY_CHECKED)
        result = subprocess.run(
            [sys.executable,
             str(Path(__file__).parent.parent / "work-slot" / "plan_manager.py"),
             "annotate-done", str(plan),
             "branch=issue-42-fix"],
            capture_output=True, text=True,
        )
        assert result.returncode == 1

    def test_annotate_done_cli_missing_branch(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PLAN_WITH_WRONGLY_CHECKED)
        result = subprocess.run(
            [sys.executable,
             str(Path(__file__).parent.parent / "work-slot" / "plan_manager.py"),
             "annotate-done", str(plan),
             "ref=test/repo#42"],
            capture_output=True, text=True,
        )
        assert result.returncode == 1


class TestSetScale:
    def test_set_scale_preserves_epic_structure(self, tmp_path):
        """set-scale must not lose epic structure."""
        plan = tmp_path / ".plan"
        plan.write_text("""\
# Work Plan — test

## Queue
- [ ] test/repo#10 — Epic item (epic)
  - [ ] test/repo#11 — Child one (S/Low) ← active
  - [ ] test/repo#12 — Child two

## State
branch: test
issue-repo: test/repo
status: active
covers: 10
""")
        result = subprocess.run(
            [sys.executable,
             str(Path(__file__).parent.parent / "work-slot" / "plan_manager.py"),
             "set-scale", str(plan),
             "ref=test/repo#11", "scale=M", "complexity=High"],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        assert "SCALE=M" in result.stdout
        assert "COMPLEXITY=High" in result.stdout

        tree = plan_manager.parse_plan(plan)
        leaves = plan_manager.flatten_leaves(tree)
        child = next(l for l in leaves if l.ref.number == 11)
        assert child.scale == "M"
        assert child.complexity == "High"

        # Epic structure preserved
        assert len(tree.queue) == 1
        assert tree.queue[0].is_epic
        assert len(tree.queue[0].children) == 2

    def test_set_scale_flat_item(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text("""\
# Work Plan — test

## Queue
- [ ] test/repo#42 — Some task (S/Low) ← active

## State
branch: test
issue-repo: test/repo
status: active
covers: 42
""")
        result = subprocess.run(
            [sys.executable,
             str(Path(__file__).parent.parent / "work-slot" / "plan_manager.py"),
             "set-scale", str(plan),
             "ref=test/repo#42", "scale=XL", "complexity=Med"],
            capture_output=True, text=True,
        )
        assert result.returncode == 0
        tree = plan_manager.parse_plan(plan)
        assert tree.queue[0].scale == "XL"
        assert tree.queue[0].complexity == "Med"

    def test_set_scale_not_found(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text("""\
# Work Plan — test

## Queue
- [ ] test/repo#42 — Some task ← active

## State
branch: test
issue-repo: test/repo
status: active
covers: 42
""")
        result = subprocess.run(
            [sys.executable,
             str(Path(__file__).parent.parent / "work-slot" / "plan_manager.py"),
             "set-scale", str(plan),
             "ref=test/repo#999", "scale=M"],
            capture_output=True, text=True,
        )
        assert result.returncode == 1
        assert "not_found" in result.stdout


class TestPhaseHeaders:
    """#656: optional phase headers in the queue — informative grouping."""

    def test_parse_reads_phase_from_headers(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PHASE_PLAN)
        tree = plan_manager.parse_plan(plan)
        items = tree.queue
        assert items[0].phase == "Phase 1: Foundation"
        assert items[1].phase == "Phase 1: Foundation"
        assert items[2].phase == "Phase 2: Integration"
        assert items[3].phase == "Phase 2: Integration"

    def test_round_trip_preserves_phases(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PHASE_PLAN)
        tree = plan_manager.parse_plan(plan)
        plan_manager.rewrite_plan(plan, tree)
        tree2 = plan_manager.parse_plan(plan)
        assert [i.phase for i in tree2.queue] == [i.phase for i in tree.queue]

    def test_round_trip_emits_phase_headers(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PHASE_PLAN)
        tree = plan_manager.parse_plan(plan)
        plan_manager.rewrite_plan(plan, tree)
        content = plan.read_text()
        assert "### Phase 1: Foundation" in content
        assert "### Phase 2: Integration" in content

    def test_items_without_phase_have_empty_phase(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(SINGLE_ISSUE_PLAN)
        tree = plan_manager.parse_plan(plan)
        assert tree.queue[0].phase == ""

    def test_mark_done_preserves_phase(self, tmp_path):
        plan = tmp_path / ".plan"
        plan.write_text(PHASE_PLAN)
        tree = plan_manager.parse_plan(plan)
        plan_manager._mark_completed(tree.queue, IssueRef("test/repo", 3))
        plan_manager.rewrite_plan(plan, tree)
        tree2 = plan_manager.parse_plan(plan)
        assert tree2.queue[2].phase == "Phase 2: Integration"
        assert tree2.queue[2].completed is True
