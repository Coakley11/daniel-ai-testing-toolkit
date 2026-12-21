"""The ``daitk`` command."""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from pathlib import Path

from . import __version__, health, proc, regress, release, remote, report, worktrees


def _toml(path: str, section: str) -> dict:
    with open(path, "rb") as fh:
        data = tomllib.load(fh)
    if section not in data:
        raise ValueError(f"{path} has no [{section}] section")
    return data[section]


def _write(path: str, text: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text, encoding="utf-8")


def cmd_regress(a: argparse.Namespace) -> int:
    free = proc.available_mb()
    if a.min_free_mb and free is not None and free < a.min_free_mb:
        print(f"not started: {free:.0f} MB available, {a.min_free_mb} MB required", file=sys.stderr)
        return 3
    baseline = regress.load(a.baseline) if a.baseline else None  # fail before a long run, not after
    # An interrupted run must not leave an older results file behind to be read as this run's.
    Path(a.out).unlink(missing_ok=True)
    data = regress.run(a.paths, pattern=a.pattern, command=a.command, timeout=a.timeout, jobs=a.jobs)
    _write(a.out, json.dumps(data, indent=1))
    bad = regress.problems(data)
    print(f"{len(data['files'])} file(s); {len(bad)} failing; results in {a.out}")
    for file in sorted(bad):
        print(f"  {data['files'][file]['status']}: {file}")
    if baseline is None:
        if regress.nothing_executed(data):
            print("  no test was executed")
            return 1
        return 1 if bad else 0
    diff = regress.compare(data, baseline)
    for key, label in (("new", "NEW"), ("missing", "NOT RUN"), ("fixed", "fixed")):
        for item in diff[key]:
            print(f"  {label}: {item}")
    return 0 if diff["clean"] else 1


def cmd_report(a: argparse.Namespace) -> int:
    baseline = regress.load(a.baseline) if a.baseline else None
    text = report.markdown(regress.load(a.results), baseline, title=a.title)
    if a.out:
        _write(a.out, text)
    else:
        print(text)
    return 0


def cmd_memory(a: argparse.Namespace) -> int:
    command = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
    if not command:
        print("give a command after --", file=sys.stderr)
        return 2
    free = proc.available_mb()
    if a.min_free_mb and free is not None and free < a.min_free_mb:
        print(f"not started: {free:.0f} MB available, {a.min_free_mb} MB required", file=sys.stderr)
        return 3
    result = proc.run(command, timeout=a.timeout, sample_memory=True, capture=False, max_mb=a.max_mb)
    summary = {"seconds": result.seconds, "peak_mb": result.peak_mb, "returncode": result.returncode,
               "timed_out": result.timed_out, "over_budget": bool(a.max_mb and result.peak_mb > a.max_mb)}
    print("daitk memory:", json.dumps(summary), file=sys.stderr)
    if a.out:
        _write(a.out, json.dumps(summary, indent=1))
    return 1 if summary["over_budget"] or result.timed_out else result.returncode


def cmd_worktrees(a: argparse.Namespace) -> int:
    rows = worktrees.audit(a.repo, a.base)
    if a.json:
        print(json.dumps(rows, indent=1))
        return 0
    for row in rows:
        age = "?" if row["age_days"] is None else f"{row['age_days']}d"
        print(f"{row['verdict']:<40} {row['branch']:<40} {age:>5}  {row['path']}")
    return 0


def cmd_health(a: argparse.Namespace) -> int:
    if a.config:
        targets = _toml(a.config, "health")["targets"]
    elif a.url:
        targets = [{"url": a.url, "status": a.status, "contains": a.contains, "absent": a.absent,
                    "max_seconds": a.max_seconds}]
    else:
        print("give a URL or --config", file=sys.stderr)
        return 2
    results = [health.check(t, retries=a.retries, delay=a.delay) for t in targets]
    for r in results:
        print(f"{'ok  ' if r['ok'] else 'FAIL'} {r['url']} ({r['seconds']} s)")
        for problem in r["problems"]:
            print(f"     {problem}")
    return 0 if results and all(r["ok"] for r in results) else 1


def cmd_release(a: argparse.Namespace) -> int:
    checks = release.validate(_toml(a.config, "release"), a.repo, a.config)
    for c in checks:
        print(f"{'ok  ' if c['ok'] else 'FAIL'} {c['check']}" + (f"  ({c['detail']})" if c["detail"] else ""))
    passed = all(c["ok"] for c in checks)
    print("release gate: PASS" if passed else "release gate: FAIL")
    return 0 if passed else 1


def cmd_remote(a: argparse.Namespace) -> int:
    return remote.run(_toml(a.config, "remote"), repo=a.repo, out=a.out, dry_run=a.dry_run)


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="daitk", description="Testing and release tools with no dependencies.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="tool", required=True)

    s = sub.add_parser("regress", help="run test files one per process and compare with a baseline")
    s.add_argument("paths", nargs="*")
    s.add_argument("--pattern", default="test_*.py")
    s.add_argument("--command", default="", help="template with {python} and {file}")
    s.add_argument("--timeout", type=float, default=300)
    s.add_argument("-j", "--jobs", type=int, default=1)
    s.add_argument("--baseline")
    s.add_argument("--out", default="daitk-results.json")
    s.add_argument("--min-free-mb", type=int, default=0)
    s.set_defaults(func=cmd_regress)

    s = sub.add_parser("report", help="write a Markdown report from results")
    s.add_argument("results")
    s.add_argument("--baseline")
    s.add_argument("--title", default="Test report")
    s.add_argument("--out")
    s.set_defaults(func=cmd_report)

    s = sub.add_parser("memory", help="run a command and measure its peak memory")
    s.add_argument("--max-mb", type=float, help="stop the command above this")
    s.add_argument("--min-free-mb", type=int, default=0, help="do not start with less available memory")
    s.add_argument("--timeout", type=float)
    s.add_argument("--out")
    s.add_argument("cmd", nargs=argparse.REMAINDER)
    s.set_defaults(func=cmd_memory)

    s = sub.add_parser("worktrees", help="audit git worktrees (read-only)")
    s.add_argument("repo", nargs="?", default=".")
    s.add_argument("--base", default="")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_worktrees)

    s = sub.add_parser("health", help="check a deployed URL")
    s.add_argument("url", nargs="?")
    s.add_argument("--config")
    s.add_argument("--status", type=int, default=200)
    s.add_argument("--contains", action="append", default=[])
    s.add_argument("--absent", action="append", default=[])
    s.add_argument("--max-seconds", type=float)
    s.add_argument("--retries", type=int, default=0)
    s.add_argument("--delay", type=float, default=5)
    s.set_defaults(func=cmd_health)

    s = sub.add_parser("release", help="validate that a release is ready")
    s.add_argument("--config", default="daitk.toml")
    s.add_argument("--repo", default=".")
    s.set_defaults(func=cmd_release)

    s = sub.add_parser("remote", help="run committed code on another machine over SSH (experimental)")
    s.add_argument("--config", default="daitk.toml")
    s.add_argument("--repo", default=".")
    s.add_argument("--out", default="remote-results")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(func=cmd_remote)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return args.func(args)
    except (OSError, ValueError, RuntimeError, KeyError, tomllib.TOMLDecodeError) as err:
        print(f"daitk: {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
