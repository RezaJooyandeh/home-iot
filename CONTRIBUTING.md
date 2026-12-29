# Contributing

The packages live under `packages/` in one [uv](https://docs.astral.sh/uv/)
workspace with Python 3.14 or later. Lint and type-check settings are shared in
the root `pyproject.toml`; each package keeps its own test settings. `main` is
protected: changes go through pull requests, and CI must pass before merging.

```text
uv sync --all-packages
uv run ruff check .
uv run ruff format --check .
cd packages/<package>
uv run mypy .
uv run pytest
uv build --out-dir dist
uv run twine check dist/*
```

To add a package, create `packages/<name>/` with its own `pyproject.toml`,
`README.md`, `CHANGELOG.md`, `LICENSE`, `src/` and `tests/`, and add it to the
package lists in `.github/workflows/ci.yml` and `release.yml`.

## Package-specific guidance

Each package's contribution guidance is in its own `CONTRIBUTING.md`.

## Releases

Each package is versioned and released on its own:

1. Set the new version in the package's `pyproject.toml`, for example with
   `uv version --bump minor` from the package folder.
2. Add a `## <version>` section at the top of its `CHANGELOG.md` describing
   what changed for users.
3. Merge the change into `main` through a pull request, then run the Release
   workflow for the package.

The workflow stops if the version is already tagged or has no changelog
section. Otherwise it runs the checks, builds the package, tags the commit
`<package>-v<version>`, creates a GitHub release from the changelog section,
and publishes to PyPI. PyPI accepts uploads only from the trusted publisher
registered for `release.yml` and the `pypi` environment, which only `main` can
deploy to. If the PyPI step fails after the tag is created, retry the publish
job from the same workflow run; do not bump the version just to retry.
