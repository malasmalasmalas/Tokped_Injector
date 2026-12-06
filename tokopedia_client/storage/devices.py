"""KuySpoof-FingerOTA device profile catalog and randomizer."""

from __future__ import annotations

import hashlib
import json
import os
import random
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from ..akamai_codec import ensure_persistent_boot_sec, resolve_device_hardware
from .crypto import DEFAULT_DEVICE_DIR

ANDROID_BUILDS: list[tuple[str, str, list[str]]] = [
    ("12", "31", ["SKQ1.211006.001", "SP1A.210812.016", "SQ3A.220705.004"]),
    ("13", "33", ["TKQ1.220829.002", "TP1A.220624.014", "TQ3A.230901.001"]),
    ("14", "34", ["UKQ1.230917.001", "UP1A.231005.007", "UQ1A.240205.004"]),
]

RESOLUTIONS: list[tuple[str, str]] = [
    ("1080*2016", "480"),
    ("1080*2400", "440"),
    ("1080*2340", "440"),
    ("1080*2280", "440"),
    ("720*1600", "320"),
    ("1440*3200", "560"),
]

DEVICE_PROFILE_ONLY_KEYS = {
    "manufacturer", "marketing_name", "codename", "serial_number", "build_id",
    "build_incremental", "build_display", "build_product", "build_board", "build_device",
    "build_bootloader", "build_hardware", "build_fingerprint", "vendor_fingerprint",
    "build_host", "build_tags", "build_type", "build_user", "build_codename",
    "orientation", "accelerometer_rotation", "keyboard_hidden", "adb_enabled",
    "battery_charging", "battery_level", "available_processors", "memory_class_mb",
    "orientation_sensor", "motion_sensor", "touch_enabled", "akamai_performance",
    "dalvik_user_agent", "boot_time", "cpu_model", "gpu_model", "gpu_drv", "battery_capacity",
}



def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_device_catalog(device_dir: Path = DEFAULT_DEVICE_DIR, brand: Optional[str] = None) -> list[tuple[str, dict[str, str]]]:
    if not device_dir.exists():
        raise FileNotFoundError(f"Device DB directory not found: {device_dir}")
    entries: list[tuple[str, dict[str, str]]] = []
    if brand:
        p = device_dir / f"{brand.lower()}.json"
        if not p.exists():
            raise FileNotFoundError(f"Brand file not found: {p}")
        files = [p]
    else:
        files = sorted(device_dir.glob("*.json"))
    for fp in files:
        bname = fp.stem
        for item in json.loads(fp.read_text(encoding="utf-8")):
            entries.append((bname, item))
    if not entries:
        raise RuntimeError("No device entries found in device_db")
    return entries


