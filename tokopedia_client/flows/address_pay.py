"""Shipping address, PDP checkout context, and payment risk payload builders."""

from __future__ import annotations

import json
import os
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

def build_shipping_address_save_payload(
    name: str, phone: str, address: str, label: str = "Rumah", is_default: bool = True,
    l1_id: str = "", l1_name: str = "", l2_id: str = "", l2_name: str = "",
    l3_id: str = "", l3_name: str = "", l4_id: str = "", l4_name: str = "",
    district_rows: Optional[list[dict[str, Any]]] = None,
) -> str:
    address_base: dict[str, Any] = {"gen_id_l0": 1643084, "gen_name_l0": "Indonesia"}
    districts: list[dict[str, str]] = []
    rows = district_rows or [
        {"geoname_id": gid, "name": gname}
        for gid, gname in ((l1_id, l1_name), (l2_id, l2_name), (l3_id, l3_name), (l4_id, l4_name))
        if gid
    ]
    for idx, row in enumerate(rows[:4], start=1):
        gid = str(row.get("geoname_id") or "")
        gname = str(row.get("name") or "")
        if not gid or not gname:
            raise ValueError(f"Wilayah level {idx} tidak memuat geoname_id/nama.")
        address_base[f"gen_id_l{idx}"] = int(gid) if gid.isdigit() else gid
        address_base[f"gen_name_l{idx}"] = gname
        district = {"district_key": f"geo_l{idx}", "geoname_id": gid, "name": gname}
        for key in ("latitude", "longitude"):
            if row.get(key) not in (None, ""):
                district[key] = str(row[key])
        districts.append(district)

    payload = {
        "shipping_address": {
            "address_base": address_base,
            "districts": districts,
            "items": [
                {"key": "address", "value": address[:254].strip()},
                {"key": "address_label", "value": label},
                {"key": "name", "value": name},
                {"key": "phone_number", "value": phone},
                {"key": "default", "value": "1" if is_default else "0"},
            ],
        },
        "address_entrance_scene": 0,
        "save_address_mode": 1,
        "save_address_option": {"address_save_flow": 0, "ignore_weak_error": False},
        "pre_log_id": _make_pre_log_id(),
    }
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


def _make_pre_log_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S") + os.urandom(10).hex().upper()


def build_district_list_payload(geoname_ids: Optional[list[str]] = None) -> str:
    return json.dumps({"address_entrance_scene": 0, "geoname_ids": geoname_ids or ["1643084"], "pre_log_id": _make_pre_log_id(), "without_next_level": False}, separators=(",", ":"))


def extract_pdp_skus(response: str | dict[str, Any]) -> list[dict[str, Any]]:
    """Extract selectable SKU variants (1-layer or multi-layer) from PDP GODA response."""
    try:
        obj = json.loads(response) if isinstance(response, str) else response
        root = (obj.get("data") or obj).get("goda_protocol_v2") or {}
        skus = root["extension"]["service"]["sku_panel_service"]["item_data"]["sku_panel_data"].get("skus") or []
    except (AttributeError, KeyError, TypeError, ValueError):
        return []
    out: list[dict[str, Any]] = []
    for s in skus:
        if not isinstance(s, dict) or not s.get("sku_id"):
            continue
        props = s.get("sku_sale_props") or []
        label = " / ".join(str(p.get("prop_value") or "").strip() for p in props if isinstance(p, dict) and str(p.get("prop_value") or "").strip())
        price_info = ((s.get("price") or {}).get("real_price") or {})
        out.append({
            "sku_id": str(s["sku_id"]),
            "label": label or str(s["sku_id"]),
            "props": [{"name": str(p.get("prop_name") or ""), "value": str(p.get("prop_value") or "")} for p in props if isinstance(p, dict)],
            "stock": int(s.get("stock") or 0),
            "status": int(s.get("status") if s.get("status") is not None else 1),
            "price_str": str(price_info.get("price_str") or ""),
            "price_val": str(price_info.get("price_val") or ""),
            "warehouse_id": str(s.get("warehouse_id") or ""),
        })
    return out


