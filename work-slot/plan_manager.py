"""
plan_manager.py — .plan tree parser, writer, flatten, detect, advance.

The .plan file is the universal issue queue for the unified work lifecycle.
It replaces .epic as the source of truth for issue iteration order.
"""

import json
import re
import subprocess
import sys as _sys
from dataclasses import dataclass, field
from pathlib import Path

VALID_STATUSES = frozenset({"idle", "scaffolded", "active", "transitioning", "paused", "drained"})


def _validate_status(status: str) -> None:
    if status not in VALID_STATUSES:
        raise ValueError(f"invalid status '{status}'; valid: {sorted(VALID_STATUSES)}")


@dataclass(frozen=True)
class IssueRef:
    repo: str
    number: int

    def __post_init__(self):
        if not self.repo or '/' not in self.repo:
            raise ValueError(
                f"IssueRef requires repo-qualified format, "
                f"got repo='{self.repo}'"
            )
        object.__setattr__(self, 'repo', self.repo.lower())

    def __str__(self) -> str:
        return f"{self.repo}#{self.number}"

    @classmethod
    def parse(cls, s: str) -> 'IssueRef':
        m = re.match(r'^([A-Za-z0-9._-]+/[A-Za-z0-9._-]+)#(\d+)$', s)
        if not m:
            raise ValueError(
                f"Invalid issue reference '{s}' — must be owner/repo#N"
            )
        return cls(m.group(1), int(m.group(2)))


@dataclass
class TaskItem:
    name: str
    batch: str
    done: bool = False


@dataclass
class QueueItem:
    ref: IssueRef
    title: str
    completed: bool = False
    active: bool = False
    is_epic: bool = False
    children: list['QueueItem'] = field(default_factory=list)
    batch: str | None = None
    tasks: list[TaskItem] = field(default_factory=list)
    # Done but not closed: finished on this branch, close ceremony not yet run.
    done_branch: str = ""
    # Its branch starts from the base branch, not stacked on the item before it.
    from_main: bool = False
    scale: str = ""
    complexity: str = ""
    phase: str = ""


@dataclass
class DeferredItem:
    title: str
    scale: str
    complexity: str
    repos: list[str]
    completed: bool = False
    reason: str = ""


@dataclass
class PlanTree:
    heading: str
    queue: list[QueueItem]
    current_issue: IssueRef | None
    started: str
    last_wrap: str | None = None
    deferred: list[DeferredItem] = field(default_factory=list)
    state: dict[str, str] = field(default_factory=dict)
    deferred_raw: list[str] = field(default_factory=list)
    extra_sections: list[str] = field(default_factory=list)


@dataclass
class LeafItem:
    ref: IssueRef
    title: str
    completed: bool
    active: bool
    parent_epic: IssueRef | None
    batch: str | None
    done_branch: str = ""
    from_main: bool = False
    scale: str = ""
    complexity: str = ""


@dataclass
class AdvanceResult:
    completed: IssueRef
    next_issue: IssueRef | None
    next_title: str | None = None
    batch_complete: bool = False
    epic_complete: bool = False
    safe_exit: bool = False
    has_deferred: bool = False


_ITEM_RE = re.compile(
    r'^(\s*)- \[([ x])\] (?:([A-Za-z0-9._-]+/[A-Za-z0-9._-]+))?#(\d+)\s*—\s*(.+?)(?:\s*\(epic\))?(?:\s*(?:←|<-)\s*(?:active|done on \S+))?$'
)
_EPIC_MARKER_RE = re.compile(r'\(epic\)')
_ACTIVE_MARKER_RE = re.compile(r'(?:←|<-)\s*active')
_DONE_MARKER_RE = re.compile(r'(?:←|<-)\s*done on (\S+)')
_FROM_MAIN_MARKER_RE = re.compile(r'\s*\(from main\)')
_SCALE_MARKER_RE = re.compile(r'\s*\((XS|S|M|L|XL)/(Low|Med|High)\)')
_BATCH_RE = re.compile(r'^(\s*)###\s*(Batch\s+\d+\s*—\s*.+?)(?:\s*(?:←|<-)\s*current)?$')
_DEFERRED_RE = re.compile(
    r'^- \[([ x])\]\s+(.+?)\s+\((\w+)\s*/\s*(\w+)\)\s+\[([^\]]*)\](?:\s+—\s+(.+))?$'
)
_TASK_BATCH_RE = re.compile(r'^\s*- \[([ x])\]\s*Batch\s+\d+:\s*(.+)')
_TASK_ITEM_RE = re.compile(r'^\s*- \[([ x])\]\s*Task\s+\d+:\s*(.+)')
_CURRENT_RE = re.compile(r'^Current:\s*(?:([A-Za-z0-9._-]+/[A-Za-z0-9._-]+)#)?(\d+)')
_STARTED_RE = re.compile(r'^Started:\s*(.+)')
_LAST_WRAP_RE = re.compile(r'^Last wrap:\s*(.+)')


def _read_plan_state(plan_path: Path) -> dict[str, str]:
    """Read ## State section key-values from unified .plan."""
    fields: dict[str, str] = {}
    in_state = False
    for line in plan_path.read_text().splitlines():
        if line.strip() == "## State":
            in_state = True
            continue
        if line.startswith("## "):
            in_state = False
            continue
        if in_state and ':' in line:
            k, _, v = line.partition(':')
            fields[k.strip()] = v.strip()
    if not fields:
        for line in plan_path.read_text().splitlines():
            if ':' in line:
                k, _, v = line.partition(':')
                fields[k.strip()] = v.strip()
    return fields


def _emit_issue_events(plan_path: Path, repo_path: str,
                       completed: IssueRef,
                       next_issue: IssueRef | None) -> None:
    try:
        _scripts_dir = str(Path(__file__).resolve().parent.parent / "scripts")
        if _scripts_dir not in _sys.path:
            _sys.path.insert(0, _scripts_dir)
        import worklog

        fields = _read_plan_state(plan_path)
        branch = fields.get("branch", "")
        if not branch:
            return

        conn = worklog.connect()
        worklog.record_issue_complete(conn, branch, repo_path,
                                      completed.number, completed.repo)
        if next_issue is not None:
            worklog.record_issue_activate(conn, branch, repo_path,
                                          next_issue.number, next_issue.repo)
        conn.close()
    except Exception as e:
        print(f"WARN=worklog_error detail={e}")


def _indent_level(line: str) -> int:
    return len(line) - len(line.lstrip())



def parse_plan(plan_path: Path) -> PlanTree:
    if not plan_path.exists():
        _project_dir = str(Path(__file__).resolve().parent.parent / "project")
        if _project_dir not in _sys.path:
            _sys.path.insert(0, _project_dir)
        from queue_path import follow_moved_plan
        plan_path = follow_moved_plan(plan_path)
    return parse_plan_text(plan_path.read_text())


def parse_plan_text(content: str) -> PlanTree:
    lines = content.splitlines()

    heading = ""
    queue_lines: list[str] = []
    deferred_lines: list[str] = []
    state_dict: dict[str, str] = {}
    current_issue = None
    started = ""
    last_wrap = None
    in_state = False
    in_queue = False
    in_deferred = False
    in_session = False
    pre_section = True
    in_extra = False
    extra_lines: list[str] = []

    for line in lines:
        if line.startswith("# Work Plan"):
            heading = line[2:].strip()
            continue
        if line.strip() == "## State":
            in_state = True
            in_queue = False
            in_deferred = False
            in_session = False
            pre_section = False
            in_extra = False
            continue
        if line.strip() == "## Queue":
            in_state = False
            in_queue = True
            in_deferred = False
            in_session = False
            pre_section = False
            in_extra = False
            continue
        if line.strip() == "## Deferred":
            in_state = False
            in_queue = False
            in_deferred = True
            in_session = False
            pre_section = False
            in_extra = False
            continue
        if line.strip() == "## Session State":
            in_state = False
            in_queue = False
            in_deferred = False
            in_session = True
            pre_section = False
            in_extra = False
            continue
        if line.startswith("## "):
            in_state = False
            in_queue = False
            in_deferred = False
            in_session = False
            pre_section = False
            in_extra = True
            extra_lines.append(line.rstrip())
            continue

        if in_extra:
            extra_lines.append(line.rstrip())
            continue

        if in_state:
            stripped = line.strip()
            if ':' in stripped:
                k, _, v = stripped.partition(':')
                state_dict[k.strip()] = v.strip()

        if in_session:
            stripped = line.strip()
            m = _CURRENT_RE.match(stripped)
            if m:
                repo_str = m.group(1) or ""
                num = int(m.group(2))
                if repo_str:
                    current_issue = IssueRef(repo_str, num)
                else:
                    current_issue = None
            m = _STARTED_RE.match(stripped)
            if m:
                started = m.group(1).strip()
            m = _LAST_WRAP_RE.match(stripped)
            if m:
                last_wrap = m.group(1).strip()

        if pre_section or in_queue:
            queue_lines.append(line)
        if in_deferred:
            deferred_lines.append(line)

    queue = _parse_queue_lines(queue_lines)
    deferred = _parse_deferred_lines(deferred_lines)
    deferred_raw = _unparsed_deferred_lines(deferred_lines)
    while extra_lines and not extra_lines[-1]:
        extra_lines.pop()

    if state_dict and not started:
        started = state_dict.get("date", "")
    if state_dict and not last_wrap:
        last_wrap = state_dict.get("last-wrap") or None

    return PlanTree(heading=heading, queue=queue, current_issue=current_issue,
                    started=started, last_wrap=last_wrap, deferred=deferred,
                    state=state_dict, deferred_raw=deferred_raw,
                    extra_sections=extra_lines)


_PHASE_RE = re.compile(r"^###\s+(.+)")


