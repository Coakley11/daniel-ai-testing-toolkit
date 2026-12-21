"""Run every test file in its own process and compare the run with a baseline.

One process per file means a crash, hang or leaked global in one file cannot change the result of another.
The comparison answers the question that matters on a project with existing failures: what did *this change* break?

A file's status is ``passed``, ``skipped`` (every test skipped), or one of the problems: ``failed``, ``timeout``,
``no-tests`` (nothing was collected) and ``incomplete`` (the runner exited cleanly without printing its summary).
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from . import proc

_FAILED = (re.compile(r"^(?:FAILED|ERROR) (\S+::\S+)", re.M),        # pytest
           re.compile(r"^(?:FAIL|ERROR): (\S+ \([^)]+\))", re.M))    # unittest


PROBLEMS = ("failed", "timeout", "no-tests", "incomplete")
STATUSES = ("passed", "skipped") + PROBLEMS

_UNITTEST_RAN = re.compile(r"^Ran (\d+) tests? in ", re.M)
_UNITTEST_SKIPPED = re.compile(r"^(?:OK|FAILED|NO TESTS RAN) \(.*?skipped=(\d+)", re.M)
_PYTEST_SUMMARY = re.compile(r"^(?:=+ )?((?:\d+ \w+(?:, )?)+|no tests ran) in [\d.]+s\b.*$", re.M)


def counts(output: str) -> tuple[int, int] | None:
    """(tests executed, tests skipped) from the runner's own summary; None when there is no summary."""
    ran = _UNITTEST_RAN.findall(output)
    if ran:
        skipped = _UNITTEST_SKIPPED.findall(output)
        k = int(skipped[-1]) if skipped else 0
        return max(0, int(ran[-1]) - k), k
    summary = _PYTEST_SUMMARY.findall(output)
    if not summary:
        return None
    found = {word: int(n) for n, word in re.findall(r"(\d+) (\w+)", summary[-1])}
    executed = sum(found.get(w, 0) for w in ("passed", "failed", "error", "errors", "xfailed", "xpassed"))
    return executed, found.get("skipped", 0)


def default_command() -> str:
    try:
        import pytest  # noqa: F401

        return "{python} -m pytest -q -rfE {file}"
    except ImportError:
        return "{python} -m unittest {file}"


def split_command(template: str, file: str) -> list[str]:
    """``{python}`` and ``{file}`` are substituted after splitting, so paths with spaces stay whole."""
    parts = shlex.split(template, posix=os.name != "nt")
    return [p.strip('"').replace("{python}", sys.executable).replace("{file}", file) for p in parts]


def discover(paths: list[str], pattern: str, root: Path) -> list[str]:
    found: set[str] = set()
    for raw in paths or ["."]:
        path = (root / raw).resolve()  # the same spelling as root, also through links such as macOS /var
        if path.is_file():
            found.add(path.relative_to(root).as_posix())
        elif path.is_dir():
            for item in path.rglob(pattern):
                rel = item.relative_to(root)
                if item.is_file() and not any(p.startswith(".") or p in {"node_modules", "venv", "__pycache__"}
                                              for p in rel.parts[:-1]):
                    found.add(rel.as_posix())
        else:
            raise FileNotFoundError(f"no such test path: {raw}")
    return sorted(found)


def run_file(file: str, template: str, timeout: float, root: Path) -> dict[str, Any]:
    result = proc.run(split_command(template, file), timeout=timeout, cwd=str(root))
    failed = sorted({m for rx in _FAILED for m in rx.findall(result.output)})
    found = counts(result.output)
    known_runner = "pytest" in template or "unittest" in template
    if result.timed_out:
        status = "timeout"
    elif found == (0, 0) and result.returncode in (0, 5):
        status = "no-tests"
    elif result.returncode != 0:
        status = "failed"
    elif found is None and known_runner:
        status = "incomplete"  # for example the process exited in the middle of the tests
    elif found is not None and found[0] == 0:
        status = "skipped"
    else:
        status = "passed"
    entry: dict[str, Any] = {"status": status, "returncode": result.returncode, "seconds": result.seconds,
                             "failed": failed}
    if found is not None:
        entry["executed"], entry["skipped"] = found
    if status in PROBLEMS:
        entry["tail"] = result.output[-2000:]
    return entry


