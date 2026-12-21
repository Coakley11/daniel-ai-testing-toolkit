"""Run the committed code on another machine over SSH, fetch the results, and always run the stop command.

The provider-specific part is two optional commands, ``start`` and ``stop`` (for example your cloud CLI starting and
stopping a virtual machine you already have). This tool never creates resources.
"""

from __future__ import annotations

import shlex
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

SSH = ["-o", "BatchMode=yes"]


def plan(config: dict[str, Any], repo: str, out: str, job: str) -> list[tuple[str, list[str]]]:
    """The steps as (name, argv), so ``--dry-run`` shows exactly what would happen."""
    host, workdir = config["host"], config.get("workdir", "/tmp/daitk")
    if host.startswith("-"):
        raise ValueError("host must not start with '-'")
    remote_dir = f"{workdir.rstrip('/')}/{job}"
    quoted = shlex.quote(remote_dir)
    archive = str(Path(out) / "source.tar.gz")
    seconds = int(config.get("timeout", 1800))
    command = (f"cd {quoted} && tar xzf source.tar.gz && mkdir -p results && "
               f"DAITK_RESULTS=$PWD/results timeout {seconds} sh -c {shlex.quote(config['command'])} "
               f"> results/command.log 2>&1")
    return [
        ("package", ["git", "-C", repo, "archive", "--format=tar.gz", "-o", archive, config.get("ref", "HEAD")]),
        ("prepare", ["ssh", *SSH, host, f"mkdir -p {quoted}"]),
        ("upload", ["scp", *SSH, archive, f"{host}:{remote_dir}/source.tar.gz"]),
        ("run", ["ssh", *SSH, host, command]),
        ("fetch", ["scp", *SSH, "-r", f"{host}:{remote_dir}/results", out]),
    ]


def _hook(command: str) -> int:
    return subprocess.run(command, shell=True).returncode  # the user's own command from their own config file


def run(config: dict[str, Any], *, repo: str = ".", out: str = "remote-results", dry_run: bool = False,
        execute=subprocess.run) -> int:
    job = time.strftime("%Y%m%d-%H%M%S")
    target = str(Path(out).resolve() / job)
    steps = plan(config, str(Path(repo).resolve()), target, job)
    if dry_run:
        for name in ("start",):
            if config.get(name):
                print(f"{name}: {config[name]}")
        for name, argv in steps:
            print(f"{name}: {shlex.join(argv)}")
        if config.get("stop"):
            print(f"stop: {config['stop']}")
        return 0
    Path(target).mkdir(parents=True, exist_ok=True)
    status = 0
    try:
        if config.get("start") and _hook(config["start"]) != 0:
            raise RuntimeError("the start command failed")
        ran = False
        for name, argv in steps:
            code = execute(argv).returncode
            if code != 0:
                print(f"{name} failed with exit code {code}")
                status = code
                # A failed run still has a log worth fetching; any earlier failure stops here.
                if name != "run":
                    break
            ran = ran or name == "run"
        if not (Path(target) / "results" / "command.log").is_file():
            print("no results came back: treat this run as not done, not as passed")
            status = status or 1
    finally:
        if config.get("stop") and _hook(config["stop"]) != 0:
            print("WARNING: the stop command failed; check that your machine is not still running")
            status = status or 1
    print(f"results: {target}")
    return status
