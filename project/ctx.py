#!/usr/bin/env python3
"""
Context resolver for soredium workspace-aware skills.
Prints KEY=value lines consumed by work-start, work-end, work-pause,
work-resume, handover, brief, and all lifecycle skills.

Importable: call resolve(cwd=None) to get a dict instead of printed output.

Architecture (post-#220 rewrite):
  topology.py  — resolves paths (Topology dataclass)
  work_state.py — detects lifecycle state (WorkState dataclass)
  ctx.py (this) — collects all fields from topology + work_state + CLAUDE.md
"""
import re
import sys
from pathlib import Path

_project_dir = Path(__file__).parent
if str(_project_dir) not in sys.path:
    sys.path.insert(0, str(_project_dir))

_slot_dir = Path(__file__).parent.parent / "work-slot"
if str(_slot_dir) not in sys.path:
    sys.path.insert(0, str(_slot_dir))

from topology import resolve as topo_resolve, find_design_file, _run
from work_state import detect as ws_detect
from queue_io import read_queue, validate_queue, parse_covers_qualified, Finding


def done_fields(queue) -> dict:
    """Queue items finished on a branch and awaiting the close ceremony."""
    if queue:
        from plan_manager import flatten_leaves
        items = [l for l in flatten_leaves(queue) if l.done_branch]
    else:
        items = []
    return {
        "DONE_PENDING": str(len(items)),
        "DONE_ITEMS": ",".join(f"{i.ref}@{i.done_branch}" for i in items),
    }


def _parse_meta(meta_path: Path) -> dict[str, str]:
    """Parse .meta file. Handles both ': ' and ':' separators."""
    meta: dict[str, str] = {}
    if not meta_path.exists():
        return meta
    for line in meta_path.read_text().splitlines():
        if ': ' in line:
            k, _, v = line.partition(': ')
            meta[k.strip()] = v.strip()
        elif ':' in line:
            k, _, v = line.partition(':')
            meta[k.strip()] = v.strip()
    return meta


def _scan_landed_not_archived(slot_dir: Path | None) -> list[str]:
    """Scan slot family for landed-but-not-archived slots."""
    if not slot_dir or not slot_dir.is_dir():
        return []
    slots_root = slot_dir.parent
    if not slots_root.is_dir():
        return []
    result: list[str] = []
    attic = slots_root / "attic"
    for entry in sorted(slots_root.iterdir()):
        if not entry.is_dir() or entry.name in ("attic", "quarantine"):
            continue
        if (entry / ".landed").exists():
            attic_entry = attic / entry.name
            if not attic_entry.is_dir():
                result.append(entry.name)
    return result


def _check_file(*paths: Path) -> str:
    return "yes" if any(p.exists() for p in paths) else "no"


def _check_dir(*paths: Path) -> str:
    return "yes" if any(p.is_dir() for p in paths) else "no"


def _check_sync_staleness() -> dict[str, str]:
    """Check if installed skills are behind soredium source."""
    manifest = Path.home() / ".claude" / "skills" / ".sync-manifest"
    if not manifest.is_file():
        return {}
    try:
        data = {}
        for line in manifest.read_text().splitlines():
            if "=" in line:
                k, _, v = line.partition("=")
                data[k.strip()] = v.strip()
        source = data.get("source", "")
        recorded_sha = data.get("sha", "")
        if not source or not recorded_sha or not Path(source).is_dir():
            return {}
        current_sha = _run("git", "-C", source, "rev-parse", "HEAD").strip()
        if current_sha == recorded_sha:
            return {}
        ahead = _run("git", "-C", source, "rev-list", "--count",
                      f"{recorded_sha}..{current_sha}").strip()
        return {"SYNC_STALE": "yes", "SYNC_BEHIND": ahead}
    except Exception:
        return {}


