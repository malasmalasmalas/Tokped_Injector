"""Akamai BMP sensor envelope used by Tokopedia v45.0.3 GQL auth requests."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import random
import time
import urllib.parse
from typing import Any

from Crypto.Cipher import AES, PKCS1_v1_5
from Crypto.PublicKey import RSA
from Crypto.Util.Padding import pad

from .akamai_codec import (
    build_motion_events,
    build_orientation_events,
    build_touch_events,
    ensure_persistent_boot_sec,
    resolve_device_hardware,
)

_RSA_PUBLIC_KEY_DER_B64 = (
    "MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQC4sA7vA7N/t1SRBS8tugM2X4bB"
    "yl0jaCZLqxPOql+qZ3sP4UFayqJTvXjd7eTjMwg1T70PnmPWyh1hfQr4s12oSVph"
    "TKAjPiWmEBvcpnPPMjr5fGgv0w6+KM9DLTxcktThPZAGoVcoyM/cTO/YsAMIxlmT"
    "zpXBaxddHRwi8S2NvwIDAQAB"
)


def _akamai_escape(value: str) -> str:
    """Match X.C76723U8a.LIZIZ's printable-ASCII percent encoding."""
    out: list[str] = []
    for byte in value.encode("utf-8"):
        if 33 <= byte <= 126 and byte not in (34, 37, 39, 44, 92):
            out.append(chr(byte))
        else:
            out.append(f"%{byte:02X}")
    return "".join(out)


def _ascii_sum(value: str) -> int:
    return sum(ord(char) for char in value if ord(char) < 128) if value.strip() else -1


def _java_i32(value: int) -> int:
    value &= 0xFFFFFFFF
    return value - 0x100000000 if value & 0x80000000 else value


def _rol32(value: int, shift: int) -> int:
    shift &= 31
    value &= 0xFFFFFFFF
    return ((value << shift) | (value >> ((32 - shift) & 31))) & 0xFFFFFFFF


def _feistel_tag(elapsed_ms: int, event_duration: int = 0, event_count: int = 0) -> int:
    left = _java_i32(event_count)
    right = _java_i32(event_duration)
    key = _java_i32(elapsed_ms)
    for round_index in range(16):
        left, right = _java_i32(right ^ _rol32(key, round_index) ^ (left & 0xFFFFFFFF)), left
    return ((right & 0xFFFFFFFF) << 32) | (left & 0xFFFFFFFF)

def _complete_profile(profile: dict[str, Any], query: dict[str, Any]) -> None:
    """Fill legacy device snapshots deterministically without changing selected IDs."""
    model = str(profile.get("model") or profile.get("device_type") or query.get("device_type") or "Android")
    brand = str(profile.get("brand") or query.get("device_brand") or "unknown")
    os_version = str(profile.get("os_version") or query.get("os_version") or "13")
    os_api = str(profile.get("os_api") or query.get("os_api") or "33")
    stable_id = str(profile.get("openudid") or query.get("openudid") or query.get("device_id") or model)
    hw_meta = resolve_device_hardware(brand, model, os_version, stable_id)
    codename = hw_meta["build_device"]
    build_id = str(profile.get("build_id") or hw_meta["build_id"])
    seed = hashlib.sha256(f"{model}|{brand}|{build_id}|{stable_id}".encode()).digest()
    defaults: dict[str, Any] = {
        "model": model,
        "device_type": model,
        "brand": brand,
        "manufacturer": brand,
        "codename": codename,
        "os_version": os_version,
        "os_api": os_api,
        **hw_meta,
        "build_display": build_id,
        "build_tags": "release-keys",
        "build_type": "user",
        "build_user": "android-build",
        "build_codename": "REL",
        "orientation": 1,
        "locale": "in_ID",
        "accelerometer_rotation": 1,
        "keyboard_hidden": 1,
        "adb_enabled": 0,
        "battery_charging": bool(seed[9] & 1),
        "battery_level": 35 + seed[10] % 61,
        "available_processors": 8,
        "memory_class_mb": 192,
        "orientation_sensor": True,
        "motion_sensor": True,
        "touch_enabled": True,
        "akamai_performance": ",".join(str(10 + byte % 90) for byte in seed[:9]),
        "openudid": stable_id,
        "resolution": str(profile.get("resolution") or query.get("resolution") or "1080*1920"),
        "dpi": str(profile.get("dpi") or query.get("dpi") or "440"),
    }
    for key, value in defaults.items():
        profile.setdefault(key, value)
    ensure_persistent_boot_sec(profile, stable_id)



