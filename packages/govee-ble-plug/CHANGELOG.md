# Changelog

<!-- version list -->

## Initial development (unreleased)

- Govee H5082 support: discovery from advertisements, outlet-state decoding
  with a caller-supplied manufacturer layout, pairing, authentication,
  acknowledged outlet control, and reading the firmware version, hardware
  version, and MAC address.
- Supported-model detection with `detect_model()`.
- Async Bluetooth transport built on Bleak with serialized operations,
  bounded timeouts, connection retries, and reliable disconnects.
- Typed errors for connection, timeout, pairing, authentication, and protocol
  failures.
- A manual hardware-test script.
