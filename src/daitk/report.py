"""Turn a results file (and optionally a baseline) into a Markdown report."""

from __future__ import annotations

from typing import Any

from . import regress


def markdown(current: dict[str, Any], baseline: dict[str, Any] | None = None, *, title: str = "Test report") -> str:
    files = current.get("files", {})
    bad = {f: r for f, r in files.items() if r["status"] != "passed"}
    lines = [f"# {title}", ""]
    if not files:
        lines += ["**No tests ran.** This is not a passing result.", ""]
    else:
        total = sum(r.get("seconds", 0) for r in files.values())
        lines += [f"- Test files: {len(files)}", f"- Passed: {len(files) - len(bad)}", f"- Failing: {len(bad)}",
                  f"- Total test time: {total:.1f} s", ""]
    if baseline is not None:
        diff = regress.compare(current, baseline)
        lines += ["## Compared with the baseline", "",
                  "**No new failures.**" if diff["clean"] else "**Not clean.**", ""]
        for heading, key in (("New failures", "new"), ("Not run this time", "missing"), ("Fixed", "fixed")):
            if diff[key]:
                lines += [f"### {heading} ({len(diff[key])})", ""] + [f"- `{x}`" for x in diff[key]] + [""]
    if bad:
        lines += ["## Failing files", "", "| File | Status | Tests reported |", "|---|---|---|"]
        lines += [f"| `{f}` | {r['status']} | {len(r.get('failed') or [])} |" for f, r in sorted(bad.items())]
        lines.append("")
    slow = sorted(files.items(), key=lambda kv: kv[1].get("seconds", 0), reverse=True)[:5]
    if slow:
        lines += ["## Slowest files", ""] + [f"- `{f}`: {r.get('seconds', 0):.1f} s" for f, r in slow] + [""]
    return "\n".join(lines)
