#!/usr/bin/env python3
"""Mechanical squashing of trivially-squashable branches.

Handles branches where every commit matches a known-safe pattern: one
substantive commit + N wip:/chore:/style:, all chore:, all style:, or a single
commit. Anything else is left for the git-squash skill (judgment), and so is a
branch of only wip: commits: no subject on it says what changed (#735).

Only the branch's own commits are looked at and squashed. What it was stacked on
stays underneath it untouched.

Called as a pipeline step before squash_review. Records the squash
review marker so the branch passes review_status afterwards.
"""
from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "project"))
import squash_marker  # noqa: E402

WIP_PREFIXES = ("wip:", "wip(", "checkpoint:", "savepoint:", "temp:")
CHORE_PREFIXES = ("chore:", "chore(")
STYLE_PREFIXES = ("style:", "style(")


@dataclass
class Classification:
    trivial: bool
    pattern: str
    substantive_message: str = ""


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args],
                          capture_output=True, text=True)


def _commit_messages(repo: Path, base: str, branch: str) -> list[str]:
    r = _git(repo, "log", "--format=%s", f"{base}..{branch}")
    if r.returncode != 0:
        return []
    return r.stdout.strip().splitlines() if r.stdout.strip() else []


def _is_wip(msg: str) -> bool:
    lower = msg.lower()
    return any(lower.startswith(p) for p in WIP_PREFIXES)


def _is_chore(msg: str) -> bool:
    lower = msg.lower()
    return any(lower.startswith(p) for p in CHORE_PREFIXES)


def _is_style(msg: str) -> bool:
    lower = msg.lower()
    return any(lower.startswith(p) for p in STYLE_PREFIXES)


def _is_noise(msg: str) -> bool:
    return _is_wip(msg) or _is_chore(msg) or _is_style(msg)


def classify_branch(repo: Path, branch: str, base: str) -> Classification:
    messages = _commit_messages(repo, squash_marker.own_base(repo, branch, base), branch)
    if not messages:
        return Classification(trivial=True, pattern="no_commits")

    if len(messages) == 1:
        return Classification(trivial=True, pattern="single_commit",
                              substantive_message=messages[0])

    if all(_is_wip(m) for m in messages):
        return Classification(trivial=False, pattern="all_wip")

    if all(_is_chore(m) for m in messages):
        return Classification(trivial=True, pattern="all_chore")

    if all(_is_style(m) for m in messages):
        return Classification(trivial=True, pattern="all_noise")

    substantive = [m for m in messages if not _is_noise(m)]
    if len(substantive) == 1:
        return Classification(trivial=True, pattern="one_substantive_plus_noise",
                              substantive_message=substantive[0])

    return Classification(trivial=False, pattern="mixed")


def squash_trivial(repo: Path, branch: str, base: str,
                   issue_ref: str = "") -> None:
    """Squash a trivially-squashable branch in place and record the review marker."""
    classification = classify_branch(repo, branch, base)
    if not classification.trivial or classification.pattern in ("single_commit", "no_commits"):
        return

    start = squash_marker.own_base(repo, branch, base)
    message_args: list[str] = []
    message = ""
    if classification.substantive_message:
        # The whole message, with its body and issue reference, not the subject alone.
        for line in _git(repo, "log", "--format=%H %s", f"{start}..{branch}").stdout.splitlines():
            sha, _, subject = line.partition(" ")
            if subject == classification.substantive_message:
                message_args = ["-C", sha]
    elif classification.pattern == "all_chore":
        message = f"chore: combined chore commits"
        if issue_ref:
            message += f" {issue_ref}"
    else:
        message = f"squash: combined commits"
        if issue_ref:
            message += f" {issue_ref}"

    current = _git(repo, "branch", "--show-current").stdout.strip()
    was_on_branch = (current == branch)
    if not was_on_branch:
        r = _git(repo, "checkout", branch)
        if r.returncode != 0:
            raise RuntimeError(f"cannot checkout {branch}: {r.stderr.strip()}")

    original_tip = _git(repo, "rev-parse", "HEAD").stdout.strip()
    base_sha = _git(repo, "merge-base", start, branch).stdout.strip()
    r = _git(repo, "reset", "--soft", base_sha)
    if r.returncode != 0:
        raise RuntimeError(f"reset --soft failed: {r.stderr.strip()}")
    r = _git(repo, "commit", *(message_args or ["-m", message]))
    if r.returncode != 0:
        _git(repo, "reset", "--soft", original_tip)
        raise RuntimeError(f"commit failed: {r.stderr.strip()}")

    squash_marker.mark(repo, branch)

    if not was_on_branch:
        _git(repo, "checkout", current)
