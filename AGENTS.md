# Repository guidance

## Build, test, and lint

This is a Python 3.14+ uv workspace. The root `pyproject.toml` owns development
dependencies, Ruff rules, and strict mypy settings; each package owns its build
metadata and pytest configuration. CI tests packages on Linux and Windows.

From the repository root:

```powershell
uv sync --all-packages --locked
uv run ruff check .
uv run ruff format --check .
```

Run package checks from the package directory so pytest picks up its settings:

```powershell
Set-Location packages\govee-ble-plug
uv run mypy .
uv run pytest
uv build --out-dir dist
uv run twine check dist\*
```

Run a single test or selected tests from that same directory:

```powershell
uv run pytest --no-cov tests\test_client.py::test_pair_repeats_request_until_button_pressed
uv run pytest --no-cov tests\test_client.py -k authentication
```

`--no-cov` is for focused runs: the full suite enables branch coverage.
Async tests use pytest-asyncio strict mode and must be explicitly marked,
as in `tests\test_client.py`.

## Architecture

Packages under `packages\` are independently versioned and published.

## Package changes and releases

Follow `CONTRIBUTING.md`.