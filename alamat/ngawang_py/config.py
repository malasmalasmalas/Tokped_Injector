"""Typed configuration loader for the offline Indonesian identity & address generator."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"
DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "data"


@dataclass
class AddressConfig:
    name_gender: str = "random"  # random | male | pria | female | wanita
    name_word_count: int = 2     # 1..3
    altercase: bool = False
    user_min_length: int = 6
    user_max_length: int = 16
    user_allow_dots: bool = True

    lock_provinsi: str = ""
    lock_kota: str = ""
    lock_kecamatan: str = ""
    lock_desa: str = ""

    include_admin_region: bool = True
    include_patokan: bool = True
    include_courier_instruction: bool = True
    enable_custom_code: bool = False
    custom_address_code: str = ""
    custom_address_code_position: str = "end"  # start | middle | end

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> AddressConfig:
        ident = raw.get("identity") or {}
        reg = raw.get("region_lock") or {}
        fmt = raw.get("address_format") or {}
        return cls(
            name_gender=str(ident.get("gender", raw.get("name_gender", "random"))),
            name_word_count=int(ident.get("word_count", raw.get("name_word_count", 2))),
            altercase=bool(ident.get("altercase", raw.get("altercase", False))),
            user_min_length=int(ident.get("username_min_length", raw.get("user_min_length", 6))),
            user_max_length=int(ident.get("username_max_length", raw.get("user_max_length", 16))),
            user_allow_dots=bool(ident.get("username_allow_dots", raw.get("user_allow_dots", True))),
            lock_provinsi=str(reg.get("provinsi", raw.get("lock_provinsi", ""))),
            lock_kota=str(reg.get("kota", raw.get("lock_kota", ""))),
            lock_kecamatan=str(reg.get("kecamatan", raw.get("lock_kecamatan", ""))),
            lock_desa=str(reg.get("desa", raw.get("lock_desa", ""))),
            include_admin_region=bool(fmt.get("include_admin_region", raw.get("include_admin_region", True))),
            include_patokan=bool(fmt.get("include_patokan", raw.get("include_patokan", True))),
            include_courier_instruction=bool(fmt.get("include_courier_instruction", raw.get("include_courier_instruction", True))),
            enable_custom_code=bool(fmt.get("enable_custom_code", raw.get("enable_custom_code", False))),
            custom_address_code=str(fmt.get("custom_code", raw.get("custom_address_code", ""))),
            custom_address_code_position=str(fmt.get("custom_code_position", raw.get("custom_address_code_position", "end"))),
        )

    @classmethod
    def from_file(cls, path: Optional[Path] = None) -> AddressConfig:
        target = Path(path) if path else DEFAULT_CONFIG_PATH
        if not target.exists():
            return cls()
        return cls.from_dict(json.loads(target.read_text(encoding="utf-8")))

    def to_dict(self) -> dict[str, Any]:
        return {
            "identity": {
                "gender": self.name_gender,
                "word_count": self.name_word_count,
                "altercase": self.altercase,
                "username_min_length": self.user_min_length,
                "username_max_length": self.user_max_length,
                "username_allow_dots": self.user_allow_dots,
            },
            "region_lock": {
                "provinsi": self.lock_provinsi,
                "kota": self.lock_kota,
                "kecamatan": self.lock_kecamatan,
                "desa": self.lock_desa,
            },
            "address_format": {
                "include_admin_region": self.include_admin_region,
                "include_patokan": self.include_patokan,
                "include_courier_instruction": self.include_courier_instruction,
                "enable_custom_code": self.enable_custom_code,
                "custom_code": self.custom_address_code,
                "custom_code_position": self.custom_address_code_position,
            },
        }
