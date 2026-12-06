"""Apply device profiles and defaults to TokopediaClient session configs."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import time
from typing import Any

from ..akamai_codec import ensure_persistent_boot_sec, resolve_device_hardware
from .devices import DEVICE_PROFILE_ONLY_KEYS

def apply_device_to_cfg(cfg: dict[str, Any], dev: dict[str, Any], keep_ids: bool = False) -> dict[str, Any]:
    out = json.loads(json.dumps(cfg))
    cq = out.setdefault("common_query", {})
    for key in DEVICE_PROFILE_ONLY_KEYS:
        cq.pop(key, None)
    out["device_profile"] = dict(dev)
    ensure_persistent_boot_sec(out["device_profile"], str(dev.get("openudid") or dev.get("model") or "default"))
    hw = resolve_device_hardware(str(dev.get("brand") or ""), str(dev.get("model") or ""), str(dev.get("os_version") or "13"), str(dev.get("openudid") or ""))
    for k, v in hw.items():
        out["device_profile"].setdefault(k, v)
    abi = str(dev.get("host_abi") or cq.get("host_abi") or "armeabi-v7a")
    out["device_profile"].setdefault("host_abi", abi)
    cq["host_abi"] = abi
    cq["device_brand"] = dev["brand"]
    cq["device_type"] = dev["device_type"]
    cq["os_version"] = dev["os_version"]
    cq["os_api"] = dev["os_api"]
    cq["resolution"] = dev["resolution"]
    cq["dpi"] = dev["dpi"]
    cq["device_id"] = dev["device_id"]
    cq["iid"] = dev["iid"]
    cq["cdid"] = dev["cdid"]
    cq["openudid"] = dev["openudid"]
    install_sec = int(dev.get("last_install_time") or (int(time.time()) - 3600))
    cq["last_install_time"] = str(install_sec)

    hdrs = out.setdefault("headers", {})
    gql = out.setdefault("gql_headers", {})
    if not keep_ids:
        out["buyer_addr_id"] = ""
        out["auth"] = {}
        out.pop("sample_x_argus", None)
        out.pop("argus_meta", None)
        (out.get("auth") or {}).pop("_security_state_binding", None)
        for k in ("Cookie", "Tokopro-Accounts-Authorization", "O-BRUC-NTID"):
            hdrs.pop(k, None)
        for k in (
            "Accounts-Authorization", "Authorization", "X-User-ID", "Tkpd-UserId", "x-gec-uid",
            "x-tkpd-clc", "x-tkpd-gql-query", "X-TKPD-AKAMAI", "X-acf-sensor-data",
        ):
            gql.pop(k, None)

    hdrs["User-Agent"] = dev["user_agent"]
    hdrs["Tokopro-SessionId"] = dev["tokopro_session_id"]
    hdrs.setdefault("Accept-Encoding", "gzip, deflate")
    hdrs.setdefault("x-tt-pba-enable", "1")
    hdrs.setdefault("x-tt-dm-status", "login=0;ct=0;rt=1")
    hdrs.setdefault("sdk-version", "2")
    hdrs.setdefault("passport-sdk-version", "19")
    hdrs.setdefault("x-vc-bdturing-sdk-version", "2.3.17.i18n")
    hdrs.setdefault("oec-vc-sdk-version", "3.2.2.i18n")
    hdrs.setdefault("x-tt-request-tag", "n=0;nr=111;bg=0")
    hdrs.setdefault("rpc-persist-pns-region-1", "ID")
    hdrs.setdefault("rpc-persist-pns-region-2", "ID")
    hdrs.setdefault("rpc-persist-pns-region-3", "ID")

    gql["User-Agent"] = "TokopediaPro/45.0.3 (Android; zh_CN) Cronet"
    gql["Tokopro-SessionId"] = dev["tokopro_session_id"]
    gql["Tkpd-SessionId"] = dev["tokopro_session_id"]
    gql["bd-device-id"] = dev["device_id"]
    gql["os_version"] = dev["os_api"]
    gql.setdefault("X-Device", "android-45.0.3")
    gql.setdefault("X-Tkpd-App-Version", "android-45.0.3")
    gql.setdefault("X-Tkpd-App-Name", "com.tokopedia.tkpd")
    gql.setdefault("X-APP-VERSION", "320450003")
    gql.setdefault("x-release-track", "production")
    gql.setdefault("x-android", "1")
    gql.setdefault("x-price-center", "true")
    gql.setdefault("x-theme", "default")
    gql.setdefault("oec-vc-sdk-version", "3.0.2.i18n")
    gql.setdefault("x-msisdn", "android-45.0.3")

    # Build Fingerprint-Data & Fingerprint-Hash cleanly from active device
    fp: dict[str, Any] = {}
    if keep_ids and gql.get("Fingerprint-Data"):
        try:
            fp = json.loads(base64.b64decode(gql["Fingerprint-Data"]).decode("utf-8"))
        except Exception:
            fp = {}
    codename = dev.get("codename") or dev["model"].lower().replace(" ", "_")
    dalvik_ua = f"Dalvik/2.1.0 (Linux; U; Android {dev['os_version']}; {dev['model']} Build/{dev['build_id']})"
    install_ms = install_sec * 1000
    fp.update({
        "access_type": 4,
        "advertisingId": "",
        "androidId": dev["openudid"],
        "availableProcessor": "8",
        "board": str(out["device_profile"].get("build_board") or dev.get("board") or ("s5e8825" if "samsung" in dev["brand"].lower() else "lahaina")),
        "brand": dev["brand"],
        "carrier_region": str(cq.get("carrier_region") or "ID").lower(),
        "cpuAbi": abi,
        "current_os": dev["os_version"],
        "device": codename,
        "deviceDpi": f"{int(dev['dpi']) / 160:.1f}",
        "deviceMemoryClassCapacity": "256",
        "device_manufacturer": str(dev.get("manufacturer") or dev["brand"]),
        "device_model": dev["model"],
        "device_name": dev["model"],
        "device_system": "android",
        "firstInstallTime": install_ms,
        "install_time": install_ms,
        "installer": "com.android.vending",
        "installerPackageName": "com.android.vending",
        "is_emulator": False,
        "is_jailbroken_rooted": False,
        "is_tablet": False,
        "isx86": False,
        "language": str(cq.get("app_language") or "id"),
        "lastUpdateTime": install_ms,
        "mcc_mnc": cq.get("mcc_mnc", "51010"),
        "network_country_iso": "id",
        "packageName": "com.tokopedia.tkpd",
        "product": str(out["device_profile"].get("build_product") or codename),
        "screen_resolution": dev["resolution"].replace("*", ","),
        "time": str(int(time.time() * 1000)),
        "timezone": str(cq.get("timezone_name") or "Asia/Jakarta"),
        "update_time": install_ms,
        "user_agent": dalvik_ua,
        "user_dname": dev["model"],
        "uuid": dev["tokopro_session_id"],
        "versionName": "45.0.3",
        "wideVineId": dev.get("widevine_id") or os.urandom(32).hex(),
    })
    fp_json = json.dumps(fp, separators=(",", ":"), ensure_ascii=False)
    gql["Fingerprint-Data"] = base64.b64encode(fp_json.encode("utf-8")).decode("ascii")
    gql["Fingerprint-Hash"] = hashlib.md5(fp_json.encode("utf-8")).hexdigest()
    return out
