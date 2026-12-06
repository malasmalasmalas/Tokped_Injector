"""Shared constants, exceptions, redaction helpers, and response guards for TokopediaClient."""

from __future__ import annotations

import html as _html
import json
import time
import urllib.parse
from typing import Any

from ..proxy import mask_proxy

_OUTPUT_SECRET_KEYS = {
    "access_token", "refresh_token", "validate_token", "validatetoken", "password",
    "authorization", "accounts-authorization", "tokopro-accounts-authorization", "cookie",
}


def _redact_output(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: "***" if str(key).casefold() in _OUTPUT_SECRET_KEYS else _redact_output(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_output(item) for item in value]
    return value


def _safe_body_for_output(body_text: str) -> str:
    try:
        return json.dumps(_redact_output(json.loads(body_text)), ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        return body_text[:500]

from ..signatures import AID_TOKOPEDIA

DEFAULT_COMMON_QUERY: dict[str, str] = {
    "device_platform": "android",
    "os": "android",
    "ssmix": "a",
    "channel": "googleplay",
    "aid": AID_TOKOPEDIA,
    "app_name": "tokopediapro",
    "version_code": "450003",
    "version_name": "45.0.3",
    "manifest_version_code": "320450003",
    "update_version_code": "320450003",
    "ab_version": "45.0.3",
    "language": "en",
    "ac": "4g",
    "is_pad": "0",
    "current_region": "ID",
    "app_type": "normal",
    "sys_region": "ID",
    "mcc_mnc": "51010",
    "timezone_name": "Asia/Jakarta",
    "carrier_region_v2": "ID",
    "residence": "ID",
    "account_region": "ID",
    "app_language": "id",
    "carrier_region": "ID",
    "timezone_offset": "25200",
    "host_abi": "armeabi-v7a",
    "locale": "id-ID",
    "ac2": "lte",
    "uoo": "1",
    "op_region": "ID",
    "build_number": "45.0.3",
    "region": "ID",
    "is_tts_base": "1",
}

DEVICE_QUERY_KEYS = frozenset({
    "device_brand", "device_type", "os_version", "os_api", "resolution", "dpi",
    "device_id", "iid", "cdid", "openudid", "last_install_time",
})



def classify_host_profile(url: str) -> str:
    host = urllib.parse.urlsplit(url).netloc.lower()
    if "gql.tokopedia.com" in host:
        return "gql"
    if "oec16-normal-alisg.tokopediax.com" in host:
        return "tokopediax_oec"
    if "pay.tokopediax.com" in host:
        return "pipo_probe"
    if "accounts.tokopedia.com" in host:
        return "accounts"
    if "frontier.tiktokv.com" in host or "/s_app/connect" in url:
        return "ws"
    return "tiktokv"


class ChallengeBlockedError(RuntimeError):
    """Raised when the server returns a CAPTCHA / bdturing / anti-bot challenge."""

    def __init__(
        self,
        message: str,
        verify_payload: Optional[dict[str, Any]] = None,
        verify_raw: str = "",
    ) -> None:
        super().__init__(message)
        self.verify_payload = verify_payload or {}
        self.verify_raw = verify_raw


class FlowStepError(RuntimeError):
    """Raised when an API step returns a fatal HTTP or business error."""


_CHALLENGE_MARKERS = (
    "bdturing",
    "verify_center",
    "puzzle_captcha",
    "slider_captcha",
    "g-recaptcha",
    "hcaptcha",
    "\"captcha\"",
    "errorloginakamai",
)


def _check_response_guard(
    flow: str, step: str, status_code: int, body_text: str, resp_headers: Optional[dict[str, str]] = None
) -> None:
    hdrs_low = {str(k).lower(): str(v) for k, v in (resp_headers or {}).items()}
    verify_hdr = hdrs_low.get("oec-verify") or hdrs_low.get("x-vc-bdturing-parameters") or ""
    if verify_hdr:
        try:
            v_obj = json.loads(verify_hdr)
        except Exception:
            v_obj = {}
        subtype = v_obj.get("subtype") or v_obj.get("type") or "verify"
        v_code = v_obj.get("code") or "10000"
        raise ChallengeBlockedError(
            f"[{flow}/{step}] Terkena CAPTCHA/verifikasi server (Oec-Verify subtype={subtype}, code={v_code}). "
            "Selesaikan verifikasi di perangkat/UI atau ganti proxy/device akun.",
            verify_payload=v_obj if isinstance(v_obj, dict) else {},
            verify_raw=verify_hdr,
        )
    low = (body_text or "").lower()
    if any(m in low for m in _CHALLENGE_MARKERS):
        raise ChallengeBlockedError(
            f"[{flow}/{step}] Terkena challenge/CAPTCHA dari server (HTTP {status_code}). "
            "Selesaikan challenge secara manual atau ganti proxy/device akun."
        )
    if status_code >= 400:
        raise FlowStepError(f"[{flow}/{step}] HTTP {status_code}: {(body_text or '')[:300]}")
    try:
        parsed = json.loads(body_text) if body_text else None
    except Exception:
        return
    if isinstance(parsed, dict):
        code = parsed.get("code")
        if code is not None and code != 0:
            msg = parsed.get("message") or parsed.get("msg") or str(code)
            raise FlowStepError(f"[{flow}/{step}] API error code={code}: {msg}")
    elif isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
        errs = parsed[0].get("errors")
        if errs:
            raise FlowStepError(f"[{flow}/{step}] GQL error: {errs}")

def _find_cart_item_id(payload: Any, sku_id: str) -> str:
    if isinstance(payload, dict):
        item_sku = str(payload.get("sku_id") or "")
        item_id = str(payload.get("cart_item_id") or "")
        if item_id and (not sku_id or item_sku == sku_id):
            return item_id
        for value in payload.values():
            found = _find_cart_item_id(value, sku_id)
            if found:
                return found
    elif isinstance(payload, list):
        for value in payload:
            found = _find_cart_item_id(value, sku_id)
            if found:
                return found
    return ""


def format_device_debug(cfg: dict[str, Any], *, html_mode: bool = False) -> str:
    """Render live non-hardcoded device, uptime, ABI, and security state for registration debug."""
    cq = cfg.get("common_query") or {}
    dp = cfg.get("device_profile") or {}
    meta = cfg.get("argus_meta") or {}
    now_s = int(time.time())
    boot_s = dp.get("boot_time")
    uptime_txt = f"{max(0.0, (now_s - int(boot_s)) / 3600):.1f} jam" if str(boot_s or "").isdigit() else "-"
    inst_s = dp.get("last_install_time") or cq.get("last_install_time")
    inst_txt = f"{max(0.0, (now_s - int(inst_s)) / 86400):.1f} hari" if str(inst_s or "").isdigit() else "-"
    abi = str(cq.get("host_abi") or dp.get("host_abi") or "-")
    dev_tok = str(meta.get("device_token") or "")
    rows = [
        ("Device", f"{cq.get('device_brand') or dp.get('brand') or '-'} {cq.get('device_type') or dp.get('model') or '-'} ({dp.get('build_device') or dp.get('codename') or '-'})"),
        ("OS / ABI", f"Android {cq.get('os_version') or dp.get('os_version') or '-'} (API {cq.get('os_api') or dp.get('os_api') or '-'}) | {abi} | net={cq.get('ac') or '-'}"),
        ("Screen", f"{cq.get('resolution') or dp.get('resolution') or '-'} @ {cq.get('dpi') or dp.get('dpi') or '-'} dpi"),
        ("SoC / HW", f"{dp.get('build_hardware') or '-'} / {dp.get('build_board') or '-'} | {dp.get('cpu_model') or '-'}"),
        ("Build", f"{dp.get('build_id') or '-'} | BL={dp.get('build_bootloader') or '-'}"),
        ("FP", str(dp.get("build_fingerprint") or "-")),
        ("Uptime", f"boot={uptime_txt} | install={inst_txt}"),
        ("IDs", f"did={cq.get('device_id') or '-'} | iid={cq.get('iid') or '-'}"),
        ("Native", f"did_reg={bool(cfg.get('did_registered'))} | sdi={bool(cfg.get('sdi_registered'))} (tok={len(dev_tok)}) | openudid={cq.get('openudid') or '-'}"),
        ("Proxy", mask_proxy(cfg.get("proxy"))),
    ]
    if html_mode:
        return "\n".join(f"• <b>{_html.escape(k)}:</b> <code>{_html.escape(v)}</code>" for k, v in rows)
    return "\n".join(f"  {k:<9}: {v}" for k, v in rows)



