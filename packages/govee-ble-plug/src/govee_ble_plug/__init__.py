"""Local Bluetooth discovery and control for supported Govee smart plugs."""

from ._client import (
    AuthenticationError,
    GoveePlugError,
    PairingError,
    PlugConnectionError,
    PlugTimeoutError,
    ProtocolError,
)
from ._discovery import PlugModel, detect_model
from ._h5082 import (
    H5082,
    H5082AdvertisementLayout,
    H5082Outlet,
    H5082OutletStates,
    decode_h5082_outlet_states,
    is_h5082,
)

__all__ = [
    "H5082",
    "AuthenticationError",
    "GoveePlugError",
    "H5082AdvertisementLayout",
    "H5082Outlet",
    "H5082OutletStates",
    "PairingError",
    "PlugConnectionError",
    "PlugModel",
    "PlugTimeoutError",
    "ProtocolError",
    "decode_h5082_outlet_states",
    "detect_model",
    "is_h5082",
]