def run(paths: list[str], *, pattern: str = "test_*.py", command: str = "", timeout: float = 300, jobs: int = 1,
        root: str | Path = ".") -> dict[str, Any]:
    base = Path(root).resolve()
    template = command or default_command()
    files = discover(paths, pattern, base)
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        results = list(pool.map(lambda f: run_file(f, template, timeout, base), files))
    return {"version": 1, "command": template, "files": dict(zip(files, results))}


def problems(run_data: dict[str, Any]) -> dict[str, list[str]]:
    """{file: [failing test ids]}; a problem file with no parsed ids is listed with an empty list."""
    return {f: list(r.get("failed") or []) for f, r in run_data.get("files", {}).items() if r["status"] in PROBLEMS}


def nothing_executed(run_data: dict[str, Any]) -> bool:
    """True when there are no files, or every file reports that it executed no test."""
    return all(r.get("executed") == 0 for r in run_data.get("files", {}).values())


def _worse(file: str, now: dict[str, Any], old: dict[str, Any] | None) -> list[str]:
    """What is new about a problem file compared with its baseline entry."""
    tests = list(now.get("failed") or [])
    named = [f"{file}: {t}" for t in tests]
    if old is None or old["status"] not in PROBLEMS:
        return named or [f"{file}: {now['status']}"]
    if now["status"] != old["status"]:
        return [f"{file}: now {now['status']} (was {old['status']})"]
    before = list(old.get("failed") or [])
    if tests:
        return [f"{file}: {t}" for t in tests if t not in before]
    if before:
        return [f"{file}: now {now['status']} without reporting any test"]
    if now.get("returncode") != old.get("returncode"):
        return [f"{file}: exit code {now.get('returncode')} (was {old.get('returncode')})"]
    return []


def compare(current: dict[str, Any], baseline: dict[str, Any]) -> dict[str, Any]:
    """New and fixed failures, plus whatever the baseline ran that this run did not.

    A run that did not happen is not a pass: an empty run, a missing file, or fewer executed tests in a file
    than before makes the comparison not clean.
    """
    files, before = current.get("files", {}), baseline.get("files", {})
    new: list[str] = []
    fixed: list[str] = []
    missing = sorted(set(before) - set(files))
    for file, now in files.items():
        old = before.get(file)
        if now["status"] in PROBLEMS:
            new.extend(_worse(file, now, old))
        if old is None:
            continue
        if old["status"] in PROBLEMS:
            if now["status"] == "passed":
                fixed.append(file)
            elif now["status"] == old["status"] and now.get("failed"):
                fixed.extend(f"{file}: {t}" for t in old.get("failed") or [] if t not in now["failed"])
        had, has = old.get("executed"), now.get("executed")
        if had and (has is not None and has < had or has is None and now["status"] not in PROBLEMS):
            missing.append(f"{file}: {had} test(s) ran before, {has if has is not None else 'unknown'} now")
    if files and nothing_executed(current):
        missing.append("no test was executed")
    clean = bool(files) and not new and not missing
    return {"clean": clean, "new": sorted(new), "fixed": sorted(fixed), "missing": sorted(missing)}


def load(path: str | Path) -> dict[str, Any]:
    """Read a results file, refusing anything that is not one: a damaged baseline must not compare as clean."""
    def bad(why: str) -> ValueError:
        return ValueError(f"{path} is not a daitk results file: {why}")

    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as err:
        raise bad(f"unreadable ({err})") from err
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("files"), dict):
        raise bad("expected version 1 and a 'files' table")
    for name, entry in data["files"].items():
        if not isinstance(entry, dict) or entry.get("status") not in STATUSES:
            raise bad(f"{name} has no valid status")
        failed = entry.get("failed", [])
        if not isinstance(failed, list) or not all(isinstance(t, str) for t in failed):
            raise bad(f"{name} has a malformed 'failed' list")
        for key in ("executed", "skipped"):
            if key in entry and (type(entry[key]) is not int or entry[key] < 0):
                raise bad(f"{name} has a malformed '{key}' count")
        if "seconds" in entry and type(entry["seconds"]) not in (int, float):
            raise bad(f"{name} has a malformed 'seconds' value")
    return data
