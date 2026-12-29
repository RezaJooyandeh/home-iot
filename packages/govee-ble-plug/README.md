# Govee BLE Plug

An asynchronous Python library for local Bluetooth discovery and control of
Govee smart plugs. The **Govee H5082 dual smart plug** is the first and only
supported model. Requires Python 3.14 or later. **Partially verified on real
hardware** (see [Hardware status](#hardware-status)); unit tests use mocked
Bluetooth clients. This package is not published to PyPI.

Only the H5082 unencrypted protocol is in scope. No other plug models, encrypted
firmware, energy monitoring, or cloud API are included.

## Usage

Install from this directory with `python -m pip install .`. You need a
Bluetooth adapter that can make connections, not
only receive advertisements.

```python
import asyncio

from bleak import BleakScanner
from govee_ble_plug import H5082, H5082Outlet, PlugModel, detect_model


async def main() -> None:
    # Find a plug.
    device = await BleakScanner.find_device_by_filter(
        lambda _, adv: detect_model(adv) is PlugModel.H5082
    )
    assert device is not None
    plug = H5082(device)

    # Pair once: press either button on the plug when prompted.
    key = await plug.pair(ready=lambda: print("Press a button on the plug"))

    # Store the key yourself and reuse it to switch outlets.
    await plug.set_outlet(H5082Outlet.LEFT, True, key)
    await plug.set_outlet(H5082Outlet.LEFT, False, key)


asyncio.run(main())
```

Each call connects, authenticates, and disconnects on its own. Use one `H5082`
instance per plug so calls to it run one at a time. The library never stores
or logs the key; keep it secret. Failures raise subclasses of
`GoveePlugError`.
## Hardware status

Verified on H5082 firmware 1.00.12 through a Windows Bluetooth adapter with
Bleak's WinRT backend. The observed frames are in the
[protocol notes](docs/protocol.md).

- Outlet state is broadcast unencrypted in advertisements, so anyone in range
  can read it without pairing or connecting. Some advertisements carry no
  state and decode as unknown.
- Pairing requires pressing either of the plug's two buttons while the
  library requests a key.
- Re-pairing returns the same key, and no button-based reset is known, so a
  key cannot be revoked. Deleting a stored key only removes it from that
  controller.
- After a connection, the plug may stop advertising for several seconds.
- Windows' Bluetooth backend can raise `CancelledError` while discovering
  services; the library reports this as `PlugConnectionError`.

## LICENSE
See [LICENSE](LICENSE) and [NOTICE](NOTICE).
