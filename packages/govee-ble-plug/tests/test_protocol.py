import pytest
from bleak.backends.scanner import AdvertisementData

from govee_ble_plug import (
    H5082AdvertisementLayout,
    H5082Outlet,
    H5082OutletStates,
    PlugModel,
    decode_h5082_outlet_states,
    detect_model,
    is_h5082,
)
from govee_ble_plug._h5082 import control_frame
from govee_ble_plug._unencrypted_plug import PAIR, checksum, frame

_LAYOUT = H5082AdvertisementLayout(0xFFFF, 4)
_NAME = "ihoment_H5082_00AB"


def advertisement(
    name: str | None = _NAME, data: dict[int, bytes] | None = None
) -> AdvertisementData:
    return AdvertisementData(name, data or {}, {}, [], None, -50, ())


@pytest.mark.parametrize(
    "name",
    [None, "", "ihoment_H5080_00AB", "ihoment_H5082_", _NAME + "\n", _NAME + "-fake"],
)
def test_name_filter(name: str | None) -> None:
    report = advertisement(name, {0xFFFF: b"\0\0\0\3"})
    assert not is_h5082(report)
    assert detect_model(report) is None
    assert decode_h5082_outlet_states(report, _LAYOUT) is None


@pytest.mark.parametrize(
    "data",
    [
        {},
        {0xFFFF: b""},
        {0xFFFF: b"\3"},
        {0xFFFF: b"\0\0\3"},
        {0xFFFF: b"\0\0\0\0\3"},
        {0xFFFE: b"\0\0\0\3"},
    ],
)
def test_missing_wrong_or_truncated_manufacturer_data(data: dict[int, bytes]) -> None:
    report = advertisement(data=data)
    assert is_h5082(report)
    assert detect_model(report) is PlugModel.H5082
    assert decode_h5082_outlet_states(report, _LAYOUT) is None


@pytest.mark.parametrize(
    ("flag", "left", "right"),
    [(0, False, False), (1, False, True), (2, True, False), (3, True, True)],
)
def test_state_bits(flag: int, left: bool, right: bool) -> None:
    report = advertisement(
        data={0xFFFE: b"\0\0\0\3", 0xFFFF: bytes([3, 0, 0, 0x80 | flag])}
    )
    assert decode_h5082_outlet_states(report, _LAYOUT) == H5082OutletStates(left, right)


@pytest.mark.parametrize(("vendor", "length"), [(-1, 4), (0x10000, 4), (0xFFFF, 1)])
def test_invalid_layout(vendor: int, length: int) -> None:
    with pytest.raises(ValueError):
        H5082AdvertisementLayout(vendor, length)


def test_pairing_request_checksum() -> None:
    expected = b"\xaa\xb1" + bytes(17) + b"\x1b"
    assert frame(PAIR) == expected
    assert checksum(expected) == 0
    assert checksum(b"\x01\x23\x45") == 0x67


@pytest.mark.parametrize(
    ("outlet", "on", "opcode", "xor"),
    [
        (H5082Outlet.LEFT, True, 0x22, 0x10),
        (H5082Outlet.LEFT, False, 0x20, 0x12),
        (H5082Outlet.RIGHT, True, 0x11, 0x23),
        (H5082Outlet.RIGHT, False, 0x10, 0x22),
    ],
)
def test_control_frame(outlet: H5082Outlet, on: bool, opcode: int, xor: int) -> None:
    assert control_frame(outlet, on) == bytes([0x33, 1, opcode]) + bytes(16) + bytes(
        [xor]
    )
