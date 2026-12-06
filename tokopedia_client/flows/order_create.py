"""Order creation payload builder and bill/order response parsers."""

from __future__ import annotations

import json
import time
import uuid
from typing import Any, Optional

from .address_pay import _make_pre_log_id
from .bill_render import _build_post_order_schema_params, _transaction_address
from .bill_shops import build_create_order_shops_from_bill, project_order_vouchers

def build_order_create_payload_from_bill(
    bill_resp: dict[str, Any],
    checkout_request: dict[str, Any],
    selected_vouchers: Optional[list[dict[str, Any]]],
    payment_method: dict[str, Any],
    buyer_addr_id: str = "",
    pay_risk_control_param: Optional[dict[str, Any]] = None,
    pay_auth_context: Optional[dict[str, str]] = None,
    post_order_context: Optional[dict[str, Any]] = None,
    chain_key: str = "",
    bcm_chain: str = "",
    trace_id: str = "",
    experiment_value: int = 0,
    app_scheme: str = "snssdk573733",
    use_fe_land_page_callback: bool = False,
) -> str:
    data = bill_resp.get("data") or {}
    request_id = str(data.get("request_id") or "")
    snapshot = data.get("create_order_info_from_bill")
    if not request_id or not isinstance(snapshot, str) or not snapshot:
        raise ValueError("Respons bill final tidak memuat snapshot create-order server.")
    try:
        snapshot_obj = json.loads(snapshot)
    except (TypeError, ValueError) as exc:
        raise ValueError("Snapshot create-order server bukan JSON valid.") from exc
    snapshot_shops = snapshot_obj.get("shop_orders") if isinstance(snapshot_obj, dict) else None
    if not isinstance(snapshot_shops, list) or not snapshot_shops:
        raise ValueError("Snapshot create-order server tidak memuat shop_orders.")
    summary = data.get("summary")
    if not isinstance(summary, dict):
        raise ValueError("Respons bill final tidak memuat summary harga.")
    address = ((data.get("shipping_address") or {}).get("shipping_address") or {})
    addr_id = str(address.get("address_id") or (data.get("pre_risk_param") or {}).get("address_id") or buyer_addr_id)
    if not addr_id:
        raise ValueError("buyer_addr_id kosong pada create-order.")

    payment_id = str(payment_method.get("payment_method_id") or "")
    if not payment_id:
        raise ValueError("Metode pembayaran create-order kosong.")
    final_payment_data = data.get("payment_methods") or {}
    final_consultation = str(final_payment_data.get("consultation_id") or payment_method.get("consultation_id") or "")
    payment_wire = {
        "consultation_id": final_consultation,
        "payment_method_id": payment_id,
        "payment_elements": payment_method.get("payment_elements") or [],
        "payment_method_token": payment_method.get("payment_method_token") or "",
    }
    pay_type = str(payment_method.get("_payment_method_second_type") or "")
    if not pay_type and "banktransfer" in payment_id.casefold():
        pay_type = "BANK_TRANSFER"
    commute_type = str(payment_method.get("_commute_type") or "2")
    pay_request_id = str(uuid.uuid4())
    payment_param = dict(checkout_request.get("payment_param") or {})
    if isinstance(final_payment_data, dict):
        payment_param.update(final_payment_data.get("payment_param") or {})
    if "render_time" in payment_param:
        payment_param["render_time"] = str(payment_param["render_time"])
    payment_param["interaction_configuration"] = json.dumps(
        {"use_fe_land_page_callback": use_fe_land_page_callback}, separators=(",", ":")
    )
    payment_param["retain_params_position"] = "order_submit"

    auth = pay_auth_context or {}
    if not all(auth.get(key) for key in ("merchant_id", "merchant_user_id", "locale")):
        raise ValueError("Konteks pay/auth/get wajib untuk create-order.")
    pipo_params = json.dumps({
        "product": "tts_payin_cashier",
        "locale": auth["locale"],
        "mid": auth["merchant_id"],
        "muid": auth["merchant_user_id"],
        "device_platform": "android",
        "app_version": "45.0.3",
        "page": "order_submit",
        "extra": "payment",
    }, separators=(",", ":"))

    order_shop = build_create_order_shops_from_bill(bill_resp, chain_key=chain_key, bcm_chain=bcm_chain)
    source_info = [
        str(sku["source_info"])
        for shop in order_shop for sku in shop["order_sku"]
        if sku.get("source_info")
    ]
    traffic = [int(value) for value in (checkout_request.get("traffic_source_list") or [6])]
    price_info = {key: summary[key] for key in ("bill_items", "total", "payment_before_pay_promotion") if key in summary}
    payload: dict[str, Any] = {
        "LIZ": "0",
        "bill_info_logid": request_id,
        "buy_type": int(checkout_request.get("buy_type") or 0),
        "buyer_addr_id": addr_id,
        "commute_type": commute_type,
        "create_order_info_from_bill": snapshot,
        "deeplink": f"{app_scheme}://ec/external_pay_finish",
        "experiment": {"param": {"ecom_pay_before_real_order": int(experiment_value)}},
        "is_new_payment": True,
        "order_shop": order_shop,
        "pay_request_id": pay_request_id,
        "pay_risk_control_param": pay_risk_control_param or checkout_request.get("pay_risk_control_param") or {},
        "payment_extra": {"payment_tag": str(uuid.uuid4())},
        "payment_method": payment_wire,
        "payment_param": payment_param,
        "pipo_error_code_params": pipo_params,
        "price_info": price_info,
        "shipping_address": _transaction_address(data),
        "trace_id": trace_id or str(int(time.time() * 1000)),
        "traffic_source_list": traffic,
        "use_bonus_redeem": bool(checkout_request.get("use_bonus_redeem")),
        "vouchers": project_order_vouchers(selected_vouchers),
        "__rd_tiktokec_verifier_scene_params__": checkout_request.get("__rd_tiktokec_verifier_scene_params__") or {},
    }
    if checkout_request.get("page_source_info"):
        payload["page_source_info"] = checkout_request["page_source_info"]
    if post_order_context is not None:
        product_id = str(order_shop[0]["order_sku"][0]["product_id"])
        payload["post_order_schema_params"] = _build_post_order_schema_params(
            post_order_context, pay_request_id, product_id, pay_type, source_info, traffic
        )
    if pay_type == "BANK_TRANSFER":
        payload["redirect_url"] = f"aweme://ec/pay_code_finish?pay_type={pay_type}&pay_request_id={pay_request_id}"
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


