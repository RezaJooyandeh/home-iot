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

Tests must not use an adapter, proxy, real plug, or a network service. Use
synthetic frames and keep keys, names, addresses, and raw pair/auth payloads
out of reports and fixtures. Hardware observations should distinguish
captures from hypotheses and identify firmware, adapter/backend and test steps
without exposing device identifiers.

To add a package, create `packages/<name>/` with its own `pyproject.toml`,
`README.md`, `CHANGELOG.md`, `LICENSE`, `src/` and `tests/`, and add it to the
package lists in `.github/workflows/ci.yml` and `release.yml`.

## govee-ble-plug

To check a real H5082 manually, run `packages/govee-ble-plug/scripts/h5082_hardware_test.py` with
`observe`, `pair`, `auth`, `firmware`, `set left|right on|off` or `forget`. Each plug
appears as a six-character tag hashed from its address; pass `--plug TAG`
when more than one is in range and `--layout 0x8802:5` to decode states. Keys
are stored with Windows DPAPI under `%LOCALAPPDATA%\govee-ble-plug`; the script
does not implement key storage on other platforms.

To add a model, put its discovery, advertisement decoding, and commands in a
model-specific module and register its matcher in `_discovery.py`.
`_client.py` provides GATT connection retries, locking, timeouts, and cleanup.
If the model uses the same unencrypted framing, pairing, and authentication as
the H5082, subclass `UnencryptedPlug` from `_unencrypted_plug.py` and supply only its
command frames and acknowledgement decoders, as `_h5082.py` does. Confirm the
pairing and authentication status bytes on the new model's hardware first;
they are verified on the H5082 only. According to
[virtuald/govee-ble-plugs](https://github.com/virtuald/govee-ble-plugs),
encrypted firmware (H5083, newer H5080 and H5086) sends the same messages
inside an encrypted session, so it would need an encryption layer between
`_client.py` and this message logic; that layer does not exist yet.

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

Any eventual Home Assistant submission should be prepared and submitted by a
human after reviewing its contribution policy. This project does not submit
anything upstream automatically.