def _parse_queue_lines(lines: list[str]) -> list[QueueItem]:
    items: list[QueueItem] = []
    i = 0
    current_batch = None
    current_phase = ""
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if not stripped or stripped.startswith("("):
            i += 1
            continue

        phase_m = _PHASE_RE.match(stripped)
        if phase_m and not line.startswith("  "):
            current_phase = phase_m.group(1).strip()
            i += 1
            continue

        batch_m = _BATCH_RE.match(line)
        if batch_m:
            current_batch = batch_m.group(2).strip()
            i += 1
            continue

        item_m = _ITEM_RE.match(line)
        if item_m:
            indent = len(item_m.group(1))
            completed = item_m.group(2) == "x"
            repo = item_m.group(3)
            if not repo:
                raise ValueError(
                    f"Bare issue number in queue line: '{line.strip()}' "
                    f"— must be owner/repo#N format"
                )
            ref = IssueRef(repo, int(item_m.group(4)))
            title_raw = item_m.group(5).strip()
            title = _EPIC_MARKER_RE.sub("", title_raw).strip()
            title = _ACTIVE_MARKER_RE.sub("", title).strip()
            title = _DONE_MARKER_RE.sub("", title).strip()
            from_main = bool(_FROM_MAIN_MARKER_RE.search(title))
            title = _FROM_MAIN_MARKER_RE.sub("", title).strip()
            scale_m = _SCALE_MARKER_RE.search(title)
            scale = scale_m.group(1) if scale_m else ""
            complexity = scale_m.group(2) if scale_m else ""
            if scale_m:
                title = title[:scale_m.start()] + title[scale_m.end():]
                title = title.strip()
            is_epic = bool(_EPIC_MARKER_RE.search(item_m.group(0)))
            active = bool(_ACTIVE_MARKER_RE.search(item_m.group(0)))
            done_m = _DONE_MARKER_RE.search(item_m.group(0))

            item = QueueItem(
                ref=ref,
                title=title,
                completed=completed,
                active=active,
                is_epic=is_epic,
                batch=current_batch,
                done_branch=done_m.group(1) if done_m else "",
                from_main=from_main,
                scale=scale,
                complexity=complexity,
                phase=current_phase,
            )

            if is_epic:
                child_lines = []
                j = i + 1
                while j < len(lines):
                    next_line = lines[j]
                    if not next_line.strip():
                        j += 1
                        continue
                    next_indent = _indent_level(next_line)
                    if next_indent <= indent and _ITEM_RE.match(next_line):
                        break
                    if next_indent <= indent and not _BATCH_RE.match(next_line):
                        break
                    child_lines.append(next_line)
                    j += 1

                item.children = _parse_queue_lines(child_lines)
                if not current_batch:
                    for child in item.children:
                        if child.batch:
                            break
                i = j
            else:
                j = i + 1
                task_batch = ""
                while j < len(lines):
                    next_line = lines[j]
                    if not next_line.strip():
                        j += 1
                        continue
                    next_indent = _indent_level(next_line)
                    if next_indent <= indent:
                        break
                    bm = _TASK_BATCH_RE.match(next_line)
                    if bm:
                        task_batch = bm.group(2).strip()
                        j += 1
                        continue
                    tm = _TASK_ITEM_RE.match(next_line)
                    if tm:
                        item.tasks.append(TaskItem(
                            name=tm.group(2).strip(),
                            batch=task_batch,
                            done=tm.group(1) == "x",
                        ))
                        j += 1
                        continue
                    break
                i = j if item.tasks else i + 1

            items.append(item)
        else:
            i += 1

    return items


def _parse_deferred_lines(lines: list[str]) -> list[DeferredItem]:
    items: list[DeferredItem] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        m = _DEFERRED_RE.match(stripped)
        if m:
            completed = m.group(1) == "x"
            title = m.group(2).strip()
            scale = m.group(3).strip()
            complexity = m.group(4).strip()
            repos = [r.strip() for r in m.group(5).split(",") if r.strip()]
            reason = (m.group(6) or "").strip()
            items.append(DeferredItem(title, scale, complexity, repos, completed, reason))
    return items


def _unparsed_deferred_lines(lines: list[str]) -> list[str]:
    """Deferred-section lines that are not recognised items; kept verbatim across a rewrite."""
    return [line.rstrip() for line in lines
            if line.strip() and not _DEFERRED_RE.match(line.strip())]


def flatten_leaves(tree: PlanTree) -> list[LeafItem]:
    result: list[LeafItem] = []
    _flatten_items(tree.queue, result, parent_epic=None)
    return result


def _flatten_items(items: list[QueueItem], result: list[LeafItem],
                   parent_epic: IssueRef | None) -> None:
    for item in items:
        if item.is_epic and item.children:
            _flatten_items(item.children, result, parent_epic=item.ref)
        else:
            result.append(LeafItem(
                ref=item.ref,
                title=item.title,
                completed=item.completed,
                active=item.active,
                parent_epic=parent_epic,
                batch=item.batch,
                done_branch=item.done_branch,
                from_main=item.from_main,
                scale=item.scale,
                complexity=item.complexity,
            ))


def rewrite_plan(plan_path: Path, tree: PlanTree) -> None:
    status = tree.state.get("status", "")
    if status:
        _validate_status(status)
    content = build_plan_content(
        re.sub(r"^(?:Work Plan\s*—\s*)+", "", tree.heading).strip(),
        tree.queue,
        tree.started,
        last_wrap=tree.last_wrap,
        deferred=tree.deferred,
        state=tree.state,
        deferred_raw=tree.deferred_raw,
        extra_sections=tree.extra_sections,
    )
    _project_dir = str(Path(__file__).resolve().parent.parent / "project")
    if _project_dir not in _sys.path:
        _sys.path.insert(0, _project_dir)
    from plan_io import write_plan
    from queue_path import follow_moved_plan
    write_plan(follow_moved_plan(plan_path), content)


def build_plan_content(branch_slug: str, items: list[QueueItem], date: str,
                       last_wrap: str | None = None,
                       deferred: list[DeferredItem] | None = None,
                       state: dict[str, str] | None = None,
                       deferred_raw: list[str] | None = None,
                       extra_sections: list[str] | None = None) -> str:
    lines = [f"# Work Plan — {branch_slug}".rstrip()]

    if state:
        lines.append("")
        lines.append("## State")
        for k, v in state.items():
            lines.append(f"{k}: {v}")

    lines.extend(["", "## Queue"])

    if not items:
        lines.append("(empty — issues created during design)")
    else:
        last_phase = ""
        for item in items:
            if item.phase != last_phase:
                if item.phase:
                    lines.append(f"\n### {item.phase}")
                last_phase = item.phase
            _write_item(item, lines, indent=0)

    if deferred or deferred_raw:
        lines.append("")
        lines.append("## Deferred")
        for d in deferred or []:
            check = "x" if d.completed else " "
            repos_str = ", ".join(d.repos)
            reason_suffix = f" — {d.reason}" if d.reason else ""
            lines.append(f"- [{check}] {d.title} ({d.scale} / {d.complexity}) [{repos_str}]{reason_suffix}")
        lines.extend(deferred_raw or [])

    if not state:
        lines.append("")
        lines.append("## State")
        lines.append(f"branch: {branch_slug}")
        lines.append("state: active")
        active_leaf = _find_active_leaf(items)
        if active_leaf:
            lines.append(f"issue-repo: {active_leaf.ref.repo}")
            lines.append(f"covers: {active_leaf.ref}")
            lines.append(f"Current: {active_leaf.ref} — {active_leaf.title}")
        else:
            lines.append("Current: none")
        lines.append(f"date: {date}")
        if last_wrap:
            lines.append(f"Last wrap: {last_wrap}")

    if extra_sections:
        lines.append("")
        lines.extend(extra_sections)

    lines.append("")
    return "\n".join(lines)


def _write_item(item: QueueItem, lines: list[str], indent: int) -> None:
    prefix = "  " * indent
    check = "x" if item.completed else " "
    epic_marker = " (epic)" if item.is_epic else ""
    active_marker = " ← active" if item.active else ""
    if item.done_branch and not item.active:
        active_marker = f" ← done on {item.done_branch}"
    scale_str = f" ({item.scale}/{item.complexity})" if item.scale else ""
    base_marker = " (from main)" if item.from_main else ""
    lines.append(f"{prefix}- [{check}] {item.ref} — {item.title}{scale_str}{base_marker}{epic_marker}{active_marker}")

    if item.is_epic and item.children:
        current_batch = None
        for child in item.children:
            if child.batch and child.batch != current_batch:
                current_batch = child.batch
                batch_marker = ""
                if any(c.active for c in item.children if c.batch == current_batch):
                    batch_marker = " ← current"
                elif not any(c.active for c in item.children) and not all(c.completed for c in item.children if c.batch == current_batch):
                    first_uncompleted_batch = None
                    for c2 in item.children:
                        if not c2.completed and c2.batch:
                            first_uncompleted_batch = c2.batch
                            break
                    if current_batch == first_uncompleted_batch:
                        batch_marker = " ← current"
                lines.append(f"{prefix}  ### {current_batch}{batch_marker}")
            _write_item(child, lines, indent + 1)

    if item.tasks and not item.completed:
        _write_tasks(item.tasks, lines, indent + 1)


def _write_tasks(tasks: list[TaskItem], lines: list[str], indent: int) -> None:
    prefix = "  " * indent
    current_batch = None
    batch_num = 0
    task_num = 0
    for task in tasks:
        if task.batch != current_batch:
            current_batch = task.batch
            batch_num += 1
            batch_check = "x" if all(t.done for t in tasks if t.batch == current_batch) else " "
            lines.append(f"{prefix}- [{batch_check}] Batch {batch_num}: {current_batch}")
        task_num += 1
        task_check = "x" if task.done else " "
        lines.append(f"{prefix}  - [{task_check}] Task {task_num}: {task.name}")


def _find_active_leaf(items: list[QueueItem]) -> QueueItem | None:
    for item in items:
        if item.active and not item.is_epic:
            return item
        if item.is_epic and item.children:
            found = _find_active_leaf(item.children)
            if found:
                return found
    return None


class NoQueueFile(Exception):
    pass



