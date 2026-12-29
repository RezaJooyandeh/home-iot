"""Identify supported Govee plug models from their advertisements."""

from collections.abc import Callable
from enum import StrEnum

from bleak.backends.scanner import AdvertisementData

from ._h5082 import is_h5082


class PlugModel(StrEnum):
    """Models currently supported by this library."""

    H5082 = "H5082"


_MATCHERS: dict[PlugModel, Callable[[AdvertisementData], bool]] = {
    PlugModel.H5082: is_h5082,
}


def detect_model(advertisement: AdvertisementData) -> PlugModel | None:
    """Identify a supported model, or return None for an unrecognized report."""
    for model, matches in _MATCHERS.items():
        if matches(advertisement):
            return model
    return None
