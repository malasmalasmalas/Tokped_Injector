"""Indonesian address & landmark generator ported from MpAddressEngine.kt."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any, Optional

from .config import DEFAULT_DATA_DIR, AddressConfig
from .constants import (
    ALLEY_NAMES,
    ANCER_DELIVERY_INSTRUCTIONS,
    ANCER_HOUSE_TRAITS,
    ANCER_LANDMARKS,
    ANCER_POSITIONS,
    HAMLET_NAMES,
    HOUSING_NAMES,
    HOUSING_PREFIXES,
    STREET_NAMES,
)


class MpAddressEngine:
    def __init__(self, assets_dir: Path = DEFAULT_DATA_DIR) -> None:
        self.assets_dir = Path(assets_dir)
        self.province_manifest: list[dict[str, Any]] = []
        self._province_cache: dict[str, list[dict[str, Any]]] = {}
        self._legacy_province: str = ""
        self._legacy_regencies: list[dict[str, Any]] = []
        self._loaded = False

    def init(self) -> None:
        if self._loaded:
            return
        manifest_path = self.assets_dir / "regions" / "manifest.json"
        if manifest_path.exists():
            self.province_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self._loaded = True
            return

        legacy_path = self.assets_dir / "mp_address_data.json"
        if legacy_path.exists():
            obj = json.loads(legacy_path.read_text(encoding="utf-8"))
            self._legacy_province = obj.get("province", "")
            self._legacy_regencies = obj.get("regencies", [])
            self._loaded = True
            return

        raise FileNotFoundError(f"Region assets not found in {self.assets_dir}")

    def load_province(self, prov_name_or_slug: str) -> list[dict[str, Any]]:
        self.init()
        target = prov_name_or_slug.strip().lower()
        for p in self.province_manifest:
            if p.get("name", "").lower() == target or p.get("slug", "").lower() == target:
                slug = p["slug"]
                if slug not in self._province_cache:
                    fp = self.assets_dir / "regions" / f"{slug}.json"
                    if fp.exists():
                        data = json.loads(fp.read_text(encoding="utf-8"))
                        self._province_cache[slug] = data.get("regencies", data) if isinstance(data, dict) else data
                    else:
                        self._province_cache[slug] = []
                return self._province_cache[slug]
        return self._legacy_regencies

    def get_province_list(self) -> list[str]:
        self.init()
        if self.province_manifest:
            return [p["name"] for p in self.province_manifest]
        return [self._legacy_province] if self._legacy_province else []

    def get_kabupaten_list(self, prov_name: str = "") -> list[str]:
        regs = self.load_province(prov_name) if prov_name else self._legacy_regencies
        return [r["name"] for r in regs]

    def get_kecamatan_list(self, regency_name: str, prov_name: str = "") -> list[str]:
        regs = self.load_province(prov_name) if prov_name else self._legacy_regencies
        for r in regs:
            if r.get("name", "").lower() == regency_name.lower():
                return [d.get("n") or d.get("name", "") for d in r.get("districts", [])]
        return []

    def get_desa_list(self, regency_name: str, district_name: str, prov_name: str = "") -> list[str]:
        regs = self.load_province(prov_name) if prov_name else self._legacy_regencies
        for r in regs:
            if r.get("name", "").lower() == regency_name.lower():
                for d in r.get("districts", []):
                    d_name = d.get("n") or d.get("name", "")
                    if d_name.lower() == district_name.lower():
                        return [v.get("n") or v.get("name", "") for v in (d.get("v") or d.get("villages") or [])]
        return []

    def _find_province_for_regency(self, regency_name: str) -> str:
        target = regency_name.strip().lower()
        for p in self.province_manifest:
            for r in p.get("regencies", []):
                if r.get("name", "").lower() == target or r.get("clean_name", "").lower() == target:
                    return p["name"]
        return ""

    @staticmethod
    def _cap_first(s: str) -> str:
        return (s[0].upper() + s[1:]) if s else s

    def generate_notes(self, settings: AddressConfig) -> str:
        if not settings.include_patokan and not settings.include_courier_instruction:
            return ""
        pos = random.choice(ANCER_POSITIONS)
        landmark = random.choice(ANCER_LANDMARKS)
        trait = random.choice(ANCER_HOUSE_TRAITS)
        instr = random.choice(ANCER_DELIVERY_INSTRUCTIONS)

        style = random.randint(1, 4)
        if style == 1:
            patokan = f"{pos} {landmark}, {trait}"
        elif style == 2:
            patokan = f"{self._cap_first(trait)}, {pos.lower()} {landmark}"
        elif style == 3:
            dist = random.choice(["20", "30", "50", "75", "100"])
            patokan = f"Masuk gang samping {landmark} sekitar {dist} meter, {trait}"
        else:
            patokan = f"{pos} {landmark}"

        if settings.include_patokan and settings.include_courier_instruction:
            if random.randint(1, 3) == 2:
                return f"{patokan}, {instr}"
            return f"{patokan} ({instr})"
        if settings.include_patokan:
            return patokan
        return self._cap_first(instr)

    @staticmethod
    def _apply_custom_code(text: str, settings: AddressConfig) -> str:
        code = settings.custom_address_code.strip() if settings.enable_custom_code else ""
        if not code:
            return text
        pos = settings.custom_address_code_position
        if pos == "start":
            return f"{code} {text}"
        if pos == "middle":
            return f"{text} {code}"
        return text

    @staticmethod
    def _apply_custom_code_end(text: str, settings: AddressConfig) -> str:
        code = settings.custom_address_code.strip() if settings.enable_custom_code else ""
        if code and settings.custom_address_code_position == "end":
            return f"{text} {code}"
        return text

    def generate_detail(self, settings: Optional[AddressConfig] = None) -> dict[str, Any]:
        cfg = settings or AddressConfig()
        self.init()

        prov_name = ""
        if cfg.lock_provinsi.strip():
            for p in self.province_manifest:
                if p["name"].lower() == cfg.lock_provinsi.strip().lower():
                    prov_name = p["name"]
                    break
        elif cfg.lock_kota.strip():
            prov_name = self._find_province_for_regency(cfg.lock_kota)

        if not prov_name:
            if self.province_manifest:
                prov_name = random.choice(self.province_manifest)["name"]
            else:
                prov_name = self._legacy_province

        if not prov_name:
            return {"address": "Alamat tidak dapat dibuat (data wilayah belum dimuat)", "provinsi": "", "kota": "", "kecamatan": "", "desa": "", "zip": ""}

        regencies = self.load_province(prov_name)
        rt = str(random.randint(1, 15)).zfill(2)
        rw = str(random.randint(1, 10)).zfill(2)

        if not regencies:
            base = f"Jl. {random.choice(STREET_NAMES)} No. {random.randint(1, 240)} RT {rt}/RW {rw}"
            base = self._apply_custom_code(base, cfg)
            if cfg.include_admin_region:
                base = f"{base}, {prov_name}"
            notes = self.generate_notes(cfg)
            if notes:
                base = f"{base}. {notes}"
            base = self._apply_custom_code_end(base, cfg)
            return {"address": base, "provinsi": prov_name, "kota": "", "kecamatan": "", "desa": "", "zip": ""}

        regency = next((r for r in regencies if r.get("name", "").lower() == cfg.lock_kota.strip().lower()), None) if cfg.lock_kota.strip() else None
        if regency is None:
            regency = random.choice(regencies)

        districts = regency.get("districts") or []
        district = next((d for d in districts if (d.get("n") or d.get("name", "")).lower() == cfg.lock_kecamatan.strip().lower()), None) if (cfg.lock_kecamatan.strip() and districts) else None
        if district is None and districts:
            district = random.choice(districts)

        villages = (district.get("v") or district.get("villages") or []) if district else []
        village = next((v for v in villages if (v.get("n") or v.get("name", "")).lower() == cfg.lock_desa.strip().lower()), None) if (cfg.lock_desa.strip() and villages) else None
        if village is None:
            village = random.choice(villages) if villages else {"n": "Pusat", "z": ""}

        kec_name = (district.get("n") or district.get("name", "Pusat")) if district else "Pusat"
        kota_name = regency.get("name", "")
        desa_name = village.get("n") or village.get("name", "Pusat")
        zip_code = (village.get("z") or village.get("zip") or "").strip() or str(random.randint(10000, 99998))
        is_city = bool(regency.get("is_city", False))

        street = random.choice(STREET_NAMES)
        alley = random.choice(ALLEY_NAMES)
        hamlet = random.choice(HAMLET_NAMES)
        h_pref = random.choice(HOUSING_PREFIXES)
        h_name = random.choice(HOUSING_NAMES)
        blk_char = chr(random.randint(ord("A"), ord("L")))
        blk = f"Blok {blk_char}{random.randint(1, 30)}" if random.random() < 0.6 else f"Blok {blk_char}"
        dusun = f"Lingkungan {hamlet}" if (is_city and random.random() < 0.5) else f"Dusun {hamlet}"

        fmt = random.randint(1, 5)
        no_rumah = random.randint(1, 240)
        if fmt == 1:
            addr = f"Jl. {street} No. {no_rumah}, {dusun}, RT {rt}/RW {rw}"
        elif fmt == 2:
            addr = f"Jl. {street}, Gg. {alley} No. {random.randint(1, 50)}, {dusun}, RT {rt}/RW {rw}"
        elif fmt == 3:
            addr = f"{dusun}, Jl. {street} No. {no_rumah}, RT {rt}/RW {rw}"
        elif fmt == 4:
            addr = f"{h_pref} {h_name} {blk} No. {random.randint(1, 60)}, {dusun}, RT {rt}/RW {rw}"
        else:
            addr = f"Jl. {street} Kav. {random.randint(1, 50)}, {dusun}, RT {rt}/RW {rw}"

        addr = self._apply_custom_code(addr, cfg)
        if cfg.include_admin_region:
            addr = f"{addr}, Kel. {desa_name}, Kec. {kec_name}, {kota_name}, {prov_name} {zip_code}"
        notes = self.generate_notes(cfg)
        if notes:
            addr = f"{addr}. {notes}"
        addr = self._apply_custom_code_end(addr, cfg)

        return {
            "address": addr,
            "provinsi": prov_name,
            "kota": kota_name,
            "kecamatan": kec_name,
            "desa": desa_name,
            "zip": zip_code,
            "notes": notes,
        }

    def generate(self, settings: Optional[AddressConfig] = None) -> str:
        return self.generate_detail(settings)["address"]