def advance(plan_path: Path,
            repo_path: str | None = None) -> AdvanceResult:
    tree = parse_plan(plan_path)
    leaves = flatten_leaves(tree)

    active_idx = None
    for i, leaf in enumerate(leaves):
        if leaf.active:
            active_idx = i
            break

    if active_idx is None:
        return AdvanceResult(
            completed=IssueRef("_/none", 0), next_issue=None,
            epic_complete=True, has_deferred=len(tree.deferred) > 0,
        )

    completed_leaf = leaves[active_idx]

    _mark_completed(tree.queue, completed_leaf.ref)
    _mark_parent_epics_if_done(tree.queue)

    next_leaf = _next_open_leaf(leaves, active_idx)
    if next_leaf:
        _mark_active(tree.queue, next_leaf.ref)

    batch_complete = False
    safe_exit = False
    if completed_leaf.batch and next_leaf:
        if next_leaf.batch != completed_leaf.batch:
            batch_complete = True
            safe_exit = True
    if completed_leaf.batch and not next_leaf:
        batch_complete = True
        safe_exit = True

    epic_complete = next_leaf is None
    has_deferred = epic_complete and len(tree.deferred) > 0

    tree.current_issue = next_leaf.ref if next_leaf else None
    if next_leaf:
        tree.state["branch"] = ""
    else:
        tree.state["branch"] = ""
        tree.state["status"] = "drained"
    rewrite_plan(plan_path, tree)

    _close_github_issue(completed_leaf.ref)

    if repo_path:
        try:
            _emit_issue_events(
                plan_path, repo_path,
                completed_leaf.ref,
                next_leaf.ref if next_leaf else None,
            )
        except Exception as e:
            print(f"WARN=worklog_error detail={e}")

    return AdvanceResult(
        completed=completed_leaf.ref,
        next_issue=next_leaf.ref if next_leaf else None,
        next_title=next_leaf.title if next_leaf else None,
        batch_complete=batch_complete,
        epic_complete=epic_complete,
        safe_exit=safe_exit,
        has_deferred=has_deferred,
    )


def _next_open_leaf(leaves: list[LeafItem], after: int) -> LeafItem | None:
    """The next item that is neither closed nor done-awaiting-close."""
    for leaf in leaves[after + 1:]:
        if not leaf.completed and not leaf.done_branch:
            return leaf
    return None


class MarkDoneError(Exception):
    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code


def _verify_branch_exists(repo_path: str, branch: str, ref: IssueRef) -> None:
    result = subprocess.run(["git", "-C", repo_path, "rev-parse", "--verify",
                             f"refs/heads/{branch}"],
                            capture_output=True, text=True)
    if result.returncode != 0:
        raise MarkDoneError(
            "branch_not_found",
            f"branch {branch} does not exist in {repo_path}; "
            f"refusing to mark {ref} done on a nonexistent branch")


def _reject_stamped_branch(repo_path: str, branch: str, ref: IssueRef) -> None:
    result = subprocess.run(["git", "-C", repo_path, "log", "-1", "--format=%s", branch],
                            capture_output=True, text=True)
    if result.returncode == 0 and result.stdout.strip().startswith("chore: branch closed"):
        raise MarkDoneError(
            "branch_stamped",
            f"branch {branch} is stamped closed; "
            f"refusing to mark {ref} done on a closed branch")


def _set_done(items: list[QueueItem], ref: IssueRef, branch: str) -> bool:
    for item in items:
        if item.ref == ref and not item.is_epic:
            item.active = False
            item.done_branch = branch
            return True
        if item.is_epic and item.children and _set_done(item.children, ref, branch):
            return True
    return False


class ActivateError(Exception):
    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code


def activate(plan_path: Path, ref: str = "") -> dict:
    """Make an open item the active one: `ref`, or the first open item.

    Used when the queue has open items but none is active. It never displaces
    an active item, and never reopens one that is closed or done on a branch.
    """
    tree = parse_plan(plan_path)
    leaves = flatten_leaves(tree)
    current = next((leaf for leaf in leaves if leaf.active), None)
    if ref:
        wanted = IssueRef.parse(ref)
        target = next((leaf for leaf in leaves if leaf.ref == wanted), None)
        if target is None:
            raise ActivateError("not_in_queue", f"{ref} is not in the queue")
        if target.completed or target.done_branch:
            raise ActivateError("not_open", f"{ref} is closed or already done on a branch")
    else:
        target = next((leaf for leaf in leaves
                       if not leaf.completed and not leaf.done_branch), None)
        if target is None:
            raise ActivateError("no_open_item", "the queue has no open item to activate")
    if current is not None and current.ref != target.ref:
        raise ActivateError(
            "another_item_active",
            f"{current.ref} is active; finish it with `work next` before activating {target.ref}")
    already = current is not None
    if not already:
        _mark_active(tree.queue, target.ref)
        tree.current_issue = target.ref
        tree.state["covers"] = str(target.ref)
        if tree.state.get("status") in ("drained", "idle", ""):
            tree.state["status"] = "active"
        rewrite_plan(plan_path, tree)
    return {"ref": target.ref, "title": target.title, "already": already}


def _run_gh_issue_close(cmd, **kwargs):
    """Run a gh issue close command. Separated for testability."""
    return subprocess.run(cmd, **kwargs)


def _close_github_issue(ref: 'IssueRef') -> dict:
    """Close a GitHub issue via gh CLI. Never raises — warns on failure."""
    try:
        result = _run_gh_issue_close(
            ["gh", "issue", "close", "--repo", ref.repo,
             "--reason", "completed", str(ref.number)],
            capture_output=True, text=True, timeout=30,
        )
        if result.returncode == 0:
            return {"gh_closed": True}
        detail = (result.stderr or result.stdout).strip()[:200]
        return {"gh_closed": False, "gh_close_warn": detail}
    except FileNotFoundError:
        return {"gh_closed": False, "gh_close_warn": "gh not installed"}
    except subprocess.TimeoutExpired:
        return {"gh_closed": False, "gh_close_warn": "timeout"}


def mark_done(plan_path: Path, branch: str = "", on_main: bool = False,
              repo_path: str | None = None) -> dict:
    """Mark the active item done on its branch, close the GitHub issue, and activate the next.

    The GitHub issue is closed immediately via `gh issue close`. Failure to
    close warns but never fails the operation.

    When `on_main=True`, the item is completed directly (checked [x]) without
    recording a done_branch — the work is already on the base branch and there
    is nothing to land.

    When `repo_path` is given, validates that the branch exists in git and is
    not stamped closed before recording it as the done_branch.
    """
    tree = parse_plan(plan_path)
    leaves = flatten_leaves(tree)
    active_idx = next((i for i, leaf in enumerate(leaves) if leaf.active), None)
    if active_idx is None:
        item_summary = "; ".join(
            f"{l.ref}({'done' if l.done_branch else 'closed' if l.completed else 'open'})"
            for l in leaves[:5])
        raise MarkDoneError(
            "no_active_issue",
            f"the queue has no active item to mark done "
            f"(plan={plan_path}, items={len(leaves)}: {item_summary})")

    done_leaf = leaves[active_idx]

    def _settle(tree, next_leaf, leaves, active_idx):
        if next_leaf:
            _mark_active(tree.queue, next_leaf.ref)
        tree.current_issue = next_leaf.ref if next_leaf else None
        tree.state["branch"] = ""
        if not next_leaf:
            tree.state["status"] = "drained"
        if "covers" in tree.state or next_leaf:
            tree.state["covers"] = str(next_leaf.ref) if next_leaf else ""

    if on_main:
        _mark_completed(tree.queue, done_leaf.ref)
        next_leaf = _next_open_leaf(leaves, active_idx)
        _settle(tree, next_leaf, leaves, active_idx)
        rewrite_plan(plan_path, tree)
        gh = _close_github_issue(done_leaf.ref)
        pending = sum(1 for leaf in flatten_leaves(parse_plan(plan_path)) if leaf.done_branch)
        return {"done": done_leaf.ref, "branch": "",
                "next": next_leaf.ref if next_leaf else None,
                "next_title": next_leaf.title if next_leaf else "",
                "pending": pending, **gh}

    branch = branch or tree.state.get("branch", "")
    if not branch:
        raise MarkDoneError(
            "no_branch", "the queue names no branch for the active item; pass branch=<name>")

    state_branch = tree.state.get("branch", "")
    if not state_branch and branch:
        raise MarkDoneError(
            "item_not_started",
            f"the active item {done_leaf.ref} has no branch in state — "
            f"it was never started; refusing to mark it done on {branch}")
    if repo_path:
        _verify_branch_exists(repo_path, branch, done_leaf.ref)
        _reject_stamped_branch(repo_path, branch, done_leaf.ref)
    _set_done(tree.queue, done_leaf.ref, branch)
    next_leaf = _next_open_leaf(leaves, active_idx)
    _settle(tree, next_leaf, leaves, active_idx)
    rewrite_plan(plan_path, tree)

    gh = _close_github_issue(done_leaf.ref)
    pending = sum(1 for leaf in flatten_leaves(parse_plan(plan_path)) if leaf.done_branch)
    return {"done": done_leaf.ref, "branch": branch,
            "next": next_leaf.ref if next_leaf else None,
            "next_title": next_leaf.title if next_leaf else "",
            "pending": pending, **gh}


def _remove_ref(items: list[QueueItem], ref: IssueRef) -> bool:
    for i, item in enumerate(items):
        if item.ref == ref and not item.is_epic:
            items.pop(i)
            return True
        if item.is_epic and item.children and _remove_ref(item.children, ref):
            return True
    return False


def skip_active(plan_path: Path) -> dict:
    """Skip the active item: deactivate it in place and activate the next one.

    The item stays in its queue position — next time through the queue it will
    be encountered again.  Used when an item isn't ready but shouldn't be
    removed or moved.
    """
    tree = parse_plan(plan_path)
    active = _find_active_leaf(tree.queue)
    if not active:
        raise MarkDoneError("no_active_issue", "no active item to skip")
    ref = active.ref
    active.active = False
    leaves = flatten_leaves(tree)
    next_leaf = next((l for l in leaves if not l.completed and not l.done_branch
                      and not l.active and l.ref != ref), None)
    if next_leaf:
        _mark_active(tree.queue, next_leaf.ref)
    tree.current_issue = next_leaf.ref if next_leaf else None
    tree.state["branch"] = ""
    tree.state["covers"] = str(next_leaf.ref) if next_leaf else ""
    rewrite_plan(plan_path, tree)
    return {"skipped": str(ref), "next": str(next_leaf.ref) if next_leaf else ""}


