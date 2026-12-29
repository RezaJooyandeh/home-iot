# Contributing to govee-ble-plug

See the [repository contributing guide](../../CONTRIBUTING.md) for workspace
setup, quality checks, and releases.

## Testing and hardware observations

Tests must not use an adapter, proxy, real plug, or a network service. Use
synthetic frames and keep keys, names, addresses, and raw pair/auth payloads
out of reports and fixtures. Hardware observations should distinguish
captures from hypotheses and identify firmware, adapter/backend and test steps
without exposing device identifiers.

To check a real H5082 manually, run `scripts/h5082_hardware_test.py` from this
package folder with `observe`, `pair`, `auth`, `firmware`, `set left|right on|off`
or `forget`. Each plug appears as a six-character tag hashed from its address;
pass `--plug TAG` when more than one is in range and `--layout 0x8802:5` to decode
states. Keys are stored with Windows DPAPI under
`%LOCALAPPDATA%\govee-ble-plug`; the script does not implement key storage on
other platforms.

## Adding a model

To add a model, put its discovery, advertisement decoding, and commands in a
model-specific module and register its matcher in `_discovery.py`.
`_client.py` provides GATT connection retries, locking, timeouts, and cleanup.
If the model uses the same unencrypted framing, pairing, and authentication as
the H5082, subclass `UnencryptedPlug` from `_unencrypted_plug.py` and supply only
its command frames and acknowledgement decoders, as `_h5082.py` does. Confirm
the pairing and authentication status bytes on the new model's hardware first;
they are verified on the H5082 only. According to
[virtuald/govee-ble-plugs](https://github.com/virtuald/govee-ble-plugs),
encrypted firmware (H5083, newer H5080 and H5086) sends the same messages
inside an encrypted session, so it would need an encryption layer between
`_client.py` and this message logic; that layer does not exist yet.

## Home Assistant submissions

Any eventual Home Assistant submission should be prepared and submitted by a
human after reviewing its contribution policy. This project does not submit
anything upstream automatically.
