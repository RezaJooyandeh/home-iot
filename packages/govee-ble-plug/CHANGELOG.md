# Changelog

## 0.1.1

- The PyPI page links to the source code, issue tracker and changelog.
- The README says to install the package from PyPI.

## 0.1.0

First release, supporting the Govee H5082 dual smart plug.

- **Find plugs:** recognize an H5082 from its Bluetooth advertisement with
  `is_h5082()` or `detect_model()`, and read both outlets' on/off state from
  the same advertisement with `decode_h5082_outlet_states()`.
- **Pair:** `H5082.pair()` gets the plug's key while you press either of its
  buttons. Store the key yourself; the library never saves or logs it.
- **Control:** `H5082.set_outlet()` turns the left or right outlet on or off
  using the key, and waits for the plug to confirm.
- **Plug information:** `firmware_version()`, `hardware_version()` and
  `mac_address()` read details from the plug without a key.
- **Errors:** every failure raises a `GoveePlugError` subclass naming its cause:
  `PlugConnectionError`, `PlugTimeoutError`, `PairingError`,
  `AuthenticationError` or `ProtocolError`.
- **Connections:** each operation opens its own connection, with timeouts and
  retries, and always disconnects. Operations on the same `H5082` object run
  one at a time.
