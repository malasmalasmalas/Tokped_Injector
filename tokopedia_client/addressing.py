"""Adapter for the project-local Indonesian address and identity generator."""

from __future__ import annotations

import random
import re
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[1]
_ADDRESS_ROOT = _REPO_ROOT / "alamat" if (_REPO_ROOT / "alamat").is_dir() else _REPO_ROOT.parent / "alamat"
if str(_ADDRESS_ROOT) not in sys.path:
    sys.path.insert(0, str(_ADDRESS_ROOT))

from ngawang_py import AddressConfig, MpAddressEngine, generate_name, generate_phone  # noqa: E402


def sanitize_tokopedia_name(raw_name: str) -> str:
    """Keep only ASCII letters and single spaces as required by Tokopedia profile API."""
    cleaned = re.sub(r"[^A-Za-z\s]", " ", str(raw_name or "").replace("-", " "))
    cleaned = " ".join(cleaned.split())
    return cleaned or "Budi Santoso"


def _region_key(value: str) -> str:
    normalized = " ".join(value.casefold().replace(".", " ").split())
    for prefix in ("kabupaten ", "kab ", "kota administrasi ", "kota "):
        if normalized.startswith(prefix):
            return normalized[len(prefix):]
    return normalized


def _match_name(value: str, choices: list[str], label: str) -> str:
    exact = [choice for choice in choices if choice.casefold() == value.strip().casefold()]
    if len(exact) == 1:
        return exact[0]
    target = _region_key(value)
    matches = [choice for choice in choices if _region_key(choice) == target]
    if len(matches) != 1:
        raise ValueError(f"{label} tidak ditemukan atau ambigu di data alamat: {value}")
    return matches[0]
def region_options(
    level: str,
    province: str = "",
    city: str = "",
    district: str = "",
) -> list[str]:
    """Return children for one region level, constrained by selected parents."""
    engine = MpAddressEngine()
    if level == "province":
        return engine.get_province_list()
    if level == "city":
        return engine.get_kabupaten_list(province)
    if level == "district":
        return engine.get_kecamatan_list(city, province)
    if level == "village":
        return engine.get_desa_list(city, district, province)
    raise ValueError(f"Level wilayah tidak dikenal: {level}")


def filter_region_options(options: list[str], query: str) -> list[str]:
    key = _region_key(query)
    if not key:
        return options
    return [option for option in options if key in _region_key(option)]


