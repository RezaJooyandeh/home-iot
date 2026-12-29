"""Manual H5082 hardware check: observe, pair, authenticate and switch outlets.

Each plug is shown as a short tag hashed from its address; pass it with --plug
when more than one H5082 is in range. Output never includes the pairing key,
the device name or the Bluetooth address. On Windows keys are stored encrypted
with DPAPI for the current user, outside the repository, one per plug tag.
"""

import argparse
import asyncio
import hashlib
import logging
import os
import sys
import time
from pathlib import Path

from bleak import BleakScanner
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData

from govee_ble_plug import (
    H5082,
    GoveePlugError,
    H5082AdvertisementLayout,
    H5082Outlet,
    PlugModel,
    decode_h5082_outlet_states,
    detect_model,
)

_KEY_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "govee-ble-plug"

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char)),
        ]

    def _dpapi(data: bytes, *, protect: bool) -> bytes:
        buffer = ctypes.create_string_buffer(data, len(data))
        source = _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
        result = _Blob()
        crypt32 = ctypes.windll.crypt32
        call = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
        if not call(
            ctypes.byref(source), None, None, None, None, 0, ctypes.byref(result)
        ):
            raise ctypes.WinError()
        try:
            return ctypes.string_at(result.pbData, result.cbData)
        finally:
            ctypes.windll.kernel32.LocalFree(result.pbData)

else:

    def _dpapi(data: bytes, *, protect: bool) -> bytes:
        raise SystemExit("Key storage is only implemented for Windows DPAPI")


def _tag(device: BLEDevice) -> str:
    return hashlib.sha256(device.address.upper().encode()).hexdigest()[:6]


def _key_file(tag: str) -> Path:
    return _KEY_DIR / f"h5082-{tag}.key"


def _save_key(tag: str, key: bytes) -> None:
    _KEY_DIR.mkdir(parents=True, exist_ok=True)
    _key_file(tag).write_bytes(_dpapi(key, protect=True))


def _load_key(tag: str) -> bytes:
    path = _key_file(tag)
    if not path.exists():
        raise SystemExit(f"No stored key for plug {tag}; run pair first")
    return _dpapi(path.read_bytes(), protect=False)


def _parse_layout(value: str) -> H5082AdvertisementLayout:
    manufacturer_id, length = value.split(":")
    return H5082AdvertisementLayout(int(manufacturer_id, 0), int(length))


def _stamp() -> str:
    return time.strftime("%H:%M:%S")


async def _find_one(seconds: float, tag: str | None) -> BLEDevice:
    reports = await BleakScanner.discover(timeout=seconds, return_adv=True)
    found = [
        device
        for device, adv in reports.values()
        if detect_model(adv) is PlugModel.H5082 and tag in (None, _tag(device))
    ]
    if len(found) != 1:
        tags = ", ".join(_tag(device) for device in found) or "none"
        raise SystemExit(f"Expected one matching H5082, found: {tags}; use --plug")
    print(f"{_stamp()} Found H5082 plug {_tag(found[0])}", flush=True)
    return found[0]


async def observe(seconds: float, layout: H5082AdvertisementLayout | None) -> None:
    last: dict[str, tuple[tuple[int, bytes], ...]] = {}

    def seen(device: BLEDevice, adv: AdvertisementData) -> None:
        if detect_model(adv) is not PlugModel.H5082:
            return
        snapshot = tuple(sorted(adv.manufacturer_data.items()))
        if last.get(device.address) == snapshot:
            return
        last[device.address] = snapshot
        parts = [
            f"id=0x{vendor:04x} len={len(data)} data={data.hex()} "
            f"last&3={data[-1] & 3 if data else '-'}"
            for vendor, data in snapshot
        ] or ["no manufacturer data"]
        line = f"{_stamp()} plug {_tag(device)} rssi={adv.rssi} " + "; ".join(parts)
        if layout is not None:
            line += f" decoded={decode_h5082_outlet_states(adv, layout)}"
        print(line, flush=True)

    async with BleakScanner(seen):
        await asyncio.sleep(seconds)
    print(f"{_stamp()} Done; distinct H5082 plugs seen: {len(last)}", flush=True)


async def pair(tag: str | None, wait: float) -> None:
    device = await _find_one(8, tag)
    plug = H5082(device, pairing_timeout=wait)
    print(f"{_stamp()} Connecting and requesting a pairing key", flush=True)
    key = await plug.pair(
        ready=lambda: print(
            f"{_stamp()} Request sent: press either of the plug's buttons now "
            f"(waiting up to {wait:g}s)",
            flush=True,
        )
    )
    _save_key(_tag(device), key)
    print(f"{_stamp()} Paired; key stored encrypted at {_key_file(_tag(device))}")


async def authenticate(tag: str | None) -> None:
    device = await _find_one(8, tag)
    await H5082(device).authenticate(_load_key(_tag(device)))
    print(f"{_stamp()} Authentication accepted")


async def firmware(tag: str | None) -> None:
    device = await _find_one(8, tag)
    version = await H5082(device).firmware_version()
    print(f"{_stamp()} Firmware {version}")


async def set_outlet(
    tag: str | None,
    outlet: H5082Outlet,
    on: bool,
    layout: H5082AdvertisementLayout | None,
) -> None:
    device = await _find_one(8, tag)
    await H5082(device).set_outlet(outlet, on, _load_key(_tag(device)))
    print(f"{_stamp()} Acknowledged: {outlet} {'on' if on else 'off'}", flush=True)
    await observe(8, layout)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--layout",
        type=_parse_layout,
        help="Manufacturer ID and payload length to decode, e.g. 0x1234:6",
    )
    parser.add_argument("--plug", help="Plug tag printed by observe")
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Show library debug messages (never includes keys)",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    watch = commands.add_parser("observe", help="Print H5082 advertisement changes")
    watch.add_argument("--seconds", type=float, default=20)
    pairing = commands.add_parser("pair", help="Pair and store the key")
    pairing.add_argument("--timeout", type=float, default=120)
    commands.add_parser("auth", help="Authenticate with the stored key")
    commands.add_parser("firmware", help="Read the firmware version (no key)")
    switch = commands.add_parser("set", help="Switch one outlet")
    switch.add_argument("outlet", choices=[outlet.value for outlet in H5082Outlet])
    switch.add_argument("state", choices=["on", "off"])
    commands.add_parser("forget", help="Delete stored keys (all, or --plug)")
    args = parser.parse_args()
    if args.verbose:
        logging.basicConfig(format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
        logging.getLogger("govee_ble_plug").setLevel(logging.DEBUG)

    try:
        match args.command:
            case "observe":
                asyncio.run(observe(args.seconds, args.layout))
            case "pair":
                asyncio.run(pair(args.plug, args.timeout))
            case "auth":
                asyncio.run(authenticate(args.plug))
            case "firmware":
                asyncio.run(firmware(args.plug))
            case "set":
                asyncio.run(
                    set_outlet(
                        args.plug,
                        H5082Outlet(args.outlet),
                        args.state == "on",
                        args.layout,
                    )
                )
            case "forget":
                for path in _KEY_DIR.glob(f"h5082-{args.plug or '*'}.key"):
                    path.unlink()
                print("Stored keys deleted")
    except GoveePlugError as exc:
        raise SystemExit(f"{_stamp()} {type(exc).__name__}: {exc}") from None


if __name__ == "__main__":
    main()
