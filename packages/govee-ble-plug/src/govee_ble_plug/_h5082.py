"""H5082 discovery, outlet state decoding, and outlet commands."""

import re
from dataclasses import dataclass
from enum import StrEnum

from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData

from ._client import ProtocolError
from ._unencrypted_plug import CONTROL, UnencryptedPlug, frame

_LOCAL_NAME = re.compile(r"ihoment_H5082_[0-9A-Fa-f]{4}")


class H5082Outlet(StrEnum):
    """The H5082's two outlets, left and right as seen when facing the plug."""

    LEFT = "left"
    RIGHT = "right"


@dataclass(frozen=True, slots=True)
class H5082OutletStates:
    """Reported state from one advertisement, not a cached reading."""

    left: bool
    right: bool


@dataclass(frozen=True, slots=True)
class H5082AdvertisementLayout:
    """Manufacturer data layout confirmed by the caller for its firmware."""

    manufacturer_id: int
    payload_length: int

    def __post_init__(self) -> None:
        if not 0 <= self.manufacturer_id <= 0xFFFF:
            raise ValueError("Manufacturer ID must be an unsigned 16-bit integer")
        if self.payload_length < 2:
            raise ValueError("Manufacturer payload must be at least two bytes")


def is_h5082(advertisement: AdvertisementData) -> bool:
    """Match the H5082 local-name pattern; any device could advertise this name."""
    name = advertisement.local_name
    return name is not None and _LOCAL_NAME.fullmatch(name) is not None


def decode_h5082_outlet_states(
    advertisement: AdvertisementData, layout: H5082AdvertisementLayout
) -> H5082OutletStates | None:
    """Return states only for the supplied layout; None means unknown."""

    if not is_h5082(advertisement):
        return None
    data = advertisement.manufacturer_data.get(layout.manufacturer_id)
    if data is None or len(data) != layout.payload_length:
        return None
    flags = data[-1]
    return H5082OutletStates(left=bool(flags & 0x02), right=bool(flags & 0x01))


def control_frame(outlet: H5082Outlet, on: bool) -> bytes:
    if not isinstance(on, bool):
        raise TypeError("Outlet state must be a bool")
    match outlet:
        case H5082Outlet.LEFT:
            command = 0x22 if on else 0x20
        case H5082Outlet.RIGHT:
            command = 0x11 if on else 0x10
        case _:
            raise ValueError("Unsupported outlet")
    return frame(CONTROL, bytes([command]))


def _outlet_ack(data: bytearray) -> bytes:
    if data[2] != 0 or any(data[3:-1]):
        raise ProtocolError("Unrecognized outlet command acknowledgement")
    return b""


class H5082(UnencryptedPlug):
    """Control one caller-supplied H5082; reuse one instance per physical plug."""

    def __init__(
        self,
        device: BLEDevice,
        *,
        io_timeout: float = 10,
        connect_timeout: float = 30,
        pairing_timeout: float = 30,
    ) -> None:
        super().__init__(
            device,
            name="Govee H5082",
            io_timeout=io_timeout,
            connect_timeout=connect_timeout,
            pairing_timeout=pairing_timeout,
        )

    async def set_outlet(self, outlet: H5082Outlet, on: bool, key: bytes) -> None:
        """Authenticate, set one outlet, and wait for a success acknowledgement."""
        await self._command(
            control_frame(outlet, on), _outlet_ack, key, operation="outlet command"
        )
