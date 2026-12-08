"""Offline Indonesian identity & address generator (ported from Ngawang 2.0)."""

from .address_engine import MpAddressEngine
from .config import AddressConfig, DEFAULT_CONFIG_PATH, DEFAULT_DATA_DIR
from .generators import generate_name, generate_phone, generate_username, to_altercase

__all__ = [
    "AddressConfig",
    "DEFAULT_CONFIG_PATH",
    "DEFAULT_DATA_DIR",
    "MpAddressEngine",
    "generate_name",
    "generate_phone",
    "generate_username",
    "to_altercase",
]