def defer_active(plan_path: Path, reason: str = "") -> dict:
    """Defer the active item: remove from queue, add to deferred, activate next."""
    tree = parse_plan(plan_path)
    active = _find_active_leaf(tree.queue)
    if not active:
        raise MarkDoneError("no_active_issue", "no active item to defer")
    ref = active.ref
    title = active.title
    scale = getattr(active, "scale", "") or "M"
    complexity = getattr(active, "complexity", "") or "Med"
    _remove_ref(tree.queue, ref)
    tree.deferred.append(DeferredItem(title, scale, complexity, [], reason=reason))
    leaves = flatten_leaves(tree)
    next_leaf = next((l for l in leaves if not l.completed and not l.done_branch), None)
    if next_leaf:
        _mark_active(tree.queue, next_leaf.ref)
    tree.current_issue = next_leaf.ref if next_leaf else None
    tree.state["branch"] = ""
    tree.state["covers"] = str(next_leaf.ref) if next_leaf else ""
    rewrite_plan(plan_path, tree)
    return {"deferred": str(ref), "next": str(next_leaf.ref) if next_leaf else ""}


def remove_active(plan_path: Path) -> dict:
    """Remove the active item from the queue entirely and activate next.

    Unlike defer_active, the item is NOT added to the deferred section.
    The GitHub issue stays open — it's just removed from this queue's scope.
    Used by `work defer --remove`.
    """
    tree = parse_plan(plan_path)
    active = _find_active_leaf(tree.queue)
    if not active:
        raise MarkDoneError("no_active_issue", "no active item to remove")
    ref = active.ref
    active.active = False
    _remove_ref(tree.queue, ref)
    leaves = flatten_leaves(tree)
    next_leaf = next((l for l in leaves if not l.completed and not l.done_branch), None)
    if next_leaf:
        _mark_active(tree.queue, next_leaf.ref)
    tree.current_issue = next_leaf.ref if next_leaf else None
    tree.state["branch"] = ""
    tree.state["covers"] = str(next_leaf.ref) if next_leaf else ""
    rewrite_plan(plan_path, tree)
    return {"removed": str(ref), "next": str(next_leaf.ref) if next_leaf else ""}


def move_down(plan_path: Path, position: str = "end") -> dict:
    """Move the active item down in the queue: deactivate, reposition, activate next."""
    tree = parse_plan(plan_path)
    active = _find_active_leaf(tree.queue)
    if not active:
        raise MarkDoneError("no_active_issue", "no active item to move")
    ref = active.ref
    # Find and remove from current position
    idx = next((i for i, item in enumerate(tree.queue) if item.ref == ref), None)
    if idx is None:
        raise MarkDoneError("not_found", f"{ref} not found in queue")
    moved = tree.queue.pop(idx)
    moved.active = False
    if position == "end":
        tree.queue.append(moved)
    else:
        target = next((i for i, item in enumerate(tree.queue) if str(item.ref) == position), None)
        if target is not None:
            tree.queue.insert(target + 1, moved)
        else:
            tree.queue.append(moved)
    leaves = flatten_leaves(tree)
    next_leaf = next((l for l in leaves if not l.completed and not l.done_branch and not l.active), None)
    if next_leaf:
        _mark_active(tree.queue, next_leaf.ref)
    tree.current_issue = next_leaf.ref if next_leaf else None
    tree.state["branch"] = ""
    tree.state["covers"] = str(next_leaf.ref) if next_leaf else ""
    rewrite_plan(plan_path, tree)
    return {"moved": str(ref), "next": str(next_leaf.ref) if next_leaf else ""}


def advance_issue(plan_path: Path | None,
                  repo_path: str | None = None) -> AdvanceResult:
    if plan_path and plan_path.exists():
        return advance(plan_path, repo_path=repo_path)
    raise NoQueueFile("No .plan found")


def complete_active_issue(plan_path: Path,
                          repo_path: str) -> IssueRef | None:
    tree = parse_plan(plan_path)
    active = _find_active_leaf(tree.queue)
    if not active:
        return None
    _emit_issue_events(plan_path, repo_path, active.ref, next_issue=None)
    return active.ref


def _mark_completed(items: list[QueueItem], ref: IssueRef) -> bool:
    for item in items:
        if item.ref == ref and not item.is_epic:
            item.completed = True
            item.active = False
            item.done_branch = ""
            item.tasks = []
            return True
        if item.is_epic and item.children:
            if _mark_completed(item.children, ref):
                return True
    return False


def mark_completed(plan_path: Path, ref: IssueRef) -> bool:
    """Mark an issue as completed [x] in the plan. Public API for work_health.py."""
    tree = parse_plan(plan_path)
    changed = _mark_completed(tree.queue, ref)
    if changed:
        rewrite_plan(plan_path, tree)
    return changed


def annotate_done(plan_path: Path, ref: IssueRef, branch: str) -> dict:
    """Retroactively mark a non-active item as done on a branch.

    If the item is [x] (wrongly landed), unchecks it first. Refuses to
    annotate active items or epics.
    """
    tree = parse_plan(plan_path)

    def _find(items: list[QueueItem]) -> QueueItem | None:
        for item in items:
            if item.ref == ref and not item.is_epic:
                return item
            if item.is_epic:
                if item.ref == ref:
                    raise ValueError(f"{ref} is an epic — annotate its children instead")
                found = _find(item.children)
                if found:
                    return found
        return None

    target = _find(tree.queue)
    if target is None:
        raise ValueError(f"{ref} not found in queue")
    if target.active:
        raise ValueError(f"{ref} is active — use mark-done instead")
    if target.done_branch:
        raise ValueError(f"{ref} already done on {target.done_branch}")

    unchecked = target.completed
    if unchecked:
        target.completed = False
    target.done_branch = branch
    rewrite_plan(plan_path, tree)
    return {"ref": ref, "branch": branch, "unchecked": unchecked}


def _uncheck_item(items: list[QueueItem], ref: IssueRef) -> bool:
    for item in items:
        if item.ref == ref and item.completed:
            item.completed = False
            return True
        if item.children:
            if _uncheck_item(item.children, ref):
                return True
    return False


def uncheck_item(plan_path: Path, ref: IssueRef) -> bool:
    """Mark a completed issue as incomplete [ ] in the plan."""
    tree = parse_plan(plan_path)
    changed = _uncheck_item(tree.queue, ref)
    if changed:
        rewrite_plan(plan_path, tree)
    return changed


def _clear_done_branch(items: list[QueueItem], ref: IssueRef) -> bool:
    for item in items:
        if item.ref == ref and item.done_branch:
            item.done_branch = ""
            return True
        if item.children:
            if _clear_done_branch(item.children, ref):
                return True
    return False


def clear_done_branch(plan_path: Path, ref: IssueRef, reason: str = "") -> bool:
    """Strip the done_branch marker from an item. Repair operation — requires a reason.

    Use when a branch was already landed and stamped but its done_branch marker
    is still in the queue, causing the ceremony to try landing it again.
    """
    if not reason or not reason.strip():
        raise ValueError("reason is required for clear-done-branch (audit trail)")
    tree = parse_plan(plan_path)
    changed = _clear_done_branch(tree.queue, ref)
    if changed:
        rewrite_plan(plan_path, tree)
    return changed


def inject_tasks(plan_path: Path, tasks: list[dict]) -> None:
    """Add task breakdown to the active issue in the plan.

    tasks: list of {"batch": str, "name": str}
    Replaces any existing tasks on the active issue.
    """
    tree = parse_plan(plan_path)
    active = _find_active_leaf(tree.queue)
    if not active:
        print("ERROR=no_active_issue")
        return
    active.tasks = [TaskItem(name=t["name"], batch=t["batch"]) for t in tasks]
    rewrite_plan(plan_path, tree)


def check_task(plan_path: Path, task_name: str) -> dict:
    """Mark a task as done on the active issue. Returns batch status."""
    tree = parse_plan(plan_path)
    active = _find_active_leaf(tree.queue)
    if not active:
        return {"error": "no_active_issue"}
    for task in active.tasks:
        if task.name == task_name and not task.done:
            task.done = True
            batch = task.batch
            batch_tasks = [t for t in active.tasks if t.batch == batch]
            batch_done = all(t.done for t in batch_tasks)
            all_done = all(t.done for t in active.tasks)
            remaining_batches = len({t.batch for t in active.tasks if not all(
                bt.done for bt in active.tasks if bt.batch == t.batch
            )})
            rewrite_plan(plan_path, tree)
            return {
                "checked": task_name,
                "batch": batch,
                "batch_done": batch_done,
                "all_done": all_done,
                "remaining_batches": remaining_batches,
            }
    return {"error": f"task_not_found: {task_name}"}


def create_main_plan(workspace_path: Path, items: list[dict],
                     project_name: str = "project",
                     issue_repo: str = "") -> Path:
    """Create a main .plan on workspace main with the given issues.

    items: list of {"number": int, "title": str, "repo": str (optional)}
    Returns path to created .plan file.
    """
    from datetime import date
    _project_dir2 = str(Path(__file__).resolve().parent.parent / "project")
    if _project_dir2 not in _sys.path:
        _sys.path.insert(0, _project_dir2)
    from queue_path import queue_dir_ensure as _qd_ensure
    qdir = _qd_ensure(workspace_path)
    plan_path = qdir / ".plan"
    queue_items = []
    for i, item in enumerate(items):
        repo = item.get("repo", issue_repo)
        queue_items.append(QueueItem(
            ref=IssueRef(repo, item["number"]),
            title=item["title"],
            active=(i == 0),
        ))
    content = build_plan_content(project_name, queue_items, str(date.today()))
    _project_dir = str(Path(__file__).resolve().parent.parent / "project")
    if _project_dir not in _sys.path:
        _sys.path.insert(0, _project_dir)
    from plan_io import write_plan
    write_plan(plan_path, content)
    return plan_path


def _mark_active(items: list[QueueItem], ref: IssueRef) -> bool:
    for item in items:
        if item.ref == ref and not item.is_epic:
            item.active = True
            return True
        if item.is_epic and item.children:
            if _mark_active(item.children, ref):
                return True
    return False


def _clear_active(items: list[QueueItem], ref: IssueRef) -> bool:
    for item in items:
        if item.ref == ref and item.active:
            item.active = False
            return True
        if item.is_epic and item.children:
            if _clear_active(item.children, ref):
                return True
    return False