def normalize_address_setup(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate region locks and return their canonical names."""
    position = str(raw.get("code_position") or "end")
    if position not in {"start", "middle", "end", "random"}:
        raise ValueError("Posisi kode harus start, middle, end, atau random.")
    if raw.get("source") == "tokopedia_api" and raw.get("provinsi") and raw.get("kota"):
        return {
            "enabled": True,
            "source": "tokopedia_api",
            "provinsi": str(raw["provinsi"]).strip(),
            "kota": str(raw["kota"]).strip(),
            "kecamatan": str(raw.get("kecamatan") or "").strip(),
            "desa": str(raw.get("desa") or "").strip(),
            "l1_id": str(raw.get("l1_id") or ""),
            "l2_id": str(raw.get("l2_id") or ""),
            "l3_id": str(raw.get("l3_id") or ""),
            "l4_id": str(raw.get("l4_id") or ""),
            "custom_code": str(raw.get("custom_code") or "").strip(),
            "code_position": position,
            "pinpoint_enabled": bool(raw.get("pinpoint_enabled", raw.get("random_coordinates", False))),
        }
    engine = MpAddressEngine()
    province = _match_name(str(raw.get("provinsi") or ""), engine.get_province_list(), "Provinsi")
    city = _match_name(str(raw.get("kota") or ""), engine.get_kabupaten_list(province), "Kabupaten/kota")
    district_raw = str(raw.get("kecamatan") or "").strip()
    district = _match_name(district_raw, engine.get_kecamatan_list(city, province), "Kecamatan") if district_raw else ""
    village_raw = str(raw.get("desa") or "").strip()
    if village_raw and not district:
        raise ValueError("Kecamatan wajib diisi bila desa/kelurahan dikunci.")
    village = _match_name(village_raw, engine.get_desa_list(city, district, province), "Desa/kelurahan") if village_raw else ""
    return {
        "enabled": True,
        "provinsi": province,
        "kota": city,
        "kecamatan": district,
        "desa": village,
        "custom_code": str(raw.get("custom_code") or "").strip(),
        "code_position": position,
        "pinpoint_enabled": bool(raw.get("pinpoint_enabled", raw.get("random_coordinates", False))),
    }


def auto_offline_address_setup() -> dict[str, Any]:
    """Build a valid random offline address setup for one-click auto mode."""
    engine = MpAddressEngine()
    province = random.choice(engine.get_province_list())
    city = random.choice(engine.get_kabupaten_list(province))
    return normalize_address_setup({
        "enabled": True,
        "provinsi": province,
        "kota": city,
        "pinpoint_enabled": True,
    })


def generate_address_identity(setup: dict[str, Any]) -> dict[str, Any]:
    """Generate one internally consistent identity and address from a saved setup."""
    normalized = normalize_address_setup(setup)
    gender_name = random.choice(("male", "female"))
    position = normalized["code_position"]
    if position == "random":
        position = random.choice(("start", "middle", "end"))
    eng = MpAddressEngine()
    lock_p = normalized["provinsi"]
    lock_c = normalized["kota"]
    lock_d = normalized["kecamatan"]
    lock_v = normalized["desa"]
    if normalized.get("source") == "tokopedia_api":
        try:
            lock_p = _match_name(lock_p, eng.get_province_list(), "Provinsi")
            lock_c = _match_name(lock_c, eng.get_kabupaten_list(lock_p), "Kabupaten/kota")
            lock_d = _match_name(lock_d, eng.get_kecamatan_list(lock_c, lock_p), "Kecamatan") if lock_d else ""
            lock_v = _match_name(lock_v, eng.get_desa_list(lock_c, lock_d, lock_p), "Desa/kelurahan") if (lock_d and lock_v) else ""
        except ValueError:
            lock_p, lock_c, lock_d, lock_v = "", "", "", ""
    cfg = AddressConfig(
        name_gender=gender_name,
        name_word_count=2,
        lock_provinsi=lock_p,
        lock_kota=lock_c,
        lock_kecamatan=lock_d,
        lock_desa=lock_v,
        enable_custom_code=bool(normalized["custom_code"]),
        custom_address_code=normalized["custom_code"],
        custom_address_code_position=position,
    )
    detail = eng.generate_detail(cfg)
    if normalized.get("source") == "tokopedia_api":
        detail["provinsi"] = normalized["provinsi"]
        detail["kota"] = normalized["kota"]
        if normalized["kecamatan"]:
            detail["kecamatan"] = normalized["kecamatan"]
        if normalized["desa"]:
            detail["desa"] = normalized["desa"]
    addr = str(detail.get("address") or "").strip()
    if len(addr) > 250:
        notes = str(detail.get("notes") or "").strip()
        if notes and notes in addr:
            addr = addr.replace(notes, "").replace("  ", " ").strip(" .")
        if len(addr) > 250:
            code = normalized["custom_code"]
            if code and position == "end" and addr.endswith(code):
                max_base = 250 - len(code) - 1
                addr = f"{addr[:max_base].rstrip(' ,.')} {code}"
            else:
                addr = addr[:250].rstrip(" ,.")
        detail["address"] = addr
    birthday = date(1985, 1, 1) + timedelta(days=random.randint(0, (date(2003, 12, 31) - date(1985, 1, 1)).days))
    return {
        "name": sanitize_tokopedia_name(generate_name(cfg)),
        "gender": 1 if gender_name == "male" else 2,
        "birthdate": birthday.isoformat(),
        "phone": generate_phone(),
        "label": "Rumah",
        "pinpoint_enabled": normalized["pinpoint_enabled"],
        **detail,
    }


def address_setup_label(setup: dict[str, Any]) -> str:
    if not setup.get("enabled"):
        return "Belum diatur"
    scope = " > ".join(
        filter(None, (
            str(setup.get("provinsi") or ""),
            str(setup.get("kota") or ""),
            str(setup.get("kecamatan") or "Kecamatan acak"),
            str(setup.get("desa") or "Kelurahan acak"),
        ))
    )
    code = str(setup.get("custom_code") or "")
    pinpoint = "aktif" if setup.get("pinpoint_enabled", setup.get("random_coordinates", False)) else "nonaktif"
    return f"{scope} | kode {code or '-'} ({setup.get('code_position', 'end')}) | pinpoint {pinpoint}"