def extract_pdp_checkout_context(response: str | dict[str, Any]) -> dict[str, Any]:
    """Extract server-authored checkout inputs from the PDP GODA response."""
    try:
        obj = json.loads(response) if isinstance(response, str) else response
        root = (obj.get("data") or obj).get("goda_protocol_v2") or {}
        sku_panel = root["extension"]["service"]["sku_panel_service"]["item_data"]["sku_panel_data"]
        add_params = root["data"]["cta_item"]["item_data"]["action_params"]["add_to_cart_params"]
        sku_info = add_params["sku_info"]
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("PDP tidak memuat konteks checkout GODA.") from exc
    required = {
        "bill_info_server_params": sku_panel.get("bill_params"), "product_id": add_params.get("product_id") or sku_panel.get("product_id"),
        "sku_id": sku_info.get("sku_id") or sku_panel.get("sku_id"), "seller_id": add_params.get("seller_id"),
        "warehouse_id": sku_info.get("warehouse_id"), "buyer_addr_id": add_params.get("default_address_id") or sku_panel.get("default_address_id"),
        "logistics_service_id": add_params.get("logistic_service_id"), "chain_key": add_params.get("chain_key") or sku_panel.get("chain_key") or "",
        "claim_voucher_type_ids": sku_info.get("voucher_info_best_voucher_type_ids") or [], "sku_price": sku_info.get("real_price_value"),
    }
    for key in ("bill_info_server_params", "product_id", "sku_id", "seller_id", "warehouse_id"):
        if required.get(key) in (None, ""):
            raise ValueError(f"PDP tidak memuat {key}.")
    return required


_DEFAULT_APP_VERIFY_RESULT = '{"Akulaku":"0","DanaRupiah":"0","Kredivo":"0","TunaiKita":"0","Indodana":"0","ATOME":"0","Lazada":"0","Shopee":"0","JD":"0","MatahariMall":"0","Bukalapak":"0","Blibili":"0","OLX Indonesia":"0","Temu":"0","Shein":"0"}'


def _device_clean_ip(device_id: str, net_type: str = "WIFI") -> str:
    seed = sum(ord(ch) for ch in str(device_id or "")) or 1337
    if net_type == "MOBILE_4G":
        return f"10.{10 + ((seed >> 8) % 200)}.{1 + ((seed >> 4) % 240)}.{20 + (seed % 200)}"
    return f"192.168.1.{20 + (seed % 200)}"


def build_pay_risk_control_param(
    device_profile: dict[str, Any],
    timezone_name: str = "Asia/Jakarta",
    browser_ip: str = "",
    app_verify_result: str = "",
    net_type: str = "WIFI",
) -> dict[str, Any]:
    """Build only risk fields observable from the current runtime/device snapshot."""
    resolution = str(device_profile.get("resolution") or "")
    try:
        width, height = resolution.split("*", 1)
        int(width), int(height)
    except (TypeError, ValueError) as exc:
        raise ValueError("Device profile tidak memuat resolusi valid.") from exc
    return {
        "browser_accept_header": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "browser_color_depth": "24",
        "browser_ip": browser_ip or _device_clean_ip(str(device_profile.get("device_id") or ""), net_type),
        "browser_java_enabled": False,
        "browser_javascript_enabled": True,
        "browser_language": "id",
        "browser_screen_height": height,
        "browser_screen_width": width,
        "browser_tz": timezone_name,
        "device_fp_id": "",
        "extra": {"app_verify_result": app_verify_result or _DEFAULT_APP_VERIFY_RESULT},
        "gp_device_fp_id": "",
        "target": "0",
    }


