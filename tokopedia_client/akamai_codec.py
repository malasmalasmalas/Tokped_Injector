"""Native-parity Akamai BMP sensor codecs and shared hardware helpers (X.U8f/U8g/U8h/U8l/U8b/T7v)."""

from __future__ import annotations

import random
import time
import zlib
from typing import Any

_T7V_TABLE = [
    (
        (lambda x: x)(
            __import__("functools").reduce(
                lambda c, _: (c >> 1) ^ 0xEDB88320 if (c & 1) else (c >> 1),
                range(8),
                i ^ 0xFF,
            )
            ^ 0xFF000000
        )
    )
    for i in range(256)
]


def _java_crc32(seed_str: str, salt: str) -> int:
    return zlib.crc32(f"{seed_str or 'default'}|{salt}".encode("utf-8")) & 0xFFFFFFFF


def resolve_soc_tuple(brand: str, seed_str: str) -> tuple[str, str, str, str]:
    """Mirror AndroidEnvHelper.resolveSoc deterministically."""
    if "samsung" in brand.lower():
        return ("exynos", "s5e8825", "Samsung Exynos 1280", "mali")
    socs = (
        ("qcom", "lahaina", "Qualcomm Technologies, Inc SM7325", "adreno"),
        ("qcom", "taro", "Qualcomm Technologies, Inc SM8450", "adreno"),
        ("qcom", "kalama", "Qualcomm Technologies, Inc SM8550", "adreno"),
        ("qcom", "bengal", "Qualcomm Technologies, Inc SM6225", "adreno"),
        ("mtk", "mt6877", "MT6877V/ZA", "mali"),
    )
    return socs[_java_crc32(seed_str, "soc") % len(socs)]


def resolve_device_hardware(brand: str, model: str, os_ver: str, seed_str: str) -> dict[str, str]:
    """Build hardware, bootloader, build_id, and fingerprint identical to AndroidEnvHelper.java."""
    b_clean = "".join(ch for ch in (brand or "realme").lower() if ch.isalnum()) or "realme"
    dev = "".join(ch for ch in (model or "RMX2189") if ch.isalnum() or ch == "_") or "RMX2189"
    v = os_ver or "13"
    pfx = {"10": "QQ3A.", "12": "SKQ1.", "14": "UKQ1."}.get(v, "TP1A.")
    bid = f"{pfx}{220101 + (_java_crc32(seed_str, 'bid') % 9000)}.001"
    inc = f"S.{1670000000 + (_java_crc32(seed_str, 'inc') % 9999999)}"
    hw, board, cpu_model, gpu_drv = resolve_soc_tuple(b_clean, seed_str)
    gpu_model = {
        "s5e8825": "Mali-G68",
        "lahaina": "Adreno (TM) 642L",
        "taro": "Adreno (TM) 730",
        "kalama": "Adreno (TM) 740",
        "bengal": "Adreno (TM) 610",
        "mt6877": "Mali-G68 MC4",
    }.get(board, "Adreno (TM) 642L")
    dev_up = dev.upper()[:8]
    bl = f"{dev_up}XXU{1 + (_java_crc32(seed_str, 'bl') % 9)}AW{(_java_crc32(seed_str, 'bl2') & 0xFFFF):04X}"
    fp = f"{b_clean}/{dev}/{dev}:{v}/{bid}/{inc}:user/release-keys"
    return {
        "build_id": bid,
        "build_incremental": inc,
        "build_product": dev,
        "build_device": dev,
        "build_board": board,
        "build_hardware": hw,
        "build_bootloader": bl,
        "build_host": "abfarm-release-build01",
        "build_fingerprint": fp,
        "cpu_model": cpu_model,
        "gpu_drv": gpu_drv,
        "gpu_model": gpu_model,
    }


def ensure_persistent_boot_sec(profile: dict[str, Any], seed_str: str) -> int:
    """Return persistent device boot epoch (6h..18d old) without resetting to 0s on each run."""
    now_sec = int(time.time())
    raw = profile.get("boot_time")
    if raw is not None:
        try:
            b = int(raw)
            if 1600000000 < b <= now_sec - 1800 and (now_sec - b) <= 21 * 86400:
                return b
        except (TypeError, ValueError):
            pass
    boot_sec = now_sec - (6 * 3600 + (_java_crc32(seed_str, "boot") % (5 * 86400)))
    profile["boot_time"] = boot_sec
    return boot_sec


def t7v_crc32(text: str) -> int:
    """Exact LX/T7v;->LIZ(Ljava/lang/String;)J checksum."""
    crc = 0
    for ch in text:
        crc = (crc >> 8) ^ _T7V_TABLE[(crc ^ ord(ch)) & 0xFF]
    return crc


