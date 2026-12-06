"""SQLite session/device/proxy/log storage and KuySpoof-FingerOTA randomizer."""

from __future__ import annotations

from .crypto import DEFAULT_DB_PATH, DEFAULT_DEVICE_DIR
from .devices import (
    ANDROID_BUILDS,
    DEVICE_PROFILE_ONLY_KEYS,
    RESOLUTIONS,
    load_device_catalog,
    random_device_profile,
)
from .schema import StorageSchemaMixin
from .session_cfg import apply_device_to_cfg
from .sessions_repo import StorageSessionsMixin
from .settings_repo import StorageSettingsMixin


class SessionStore(StorageSessionsMixin, StorageSettingsMixin, StorageSchemaMixin):
    """Unified SQLite store for sessions, devices, proxies, settings, and logs."""


__all__ = [
    "DEFAULT_DB_PATH",
    "DEFAULT_DEVICE_DIR",
    "ANDROID_BUILDS",
    "RESOLUTIONS",
    "DEVICE_PROFILE_ONLY_KEYS",
    "load_device_catalog",
    "random_device_profile",
    "apply_device_to_cfg",
    "SessionStore",
]
