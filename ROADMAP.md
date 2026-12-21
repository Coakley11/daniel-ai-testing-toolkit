# Roadmap

Priorities follow what users ask for. Open an issue to argue for one.

## 0.2: solid for daily use
- Parse JUnit XML, so any runner can be compared test by test.
- Retry new failures once and label them `flaky` when the retry passes.
- `regress --changed` to run only files affected by a diff.
- Publish to PyPI.

## 0.3: better evidence
- HTML report with history across runs.
- Memory and duration budgets per test file, with regression against a baseline.
- Health checks that can use a headless browser (optional extra), for JavaScript-rendered apps.

## 0.4: integrations
- A reusable GitHub Action.
- `remote` recipes for common providers and a container transport.

## Not planned
Replacing test runners, creating cloud resources, or collecting telemetry.