def deactivate(plan_path: Path, ref: IssueRef, reason: str = "") -> bool:
    """Clear the active marker from an item. Repair operation — requires a reason.

    Returns True if the item was active and is now deactivated, False if
    the item was not found or was not active.
    """
    if not reason or not reason.strip():
        raise ValueError("reason is required for deactivate (audit trail)")
    tree = parse_plan(plan_path)
    changed = _clear_active(tree.queue, ref)
    if changed:
        if tree.current_issue == ref:
            tree.current_issue = None
        rewrite_plan(plan_path, tree)
    return changed


def _mark_parent_epics_if_done(items: list[QueueItem]) -> None:
    for item in items:
        if item.is_epic and item.children:
            _mark_parent_epics_if_done(item.children)
            if all(c.completed for c in item.children):
                item.completed = True


def get_completed_epic_parents(plan_path: Path) -> list[IssueRef]:
    """Return refs of epic parents where all children are completed."""
    tree = parse_plan(plan_path)
    result: list[IssueRef] = []
    _collect_completed_epics(tree.queue, result)
    return result


def _collect_completed_epics(items: list, result: list[IssueRef]) -> None:
    for item in items:
        if item.is_epic and item.children:
            _collect_completed_epics(item.children, result)
            if item.completed or all(c.completed for c in item.children):
                result.append(item.ref)


def reorder_queue(plan_path: Path, order: list[IssueRef],
                  keep_active: bool = False) -> list[IssueRef]:
    """Reorder top-level queue items by IssueRef. Returns the new order.

    `order` is a list of IssueRefs in the desired sequence.
    Items not in `order` keep their relative position at the end.
    The first uncompleted item becomes the active one. When that is another item,
    the old one's branch is released with it: left behind, the new item looks
    started and its commits land on the wrong branch. With `keep_active` the item
    in progress stays active wherever it now sits.
    """
    tree = parse_plan(plan_path)
    was_active = _find_active_leaf(tree.queue)
    by_ref = {item.ref: item for item in tree.queue}
    reordered: list[QueueItem] = []
    seen: set[IssueRef] = set()
    for ref in order:
        if ref in by_ref and ref not in seen:
            reordered.append(by_ref[ref])
            seen.add(ref)
    for item in tree.queue:
        if item.ref not in seen:
            reordered.append(item)
    if not (keep_active and was_active):
        for item in reordered:
            item.active = False
        _set_first_uncompleted_active(reordered)
    tree.queue = reordered
    active = _find_active_leaf(tree.queue)
    tree.current_issue = active.ref if active else None
    if active and (was_active is None or was_active.ref != active.ref):
        tree.state["branch"] = ""
        tree.state["covers"] = str(active.ref)
    rewrite_plan(plan_path, tree)
    return [item.ref for item in reordered]


def remove_from_queue(plan_path: Path, refs: list[IssueRef]) -> list[IssueRef]:
    """Remove items from the queue by IssueRef. Returns removed refs.

    Refuses to remove the currently active item — advance or complete it first.
    Recalculates active marker after removal.
    """
    tree = parse_plan(plan_path)
    to_remove = set(refs)
    active = _find_active_leaf(tree.queue)
    if active and active.ref in to_remove:
        raise ValueError(
            f"Cannot remove active item {active.ref} — "
            f"advance or complete it first"
        )
    removed: list[IssueRef] = []

    def _filter(items: list[QueueItem]) -> list[QueueItem]:
        kept: list[QueueItem] = []
        for item in items:
            if item.ref in to_remove and not item.children:
                removed.append(item.ref)
                continue
            if item.children:
                item.children = _filter(item.children)
                if not item.children and item.ref in to_remove:
                    removed.append(item.ref)
                    continue
            kept.append(item)
        return kept

    tree.queue = _filter(tree.queue)
    new_active = _find_active_leaf(tree.queue)
    tree.current_issue = new_active.ref if new_active else None
    rewrite_plan(plan_path, tree)
    return removed