def build_probe_sample_info_payload(
    cfg: dict[str, Any],
    *,
    probe_id: Optional[str] = None,
    entrance: str = "toko_cashier",
    event_name: str = "sdk_setup",
) -> tuple[str, str]:
    """Build a device-clean PIPO Probe /security/v1/psd/sample_info payload."""
    now_ms = int(time.time() * 1000)
    pid = probe_id or f"{uuid.uuid4()}{now_ms}"
    cq = cfg.get("common_query") or {}
    dev = cfg.get("device_profile") or {}
    did = str(cq.get("device_id") or "")
    seed = sum(ord(ch) for ch in did) if did else 1337
    dpi = int(cq.get("dpi") or dev.get("dpi") or 440)
    res_raw = str(cq.get("resolution") or dev.get("resolution") or "1080*2280")
    try:
        px_w, px_h = (int(x) for x in res_raw.split("*", 1))
    except (TypeError, ValueError):
        px_w, px_h = 1080, 2280
    total_disk = (51200 + (seed % 9) * 8192) * 1024 * 1024
    free_disk = int(total_disk * (0.72 + (seed % 15) * 0.01))
    brand = str(cq.get("device_brand") or dev.get("brand") or "")
    model = str(cq.get("device_type") or dev.get("model") or "")
    codename = str(dev.get("build_device") or dev.get("codename") or dev.get("device") or model.lower().replace(" ", "_"))
    net_type = "MOBILE_4G" if str(cq.get("ac") or "").lower() in ("4g", "5g", "lte", "3g") else "WIFI"
    cam_back, cam_front = (("4000x3000", "2592x1940"), ("4080x3060", "3264x2448"), ("4624x3468", "3264x2448"), ("4032x3024", "2592x1944"))[seed % 4]
    board = str(dev.get("build_board") or "lahaina")
    gpu_model = str(dev.get("gpu_model") or {"s5e8825": "Mali-G68", "lahaina": "Adreno (TM) 642L", "taro": "Adreno (TM) 730", "kalama": "Adreno (TM) 740", "bengal": "Adreno (TM) 610", "mt6877": "Mali-G68 MC4"}.get(board, "Adreno (TM) 642L"))
    bat_cap = int(dev.get("battery_capacity") or (4500, 4800, 5000, 5100)[seed % 4])
    bat_rem = str(dev.get("battery_level") if dev.get("battery_level") is not None else (42 + (seed % 45)))
    mcc = str(cq.get("mcc_mnc") or "51010")
    carrier_name = {"51010": "Telkomsel", "51011": "XL", "51001": "INDOSAT", "51089": "3"}.get(mcc, "Telkomsel")
    snapshot = {
        "aid": str(cq.get("aid") or "573733"),
        "android_id": str(dev.get("openudid") or cq.get("openudid") or ""),
        "app_channel": str(cq.get("channel") or "googleplay"),
        "app_language": str(cq.get("app_language") or "id"),
        "app_name": str(cq.get("app_name") or "tokopediapro"),
        "app_region": str(cq.get("region") or "ID"),
        "app_version": str(cq.get("version_name") or "45.0.3"),
        "battery_capacity": bat_cap,
        "battery_remaining": bat_rem,
        "build_device": codename,
        "build_manufacturer": str(dev.get("manufacturer") or brand),
        "build_model": model,
        "build_product": str(dev.get("build_product") or dev.get("product") or codename),
        "bundle_id": "com.tokopedia.tkpd",
        "camera_available_count": 2,
        "camera_specifications": (
            f"[IosAlignedCameraConfig(maxFps=30, hasTorch=true, deviceType=AVCaptureDeviceTypeBuiltInTelephotoCamera, position=back, hasFlash=true, minFps=1, id=0, maxResolution={cam_back}), "
            f"IosAlignedCameraConfig(maxFps=30, hasTorch=true, deviceType=AVCaptureDeviceTypeBuiltInTelephotoCamera, position=front, hasFlash=true, minFps=1, id=1, maxResolution={cam_front})]"
        ),
        "carrier": carrier_name,
        "carrier_region": str(cq.get("carrier_region") or "ID"),
        "channel": str(cq.get("channel") or "googleplay"),
        "channel_op": str(cq.get("channel") or "googleplay"),
        "cpu_cores": str(dev.get("available_processors") or 8),
        "cpu_model": str(dev.get("cpu_model") or "Qualcomm Technologies, Inc SM7325"),
        "device_brand": brand,
        "device_cpu_abi": str(cq.get("host_abi") or dev.get("host_abi") or "armeabi-v7a"),
        "device_id": did,
        "device_manufacturer": str(dev.get("manufacturer") or brand),
        "device_model": model,
        "domain": "https://pay.tokopediax.com",
        "entrance": entrance,
        "eth_ip": _device_clean_ip(did, net_type),
        "event_name": event_name,
        "free_disk_space": free_disk,
        "gaid": "",
        "gpu_model": gpu_model,
        "iid": str(cq.get("iid") or ""),
        "in_app": True,
        "is_bootloader": False,
        "is_charging": 1 if dev.get("battery_charging") else 0,
        "is_child_mode": False,
        "is_debugger": False,
        "is_developer_mode": False,
        "is_emulator": False,
        "is_hook": False,
        "is_multi_app": False,
        "is_proxy": False,
        "is_root": False,
        "is_usb_linking": False,
        "is_vpn": False,
        "net_type": net_type,
        "os": "android",
        "os_version": f"android{cq.get('os_version') or dev.get('os_version') or '13'}",
        "platform": "android",
        "priority_region": "ID",
        "probe_id": pid,
        "screen_brightness": round(0.32 + (seed % 45) * 0.01, 2),
        "screen_height": max(320, px_h * 160 // max(160, dpi)),
        "screen_refresh_rate": (60, 90, 120)[seed % 3],
        "screen_width": max(240, px_w * 160 // max(160, dpi)),
        "source": "API",
        "status_bar_height": 24 + (seed % 4) * 2,
        "sys_language": "in",
        "sys_region": "ID",
        "sys_timezone": str(cq.get("timezone_name") or "Asia/Jakarta"),
        "time_system": "24",
        "total_disk_space": total_disk,
    }
    data_str = json.dumps({"fp_session_id": "", "mode": "active", "sampled_at": str(now_ms), "snapshot": snapshot}, separators=(",", ":"))
    body = json.dumps({"container_type": "NATIVE_ANDROID", "data": data_str, "transaction_id": pid}, separators=(",", ":"))
    return pid, body


