# Releasing

1. `python -m unittest discover -s tests` and a green CI run, including the package job.
2. Update the version in `pyproject.toml` and `src/daitk/__init__.py`, and date the CHANGELOG entry.
3. `daitk release --config examples/daitk.toml`
4. Tag `vX.Y.Z` and create a GitHub release.

## PyPI (first time)

Use PyPI [trusted publishing](https://docs.pypi.org/trusted-publishers/), so that no token is stored anywhere:
register the project as a pending publisher for this repository, add a publishing workflow that requires a manual
approval, then publish from the tag. No publishing workflow exists yet, on purpose.