def random_device_profile(
    device_dir: Path = DEFAULT_DEVICE_DIR,
    brand: Optional[str] = None,
    model: Optional[str] = None,
    keep_device_id: Optional[str] = None,
    keep_iid: Optional[str] = None,
) -> dict[str, Any]:
    catalog = load_device_catalog(device_dir, brand=brand)
    canonical_by_model: dict[str, tuple[str, dict[str, str]]] = {}
    for entry in catalog:
        model_key = str(entry[1].get("m") or entry[1].get("k") or "").casefold()
        current = canonical_by_model.get(model_key)
        sort_key = tuple(str(entry[1].get(key, "")).casefold() for key in ("m", "k", "d"))
        if current is None or sort_key < tuple(str(current[1].get(key, "")).casefold() for key in ("m", "k", "d")):
            canonical_by_model[model_key] = entry
    catalog = list(canonical_by_model.values())
    if model:
        target = model.strip().casefold()
        model_matches = [entry for entry in catalog if str(entry[1].get("m") or entry[1].get("k") or "").casefold() == target]
        matches = model_matches or [entry for entry in catalog if target in {str(entry[1].get(key, "")).casefold() for key in ("k", "d")}]
        if not matches:
            raise ValueError(f"Device model not found for selected brand: {model}")
        catalog = [min(matches, key=lambda entry: tuple(str(entry[1].get(key, "")).casefold() for key in ("m", "k", "d")))]
    bname, item = random.choice(catalog)

    model = item.get("m") or item.get("k")
    if not model:
        raise ValueError(f"Device entry missing model: {item}")
    marketing = item.get("k") or model
    codename = item.get("d") or model.lower().replace(" ", "_")
    os_ver, os_api, _ = random.choice(ANDROID_BUILDS)
    res, dpi = random.choice(RESOLUTIONS)

    dev_id = keep_device_id or str(random.randint(7000000000000000000, 7999999999999999999))
    iid = keep_iid or str(random.randint(7000000000000000000, 7999999999999999999))
    cdid = str(uuid.uuid4())
    openudid = f"{random.getrandbits(64):016x}"
    serial_number = f"{random.getrandbits(64):016X}"
    tokopro_sid = str(uuid.uuid4())
    now_sec = int(time.time())
    install_sec = now_sec - random.randint(7 * 86400, 45 * 86400)
    boot_sec = now_sec - random.randint(6 * 3600, 5 * 86400)
    widevine_id = os.urandom(32).hex()
    brand_name = bname.capitalize()
    manufacturer = {
        "google": "Google", "honor": "HONOR", "huawei": "HUAWEI", "infinix": "Infinix",
        "motorola": "motorola", "oneplus": "OnePlus", "oppo": "OPPO", "realme": "realme",
        "samsung": "samsung", "tecno": "TECNO", "vivo": "vivo", "xiaomi": "Xiaomi", "zte": "ZTE",
    }.get(bname.lower(), brand_name)
    hw = resolve_device_hardware(brand_name, model, os_ver, openudid)
    build_id = hw["build_id"]
    codename = hw["build_device"]
    product = hw["build_product"]
    incremental = hw["build_incremental"]
    build_fingerprint = hw["build_fingerprint"]
    vendor_fingerprint = f"{bname.lower()}/{product}/{codename}:{os_ver}/{build_id}/{incremental}:user/release-keys/vendor"
    width, height = (int(part) for part in res.split("*", 1))
    profile_seed = hashlib.sha256(f"{model}|{codename}|{build_id}|{openudid}".encode()).digest()
    performance = ",".join(str(10 + byte % 90) for byte in profile_seed[:9])
    dalvik_ua = f"Dalvik/2.1.0 (Linux; U; Android {os_ver}; {model} Build/{build_id})"
    ua = (
        f"com.tokopedia.tkpd/320450003 (Linux; U; Android {os_ver}; in_ID; "
        f"{model}; Build/{build_id}; "
        f"Cronet/TTNetVersion:37242f85 2025-12-18 QuicVersion:88e06013 2025-11-26)"
    )

    prof = {
        "brand": brand_name,
        "manufacturer": manufacturer,
        "model": model,
        "marketing_name": marketing,
        "codename": codename,
        "device_type": model,
        "serial_number": serial_number,
        "os_version": os_ver,
        "os_api": os_api,
        **hw,
        "build_display": build_id,
        "vendor_fingerprint": vendor_fingerprint,
        "build_tags": "release-keys",
        "build_type": "user",
        "build_user": "android-build",
        "build_codename": "REL",
        "resolution": res,
        "dpi": dpi,
        "orientation": 1 if height >= width else 2,
        "locale": "in_ID",
        "accelerometer_rotation": 1,
        "keyboard_hidden": 1,
        "adb_enabled": 0,
        "battery_charging": bool(profile_seed[9] & 1),
        "battery_level": 35 + profile_seed[10] % 61,
        "battery_capacity": (4500, 4800, 5000, 5100)[profile_seed[11] % 4],
        "available_processors": 8,
        "memory_class_mb": 192 if int(dpi) >= 440 else 128,
        "host_abi": "armeabi-v7a",
        "orientation_sensor": True,
        "motion_sensor": True,
        "touch_enabled": True,
        "akamai_performance": performance,
        "dalvik_user_agent": dalvik_ua,
        "device_id": dev_id,
        "iid": iid,
        "cdid": cdid,
        "openudid": openudid,
        "tokopro_session_id": tokopro_sid,
        "last_install_time": str(install_sec),
        "boot_time": boot_sec,
        "widevine_id": widevine_id,
        "user_agent": ua,
        "created_at": _now_iso(),
    }
    ensure_persistent_boot_sec(prof, openudid)
    return prof