class AkamaiSensor:
    """Per-app-lifecycle AES/HMAC keys and fresh sensor payloads."""

    def __init__(self, cfg: dict[str, Any]) -> None:
        self._cfg = cfg
        _complete_profile(self._cfg.setdefault("device_profile", {}), self._cfg.setdefault("common_query", {}))
        self._started_ms = int(time.time() * 1000) - random.randint(6500, 19500)
        self._rng = random.Random()
        self._aes_key = os.urandom(16)
        self._hmac_key = os.urandom(32)
        rsa = RSA.import_key(base64.b64decode(_RSA_PUBLIC_KEY_DER_B64))
        encryptor = PKCS1_v1_5.new(rsa)
        self._rsa_aes = base64.b64encode(encryptor.encrypt(self._aes_key)).decode("ascii")
        self._rsa_hmac = base64.b64encode(encryptor.encrypt(self._hmac_key)).decode("ascii")

    def _system_info(self) -> str:
        profile = self._cfg["device_profile"]
        model = str(profile["device_type"])
        brand = str(profile["brand"])
        os_version = str(profile["os_version"])
        os_api = str(profile["os_api"])
        width, height = str(profile["resolution"]).split("*", 1)
        values: list[str | int] = [
            -1, "uaend", -1, height, width,
            int(bool(profile["battery_charging"])), int(profile["battery_level"]), int(profile["orientation"]),
            _akamai_escape(str(profile["locale"])), _akamai_escape(os_version), int(profile["accelerometer_rotation"]),
            _akamai_escape(model), _akamai_escape(str(profile["build_bootloader"])),
            _akamai_escape(str(profile["build_hardware"])), _akamai_escape("-1"), "com.tokopedia.tkpd",
            _akamai_escape("-1"), -1, str(profile["openudid"]), -1, int(profile["keyboard_hidden"]),
            int(profile["adb_enabled"]), _akamai_escape(str(profile["build_codename"])),
            _akamai_escape(str(profile["build_incremental"])), os_api,
            _akamai_escape(str(profile["manufacturer"])), _akamai_escape(str(profile["build_product"])),
            _akamai_escape(str(profile["build_tags"])), _akamai_escape(str(profile["build_type"])),
            _akamai_escape(str(profile["build_user"])), _akamai_escape(str(profile["build_display"])),
            _akamai_escape(str(profile["build_board"])), _akamai_escape(brand),
            _akamai_escape(str(profile["build_device"])), _akamai_escape(str(profile["build_fingerprint"])),
            _akamai_escape(str(profile["build_host"])), _akamai_escape(str(profile["build_id"])),
        ]
        return ",".join(map(str, values))

    def _plaintext(self) -> str:
        started = time.perf_counter_ns()
        profile = self._cfg["device_profile"]
        info = self._system_info()
        elapsed = max(1, int(time.time() * 1000) - self._started_ms)
        random_value = random.randint(-(1 << 31), (1 << 31) - 1)
        system_block = f"{info},{_ascii_sum(info)},{random_value},{self._started_ms // 2}"
        rng = getattr(self, "_rng", random.Random())
        prev_t = getattr(self, "_touch_cnt", 0)
        new_t = rng.randint(2, 4) if (profile["touch_enabled"] and prev_t < 28) else 0
        t_str, t_delta, t_added = build_touch_events(rng, new_t, bool(profile["touch_enabled"]))
        o_step = 4 if getattr(self, "_orient_cnt", 0) < 4 else 8
        m_step = 4 if getattr(self, "_motion_cnt", 0) < 4 else 8
        o_raw, o_142, o_144, o_sum, o_cnt = build_orientation_events(rng, o_step, bool(profile["orientation_sensor"]))
        m_raw, m_143, m_145, m_sum, m_cnt = build_motion_events(rng, m_step, bool(profile["motion_sensor"]))
        t_total_cnt = prev_t + t_added
        self._touch_cnt = t_total_cnt
        self._orient_cnt = o_cnt
        self._motion_cnt = m_cnt
        touch_sum = getattr(self, "_touch_sum", 0) + t_delta
        self._touch_sum = touch_sum
        self._touch_buf = getattr(self, "_touch_buf", "") + t_str
        ts_total = touch_sum + o_sum + m_sum
        cnt_total = t_total_cnt + o_cnt + m_cnt
        devinfo_us = rng.randint(1, 4) * 1000
        lj16 = 1 if profile["orientation_sensor"] else 0
        feistel = _feistel_tag(elapsed, event_duration=ts_total, event_count=cnt_total)
        event_tag = (
            f"0,{touch_sum},{o_sum},{m_sum},{ts_total},{elapsed},"
            f"0,{t_total_cnt},{o_cnt},{m_cnt},{devinfo_us},"
            f"{max(1, (time.perf_counter_ns() - started) // 1000)},{lj16},{feistel},{self._started_ms},0"
        )
        lifecycle = f"3,{self._started_ms + 120};"
        orientation = "do_en" if profile["orientation_sensor"] else "do_dis"
        motion = "dm_en" if profile["motion_sensor"] else "dm_dis"
        touch = "t_en" if profile["touch_enabled"] else "t_dis"
        performance = str(profile["akamai_performance"])
        return (
            f"3.1.0-1,2,-94,-100,{system_block}"
            f"-1,2,-94,-101,{orientation},{motion},{touch}"
            f"-1,2,-94,-102,-1,2,-94,-108,-1,2,-94,-117,{self._touch_buf}"
            f"-1,2,-94,-111,{o_raw}-1,2,-94,-109,{m_raw}-1,2,-94,-144,{o_144}"
            f"-1,2,-94,-142,{o_142}-1,2,-94,-145,{m_145}-1,2,-94,-143,{m_143}"
            f"-1,2,-94,-115,{event_tag}"
            f"-1,2,-94,-106,-1,0-1,2,-94,-120,-1,2,-94,-112,{performance}"
            f"-1,2,-94,-103,{lifecycle}"
        )

    def build(self) -> str:
        plain = self._plaintext().encode("utf-8")
        encrypt_started = time.perf_counter_ns()
        iv = os.urandom(AES.block_size)
        ciphertext = AES.new(self._aes_key, AES.MODE_CBC, iv).encrypt(pad(plain, AES.block_size))
        aes_us = max(1, (time.perf_counter_ns() - encrypt_started) // 1000)

        hmac_started = time.perf_counter_ns()
        encrypted = iv + ciphertext
        mac = hmac.new(self._hmac_key, encrypted, hashlib.sha256).digest()
        hmac_us = max(1, (time.perf_counter_ns() - hmac_started) // 1000)

        b64_started = time.perf_counter_ns()
        payload = base64.b64encode(encrypted + mac).decode("ascii")
        b64_us = max(1, (time.perf_counter_ns() - b64_started) // 1000)
        return f"2,a,{self._rsa_aes},{self._rsa_hmac}${payload}${aes_us},{hmac_us},{b64_us}$$"


def akamai_marker(path: str) -> str | None:
    endpoint = urllib.parse.urlsplit(path).path.rsplit("/", 1)[-1]
    return {
        "registercheck": "rgsc",
        "loginemailv2": "login",
        "otprequest": "otp",
        "otpvalidate": "otp",
        "loginaftersq": "login",
        "register": "register",
    }.get(endpoint)