def u8b_encode(values: list[float]) -> tuple[str, int]:
    """Exact LX/U8b;->LIZ RLE format '2;min;max;crc;rle' + score sum."""
    if not values:
        return "", 0
    lo, hi = min(values), max(values)
    span = (hi - lo) / 60.0
    chars: list[str] = []
    for x in values:
        if span <= 0.0 or x == hi:
            ch = "}" if (span > 0.0 and x == hi) else "A"
        else:
            q = int((x - lo) // span) + 65
            ch = chr(min(125, max(65, q)))
        if ch == "\\":
            ch = "."
        elif ch == ".":
            ch = "\\"
        chars.append(ch)
    rle_parts: list[str] = []
    i = 0
    while i < len(chars):
        j = i + 1
        while j < len(chars) and chars[j] == chars[i]:
            j += 1
        cnt = j - i
        rle_parts.append(f"{cnt}{chars[i]}" if cnt > 1 else chars[i])
        i = j
    rle = "".join(rle_parts)
    crc = t7v_crc32(rle)
    lo2 = round(lo * 100.0) / 100.0
    hi2 = round(hi * 100.0) / 100.0
    encoded = f"2;{lo2:.2f};{hi2:.2f};{crc};{rle}"
    return encoded, round(lo2 * 100.0 + hi2 * 100.0) + crc


def build_touch_events(rng: random.Random, count: int, enabled: bool) -> tuple[str, int, int]:
    """Match C76734U8l: '{action},{dt},0,0,1,1,1,-1;' + sum(dt + action)."""
    if not enabled or count <= 0:
        return "", 0, 0
    parts: list[str] = []
    total = 0
    for idx in range(count):
        action = 0 if idx == 0 else (1 if idx == count - 1 else 2)
        dt = rng.randint(18, 85) if action == 2 else rng.randint(90, 260)
        parts.append(f"{action},{dt},0,0,1,1,1,-1;")
        total += dt + action
    return "".join(parts), total, count


def build_orientation_events(rng: random.Random, count: int, enabled: bool) -> tuple[str, str, str, int, int]:
    """Match C76729U8g + U8b: (-111 raw, -142 enc angles, -144 enc dt, orient_sum, pow2_cnt)."""
    if not enabled or count < 2:
        return "", "", "", 0, 0
    n = 4 if count < 8 else 8
    az0, pi0, ro0 = rng.uniform(12.0, 340.0), rng.uniform(-42.0, -18.0), rng.uniform(-6.0, 6.0)
    az_s, pi_s, ro_s, dt_s, raw = [], [], [], [], []
    for _ in range(n):
        az_s.append((az0 + rng.uniform(-1.5, 1.5)) % 360.0)
        pi_s.append(pi0 + rng.uniform(-1.2, 1.2))
        ro_s.append(ro0 + rng.uniform(-1.2, 1.2))
        dt = float(rng.randint(16, 45))
        dt_s.append(dt)
        raw.append(f"{int(dt)},{az_s[-1]:.2f},{pi_s[-1]:.2f},{ro_s[-1]:.2f},1;")
    e_az, s_az = u8b_encode(az_s)
    e_pi, s_pi = u8b_encode(pi_s)
    e_ro, s_ro = u8b_encode(ro_s)
    e_dt, _ = u8b_encode(dt_s)
    return "".join(raw), f"{e_az}:{e_pi}:{e_ro}", e_dt, s_az + s_pi + s_ro, n


def build_motion_events(rng: random.Random, count: int, enabled: bool) -> tuple[str, str, str, int, int]:
    """Match C76730U8h + U8b: (-109 raw, -143 enc 9-axis, -145 enc dt, motion_sum, pow2_cnt)."""
    if not enabled or count < 2:
        return "", "", "", 0, 0
    n = 4 if count < 8 else 8
    cols: list[list[float]] = [[] for _ in range(9)]
    dt_s: list[float] = []
    raw: list[str] = []
    bases = [0.02, -0.01, 0.01, 0.15, 4.6, 8.55, 0.01, -0.02, 0.01]
    for _ in range(n):
        row = [round(b + rng.uniform(-0.08, 0.08), 2) for b in bases]
        for idx, val in enumerate(row):
            cols[idx].append(val)
        dt = float(rng.randint(14, 38))
        dt_s.append(dt)
        raw.append(f"{int(dt)},{','.join(f'{v:.2f}' for v in row)},1;")
    encs = [u8b_encode(col) for col in cols]
    e_dt, _ = u8b_encode(dt_s)
    return "".join(raw), ":".join(e for e, _ in encs), e_dt, sum(s for _, s in encs), n
