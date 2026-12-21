# Daniel AI Testing Toolkit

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

Status: **alpha** (0.1). Interfaces may change.

## Install

Python 3.11 or newer and, for the git-based tools, `git`.

```bash
git clone https://github.com/Coakley11/daniel-ai-testing-toolkit
cd daniel-ai-testing-toolkit
pip install .
daitk --help
```

## Quick start

On a project that already has some failing tests:

```bash
# on your main branch
daitk regress tests --out baseline.json

# on your change
daitk regress tests --baseline baseline.json --out now.json
daitk report now.json --baseline baseline.json --out report.md
```

The second command exits non-zero only when something is **new** or a test file from the baseline **did not run**.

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
- `remote` needs a POSIX shell with `timeout` and `tar` on the remote machine, and has not been exercised against
  many setups.

## License

[MIT](LICENSE)
