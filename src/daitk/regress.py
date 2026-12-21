"""Run every test file in its own process and compare the run with a baseline.

One process per file means a crash, hang or leaked global in one file cannot change the result of another.
The comparison answers the question that matters on a project with existing failures: what did *this change* break?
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
        path = root / raw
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
    status = "timeout" if result.timed_out else "passed" if result.returncode == 0 else "failed"
    entry: dict[str, Any] = {"status": status, "returncode": result.returncode, "seconds": result.seconds,
                             "failed": failed}
    if status != "passed":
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
    """{file: [failing test ids]}; a failing file with no parsed ids is listed with an empty list."""
    return {f: list(r.get("failed") or []) for f, r in run_data.get("files", {}).items() if r["status"] != "passed"}


def compare(current: dict[str, Any], baseline: dict[str, Any]) -> dict[str, Any]:
    """New and fixed failures, plus files the baseline ran that this run did not.

    A run that did not happen is not a pass: an empty run, or missing files, makes the comparison not clean.
    """
    now, before = problems(current), problems(baseline)
    new: list[str] = []
    fixed: list[str] = []
    for file, tests in now.items():
        if file not in before:
            new.extend(f"{file}: {t}" for t in tests) if tests else new.append(file)
            continue
        new.extend(f"{file}: {t}" for t in tests if t not in before[file])
        # A file that failed test by test and now dies as a whole is worse, not the same.
        if before[file] and not tests:
            new.append(f"{file}: now fails without reporting any test ({current['files'][file]['status']})")
    for file, tests in before.items():
        if file not in current.get("files", {}):
            continue
        if file not in now:
            fixed.append(file)
        else:
            fixed.extend(f"{file}: {t}" for t in tests if t not in now[file] and now[file])
    missing = sorted(set(baseline.get("files", {})) - set(current.get("files", {})))
    clean = bool(current.get("files")) and not new and not missing
    return {"clean": clean, "new": sorted(new), "fixed": sorted(fixed), "missing": missing}


def load(path: str | Path) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("files"), dict):
        raise ValueError(f"{path} is not a daitk results file")
    return data
