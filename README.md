# Daniel AI Testing Toolkit

> **Early alpha (0.1.0).** New project with no track record yet: interfaces may change, and you should check its
> results before relying on them. Bug reports are very welcome.

Small command-line tools for testing and releasing software. Pure Python standard library, no dependencies, no
services, no accounts.

The idea behind all of them: **know what your change broke, and never mistake "did not run" for "passed".**

| Command | What it does |
|---|---|
| `daitk regress` | Runs each test file in its own process and reports only what is new compared with a baseline |
| `daitk report` | Turns a results file into a Markdown report |
| `daitk memory` | Measures a command's peak memory (whole process tree) and enforces a budget |
| `daitk release` | Release gate: clean tree, branch, unused tag, test results, obvious secrets |
| `daitk worktrees` | Shows which git worktrees hold work that exists nowhere else (read-only) |
| `daitk health` | Checks a deployed URL for status, content and response time |
| `daitk remote` | Runs your committed code on a machine you already have, over SSH (experimental) |

> **`daitk remote` is experimental and has not yet been run against a real remote machine.** Its steps are tested
> only as a dry run and with simulated commands. Try `--dry-run` first, and check for yourself that your stop command
> really stopped the machine.

## Install

Python 3.11 or newer and, for the git-based tools, `git`.

```bash
pip install git+https://github.com/Coakley11/daniel-ai-testing-toolkit
daitk --help
```

It is not on PyPI yet.

## Quick start

On a project that already has some failing tests:

```bash
# on your main branch
daitk regress tests --out baseline.json

# on your change
daitk regress tests --baseline baseline.json --out now.json
daitk report now.json --baseline baseline.json --out report.md
```

The second command exits non-zero only when something is **new** or something the baseline ran **did not run**:
a missing file, fewer executed tests (including newly skipped ones), or a run that executed nothing. When you remove
or skip tests on purpose, record a new baseline.

```bash
daitk memory --max-mb 2000 --min-free-mb 3000 -- python -m pytest
daitk worktrees . --base origin/main
daitk health https://example.com --contains "Example" --max-seconds 5
daitk release --config daitk.toml
```

See [docs/tools.md](docs/tools.md) for every option, [examples/](examples/) for configuration and CI, and
[ROADMAP.md](ROADMAP.md) for what is next.

## Why another test tool?

Test runners tell you what failed. On a real project that is often the same forty failures as yesterday. `regress`
compares two runs test by test, treats each file in isolation so one crash cannot hide others, and refuses to call a
run clean when results are missing. It wraps your runner (`pytest`, `unittest`, or any command) rather than
replacing it.

## Limits

- Failing test names are read from `pytest` and `unittest` output. Other runners are compared file by file.
- The secret check in `release` catches a few obvious formats. Use a dedicated scanner as well.
- `health` fetches the page over HTTP; it does not run JavaScript.
- Test counts, and so the skipped and incomplete checks, are read only from `pytest` and `unittest` summaries.
  With another `--command` a file is judged by its exit code.
- A file that fails or times out with no test names in both runs is treated as the same failure if its status and
  exit code are unchanged.
- `remote` needs a POSIX shell with `timeout` and `tar` on the remote machine, and has not yet been run against a
  real one.

## License

[MIT](LICENSE)
