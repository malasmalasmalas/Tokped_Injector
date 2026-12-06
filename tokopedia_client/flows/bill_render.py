"""Bill refresh, render, discount list, and transaction address payload builders."""

from __future__ import annotations

import json
import random
import time
import urllib.parse
from typing import Any, Optional

from .address_pay import _make_pre_log_id
from .bill_shops import build_order_shops_from_bill, project_bill_vouchers

def build_bill_info_refresh_payload(
    initial_payload: dict[str, Any],
    bill_obj: dict[str, Any],
    selected_vouchers: Optional[list[dict[str, Any]]],
    payment_method: dict[str, Any],
    buyer_addr_id: str,
) -> str:
    data = bill_obj.get("data") or {}
    request_id = str(data.get("request_id") or "")
    server_params = data.get("bill_info_server_params")
    if not request_id or not isinstance(server_params, str) or not server_params:
        raise ValueError("Respons bill awal tidak memuat request_id/bill_info_server_params.")
    payload = json.loads(json.dumps(initial_payload))
    payment_data = data.get("payment_methods") or {}
    selected_method: dict[str, Any] = {}
    elements = payment_method.get("payment_elements")
    if isinstance(elements, list) and elements:
        selected_method["payment_elements"] = elements
    token = payment_method.get("payment_method_token")
    if token:
        selected_method["payment_method_token"] = token
    payload.update({
        "addon_scene": 0,
        "bill_info_server_params": server_params,
        "buyer_addr_id": buyer_addr_id,
        "change_info": data.get("change_info") or {"change_type": 5, "pre_bill_info_log_id": request_id},
        "firstLoad": False,
        "need_addr_upgrade_exception": False,
        "order_shop": build_order_shops_from_bill(bill_obj),
        "payment_method": selected_method,
        "promotion_ids": [],
        "selected_voucher_metas": project_bill_vouchers(selected_vouchers),
        "use_activity_user_selection": False,
        "use_user_selection": not bool(selected_vouchers),
    })
    if isinstance(payment_data, dict):
        payment_param = dict(payment_data.get("payment_param") or {})
        consultation_id = str(payment_data.get("consultation_id") or "")
        if consultation_id:
            payment_param["first_checkout_consultation_id"] = consultation_id
        payment_param["retain_params_position"] = "order_submit"
        payload["payment_param"] = payment_param
        track = payment_data.get("pay_track_info") or {}
        if isinstance(track, dict) and track.get("main_track_id"):
            payload["pay_track_info"] = {"main_track_id": track["main_track_id"], "render_time": 2}
    payload["__rd_tiktokec_verifier_scene_params__"] = {
        "buy_type": int(payload.get("buy_type") or 0),
        "has_selected_activity": int(bool(payload["promotion_ids"])),
        "has_selected_voucher": int(bool(selected_vouchers)),
        "is_auto_claim_voucher": 0,
        "is_flash_sale": 0,
        "is_from_follow": int(bool(payload.get("is_from_follow"))),
        "is_refresh_osp": 1,
        "is_use_bonus_redeem": int(bool(payload.get("use_bonus_redeem"))),
        "is_virtual_product": 0,
        "use_user_selection_activity": 0,
        "use_user_selection_voucher": 1,
    }
    for obsolete in ("claim_voucher_type_ids", "pay_risk_control_param", "pre_log_id"):
        payload.pop(obsolete, None)
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


def _project_render_payment_method(method: dict[str, Any]) -> dict[str, Any]:
    projected: dict[str, Any] = {}
    for key in (
        "payment_method_id", "needs_independent_pricing", "installment_info_list",
        "payment_unit_id", "payment_method_token",
    ):
        if key in method:
            projected[key] = method[key]
    projected["sub_payment_methods"] = [
        _project_render_payment_method(item)
        for item in method.get("sub_payment_methods") or []
        if isinstance(item, dict)
    ]
    return projected


def build_bill_info_render_payload(
    bill_obj: dict[str, Any],
    pay_risk_control_param: Optional[dict[str, Any]] = None,
) -> str:
    data = bill_obj.get("data") or {}
    server_params = data.get("bill_info_server_params")
    payment_data = data.get("payment_methods") or {}
    if not isinstance(server_params, str) or not server_params or not isinstance(payment_data, dict):
        raise ValueError("Respons bill tidak memuat artefak render.")
    independent = payment_data.get("independent_pricing_param") or {}
    methods = [
        _project_render_payment_method(method)
        for method in payment_data.get("payment_methods") or []
        if isinstance(method, dict) and str(method.get("payment_method_id") or "").startswith("pm_pi_cci_")
    ]
    if not methods:
        raise ValueError("Respons bill tidak memuat metode kartu untuk render native.")
    payment_params = {
        "consultation_id": payment_data.get("consultation_id") or "",
        "payment_methods_data": {
            "payment_methods": methods,
            "independent_pricing_param": independent,
        },
        "independent_pricing_param": independent,
        "pay_risk_control_param": pay_risk_control_param or {},
        "payment_methods": methods,
    }
    return json.dumps(
        {"bill_info_server_params": server_params, "payment_params": payment_params},
        separators=(",", ":"),
        ensure_ascii=False,
    )


def build_discount_list_payload(
    selected_vouchers: Optional[list[dict[str, Any]]] = None,
    selected_payment_method_id: str = "",
) -> str:
    return json.dumps({
        "scene": 3,
        "selected_voucher_metas": project_bill_vouchers(selected_vouchers),
        "is_plus_voucher_claimed": False,
        "selected_payment_method_id": selected_payment_method_id,
        "is_pipo_voucher_switched": False,
    }, separators=(",", ":"))


