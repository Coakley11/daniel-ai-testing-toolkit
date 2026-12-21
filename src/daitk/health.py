"""Check that a deployment answers, with the expected status and content, within a time limit."""

from __future__ import annotations

import time
import urllib.error
import urllib.request
from typing import Any

MAX_BYTES = 2 * 1024 * 1024


def fetch(url: str, timeout: float) -> tuple[int, str]:
    if not url.lower().startswith(("http://", "https://")):
        raise ValueError("only http and https URLs can be checked")
    request = urllib.request.Request(url, headers={"User-Agent": "daitk-health"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read(MAX_BYTES).decode("utf-8", "replace")
    except urllib.error.HTTPError as err:
        return err.code, err.read(MAX_BYTES).decode("utf-8", "replace")


def check(target: dict[str, Any], *, retries: int = 0, delay: float = 5.0, timeout: float = 30.0) -> dict[str, Any]:
    """``target``: url, status (200), contains [..], absent [..], max_seconds."""
    url = target["url"]
    problems: list[str] = []
    seconds = 0.0
    for attempt in range(retries + 1):
        problems = []
        started = time.monotonic()
        try:
            status, body = fetch(url, timeout)
        except (OSError, ValueError) as err:
            status, body = 0, ""
            problems.append(f"request failed: {getattr(err, 'reason', err)}")
        seconds = round(time.monotonic() - started, 2)
        if status:
            if status != target.get("status", 200):
                problems.append(f"status {status}, expected {target.get('status', 200)}")
            problems += [f"missing text: {t!r}" for t in target.get("contains", []) if t not in body]
            problems += [f"unwanted text: {t!r}" for t in target.get("absent", []) if t in body]
            limit = target.get("max_seconds")
            if limit and seconds > limit:
                problems.append(f"took {seconds} s, limit {limit} s")
        if not problems:
            break
        if attempt < retries:
            time.sleep(delay)
    return {"url": url, "ok": not problems, "seconds": seconds, "problems": problems}
