"""Audit git worktrees: which hold work that exists nowhere else, and which are safe to remove. Read-only."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path
from typing import Any


def git(repo: str, *args: str) -> str:
    done = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace")
    if done.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {done.stderr.strip()}")
    return done.stdout.strip()


def listed(repo: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for block in git(repo, "worktree", "list", "--porcelain").split("\n\n"):
        item: dict[str, str] = {}
        for line in block.splitlines():
            key, _, value = line.partition(" ")
            item[key] = value
        if "worktree" in item:
            out.append(item)
    return out


def default_base(repo: str) -> str:
    for ref in ("origin/HEAD", "origin/main", "origin/master", "main", "master"):
        try:
            git(repo, "rev-parse", "--verify", "--quiet", ref)
            return ref
        except RuntimeError:
            continue
    raise RuntimeError("no base branch found; pass --base")


def audit(repo: str = ".", base: str = "") -> list[dict[str, Any]]:
    base = base or default_base(repo)
    git(repo, "rev-parse", "--verify", base)
    rows = []
    for i, item in enumerate(listed(repo)):
        path = item["worktree"]
        row: dict[str, Any] = {"path": path, "branch": item.get("branch", "").removeprefix("refs/heads/") or "(detached)",
                               "main": i == 0, "uncommitted": 0, "unmerged": 0, "age_days": None}
        if "bare" in item:
            continue
        if not Path(path).is_dir():
            row["verdict"] = "missing: run 'git worktree prune'"
            rows.append(row)
            continue
        row["uncommitted"] = len(git(path, "status", "--porcelain").splitlines())
        # "git cherry" treats a commit that was cherry-picked into base as merged.
        row["unmerged"] = sum(1 for line in git(path, "cherry", base, "HEAD").splitlines() if line.startswith("+"))
        row["age_days"] = int((time.time() - int(git(path, "log", "-1", "--format=%ct"))) / 86400)
        if row["uncommitted"]:
            row["verdict"] = "keep: uncommitted files"
        elif row["unmerged"]:
            row["verdict"] = f"keep: {row['unmerged']} commit(s) not in {base}"
        elif row["main"]:
            row["verdict"] = "main checkout"
        elif "locked" in item:
            row["verdict"] = "keep: locked"
        else:
            row["verdict"] = "safe to remove"
        rows.append(row)
    return rows