def _check_issue_state(repo: str, number: int) -> str | None:
    """Check GitHub issue state. Returns 'OPEN', 'CLOSED', or None if unreachable."""
    try:
        result = subprocess.run(
            ["gh", "issue", "view", str(number), "--repo", repo, "--json", "state", "--jq", ".state"],
            capture_output=True, text=True, timeout=10,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
        return None
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None


_SCALE_LABEL_RE = re.compile(r'^scale:\s*(XS|S|M|L|XL)$', re.IGNORECASE)
_COMPLEXITY_LABEL_RE = re.compile(r'^complexity:\s*(Low|Med|High)$', re.IGNORECASE)


def _fetch_issue_scale(repo: str, number: int) -> tuple[str, str]:
    """Query GitHub labels for scale/complexity. Returns (scale, complexity)."""
    try:
        result = subprocess.run(
            ["gh", "issue", "view", str(number), "--repo", repo,
             "--json", "labels", "--jq", ".labels[].name"],
            capture_output=True, text=True, timeout=10,
        )
        if result.returncode != 0:
            return ("", "")
        scale, complexity = "", ""
        for label in result.stdout.strip().splitlines():
            sm = _SCALE_LABEL_RE.match(label.strip())
            if sm:
                scale = sm.group(1).upper()
            cm = _COMPLEXITY_LABEL_RE.match(label.strip())
            if cm:
                complexity = cm.group(1).capitalize()
        return (scale, complexity)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return ("", "")


def append_to_queue(plan_path: Path, new_items: list[QueueItem],
                    position: int | None = None,
                    skip_state_check: bool = False,
                    slot_path: Path | None = None) -> list[QueueItem]:
    if slot_path is not None:
        landed = slot_path / ".landed"
        if landed.exists():
            landed.unlink()
            slot_file = slot_path / ".slot"
            if slot_file.exists():
                content = slot_file.read_text()
                if "state: landed" in content:
                    slot_file.write_text(content.replace("state: landed", "state: active"))
    tree = parse_plan(plan_path)
    queue_repo = tree.state.get("issue-repo", "").lower() if tree.state else ""
    if queue_repo:
        wrong_repo = [item for item in new_items
                      if item.ref.repo and item.ref.repo.lower() != queue_repo]
        if wrong_repo:
            for item in wrong_repo:
                print(f"REJECTED_WRONG_REPO={item.ref} queue_repo={queue_repo}")
            new_items = [item for item in new_items if item not in wrong_repo]
            if not new_items:
                return []
    existing_refs = _collect_refs(tree.queue)
    for item in new_items:
        if item.is_epic:
            print(f"SKIPPED_EPIC={item.ref}")
    deduped = [item for item in new_items
               if item.ref not in existing_refs and not item.is_epic]
    skipped = len(new_items) - len(deduped)
    if skipped > 0:
        for item in new_items:
            if item.ref in existing_refs:
                print(f"SKIPPED_DUP={item.ref}")
    if not deduped:
        return []
    if not skip_state_check:
        accepted = []
        for item in deduped:
            state = _check_issue_state(item.ref.repo, item.ref.number)
            if state == "CLOSED":
                print(f"REJECTED_CLOSED={item.ref}")
            elif state is None:
                print(f"WARN=github_unreachable ref={item.ref}")
                accepted.append(item)
            else:
                accepted.append(item)
        deduped = accepted
        if not deduped:
            return []
    for item in deduped:
        if not item.scale:
            s, c = _fetch_issue_scale(item.ref.repo, item.ref.number)
            item.scale = s
            item.complexity = c
    if position is not None:
        for i, item in enumerate(reversed(deduped)):
            tree.queue.insert(position, item)
    else:
        tree.queue.extend(deduped)
    active = _find_active_leaf(tree.queue)
    if active:
        tree.current_issue = active.ref
    rewrite_plan(plan_path, tree)
    return deduped


def _collect_refs(items: list[QueueItem]) -> set[IssueRef]:
    refs: set[IssueRef] = set()
    for item in items:
        refs.add(item.ref)
        if item.children:
            refs.update(_collect_refs(item.children))
    return refs


def append_deferred(plan_path: Path, title: str, scale: str,
                    complexity: str, repos: list[str],
                    reason: str = "") -> bool:
    """Add a deferred item. False, with nothing written, when it is already there."""
    tree = parse_plan(plan_path)
    if any(d.title == title and d.repos == repos and not d.completed for d in tree.deferred):
        return False
    tree.deferred.append(DeferredItem(title, scale, complexity, repos, reason=reason))
    rewrite_plan(plan_path, tree)
    return True


def remove_deferred(plan_path: Path, title: str, repos: list[str] | None = None) -> int:
    """Remove every deferred item with this exact title, and these repos when given.
    Returns how many there were."""
    tree = parse_plan(plan_path)
    kept = [d for d in tree.deferred
            if d.title != title or (repos and d.repos != repos)]
    removed = len(tree.deferred) - len(kept)
    if removed:
        tree.deferred = kept
        rewrite_plan(plan_path, tree)
    return removed


def list_deferred(plan_path: Path) -> list[DeferredItem]:
    tree = parse_plan(plan_path)
    return tree.deferred


def promote_deferred(plan_path: Path,
                     available_repos: list[str]) -> list[DeferredItem]:
    tree = parse_plan(plan_path)
    available = set(available_repos)
    to_promote: list[DeferredItem] = []
    remaining: list[DeferredItem] = []

    for d in tree.deferred:
        if all(r in available for r in d.repos):
            to_promote.append(d)
        else:
            remaining.append(d)

    if not to_promote:
        return []

    next_issue_num = 9000
    for existing in tree.queue:
        if existing.ref.number >= next_issue_num:
            next_issue_num = existing.ref.number + 1
    issue_repo = tree.state.get("issue-repo", "") if tree.state else ""
    if not issue_repo:
        raise ValueError("Cannot promote deferred items — no issue-repo in plan state")
    for d in to_promote:
        tree.queue.append(QueueItem(
            ref=IssueRef(issue_repo, next_issue_num),
            title=d.title,
        ))
        next_issue_num += 1

    if not _find_active_leaf(tree.queue):
        _set_first_uncompleted_active(tree.queue)

    tree.deferred = remaining
    rewrite_plan(plan_path, tree)
    return to_promote


def promote_selected(plan_path: Path,
                     indices: list[int]) -> list[DeferredItem]:
    """Promote specific deferred items (by 0-based index) to the queue."""
    tree = parse_plan(plan_path)
    index_set = set(indices)
    to_promote: list[DeferredItem] = []
    remaining: list[DeferredItem] = []

    for i, d in enumerate(tree.deferred):
        if i in index_set:
            to_promote.append(d)
        else:
            remaining.append(d)

    if not to_promote:
        return []

    next_issue_num = 9000
    for existing in tree.queue:
        if existing.ref.number >= next_issue_num:
            next_issue_num = existing.ref.number + 1
    issue_repo = tree.state.get("issue-repo", "") if tree.state else ""
    if not issue_repo:
        raise ValueError("Cannot promote deferred items — no issue-repo in plan state")
    for d in to_promote:
        tree.queue.append(QueueItem(
            ref=IssueRef(issue_repo, next_issue_num),
            title=d.title,
        ))
        next_issue_num += 1

    if not _find_active_leaf(tree.queue):
        _set_first_uncompleted_active(tree.queue)

    tree.deferred = remaining
    rewrite_plan(plan_path, tree)
    return to_promote


def _set_first_uncompleted_active(items: list[QueueItem]) -> bool:
    for item in items:
        if not item.completed and not item.is_epic and not item.done_branch:
            item.active = True
            return True
        if item.is_epic and item.children:
            if _set_first_uncompleted_active(item.children):
                return True
    return False


def _detect_from_queue(queue_path: Path, workspace_path: Path) -> dict | None:
    _project_dir = str(Path(__file__).resolve().parent.parent / "project")
    if _project_dir not in _sys.path:
        _sys.path.insert(0, _project_dir)
    from queue_io import read_queue
    queue = read_queue(workspace_path)
    if not queue:
        return None
    completed_count = sum(1 for i in queue.items if i.completed)
    total_count = len(queue.items)
    active = queue.active_item()
    state = {
        "branch": queue.state.get("branch", ""),
        "issue-repo": queue.state.get("issue-repo", ""),
        "status": queue.state.get("status", ""),
    }
    if queue.state.get("covers", ""):
        state["covers"] = queue.state["covers"]
    for k, v in queue.state.items():
        if k not in ("branch", "issue-repo", "status", "covers"):
            state[k] = v
    return {
        "plan_path": str(queue_path),
        "active_issue": active.ref if active else None,
        "completed_count": completed_count,
        "total_count": total_count,
        "current_batch": None,
        "state": state,
    }


def detect(workspace_path: Path) -> dict | None:
    _project_dir = str(Path(__file__).resolve().parent.parent / "project")
    if _project_dir not in _sys.path:
        _sys.path.insert(0, _project_dir)
    from queue_path import queue_dir as _queue_dir
    decided = _queue_dir(workspace_path)
    if decided != Path(workspace_path) and not (decided / ".plan").exists():
        return None

    plan_path = decided / ".plan" if decided != Path(workspace_path) else workspace_path / ".plan"
    if not plan_path.exists():
        plan_path = workspace_path / "design" / ".plan"
    if not plan_path.exists():
        return None

    tree = parse_plan(plan_path)
    leaves = flatten_leaves(tree)
    completed_count = sum(1 for leaf in leaves if leaf.completed)
    total_count = len(leaves)
    active = _find_active_leaf(tree.queue)

    batch = None
    if active:
        for leaf in leaves:
            if leaf.active and leaf.batch:
                batch = leaf.batch
                break
        # #488: derive from task-level batches when no top-level batch
        if not batch and active.tasks:
            seen: list[str] = []
            for task in active.tasks:
                if task.batch and task.batch not in seen:
                    seen.append(task.batch)
            for b in seen:
                if not all(t.done for t in active.tasks if t.batch == b):
                    batch = b
                    break

    return {
        "has_plan": True,
        "plan_path": str(plan_path),
        "active_issue": str(active.ref) if active else None,
        "active_issue_repo": active.ref.repo if active else None,
        "active_title": active.title if active else None,
        "completed_count": completed_count,
        "total_count": total_count,
        "current_batch": batch,
        "state": tree.state,
    }


# --- Epic auto-detection ---

_SCOPE_CHILD_RE = re.compile(r'^- \[([ x])\]\s+#(\d+)\s*(?:—\s*(.+))?')


def _gh_issue_body(ref: IssueRef) -> str:
    result = subprocess.run(
        ["gh", "issue", "view", str(ref.number), "--repo", ref.repo,
         "--json", "body", "--jq", ".body"],
        capture_output=True, text=True,
    )
    return result.stdout.strip() if result.returncode == 0 else ""


def _gh_issue_title(ref: IssueRef) -> str:
    result = subprocess.run(
        ["gh", "issue", "view", str(ref.number), "--repo", ref.repo,
         "--json", "title", "--jq", ".title"],
        capture_output=True, text=True,
    )
    return result.stdout.strip() if result.returncode == 0 else f"Issue #{ref.number}"


def detect_epic(ref: IssueRef) -> QueueItem:
    body = _gh_issue_body(ref)
    title = _gh_issue_title(ref)

    in_scope = False
    children: list[QueueItem] = []

    for line in body.splitlines():
        stripped = line.strip()
        if stripped == "## Scope":
            in_scope = True
            continue
        if stripped.startswith("## ") and stripped != "## Scope":
            in_scope = False
            continue

        if in_scope:
            m = _SCOPE_CHILD_RE.match(stripped)
            if m:
                checked = m.group(1) == "x"
                child_num = int(m.group(2))
                child_title = (m.group(3) or "").strip()
                if not checked:
                    if not child_title:
                        child_title = _gh_issue_title(IssueRef(ref.repo, child_num))
                    children.append(QueueItem(ref=IssueRef(ref.repo, child_num), title=child_title))

    if children:
        return QueueItem(ref=ref, title=title, is_epic=True, children=children)
    return QueueItem(ref=ref, title=title)


def build_queue(refs: list[IssueRef],
                visited: set[int] | None = None) -> list[QueueItem]:
    if visited is None:
        visited = set()

    queue: list[QueueItem] = []
    for ref in refs:
        if ref.number in visited:
            continue
        visited.add(ref.number)

        item = detect_epic(ref)
        if item.is_epic and item.children:
            child_refs = [c.ref for c in item.children]
            item.children = build_queue(child_refs, visited)

        queue.append(item)

    if queue and not any(_find_active_leaf(queue) is not None for _ in [1]):
        _set_first_leaf_active(queue)

    return queue


def _set_first_leaf_active(items: list[QueueItem]) -> bool:
    for item in items:
        if not item.is_epic or not item.children:
            item.active = True
            return True
        if _set_first_leaf_active(item.children):
            return True
    return False


def _tick_github_checkboxes(epic_ref: IssueRef,
                            completed_issues: list[int]) -> bool:
    """Tick checkboxes on the GitHub epic issue body. Returns True on success."""
    try:
        r = subprocess.run(
            ["gh", "api", f"repos/{epic_ref.repo}/issues/{epic_ref.number}",
             "--jq", ".body"],
            capture_output=True, text=True, timeout=30,
        )
        if r.returncode != 0:
            return False
        body = r.stdout
        updated = body
        for issue_num in completed_issues:
            updated = re.sub(
                rf'- \[ \] #?{issue_num}\b',
                f'- [x] #{issue_num}',
                updated,
            )
        if updated == body:
            return True
        r = subprocess.run(
            ["gh", "api", "-X", "PATCH",
             f"repos/{epic_ref.repo}/issues/{epic_ref.number}",
             "-f", f"body={updated}"],
            capture_output=True, text=True, timeout=30,
        )
        return r.returncode == 0
    except Exception:
        return False


_DEFER_OPTIONS = {"title", "scale", "complexity", "repos", "reason", "remove"}


def _parse_cli_args(args: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for arg in args:
        if "=" in arg:
            k, _, v = arg.partition("=")
            result[k.strip()] = v.strip()
    return result


def _resolve_ref(ref_str: str, tree: PlanTree) -> IssueRef:
    """Resolve a ref string — full ref or bare number within loaded plan."""
    try:
        return IssueRef.parse(ref_str)
    except ValueError:
        pass
    if ref_str.isdigit():
        num = int(ref_str)
        matches = [item for item in tree.queue if item.ref.number == num]
        if len(matches) == 1:
            return matches[0].ref
        if len(matches) > 1:
            repos = [str(m.ref) for m in matches]
            raise ValueError(
                f"Ambiguous issue number #{num} — matches: {', '.join(repos)}. "
                f"Use full owner/repo#N format."
            )
    raise ValueError(f"Cannot resolve '{ref_str}' — use owner/repo#N format")


def _is_slot_file(path: Path) -> bool:
    """Detect .slot format by checking for slot-specific markers."""
    try:
        head = path.read_text()[:200]
    except (OSError, UnicodeDecodeError):
        return False
    return head.startswith("# Slot ") or "\nslug:" in head or "slug:" == head[:5]


def main() -> int:
    if len(_sys.argv) < 3:
        print("Usage: plan_manager.py <command> <plan_path> [key=value ...]",
              file=_sys.stderr)
        return 1

    command = _sys.argv[1]
    plan_path = Path(_sys.argv[2])
    opts = _parse_cli_args(_sys.argv[3:])

    if command == "help":
        print("""\
plan_manager.py <command> <slot, clone or workspace directory> [key=value ...]

The directory is enough: the tool finds the plan the area uses. A path to that
plan also works; a path to any other plan file is refused.

Commands:
  append        Add issues to the queue
  activate      Make an open item active
  mark-done     Mark active item done on its branch
  advance       Mark active done and activate next
  set-state     Update a state field
  set-scale     Set scale/complexity on an item
  set-base      Set stack/main base for an item
  defer         Add to deferred section (title=); with remove=yes, take it out again
  skip-active   Skip the active item (stays in position, next item activated)
  defer-active  Defer the active item (moves to deferred section)
  remove-active Remove the active item from queue entirely (not to deferred)
  move-down     Move active item down in queue
  remove        Remove an item from the queue
  reorder       Reorder queue items
  inject-tasks  Add task breakdown to active issue
  check-task    Mark a task complete
  check         Mark an item completed [x]
  annotate-done Annotate an item as done on a branch
  build-next    Build data for the next open item
  detect        Detect plan file and queue state

Repair commands (require reason= for audit trail):
  uncheck          Mark a completed item as incomplete [ ]
  deactivate       Clear the active marker from an item
  clear-done-branch  Strip the done_branch marker from an item

  These are repair tools for inconsistent queue state, not shortcuts
  to skip work. Every use is recorded. The reason= must explain what
  went wrong — "wrongly marked done by failed ceremony", not "don't
  want to do this".
""", file=_sys.stderr)
        return 0

    if command not in ("detect",) and plan_path.exists() and _is_slot_file(plan_path):
        print(f"ERROR=slot_file_rejected", file=_sys.stderr)
        print(f"ERROR_DETAIL='{plan_path.name}' is a .slot file, not a .plan. "
              f"Use slot_state.transition() instead.",
              file=_sys.stderr)
        return 1

    _project_dir = str(Path(__file__).resolve().parent.parent / "project")
    if _project_dir not in _sys.path:
        _sys.path.insert(0, _project_dir)
    from queue_path import WrongPlanError, resolve_plan_arg
    try:
        plan_path = resolve_plan_arg(plan_path)
    except WrongPlanError as wrong:
        print("ERROR=wrong_plan")
        print(f"USE={wrong.home}")
        print(f"DETAIL={wrong}")
        return 1

    if command == "defer":
        unknown = sorted(set(opts) - _DEFER_OPTIONS) + [a for a in _sys.argv[3:] if "=" not in a]
        if unknown or opts.get("remove", "no") not in ("yes", "no"):
            # Ignored, an option like remove=yes turned a removal into an add (#733).
            what = ", ".join(unknown) or f"remove={opts['remove']}"
            print(f"ERROR=unknown_option\nERROR_DETAIL=defer does not know: {what}. "
                  f"It takes {', '.join(sorted(_DEFER_OPTIONS))}; remove is yes or no",
                  file=_sys.stderr)
            return 1
        title = opts.get("title", "")
        scale = opts.get("scale", "M")
        complexity = opts.get("complexity", "Med")
        repos_str = opts.get("repos", "")
        reason = opts.get("reason", "")
        if not title:
            print("ERROR=title is required", file=_sys.stderr)
            return 1
        repos = [r.strip() for r in repos_str.split(",") if r.strip()] if repos_str else []
        if opts.get("remove") == "yes":
            count = remove_deferred(plan_path, title, repos)
            if not count:
                print(f"ERROR=not_deferred\nERROR_DETAIL=no deferred item is titled '{title}'. "
                      f"list-deferred shows them; remove-active takes the active item "
                      f"out of the queue", file=_sys.stderr)
                return 1
            print(f"REMOVED_DEFERRED={title}\nREMOVED_COUNT={count}")
            return 0
        added = append_deferred(plan_path, title, scale, complexity, repos, reason)
        print(f"{'DEFERRED' if added else 'ALREADY_DEFERRED'}={title}")
        return 0

    elif command == "skip-active":
        try:
            result = skip_active(plan_path)
        except MarkDoneError as e:
            print(f"ERROR={e.code}", file=_sys.stderr)
            print(f"ERROR_DETAIL={e}", file=_sys.stderr)
            return 1
        print(f"SKIPPED={result['skipped']}")
        print(f"NEXT={result['next']}")
        return 0

    elif command == "defer-active":
        reason = opts.get("reason", "")
        try:
            result = defer_active(plan_path, reason=reason)
        except MarkDoneError as e:
            print(f"ERROR={e.code}", file=_sys.stderr)
            print(f"ERROR_DETAIL={e}", file=_sys.stderr)
            return 1
        print(f"DEFERRED={result['deferred']}")
        print(f"NEXT={result['next']}")
        return 0

    elif command == "remove-active":
        try:
            result = remove_active(plan_path)
        except MarkDoneError as e:
            print(f"ERROR={e.code}", file=_sys.stderr)
            print(f"ERROR_DETAIL={e}", file=_sys.stderr)
            return 1
        print(f"REMOVED={result['removed']}")
        print(f"NEXT={result['next']}")
        return 0

    elif command == "move-down":
        position = opts.get("position", "end")
        try:
            result = move_down(plan_path, position=position)
        except MarkDoneError as e:
            print(f"ERROR={e.code}", file=_sys.stderr)
            print(f"ERROR_DETAIL={e}", file=_sys.stderr)
            return 1
        print(f"MOVED={result['moved']}")
        print(f"NEXT={result['next']}")
        return 0

    elif command == "list-deferred":
        items = list_deferred(plan_path)
        for i, d in enumerate(items):
            reason_suffix = f" — {d.reason}" if d.reason else ""
            print(f"{i}. {d.title} ({d.scale} / {d.complexity}) [{', '.join(d.repos)}]{reason_suffix}")
        print(f"TOTAL={len(items)}")
        return 0

    elif command == "promote-selected":
        indices_str = opts.get("indices", "")
        if not indices_str:
            print("ERROR=indices is required", file=_sys.stderr)
            return 1
        indices = [int(x.strip()) for x in indices_str.split(",") if x.strip()]
        promoted = promote_selected(plan_path, indices)
        for d in promoted:
            print(f"PROMOTED={d.title}")
        print(f"PROMOTED_COUNT={len(promoted)}")
        return 0

    elif command == "inject-tasks":
        tasks_raw = opts.get("tasks", "")
        if not tasks_raw:
            print("ERROR=tasks is required (format: batch1:task1,batch1:task2,batch2:task3)",
                  file=_sys.stderr)
            return 1
        tasks = []
        for entry in tasks_raw.split(","):
            entry = entry.strip()
            if ":" not in entry:
                continue
            batch, name = entry.split(":", 1)
            tasks.append({"batch": batch.strip(), "name": name.strip()})
        if not tasks:
            print("ERROR=no valid tasks parsed", file=_sys.stderr)
            return 1
        inject_tasks(plan_path, tasks)
        print(f"INJECTED={len(tasks)}")
        return 0

    elif command == "check-task":
        task_name = opts.get("task", "")
        if not task_name:
            print("ERROR=task is required", file=_sys.stderr)
            return 1
        result = check_task(plan_path, task_name)
        if "error" in result:
            print(f"ERROR={result['error']}")
            return 1
        for k, v in result.items():
            print(f"{k.upper()}={v}")
        return 0

    elif command == "detect":
        if plan_path.is_dir():
            ws = plan_path
        else:
            ws = plan_path.parent.parent if plan_path.parent.name == "design" else plan_path.parent
        result = detect(ws)
        if result:
            for k, v in result.items():
                print(f"{k.upper()}={v}")
        else:
            print("HAS_PLAN=no")
        return 0

    elif command == "append":
        issues_str = opts.get("issues", "")
        if not issues_str:
            print("ERROR=issues is required (format: 42:title,43:title)",
                  file=_sys.stderr)
            return 1
        from_main = opts.get("base", "stack") == "main"
        if opts.get("base", "stack") not in ("stack", "main"):
            print("ERROR=base must be stack or main", file=_sys.stderr)
            return 1
        items = []
        # Split only where the next entry begins, so a comma inside a title is kept.
        for entry in re.split(r',(?=\s*[A-Za-z0-9._-]+/[A-Za-z0-9._-]+#\d+\s*:)', issues_str):
            entry = entry.strip()
            if ":" not in entry:
                continue
            ref, title = entry.split(":", 1)
            ref = ref.strip()
            m = re.match(r'^([A-Za-z0-9._-]+/[A-Za-z0-9._-]+)#(\d+)$', ref)
            if not m:
                print(f"ERROR=bare issue number '{ref}' — use owner/repo#N format",
                      file=_sys.stderr)
                return 1
            items.append(QueueItem(
                ref=IssueRef(m.group(1), int(m.group(2))),
                title=title.strip(),
                from_main=from_main,
            ))
        if not items:
            print("ERROR=no valid items parsed", file=_sys.stderr)
            return 1
        pos_str = opts.get("position")
        position = int(pos_str) if pos_str else None
        if opts.get('skip-duplicate-check') != 'yes':
            _here = Path(__file__).resolve().parent.parent
            for _dir in (_here / "project", _here / "scripts", Path.home() / '.claude' / 'lib'):
                if _dir.exists() and str(_dir) not in _sys.path:
                    _sys.path.append(str(_dir))
            try:
                import worklog as _wl
                import os as _os
                _db = _os.environ.get('WORKLOG_DB')
                _conn = _wl.connect(_db) if _db else _wl.connect()
                for item in items:
                    active = _wl.check_active_work(_conn, item.ref.number, item.ref.repo)
                    if active:
                        for a in active:
                            print(f"DUPLICATE_CONFLICT={item.ref} active on {a['branch']} ({a['location']}) at {a['repo_path']}")
                        print('DUPLICATE=yes')
                        print('HINT=pass skip-duplicate-check=yes to override')
                        _conn.close()
                        return 1
                _conn.close()
            except Exception as e:
                print(f"WARN=duplicate_check_unavailable detail={e}")
        skip_state = opts.get("skip-state-check") == "yes"
        added = append_to_queue(plan_path, items, position=position, skip_state_check=skip_state)
        for item in added:
            print(f"APPENDED={item.ref} — {item.title}")
        print(f"APPENDED_COUNT={len(added)}")
        if len(added) < len(items):
            print(f"SKIPPED_DUPLICATES={len(items) - len(added)}")
        if position is not None:
            print(f"POSITION={position}")
        return 0

    elif command == "set-base":
        wanted = opts.get("ref", "")
        base = opts.get("base", "")
        if not wanted or base not in ("stack", "main"):
            print("ERROR=usage: set-base <queue> ref=<owner/repo#N> base=<stack|main>",
                  file=_sys.stderr)
            return 1
        tree = parse_plan(plan_path)

        def _find(items):
            for candidate in items:
                if str(candidate.ref).lower() == wanted.lower():
                    return candidate
                found = _find(candidate.children)
                if found:
                    return found
            return None

        target = _find(tree.queue)
        if target is None:
            print(f"ERROR=no_such_item ref={wanted}")
            return 1
        target.from_main = base == "main"
        rewrite_plan(plan_path, tree)
        print(f"SET_BASE={target.ref} base={base}")
        return 0

    elif command == "set-state":
        key = opts.get("key", "")
        value = opts.get("value", "")
        if not key:
            print("ERROR=key is required", file=_sys.stderr)
            return 1
        if key == "state":
            print("ERROR=state writes must go through lifecycle.py commit-transition")
            print("HINT=python3 project/lifecycle.py commit-transition <plan> from_state=<current> new_state=<target> event=<event>")
            return 1
        tree = parse_plan(plan_path)
        tree.state[key] = value
        rewrite_plan(plan_path, tree)
        print(f"SET={key}={value}")
        return 0

    elif command == "reorder":
        order_str = opts.get("order", "")
        if not order_str:
            print("ERROR=order is required (format: owner/repo#245,owner/repo#193)", file=_sys.stderr)
            return 1
        tree = parse_plan(plan_path)
        try:
            order = [_resolve_ref(x.strip(), tree) for x in order_str.split(",") if x.strip()]
        except ValueError as e:
            print(f"ERROR={e}", file=_sys.stderr)
            return 1
        result_order = reorder_queue(plan_path, order)
        print(f"ORDER={','.join(str(r) for r in result_order)}")
        return 0

    elif command == "remove":
        issues_str = opts.get("issues", "")
        if not issues_str:
            print("ERROR=issues is required (format: owner/repo#961,owner/repo#42)", file=_sys.stderr)
            return 1
        tree = parse_plan(plan_path)
        try:
            refs = [_resolve_ref(x.strip(), tree) for x in issues_str.split(",") if x.strip()]
            removed = remove_from_queue(plan_path, refs)
        except ValueError as e:
            print(f"ERROR={e}", file=_sys.stderr)
            return 1
        for r in removed:
            print(f"REMOVED={r}")
        print(f"REMOVED_COUNT={len(removed)}")
        return 0

    elif command == "activate":
        try:
            result = activate(plan_path, ref=opts.get("ref", ""))
        except (ActivateError, ValueError) as e:
            print(f"ERROR={getattr(e, 'code', 'invalid_ref')}")
            print(f"ERROR_DETAIL={e}")
            return 1
        print(f"ACTIVATED={result['ref']}")
        print(f"TITLE={result['title']}")
        print(f"ALREADY_ACTIVE={'yes' if result['already'] else 'no'}")
        return 0

    elif command == "set-scale":
        ref_str = opts.get("ref", "")
        scale = opts.get("scale", "")
        complexity = opts.get("complexity", "")
        if not ref_str:
            print("ERROR=ref is required", file=_sys.stderr)
            return 1
        target = IssueRef.parse(ref_str) if "/" in ref_str else None
        target_num = int(ref_str) if target is None and ref_str.isdigit() else None

        tree = parse_plan(plan_path)

        has_scale = "scale" in opts
        has_complexity = "complexity" in opts

        def _set_on_items(items: list[QueueItem]) -> bool:
            for item in items:
                match = (item.ref == target) if target else (item.ref.number == target_num)
                if match:
                    if has_scale:
                        item.scale = scale
                    if has_complexity:
                        item.complexity = complexity
                    return True
                if item.children:
                    if _set_on_items(item.children):
                        return True
            return False

        if not _set_on_items(tree.queue):
            print("ERROR=not_found")
            print(f"ERROR_DETAIL={ref_str} not in queue")
            return 1

        rewrite_plan(plan_path, tree)
        print(f"UPDATED={ref_str}")
        print(f"SCALE={scale}")
        print(f"COMPLEXITY={complexity}")
        return 0

    elif command == "mark-done":
        try:
            result = mark_done(plan_path, branch=opts.get("branch", ""),
                               on_main=bool(opts.get("on-main")),
                               repo_path=opts.get("repo") or None)
        except MarkDoneError as e:
            print(f"ERROR={e.code}")
            print(f"ERROR_DETAIL={e}")
            return 1
        print(f"DONE={result['done']}")
        print(f"DONE_BRANCH={result['branch']}")
        print(f"NEXT={result['next'] if result['next'] else 'none'}")
        if result["next_title"]:
            print(f"NEXT_TITLE={result['next_title']}")
        print(f"DONE_PENDING={result['pending']}")
        print(f"GH_CLOSED={result.get('gh_closed', False)}")
        if result.get("gh_close_warn"):
            print(f"WARN=gh_issue_close_failed reason={result['gh_close_warn']}")
        print("OFFER=wrap_or_continue")
        return 0

    elif command == "advance":
        repo = opts.get("repo", "")
        result = advance(plan_path, repo_path=repo if repo else None)
        print(f"COMPLETED={result.completed}")
        if result.next_issue is not None:
            print(f"NEXT_ISSUE={result.next_issue}")
            if result.next_title:
                print(f"NEXT_TITLE={result.next_title}")
        print(f"BATCH_COMPLETE={result.batch_complete}")
        print(f"EPIC_COMPLETE={result.epic_complete}")
        print(f"SAFE_EXIT={result.safe_exit}")
        print(f"HAS_DEFERRED={result.has_deferred}")
        return 0

    elif command == "check":
        issues_str = opts.get("issues", "")
        if not issues_str:
            print("ERROR=issues is required (format: owner/repo#N,owner/repo#M)", file=_sys.stderr)
            return 1
        tree = parse_plan(plan_path)
        for ref_str in issues_str.split(","):
            ref_str = ref_str.strip()
            if not ref_str:
                continue
            try:
                ref = _resolve_ref(ref_str, tree)
            except ValueError as e:
                print(f"ERROR={e}", file=_sys.stderr)
                return 1
            if mark_completed(plan_path, ref):
                print(f"CHECKED={ref}")
            else:
                print(f"SKIP={ref} (not found or already checked)")
            tree = parse_plan(plan_path)
        return 0

    elif command == "uncheck":
        issues_str = opts.get("issues", "")
        reason = opts.get("reason", "")
        if not issues_str:
            print("ERROR=issues is required (format: owner/repo#N)", file=_sys.stderr)
            return 1
        if not reason.strip():
            print("ERROR=reason is required — why is this item being unchecked?", file=_sys.stderr)
            return 1
        for ref_str in issues_str.split(","):
            ref_str = ref_str.strip()
            m = re.match(r'^([A-Za-z0-9._-]+/[A-Za-z0-9._-]+)#(\d+)$', ref_str)
            if not m:
                print(f"ERROR=invalid ref '{ref_str}' — use owner/repo#N", file=_sys.stderr)
                return 1
            ref = IssueRef(m.group(1), int(m.group(2)))
            if uncheck_item(plan_path, ref):
                print(f"UNCHECKED={ref}")
                print(f"REASON={reason}")
            else:
                print(f"SKIP={ref} (not found or already unchecked)")
        return 0

    elif command == "clear-done-branch":
        ref_str = opts.get("ref", "")
        reason = opts.get("reason", "")
        if not ref_str:
            print("ERROR=ref is required (format: owner/repo#N)", file=_sys.stderr)
            return 1
        if not reason.strip():
            print("ERROR=reason is required — why is the done_branch being cleared?", file=_sys.stderr)
            return 1
        try:
            ref = IssueRef.parse(ref_str)
            changed = clear_done_branch(plan_path, ref, reason=reason)
        except ValueError as e:
            print(f"ERROR={e}", file=_sys.stderr)
            return 1
        if changed:
            print(f"CLEARED={ref}")
            print(f"REASON={reason}")
        else:
            print(f"SKIP={ref} (not found or no done_branch)")
        return 0

    elif command == "deactivate":
        ref_str = opts.get("ref", "")
        reason = opts.get("reason", "")
        if not ref_str:
            print("ERROR=ref is required (format: owner/repo#N)", file=_sys.stderr)
            return 1
        if not reason.strip():
            print("ERROR=reason is required — why is this item being deactivated?", file=_sys.stderr)
            return 1
        try:
            ref = IssueRef.parse(ref_str)
            changed = deactivate(plan_path, ref, reason=reason)
        except ValueError as e:
            print(f"ERROR={e}", file=_sys.stderr)
            return 1
        if changed:
            print(f"DEACTIVATED={ref}")
            print(f"REASON={reason}")
        else:
            print(f"SKIP={ref} (not found or not active)")
        return 0

    elif command == "annotate-done":
        ref_str = opts.get("ref", "")
        branch = opts.get("branch", "")
        if not ref_str:
            print("ERROR=ref is required (format: owner/repo#N)", file=_sys.stderr)
            return 1
        if not branch:
            print("ERROR=branch is required", file=_sys.stderr)
            return 1
        try:
            ref = IssueRef.parse(ref_str)
            result = annotate_done(plan_path, ref, branch)
        except ValueError as e:
            print(f"ERROR={e}", file=_sys.stderr)
            return 1
        print(f"ANNOTATED={result['ref']}")
        print(f"BRANCH={result['branch']}")
        print(f"UNCHECKED={'yes' if result['unchecked'] else 'no'}")
        return 0

    elif command == "build-next":
        if not plan_path or not plan_path.exists():
            print("ERROR=plan_not_found", file=_sys.stderr)
            return 1
        tree = parse_plan(plan_path)
        uncompleted = [item for item in tree.queue if not item.completed]
        if not uncompleted:
            print("NO_REMAINING=yes")
            return 0
        for i, item in enumerate(uncompleted):
            item.active = (i == 0)
        next_state = dict(tree.state)
        next_state["state"] = "active"
        content = build_plan_content(
            next_state.get("branch", ""),
            uncompleted,
            tree.started,
            last_wrap=tree.last_wrap,
            deferred=tree.deferred,
            state=next_state,
        )
        next_path = plan_path.parent / ".plan-next"
        next_path.write_text(content)
        print(f"BUILT={next_path}")
        print(f"ITEMS={len(uncompleted)}")
        return 0

    else:
        print(f"Unknown command: {command}", file=_sys.stderr)
        return 1


def _run() -> int:
    try:
        return main()
    except FileNotFoundError as missing:
        if Path(str(missing.filename or "")).name != ".plan":
            raise
        print("ERROR=no_plan")
        print(f"DETAIL=this area has no plan yet ({missing.filename}); `work start` creates it")
        return 1


if __name__ == "__main__":
    _sys.exit(_run())