def resolve(cwd=None) -> dict[str, str]:
    """Resolve all workspace context. Returns a dict of KEY -> value strings."""
    topo = topo_resolve(cwd)

    # Resolving context is a read: it moves and deletes nothing. A workspace
    # still using the old design/ layout is reported (LEGACY_LAYOUT below) and
    # converted only by `plan_migrate.py to-root <workspace>`.
    legacy_layout = ""
    if topo.workspace and topo.workspace.is_dir():
        _design = topo.workspace / "design"
        if any((_design / name).exists() for name in
               (".plan", ".meta", ".epic", "JOURNAL.md", ".pause-stack", ".execute-progress")):
            legacy_layout = str(_design)
        elif (topo.workspace / ".meta").exists():
            legacy_layout = str(topo.workspace / ".meta")

    workspace_valid = "yes"
    workspace_error = ""
    if topo.workspace and topo.workspace.is_dir() and str(topo.workspace) != str(topo.project):
        _ws_init = Path(__file__).parent.parent / "workspace-init"
        if str(_ws_init) not in sys.path:
            sys.path.insert(0, str(_ws_init))
        try:
            from workspace_create import (validate_workspace_location,
                                          validate_workspace_marker,
                                          resolve_workspace)
            loc_err = validate_workspace_location(topo.workspace)
            if loc_err:
                correct_ws = resolve_workspace(topo.project)
                if correct_ws:
                    topo.workspace = correct_ws
                    workspace_valid = "repaired"
                    workspace_error = f"was nested — switched to {correct_ws}"
                else:
                    workspace_valid = "nested"
                    workspace_error = loc_err
            else:
                marker_err = validate_workspace_marker(topo.workspace, topo.project)
                if marker_err:
                    workspace_valid = "marker_stale"
                    workspace_error = marker_err
        except ImportError:
            pass

    # CLAUDE.md — scope-wins merge with root fallback
    scope_md = topo.project / "CLAUDE.md"
    scope_text = scope_md.read_text() if scope_md.exists() else ""
    scope_text_clean = scope_text.replace("**", "")

    root_md = topo.git_root / "CLAUDE.md"
    root_text = root_md.read_text() if (root_md.exists() and root_md.resolve() != scope_md.resolve()) else ""
    root_text_clean = root_text.replace("**", "")

    claude_text = scope_text
    claude_text_clean = scope_text_clean

    def _merge_search(pattern: str, *texts: str, flags: int = 0) -> re.Match | None:
        for t in texts:
            m = re.search(pattern, t, flags)
            if m is not None:
                return m
        return None

    m = _merge_search(r"(?:GitHub repo|Repository):\s*(\S+)", scope_text_clean, root_text_clean)
    owner_repo = m.group(1) if m else ""

    m = _merge_search(r"Project base branch:\s*`([^`]+)`", scope_text_clean, root_text_clean)
    base_branch = m.group(1) if m else "main"

    state = ws_detect(topo, base_branch=base_branch)

    claude_ok = "yes" if ("## Project Type" in scope_text or "## Project Type" in root_text) else "no"

    project_type = ""
    maturity_stage = "pre-release"
    for _pt_text in [scope_text, root_text]:
        if not project_type and "## Project Type" in _pt_text:
            m = re.search(r"(?:^type:\s*|^\*\*Type:\*\*\s*)(.+)", _pt_text, re.MULTILINE)
            if m:
                project_type = re.sub(r'\s*,\s*', ',', m.group(1).strip())
        if maturity_stage == "pre-release":
            m = re.search(r"(?:^stage:\s*|^\*\*Stage:\*\*\s*)(\S+)", _pt_text, re.MULTILINE)
            if m:
                maturity_stage = m.group(1).lower()

    issues_status = "absent"
    for _is_text in [scope_text_clean, root_text_clean]:
        if issues_status == "absent":
            if "Issue tracking: enabled" in _is_text:
                issues_status = "enabled"
            elif "Issue tracking: declined" in _is_text:
                issues_status = "declined"

    github_project = ""
    m = _merge_search(r"GitHub project:\s*(\S+)", scope_text_clean, root_text_clean)
    if m:
        github_project = m.group(1)

    # Workspace setup checks — project scope first, then CWD
    cwd_path = Path(cwd) if cwd else Path.cwd()
    scope_path = topo.project
    # wksp can be a symlink (canonical) or a plain directory (slot/clone)
    wksp_ok = (scope_path / "wksp").is_dir()
    proj_ok = (scope_path / "proj").is_symlink() and (scope_path / "proj").is_dir()
    wksp_ok = wksp_ok or (cwd_path / "wksp").is_dir()
    proj_ok = proj_ok or ((cwd_path / "proj").is_symlink() and (cwd_path / "proj").is_dir())
    if topo.in_worktree and topo.main_worktree_root:
        _main = topo.main_worktree_root
        wksp_ok = wksp_ok or (_main / "wksp").is_dir()
        proj_ok = proj_ok or ((_main / "proj").is_symlink() and (_main / "proj").is_dir())
    # Cross-check: if wksp symlink exists but topology fell back to single-repo,
    # the target is not in a git repo — the symlink is broken
    if wksp_ok and topo.layout == "single" and not (cwd_path / "proj").is_symlink():
        wksp_ok = False
    notes_ok = topo.notes_path is not None
    slot_root_ok = topo.slot_dir is not None and ((topo.slot_dir / ".plan-root").is_file() or (topo.slot_dir / ".queue-root").is_file())
    wksp_declined = "workspace: declined" in scope_text or "workspace: declined" in root_text
    workspace_ok = "yes" if (wksp_ok or proj_ok or wksp_declined or notes_ok or slot_root_ok) else "no"

    # #707: migrate flat .notes/.plan into queue/<slug>/ on first access
    if topo.workspace and topo.workspace.is_dir():
        from queue_path import migrate_flat_plan_to_slug
        migrate_flat_plan_to_slug(Path(topo.workspace))

    # Identity — from .queue's ## State section (via read_queue), with
    # .plan fallback (via plan_manager.detect) and .meta fallback
    queue = read_queue(topo.workspace) if topo.workspace and topo.workspace.is_dir() else None
    queue_state: dict[str, str] = {}
    if queue:
        queue_state.update(queue.state)

    # Fallback to plan_manager.detect if no queue (pre-migration branch)
    if not queue_state:
        plan_state_fallback: dict[str, str] = {}
        if state.has_plan and state.plan_path:
            from plan_manager import detect as _plan_detect_full
            plan_p = Path(state.plan_path)
            detect_base = plan_p.parent.parent if plan_p.parent.name == "design" else plan_p.parent
            plan_info_full = _plan_detect_full(detect_base)
            if plan_info_full:
                plan_state_fallback = plan_info_full.get("state", {})
        if not plan_state_fallback:
            meta_path = find_design_file(".meta", topo)
            if meta_path:
                plan_state_fallback = _parse_meta(meta_path)
        queue_state = plan_state_fallback

    branch_name = queue_state.get("branch", "")
    project_sha = queue_state.get("project-sha", "")
    covers = queue_state.get("covers", "")
    refs = parse_covers_qualified(covers) if covers else []
    issue_n = str(refs[0].number) if refs else ""
    issue_repo = queue_state.get("issue-repo") or owner_repo
    design_repo_key = queue_state.get("design-repo", "")
    flyway_next_v = queue_state.get("flyway-next-v", "")
    meta_section_hashes = queue_state.get("design-section-hashes", "")

    has_meta = "yes" if queue_state else "no"
    queue_status = queue.state.get("status", "") if queue else state.meta_state

    # Branch detection
    workspace = str(topo.workspace)
    project = str(topo.project)
    single_repo = topo.workspace == topo.project

    workspace_branch = _run("git", "-C", workspace, "branch", "--show-current")
    project_branch = _run("git", "-C", project, "branch", "--show-current") if not single_repo else workspace_branch
    current_branch = workspace_branch

    # Corruption detection — via validate_queue (replaces corruption.py)
    corruption_findings = []
    if queue:
        corruption_findings = validate_queue(
            topo.workspace, queue, current_branch, base_branch,
        )
    try:
        from verification.repo_checks import check_plan_in_project
        for _ in check_plan_in_project(Path(project)):
            corruption_findings.append(Finding(
                scenario="PLAN_IN_PROJECT", severity="high",
                detail=f".plan tracked in project repo — migrate to .notes",
                actions=["migrate_plan_to_notes"],
                auto_recoverable=True,
                auto_action="migrate_plan_to_notes",
            ))
    except ImportError:
        pass

    # Branch mismatch — guard against empty strings from git failure (F6)
    branch_mismatch = "no"
    mismatch_detail = ""
    if not single_repo and workspace_branch and project_branch and workspace_branch != project_branch:
        branch_mismatch = "yes"
        mismatch_detail = f"workspace={workspace_branch} project={project_branch}"
    if branch_name and workspace_branch and workspace_branch != branch_name and workspace_branch != base_branch:
        if branch_mismatch == "no":
            branch_mismatch = "yes"
            mismatch_detail = f"meta={branch_name} actual={workspace_branch}"

    inferred_issue = ""
    if not issue_n and current_branch:
        m_issue = re.search(r'issue-(\d+)', current_branch)
        if m_issue:
            inferred_issue = m_issue.group(1)

    # File existence — check project, workspace, AND workspace_root (F5)
    has_arc42stories = "yes" if (topo.project / "ARC42STORIES.MD").exists() else "no"
    has_project_artifacts = "yes" if ("## Project Artifacts" in scope_text or "## Project Artifacts" in root_text) else "no"
    workspace_declined_flag = "yes" if ("workspace: declined" in scope_text or "workspace: declined" in root_text) else "no"

    has_platform_doc = _check_file(
        topo.project / "docs" / "PLATFORM.md",
        topo.workspace / "docs" / "PLATFORM.md",
        topo.workspace_root / "docs" / "PLATFORM.md",
    )

    has_protocols_dir = _check_dir(
        topo.project / "docs" / "protocols",
        topo.workspace / "docs" / "protocols",
        topo.workspace_root / "docs" / "protocols",
    )

    sources_path_obj = topo.project / "SOURCES.md"
    has_sources = "yes" if sources_path_obj.exists() else "no"
    sources_path = str(sources_path_obj) if sources_path_obj.exists() else ""

    m = _merge_search(r"\*\*Blog directory:\*\*\s*`([^`]+)`", scope_text, root_text)
    blog_dir = m.group(1) if m else ""
    if blog_dir and topo.slot_dir:
        expanded = Path(blog_dir).expanduser()
        if expanded.is_absolute():
            try:
                expanded.relative_to(topo.slot_dir)
            except ValueError:
                blog_dir = ""

    has_blog_routing = _check_file(
        Path.home() / ".claude" / "blog-routing.yaml",
        topo.project / "blog-routing.yaml",
        topo.workspace / "blog-routing.yaml",
        topo.workspace_root / "blog-routing.yaml",
    )

    m = _merge_search(r"\*\*Name:\*\*\s*(\S+)", scope_text, root_text)
    project_name = m.group(1) if m else ""

    _combined_text = scope_text + root_text
    has_writing_style_ref = "yes" if (
        re.search(r"writing[\s_-]?style.*\.md", _combined_text, re.IGNORECASE)
        or "blog-technical" in _combined_text.lower()
    ) else "no"

    # Worklog cross-check: detect unfinished work from prior sessions
    unfinished_work = "no"
    unfinished_branch = ""
    unfinished_issue = ""
    unfinished_warn = ""
    from queue_io import queue_dir as _queue_dir
    _qdir = _queue_dir(Path(workspace))
    _has_local_queue = ((_qdir / ".plan").exists() or (_qdir / ".queue").exists()
                        or (Path(workspace) / ".plan").exists())
    if not _has_local_queue:
        try:
            _lib = Path.home() / ".claude" / "lib"
            if str(_lib) not in sys.path:
                sys.path.insert(0, str(_lib))
            import worklog as _wl
            _conn = _wl.connect()
            _rows = _conn.execute(
                "SELECT wi.branch, wi.state, wii.issue_number, wii.issue_repo "
                "FROM work_items wi "
                "JOIN repos r ON wi.repo_id = r.id "
                "LEFT JOIN work_item_issues wii ON wii.work_item_id = wi.id "
                "WHERE r.path = ? AND wi.state IN ('active', 'paused') "
                "ORDER BY wi.id DESC LIMIT 1",
                (project,),
            ).fetchall()
            _conn.close()
            if _rows:
                _row = _rows[0]
                _ub = _row["branch"]
                if _ub and _ub != current_branch:
                    unfinished_work = "yes"
                    unfinished_branch = _ub
                    unfinished_issue = str(_row["issue_number"]) if _row["issue_number"] else ""
                    _branch_exists = _run("git", "-C", project, "rev-parse", "--verify", f"refs/heads/{_ub}")
                    if not _branch_exists:
                        unfinished_warn = f"db_branch_missing:{_ub}"
        except Exception:
            pass

    return {
        # Topology fields
        "WORKSPACE": workspace,
        "PROJECT": project,
        "GIT_ROOT": str(topo.git_root),
        "SINGLE_REPO": "yes" if single_repo else "no",
        "IN_WORKTREE": "yes" if topo.in_worktree else "no",
        "MAIN_WORKTREE_ROOT": str(topo.main_worktree_root) if topo.main_worktree_root else "",
        "IN_SLOT": "yes" if topo.layout == "slot" else "no",
        "SLOT_PATH": str(topo.slot_dir) if topo.slot_dir else "",
        "IN_ATTIC": "yes" if topo.slot_dir and "/attic/" in str(topo.slot_dir) else "no",
        "LANDED_NOT_ARCHIVED": ",".join(_scan_landed_not_archived(topo.slot_dir)) if topo.layout == "slot" else "",
        "IN_CLONE": "yes" if topo.in_clone else "no",
        "CLONE_DIR": str(topo.clone_dir) if topo.clone_dir else "",
        "IN_CANONICAL_FAMILY": "yes" if topo.in_canonical_family else "no",
        "NOTES_PATH": str(topo.notes_path) if topo.notes_path else "",
        "CLONE_PATH": str(topo.clone_path) if topo.clone_path else "",
        "FAMILY_ROOT": str(topo.family_root) if topo.family_root else "",
        # WorkState fields (F1/F3 — work/SKILL.md reads these)
        "ROUTE": state.route,
        "ON_MAIN": "yes" if state.on_main else "no",
        "STACK_DEPTH": str(state.stack_depth),
        "HAS_HANDOFF": "yes" if state.has_handoff else "no",
        "HANDOFF_PATH": state.handoff_path,
        "HAS_PLAN": "yes" if state.has_plan else "no",
        "HAS_QUEUE": "yes" if queue else ("yes" if state.has_plan else "no"),
        "LEGACY_LAYOUT": legacy_layout,
        "PLAN_PATH": state.plan_path,
        "QUEUE_PATH": state.plan_path,
        "ACTIVE_ISSUE": state.active_issue,
        "PLAN_POSITION": state.plan_position,
        "PLAN_BATCH": state.plan_batch,
        "META_STATE": state.meta_state,
        "QUEUE_STATUS": queue_status,
        # Items finished on a branch and awaiting the close ceremony (#517)
        **done_fields(queue),
        "META_IS_TRANSIENT": "yes" if state.meta_is_transient else "no",
        # CLAUDE.md fields (all from topo.project)
        "OWNER_REPO": owner_repo,
        "BASE_BRANCH": base_branch,
        "CLAUDE_OK": claude_ok,
        "WORKSPACE_OK": workspace_ok,
        "ISSUES_STATUS": issues_status,
        "GITHUB_PROJECT": github_project,
        "PROJECT_TYPE": project_type,
        "MATURITY_STAGE": maturity_stage,
        "PROJECT_NAME": project_name,
        "BLOG_DIR": blog_dir,
        "HAS_BLOG_ROUTING": has_blog_routing,
        "HAS_WRITING_STYLE_REF": has_writing_style_ref,
        "HAS_PROJECT_ARTIFACTS": has_project_artifacts,
        "WORKSPACE_DECLINED": workspace_declined_flag,
        "WORKSPACE_VALID": workspace_valid,
        "WORKSPACE_ERROR": workspace_error,
        # Branch state
        "CURRENT_BRANCH": current_branch,
        "PROJECT_BRANCH": project_branch,
        "BRANCH_NAME": branch_name,
        "BRANCH_MISMATCH": branch_mismatch,
        "MISMATCH_DETAIL": mismatch_detail,
        # .meta fields
        "PROJECT_SHA": project_sha,
        "ISSUE_N": issue_n,
        "ISSUE_REPO": issue_repo,
        "COVERS": covers,
        "INFERRED_ISSUE": inferred_issue,
        "HAS_META": has_meta,
        "DESIGN_REPO_KEY": design_repo_key,
        "FLYWAY_NEXT_V": flyway_next_v,
        "META_SECTION_HASHES": meta_section_hashes,
        # File existence
        "HAS_ARC42STORIES": has_arc42stories,
        "HAS_PLATFORM_DOC": has_platform_doc,
        "HAS_PROTOCOLS_DIR": has_protocols_dir,
        "HAS_SOURCES": has_sources,
        "SOURCES_PATH": sources_path,
        # Worklog cross-check
        "UNFINISHED_WORK": unfinished_work,
        "UNFINISHED_BRANCH": unfinished_branch,
        "UNFINISHED_ISSUE": unfinished_issue,
        "UNFINISHED_WARN": unfinished_warn,
        # Corruption detection
        "CORRUPTION_COUNT": str(len(corruption_findings)),
        "AUTO_RECOVERABLE": "yes" if corruption_findings and all(f.auto_recoverable for f in corruption_findings) else "no",
        **{f"CORRUPTION_{i}": f.scenario for i, f in enumerate(corruption_findings)},
        **{f"CORRUPTION_{i}_SEVERITY": f.severity for i, f in enumerate(corruption_findings)},
        **{f"CORRUPTION_{i}_DETAIL": f.detail for i, f in enumerate(corruption_findings)},
        **{f"CORRUPTION_{i}_ACTIONS": ",".join(f.actions) for i, f in enumerate(corruption_findings)},
        **{f"CORRUPTION_{i}_AUTO_ACTION": f.auto_action for i, f in enumerate(corruption_findings) if f.auto_action},
        **_check_sync_staleness(),
    }


if __name__ == '__main__':
    try:
        result = resolve()
    except RuntimeError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)
    for key, value in result.items():
        print(f"{key}={value}")