def _merge_chunk_data(target: dict[str, Any], source: dict[str, Any]) -> None:
    for key, value in source.items():
        if isinstance(value, dict) and isinstance(target.get(key), dict):
            _merge_chunk_data(target[key], value)
        else:
            target[key] = value


def parse_bill_info_chunks(text: str) -> dict[str, Any]:
    """Decode bill-info chunks without decoding or rebuilding opaque server strings."""
    merged_data: dict[str, Any] = {}
    out: dict[str, Any] = {"data": merged_data, "chunks": []}
    decoder = json.JSONDecoder()
    idx = 0
    while idx < len(text or ""):
        brace = text.find("{", idx)
        if brace < 0:
            break
        try:
            obj, idx = decoder.raw_decode(text, brace)
        except (TypeError, ValueError):
            idx = brace + 1
            continue
        if not isinstance(obj, dict):
            continue
        out["chunks"].append(obj)
        if obj.get("code") not in (None, 0):
            out["code"] = obj["code"]
            out["message"] = obj.get("message") or obj.get("msg") or ""
        else:
            out.setdefault("code", obj.get("code", 0))
            out.setdefault("message", obj.get("message") or "")
        if isinstance(obj.get("data"), dict):
            _merge_chunk_data(merged_data, obj["data"])
    return out


def extract_payment_methods(bill_obj: dict[str, Any]) -> list[dict[str, Any]]:
    data = bill_obj.get("data") or {}
    pm_wrap = data.get("payment_methods") or {}
    if not isinstance(pm_wrap, dict):
        return []
    consultation_id = str(pm_wrap.get("consultation_id") or "")
    candidates: list[dict[str, Any]] = []

    def collect(values: Any) -> None:
        for item in values if isinstance(values, list) else []:
            if not isinstance(item, dict):
                continue
            candidates.append(item)
            collect(item.get("sub_payment_methods"))

    for key in ("recommend_payment_methods", "stored_methods", "payment_methods"):
        collect(pm_wrap.get(key))
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for method in candidates:
        payment_id = str(method.get("payment_method_id") or method.get("id") or "")
        if not payment_id or payment_id in seen:
            continue
        seen.add(payment_id)
        commute_types = method.get("supported_pay_commute_types") or []
        commute_type = ""
        if commute_types and isinstance(commute_types[0], dict):
            commute_type = str(commute_types[0].get("supported_commute_type") or "")
        payload = {
            "consultation_id": method.get("consultation_id") or consultation_id,
            "payment_method_id": payment_id,
            "payment_elements": method.get("payment_elements") or [],
            "payment_method_token": method.get("payment_method_token") or "",
            "_payment_method_second_type": method.get("payment_method_second_type") or "",
            "_commute_type": commute_type,
        }
        out.append({
            "payment_method_id": payment_id,
            "display_name": method.get("display_name") or method.get("payment_method_name") or payment_id,
            "consultation_id": payload["consultation_id"],
            "payload": payload,
        })
    return out


def validate_order_response(response: str | dict[str, Any]) -> str:
    try:
        obj = json.loads(response) if isinstance(response, str) else response
    except (TypeError, ValueError) as exc:
        raise ValueError("Respons create-order bukan JSON valid.") from exc
    if not isinstance(obj, dict) or obj.get("code") != 0:
        code = obj.get("code") if isinstance(obj, dict) else "?"
        message = (obj.get("message") or obj.get("msg") or "") if isinstance(obj, dict) else ""
        raise ValueError(f"Create-order ditolak: code={code} {message}".strip())
    data = obj.get("data") or {}
    identities = data.get("order_ids")
    if isinstance(identities, list) and identities:
        return ",".join(str(value) for value in identities if value is not None)
    for key in ("main_order_id", "combo_id", "order_id"):
        if data.get(key) not in (None, ""):
            return str(data[key])
    raise ValueError("Create-order code=0 tetapi identitas order kosong.")


