"""Tests use temporary folders, real subprocesses and a local web server. Nothing leaves the machine."""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from daitk import cli, health, proc, regress, release, remote, report, worktrees  # noqa: E402

PASSING = "import unittest\nclass T(unittest.TestCase):\n    def test_ok(self):\n        pass\n"
FAILING = "import unittest\nclass T(unittest.TestCase):\n    def test_bad(self):\n        self.fail('no')\n"
UNITTEST = "{python} -m unittest {file}"


def quiet(argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        return cli.main(argv), out.getvalue()


def results(**files):
    return {"version": 1, "files": {name: {"status": "failed" if tests is not None else "passed",
                                          "failed": tests or [], "seconds": 1.0} for name, tests in files.items()}}


class Temp(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(holder.cleanup)
        self.dir = Path(holder.name)

    def write(self, name, text):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def git(self, *args, cwd=None):
        subprocess.run(["git", "-C", str(cwd or self.dir), "-c", "user.name=t", "-c", "user.email=t@example.com",
                        "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)

    def repo(self):
        self.git("init", "-q", "-b", "main")
        self.write("VERSION", "1.2.0\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "first")


class RegressTests(Temp):
    def test_each_file_is_run_and_failures_are_named(self):
        self.write("tests/test_a.py", PASSING)
        self.write("tests/test_b.py", FAILING)
        data = regress.run(["tests"], command=UNITTEST, root=self.dir)
        self.assertEqual(data["files"]["tests/test_a.py"]["status"], "passed")
        self.assertIn("test_bad", data["files"]["tests/test_b.py"]["failed"][0])

    def test_a_hung_file_times_out(self):
        self.write("test_hang.py", "import time\ntime.sleep(60)\n")
        data = regress.run([], command="{python} {file}", timeout=1, root=self.dir)
        self.assertEqual(data["files"]["test_hang.py"]["status"], "timeout")

    def test_known_failures_are_not_new(self):
        diff = regress.compare(results(a=["t1"], b=None), results(a=["t1"], b=None))
        self.assertTrue(diff["clean"])

    def test_new_and_fixed_failures_are_reported(self):
        diff = regress.compare(results(a=["t2"], b=None), results(a=["t1"], b=["t3"]))
        self.assertEqual(diff["new"], ["a: t2"])
        self.assertEqual(diff["fixed"], ["a: t1", "b"])

    def test_a_run_that_did_not_happen_is_not_clean(self):
        self.assertFalse(regress.compare(results(), results())["clean"])
        diff = regress.compare(results(a=None), results(a=None, b=None))
        self.assertEqual(diff["missing"], ["b"])
        self.assertFalse(diff["clean"])

    def test_the_report_says_when_nothing_ran(self):
        self.assertIn("No tests ran", report.markdown(results()))
        self.assertIn("New failures", report.markdown(results(a=["t"]), results(a=None)))

    def test_cli_exit_code_follows_the_baseline(self):
        self.write("test_b.py", FAILING)
        base, out = self.dir / "base.json", self.dir / "now.json"
        args = ["regress", str(self.dir / "test_b.py"), "--command", UNITTEST, "--out", str(out)]
        with contextlib.chdir(self.dir):
            code, _ = quiet(args)
            self.assertEqual(code, 1)
            base.write_text(out.read_text(encoding="utf-8"), encoding="utf-8")
            code, text = quiet(args + ["--baseline", str(base)])
        self.assertEqual(code, 0, text)


class ProcessTests(unittest.TestCase):
    def test_memory_is_measured_and_a_budget_stops_the_command(self):
        hog = [sys.executable, "-c", "import time; x = bytearray(120 * 1024 * 1024); time.sleep(20)"]
        result = proc.run(hog, max_mb=60, timeout=15)
        self.assertGreater(result.peak_mb, 60)
        self.assertLess(result.seconds, 15)
        self.assertFalse(result.timed_out)

    def test_available_memory_can_be_read(self):
        self.assertGreater(proc.available_mb() or 0, 0)


class WorktreeTests(Temp):
    def test_verdicts(self):
        self.repo()
        self.git("worktree", "add", "-q", "-b", "done", str(self.dir / "wt-done"))
        self.git("worktree", "add", "-q", "-b", "work", str(self.dir / "wt-work"))
        (self.dir / "wt-work" / "new.txt").write_text("x", encoding="utf-8")
        verdicts = {r["branch"]: r["verdict"] for r in worktrees.audit(str(self.dir), "main")}
        self.assertEqual(verdicts["done"], "safe to remove")
        self.assertEqual(verdicts["work"], "keep: uncommitted files")
        self.git("add", "-A", cwd=self.dir / "wt-work")
        self.git("commit", "-qm", "work", cwd=self.dir / "wt-work")
        verdicts = {r["branch"]: r["verdict"] for r in worktrees.audit(str(self.dir), "main")}
        self.assertTrue(verdicts["work"].startswith("keep: 1 commit"))


class ReleaseTests(Temp):
    CONFIG = {"branch": "main", "version": {"file": "VERSION", "pattern": r"(\d+\.\d+\.\d+)"}}

    def outcome(self, config=None):
        return {c["check"]: c["ok"] for c in release.validate(config or self.CONFIG, self.dir)}

    def test_a_ready_repository_passes(self):
        self.repo()
        self.assertTrue(all(self.outcome().values()))

    def test_secrets_dirty_tree_and_reused_tag_fail(self):
        self.repo()
        self.git("tag", "v1.2.0")
        fake = "AKIA" + "ABCDEFGHIJKLMNOP"  # assembled so this file does not match the scanner
        self.write("config.txt", f"key = {fake}\n")
        self.git("add", "config.txt")
        checks = release.validate(self.CONFIG, self.dir)
        failed = {c["check"] for c in checks if not c["ok"]}
        self.assertEqual(failed, {"working tree is clean", "tag v1.2.0 is not already used",
                                  "no secrets or forbidden patterns in tracked files"})
        self.assertNotIn(fake, json.dumps(checks))

    def test_a_forbidden_pattern_does_not_match_the_file_that_declares_it(self):
        self.repo()
        config = self.write("daitk.toml", 'forbidden = ["DO NOT SHIP"]\n')
        self.git("add", "-A")
        self.git("commit", "-qm", "config")
        name = "no secrets or forbidden patterns in tracked files"
        outcome = lambda: {c["check"]: c["ok"] for c in release.validate({"forbidden": ["DO NOT SHIP"]}, self.dir, config)}
        self.assertTrue(outcome()[name])
        self.write("notes.txt", "DO NOT SHIP\n")
        self.git("add", "notes.txt")
        self.assertFalse(outcome()[name])

    def test_missing_results_fail(self):
        self.repo()
        self.assertFalse(self.outcome({"results": "nothing.json"})["test results are readable"])


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(500 if self.path == "/broken" else 200)
        self.end_headers()
        self.wfile.write(b"Build 1.2.0 ready")

    def log_message(self, *args):
        pass


class HealthTests(unittest.TestCase):
    def setUp(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_address[1]}"

    def test_status_and_content(self):
        self.assertTrue(health.check({"url": self.url, "contains": ["1.2.0"], "absent": ["Traceback"]})["ok"])
        self.assertFalse(health.check({"url": self.url, "contains": ["2.0.0"]})["ok"])
        self.assertFalse(health.check({"url": self.url + "/broken"})["ok"])

    def test_only_web_urls(self):
        self.assertFalse(health.check({"url": "file:///etc/hosts"})["ok"])


class RemoteTests(Temp):
    CONFIG = {"host": "runner@example.invalid", "command": "make test", "stop": "exit 0"}

    def test_dry_run_shows_the_steps_and_contacts_nothing(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = remote.run(self.CONFIG, out=str(self.dir), dry_run=True, execute=self.fail)
        self.assertEqual(code, 0)
        for step in ("package:", "upload:", "run:", "fetch:", "stop:"):
            self.assertIn(step, out.getvalue())

    def test_the_stop_command_runs_and_missing_results_fail(self):
        config = dict(self.CONFIG, stop=f'"{sys.executable}" -c "open(r\'{self.dir / "stopped"}\', \'w\')"')
        with contextlib.redirect_stdout(io.StringIO()):
            code = remote.run(config, out=str(self.dir / "out"), execute=lambda argv: SimpleNamespace(returncode=0))
        self.assertEqual(code, 1)  # every step "succeeded" but nothing came back
        self.assertTrue((self.dir / "stopped").exists())

    def test_an_option_like_host_is_refused(self):
        with self.assertRaises(ValueError):
            remote.plan(dict(self.CONFIG, host="-oProxyCommand=x"), ".", ".", "j")


if __name__ == "__main__":
    unittest.main()