def _transaction_address(data: dict[str, Any]) -> dict[str, Any]:
    wrapped = data.get("shipping_address") or {}
    address = wrapped.get("shipping_address") if isinstance(wrapped, dict) else None
    if not isinstance(address, dict):
        raise ValueError("Respons bill final tidak memuat shipping_address.")
    result = json.loads(json.dumps(address))
    base = result.get("address_base")
    if isinstance(base, dict):
        base.pop("latitude", None)
        base.pop("longitude", None)
    return result


def _build_post_order_schema_params(
    context: dict[str, Any],
    pay_request_id: str,
    product_id: str,
    pay_type: str,
    source_info: list[str],
    traffic_source_list: list[int],
) -> dict[str, Any]:
    required = ("action_type", "enter_from_info", "entrance_info", "source_page_type", "mall_schema_params")
    missing = [key for key in required if context.get(key) in (None, "")]
    if missing:
        raise ValueError(f"Konteks post-order tidak lengkap: {', '.join(missing)}.")
    common = {
        key: context[key]
        for key in (
            "action_type", "enter_from", "enter_from_info", "enter_from_merge", "enter_method",
            "entrance_info", "is_ad", "pay_to_mall_source", "pay_to_mall_tab", "room_id",
            "search_entrance", "shop_tab_ab", "source_page_type", "source_previous_page",
        )
        if context.get(key) not in (None, "")
    }
    common.update({
        "biz_type": "0",
        "channel_type": "pay",
        "checkout_type": "normal_checkout",
        "pay_request_id": pay_request_id,
        "pay_source": "ordersubmit",
        "pay_type": pay_type,
        "previous_page": "order_submit",
        "product_id": product_id,
        "source_info": source_info,
        "traffic_source": int(traffic_source_list[0]),
        "traffic_source_list": traffic_source_list,
    })
    return {"mall_schema_params": context["mall_schema_params"], "schema_common_context": common}


def build_cart_guess_like_payload(
    product_id: str,
    seller_id: str = "",
    sku_id: str = "",
    sku_price: str = "",
    count: int = 1,
) -> str:
    """Build /api/v1/recommend/guess_you_like/bff/cart payload matching native cart scroll."""
    ctx_info = {
        "id": str(product_id), "seller_id": str(seller_id or ""),
        "price": str(sku_price or ""), "currency": "IDR", "is_selected": True,
        "selected_sku_info": {
            "sku_id": str(sku_id or product_id), "sku_price": str(sku_price or ""),
            "sku_currency": "IDR", "sku_amount": str(max(1, int(count))),
        },
    }
    return json.dumps({
        "feeds_base_params": {
            "base_recall_params": {"scene": "shopping_cart_guess_like", "size": 10, "session_id": "", "next_cursor": 0, "refresh_index": 1},
            "scene_params": {"enter_from": "goods_search", "previous_page": "add_on_recommendation_page", "traffic_source": 6, "traffic_source_list": [6]},
            "bff_required_params": {"page_name": "cart", "tech_type": "Lynx", "request_type": "init_data"},
        },
        "feeds_capability_params": {
            "deduplication_params": {"exposure_item_list": []},
            "context_product": {"cart_product_info": [{"context_product_id_module": "add_cart", "product_id": str(product_id)}], "context_product_info_list": [ctx_info]},
            "promote_params": {"clicked_item_list": []},
        },
        "tabs_capability_params": {}, "personalization_params": {},
    }, separators=(",", ":"), ensure_ascii=False)


def build_recommend_impression_payload(guess_like_resp_text: str, limit: int = 4) -> Optional[str]:
    """Extract feed_recommend_product_card items from guess_you_like response for impression/write."""
    try:
        items_raw = ((json.loads(guess_like_resp_text).get("data") or {}).get("data") or [])
    except (TypeError, ValueError):
        return None
    items: list[dict[str, Any]] = []
    for entry in items_raw:
        if not isinstance(entry, dict):
            continue
        feat = entry.get("features") or {}
        if feat.get("type") != "feed_recommend_product_card":
            continue
        parts = str(feat.get("id") or "").split("_")
        if len(parts) < 3 or not parts[2].isdigit():
            continue
        items.append({"feed_type": 1, "sub_feed_type": 1001, "id": parts[2], "impression_info": {"custom_id_map_str": json.dumps({"product_id": parts[2]}, separators=(",", ":"))}})
        if len(items) >= limit:
            break
    if not items:
        return None
    return json.dumps({"impression_items": items}, separators=(",", ":"), ensure_ascii=False)


def run_cart_scroll_warmup(
    client: Any,
    product_id: str,
    pdp_context: dict[str, Any],
    sku_id: str,
    count: int,
) -> None:
    """Best-effort native cart feed + scroll impression warmup before checkout."""
    try:
        feed_url = client.build_url("https://oec16-normal-alisg.tokopediax.com/api/v1/recommend/guess_you_like/bff/cart")
        feed_body = build_cart_guess_like_payload(
            product_id, seller_id=str(pdp_context.get("seller_id") or ""),
            sku_id=sku_id, sku_price=str(pdp_context.get("sku_price") or ""), count=count,
        )
        _, feed_txt = client.dispatch("buy-link", "cart-guess-like", "POST", feed_url, body=feed_body, live=True, quiet=True, max_retries=1)
        time.sleep(random.uniform(1.5, 2.8))
        imp_body = build_recommend_impression_payload(feed_txt or "")
        if imp_body:
            imp_url = client.build_url("https://oec16-normal-alisg.tokopediax.com/api/v1/shop/recommend/impression/write")
            client.dispatch("buy-link", "cart-impression", "POST", imp_url, body=imp_body, live=True, quiet=True, max_retries=1)
    except Exception:
        pass




