"""Structured closure refs in workspace git refs (#618).

Records what happened when a branch closed — the complement of branch_base.py's
creation-time refs.  Stored as git refs in the workspace repo:

  refs/soredium/closed/<branch>       SHA the branch landed as on the base branch
  refs/soredium/closed-meta/<branch>  blob with structured metadata
"""
from __future__ import annotations

import datetime
import subprocess
from pathlib import Path
from typing import Optional

from git_util import git


CLOSED_REF = "refs/soredium/closed"
META_REF = "refs/soredium/closed-meta"


def _out(repo: Path, *args: str) -> str:
    result = git(repo, *args)
    return result.stdout.strip() if result.returncode == 0 else ""


def record(workspace: Path, branch: str, *,
           landed_sha: str,
           base_branch: str,
           issue: str = "",
           promoted: Optional[list[str]] = None,
           published: Optional[list[str]] = None) -> str:
    """Write closure refs for a closed branch. Returns the meta blob SHA."""
    git(workspace, "update-ref", f"{CLOSED_REF}/{branch}", landed_sha)

    lines = [
        f"landed_sha: {landed_sha}",
        f"landed_on: {base_branch}",
        f"promoted: {','.join(promoted or [])}",
        f"published: {','.join(published or [])}",
        f"closed: {datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}",
        f"issue: {issue}",
    ]
    blob_content = "\n".join(lines) + "\n"
    result = subprocess.run(
        ["git", "-C", str(workspace), "hash-object", "-w", "--stdin"],
        input=blob_content, capture_output=True, text=True)
    blob_sha = result.stdout.strip()
    if result.returncode != 0 or not blob_sha:
        return ""
    git(workspace, "update-ref", f"{META_REF}/{branch}", blob_sha)
    return blob_sha


def read(workspace: Path, branch: str) -> Optional[dict[str, str]]:
    """Read closure metadata for a branch. Returns None if no ref exists."""
    meta_sha = _out(workspace, "rev-parse", "--verify", "-q", f"{META_REF}/{branch}")
    if not meta_sha:
        return None
    content = _out(workspace, "cat-file", "blob", meta_sha)
    if not content:
        return None
    result: dict[str, str] = {}
    for line in content.splitlines():
        if ": " in line:
            key, _, value = line.partition(": ")
            result[key.strip()] = value.strip()
    return result


def closed_sha(workspace: Path, branch: str) -> str:
    """The SHA the branch landed as on the base branch, "" if not recorded.

    Git refuses a ref to a commit the repo does not hold, so a workspace that is
    a separate repo from its project has only the metadata, which is therefore
    read first (#730).
    """
    return ((read(workspace, branch) or {}).get("landed_sha", "")
            or _out(workspace, "rev-parse", "--verify", "-q", f"{CLOSED_REF}/{branch}"))


def list_closed(workspace: Path) -> list[str]:
    """Branch names with a recorded closure: a ref, metadata, or both."""
    output = _out(workspace, "for-each-ref", "--format=%(refname:lstrip=3)",
                  f"{CLOSED_REF}/", f"{META_REF}/")
    return sorted({name for name in output.splitlines() if name})


def remap(workspace: Path, mapping: dict[str, str]) -> list[str]:
    """Update closure refs whose landed SHA appears in `mapping` (old→new).

    Returns the branch names that were updated. Also rewrites the meta blob's
    landed_sha field so `read()` stays consistent with `closed_sha()`.
    """
    if not mapping:
        return []
    updated: list[str] = []
    for branch in list_closed(workspace):
        old = closed_sha(workspace, branch)
        if old not in mapping:
            continue
        new = mapping[old]
        git(workspace, "update-ref", f"{CLOSED_REF}/{branch}", new)
        meta = read(workspace, branch)
        if meta and meta.get("landed_sha") == old:
            meta["landed_sha"] = new
            lines = [f"{k}: {v}" for k, v in meta.items()]
            blob_content = "\n".join(lines) + "\n"
            result = subprocess.run(
                ["git", "-C", str(workspace), "hash-object", "-w", "--stdin"],
                input=blob_content, capture_output=True, text=True)
            blob_sha = result.stdout.strip()
            if result.returncode == 0 and blob_sha:
                git(workspace, "update-ref", f"{META_REF}/{branch}", blob_sha)
        updated.append(branch)
    return updated


def clear(workspace: Path, branch: str) -> None:
    """Remove closure refs for a branch."""
    git(workspace, "update-ref", "-d", f"{CLOSED_REF}/{branch}")
    git(workspace, "update-ref", "-d", f"{META_REF}/{branch}")
