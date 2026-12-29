# Contributing

The packages live under `packages/` in one [uv](https://docs.astral.sh/uv/)
workspace with Python 3.14 or later. Lint and type-check settings are shared in
the root `pyproject.toml`; each package keeps its own test settings.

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
`README.md`, `CHANGELOG.md`, `LICENSE`, `src/` and `tests/`, copy the
`[tool.semantic_release]` settings from an existing package with its own
`tag_format` and release commit message, and add it to the package lists in
`.github/workflows/ci.yml` and `release.yml`.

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

Each package is released on its own from `release.yml` by choosing it when
dispatching the workflow. Versions come from Conventional Commit subjects that
touch the package's folder, and tags are named `<package>-v<version>`.

The `.github` files are inert while nested in another repository. After
moving this folder to its own repository, review the workflows, protect
`main`, require CI, and use Conventional Commit subjects for versioned
changes. Authorize the release workflow's identity to push version commits and
tags; if branch protection requires a separate release identity, configure
that explicitly before enabling the workflow. For PyPI, configure a pending
or existing trusted publisher for
`release.yml`, using the standalone repository identity and protected `pypi`
environment. Then set repository variable `ENABLE_PUBLISHING` to `true`.
The manual release workflow still requires dispatch on `main` and environment
approval if configured. If the PyPI step fails after GitHub tags the release,
review the failure and retry the publishing job from the same workflow run;
do not create a new release just to retry publication.

Any eventual Home Assistant submission should be prepared and submitted by a
human after reviewing its contribution policy. This project does not submit
anything upstream automatically.
