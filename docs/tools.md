# Tool reference

`daitk <command> --help` lists every option. Exit codes: `0` passed, `1` the check failed, `2` usage or setup
error, `3` not started because there was not enough free memory.

## regress

```
daitk regress [paths...] [--pattern test_*.py] [--command "..."] [--timeout 300] [-j 1]
              [--baseline FILE] [--out FILE] [--min-free-mb N]
```

- Each matching file runs as its own process. A file that exceeds `--timeout` is stopped with its child processes.
- `--command` is a template with `{python}` and `{file}`; the default uses `pytest` when installed, else `unittest`.
  Example: `--command "node {file}"` with `--pattern "*.test.js"`.
- `-j` runs files in parallel. Use it only if your tests do not share files, ports or databases.
- With `--baseline`: `NEW` is a failure the baseline did not have, `NOT RUN` a baseline file absent from this run,
  `fixed` a failure that is gone. Run both on the same machine for a fair comparison.

## report

`daitk report RESULTS [--baseline FILE] [--title T] [--out FILE]`

## memory

`daitk memory [--max-mb N] [--min-free-mb N] [--timeout S] [--out FILE] -- command ...`

Samples the resident memory of the command and all its children about 20 times a second (Linux, Windows, macOS).
Very short spikes can be missed, and shared pages are counted once per process.

## release

`daitk release [--config daitk.toml] [--repo .]` with a `[release]` table; see
[examples/daitk.toml](../examples/daitk.toml). Secret findings name the file and kind, never the value.

## worktrees

`daitk worktrees [repo] [--base REF] [--json]`

`safe to remove` means: no uncommitted files and no commit that `git cherry` cannot find in the base. Ignored files
are not examined. Nothing is ever removed by this tool.

## health

`daitk health URL [--status 200] [--contains T] [--absent T] [--max-seconds S] [--retries N] [--delay S]`, or
`--config daitk.toml` with `[[health.targets]]`.

## remote (experimental)

`daitk remote [--config daitk.toml] [--repo .] [--out DIR] [--dry-run]`

Packages the committed `HEAD` (uncommitted files are never sent), copies it over SSH, runs your command there with
a time limit and copies back `results/`. `start` and `stop` are your own commands; `stop` runs even when a step
fails. Start with `--dry-run`. The config file runs commands on your machine, so only use one you trust.
