"""Decide what `work continue` (or `work next`) runs, from the queue alone.

To the user there is one command: carry on. `work`, `work start` without an
issue, `work continue` and `work next` are spellings of it. Whether that means continuing the active item, picking up the item
a branch belongs to, starting the next one or closing what is finished is state
the queue already holds, so it is decided here and never by the caller.

The one thing the queue cannot know is that the active item is finished. A
session that has finished it says so with `done`; nothing else marks an item
done, so typing `next` on unfinished work loses nothing.

Pure: reads its arguments, touches nothing.
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "work-slot"))
from plan_manager import PlanTree, LeafItem, flatten_leaves

ROUTED = ("start", "continue", "next", "done")


@dataclass(frozen=True)
class Route:
    run: str = ""        # pipeline to run; "" when nothing runs
    reason: str = ""
    activate: str = ""   # open item to make active before running
    issue: str = ""      # the item the route concerns
    title: str = ""
    stop: str = ""       # "", "end", "nothing" or "decision"
    detail: str = ""
    offer: bool = False  # finished items are waiting: weigh wrapping up
    next_item: str = ""
    next_title: str = ""
    next_scale: str = ""
    next_complexity: str = ""
    done_waiting: int = 0


def _number(ref: str) -> str:
    return ref.rpartition("#")[2]


def _branch_issue(branch: str) -> str:
    m = re.match(r"issue-(\d+)(?:-|$)", branch)
    return m.group(1) if m else ""


def _open(leaves: list[LeafItem]) -> list[LeafItem]:
    return [i for i in leaves
            if not i.completed and not i.active and not i.done_branch]


def _enrich_offer(r: Route, leaves: list[LeafItem]) -> Route:
    if not r.offer:
        return r
    open_items = _open(leaves)
    nxt = open_items[0] if open_items else None
    done_items = [l for l in leaves if l.done_branch]
    return Route(
        run=r.run, reason=r.reason, activate=r.activate, issue=r.issue,
        title=r.title, stop=r.stop, detail=r.detail, offer=r.offer,
        next_item=str(nxt.ref) if nxt else "",
        next_title=nxt.title if nxt else "",
        next_scale=(nxt.scale or "unknown") if nxt else "",
        next_complexity=(nxt.complexity or "unknown") if nxt else "",
        done_waiting=len(done_items),
    )


def route(command: str, queue: Optional[PlanTree], branch: str, base_branch: str,
          stack_depth: int = 0, active_branch_stamped: bool = False,
          paused_branches: list[str] | None = None) -> Route:
    if command not in ROUTED or queue is None:
        return Route(run=command, reason="direct" if command not in ROUTED else "no_queue")

    leaves = flatten_leaves(queue)
    done = [l for l in leaves if l.done_branch]
    n_done = len(done)
    active = next((l for l in leaves if l.active), None)
    on_base = not branch or branch == base_branch
    on_completed_branch = False
    if not on_base:
        number = _branch_issue(branch)
        if number and any(_number(str(i.ref)) == number for i in leaves if i.completed):
            on_completed_branch = True
    on_finished_branch = any(i.done_branch == branch for i in done)

    DONE_ITEM_THRESHOLD = 5
    if command in ("start", "next") and n_done >= DONE_ITEM_THRESHOLD:
        return Route(stop="decision", reason="done_items_blocked",
                     done_waiting=n_done,
                     detail=f"{n_done} done items waiting to land — "
                            f"run `work end` to land them before starting more work")

    result: Route
    state_branch = queue.state.get("branch", "")

    if active is not None:
        if active_branch_stamped and state_branch:
            result = Route(stop="decision", reason="stale_active_item",
                           issue=str(active.ref), title=active.title,
                           done_waiting=n_done,
                           detail=f"{active.ref} is active but its branch "
                                  f"{state_branch} is stamped closed — mark it done "
                                  f"and advance the queue")
            return _enrich_offer(result, leaves)
        if command == "done":
            if not state_branch:
                result = Route(stop="decision", reason="item_never_started",
                               issue=str(active.ref), title=active.title,
                               done_waiting=n_done,
                               detail=f"{active.ref} has no branch — it was never started; "
                                      f"start it first or defer it")
            else:
                result = Route(run="done", reason="mark_done", issue=str(active.ref),
                               title=active.title, offer=True, done_waiting=n_done)
        elif command in ("start", "next"):
            result = Route(stop="decision", reason="current_item_not_released",
                           issue=str(active.ref), title=active.title, done_waiting=n_done,
                           detail=f"{active.ref} is active; release it before moving on")
        elif on_base or on_finished_branch or on_completed_branch:
            if (on_completed_branch or on_finished_branch) and not on_base and command == "continue":
                if not state_branch:
                    result = Route(run="start", reason="completed_branch_auto_advance",
                                   issue=str(active.ref), title=active.title,
                                   done_waiting=n_done)
                else:
                    result = Route(run="continue", reason="completed_branch_auto_advance",
                                   issue=str(active.ref), title=active.title,
                                   done_waiting=n_done)
            elif on_completed_branch and not on_base:
                result = Route(stop="decision", reason="on_completed_branch",
                               issue=str(active.ref), done_waiting=n_done,
                               detail=f"checked out on {branch} which belongs to a completed "
                                      f"item — switch to the base branch or the active branch")
            elif not state_branch:
                result = Route(run="start", reason="active_item_not_started",
                               issue=str(active.ref), title=active.title, done_waiting=n_done)
            elif on_base and command == "continue":
                result = Route(run="continue", reason="post_landing_continue",
                               issue=str(active.ref), title=active.title, done_waiting=n_done)
            else:
                result = Route(stop="decision", reason="active_branch_not_checked_out",
                               issue=str(active.ref), done_waiting=n_done,
                               detail=f"{active.ref} is active on {state_branch}, "
                                      f"which is not the branch checked out")
        else:
            result = Route(run="continue", reason="active_work", issue=str(active.ref),
                           title=active.title, done_waiting=n_done)
    else:
        open_items = _open(leaves)

        if (on_completed_branch or on_finished_branch) and not on_base and command == "continue":
            if open_items:
                item = open_items[0]
                result = Route(run="start", reason="completed_branch_auto_advance",
                               activate=str(item.ref), issue=str(item.ref),
                               title=item.title, done_waiting=n_done)
            else:
                result = Route(stop="end", reason="queue_drained",
                               done_waiting=n_done,
                               detail="all items complete — run work end to close")
        elif on_completed_branch and not on_base:
            result = Route(stop="decision", reason="on_completed_branch",
                           done_waiting=n_done,
                           detail=f"checked out on {branch} which belongs to a completed "
                                  f"item — switch to the base branch")
        elif not on_base and not on_finished_branch:
            number = _branch_issue(branch)
            matches = [i for i in open_items if number and _number(str(i.ref)) == number]
            if len(matches) == 1:
                item = matches[0]
                result = Route(run="continue", reason="branch_item_activated",
                               activate=str(item.ref), issue=str(item.ref), title=item.title,
                               done_waiting=n_done)
            elif not matches:
                result = Route(stop="decision", reason="branch_matches_no_open_item",
                               detail=f"on {branch}, which belongs to no open queue item",
                               done_waiting=n_done)
            else:
                result = Route(stop="decision", reason="branch_matches_several_items",
                               detail=f"on {branch}; open items "
                                      f"{', '.join(str(i.ref) for i in matches)} all carry that number",
                               done_waiting=n_done)
        elif on_base and stack_depth > 0:
            orphaned = []
            if paused_branches:
                for pb in paused_branches:
                    pnum = _branch_issue(pb)
                    if pnum and not any(_number(str(i.ref)) == pnum
                                        for i in leaves
                                        if not i.completed):
                        orphaned.append(pb)
            if orphaned and len(orphaned) == len(paused_branches or []):
                result = Route(stop="decision", reason="paused_items_all_closed",
                               done_waiting=n_done,
                               detail=f"all paused branches ({', '.join(orphaned)}) belong "
                                      f"to closed queue items — clear the pause stack")
            else:
                result = Route(run="resume", reason="paused_work", done_waiting=n_done,
                               detail=f"{stack_depth} paused branch(es) on the stack"
                               + (f" ({len(orphaned)} orphaned)" if orphaned else ""))
        elif open_items:
            item = open_items[0]
            result = Route(run="start", reason="next_open_item", activate=str(item.ref),
                           issue=str(item.ref), title=item.title, done_waiting=n_done)
        elif done:
            result = Route(stop="nothing", reason="done_items_informational",
                           detail=f"{len(done)} finished item(s) waiting; run work end when ready",
                           done_waiting=n_done)
        else:
            result = Route(stop="nothing", reason="queue_empty",
                           detail="the queue has no open item; find work or name an issue")

    return _enrich_offer(result, leaves)
