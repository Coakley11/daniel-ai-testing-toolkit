"""A release gate: every condition is checked and reported; any failure makes the gate fail."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from . import regress
from .worktrees import git

# A safety net for obvious mistakes, not a replacement for a dedicated secret scanner.
SECRET_PATTERNS = {
    "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "AWS access key id": r"\bAKIA[0-9A-Z]{16}\b",
    "GitHub token": r"\bgh[pousr]_[A-Za-z0-9]{36,}\b",
    "Google API key": r"\bAIza[0-9A-Za-z_-]{35}\b",
}
MAX_SCAN = 1024 * 1024


def scan(repo: Path, extra: list[str], config_file: Path | None = None) -> list[str]:
    secrets = {name: re.compile(rx) for name, rx in SECRET_PATTERNS.items()}
    forbidden = {f"forbidden pattern {rx!r}": re.compile(rx) for rx in extra}
    hits = []
    for name in git(str(repo), "ls-files", "-z").split("\0"):
        path = repo / name
        if not name or not path.is_file() or path.stat().st_size > MAX_SCAN:
            continue
        data = path.read_bytes()
        if b"\0" in data:
            continue
        text = data.decode("utf-8", "replace")
        # The file and kind only: a report must never repeat the secret.
        # The config file spells out the forbidden patterns, so only the secret check applies to it.
        patterns = secrets if path == config_file else secrets | forbidden
        hits += [f"{name}: {kind}" for kind, rx in patterns.items() if rx.search(text)]
    return hits


def validate(config: dict[str, Any], repo: str | Path = ".",
             config_file: str | Path | None = None) -> list[dict[str, Any]]:
    root = Path(repo).resolve()
    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": ok, "detail": detail})

    if config.get("require_clean", True):
        dirty = git(str(root), "status", "--porcelain").splitlines()
        add("working tree is clean", not dirty, f"{len(dirty)} uncommitted file(s)" if dirty else "")
    if config.get("branch"):
        current = git(str(root), "rev-parse", "--abbrev-ref", "HEAD")
        add(f"on branch {config['branch']}", current == config["branch"], f"on {current}")
    for name in config.get("required_files", []):
        add(f"{name} exists", (root / name).is_file())
    version = config.get("version")
    if version:
        path = root / version["file"]
        found = re.search(version["pattern"], path.read_text(encoding="utf-8")) if path.is_file() else None
        value = found.group(1) if found else ""
        add("version found", bool(value), value)
        if value:
            tag = config.get("tag_format", "v{version}").format(version=value)
            add(f"tag {tag} is not already used", not git(str(root), "tag", "--list", tag))
    if config.get("results"):
        try:
            current = regress.load(root / config["results"])
            if config.get("baseline"):
                diff = regress.compare(current, regress.load(root / config["baseline"]))
                add("no new test failures", diff["clean"],
                    f"{len(diff['new'])} new, {len(diff['missing'])} not run")
            else:
                bad = regress.problems(current)
                add("tests ran and passed", not regress.nothing_executed(current) and not bad,
                    f"{len(current['files'])} file(s), {len(bad)} failing")
        except (OSError, ValueError) as err:
            add("test results are readable", False, str(err))
    hits = scan(root, config.get("forbidden", []), Path(config_file).resolve() if config_file else None)
    add("no secrets or forbidden patterns in tracked files", not hits, "; ".join(hits[:10]))
    return checks
