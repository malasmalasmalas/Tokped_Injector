"""Bill shop projection, voucher projection, and bill_info/get payload builders."""

from __future__ import annotations

import json
from typing import Any, Optional

from .address_pay import _make_pre_log_id

def build_order_shops_from_bill(bill_obj: dict[str, Any], count: int = 1) -> list[dict[str, Any]]:
    """Project final server bill state to refresh OrderShopDigest structures."""
    data = bill_obj.get("data") or {}
    shops = data.get("shop_orders_new")
    if not isinstance(shops, list) or not shops:
        raise ValueError("Respons bill tidak memuat shop_orders_new.")
    result: list[dict[str, Any]] = []
    for shop in shops:
        seller_id = shop.get("seller_id") or (shop.get("seller") or {}).get("seller_id")
        main_orders = shop.get("main_order_infos") or []
        if not seller_id or not main_orders:
            raise ValueError("shop_orders_new tidak memuat seller/main order.")
        order_skus: list[dict[str, Any]] = []
        delivery_option: Any = None
        for main_order in main_orders:
            logistics_id = main_order.get("selected_logistics_service_id")
            logistics = main_order.get("logistics") or []
            if logistics and isinstance(logistics[0], dict):
                logistics_id = logistics_id or logistics[0].get("logistics_service_id")
                delivery_option = delivery_option if delivery_option is not None else logistics[0].get("delivery_option")
            for sku in main_order.get("packed_skus") or []:
                if not isinstance(sku, dict) or not sku.get("product_id") or not sku.get("sku_id"):
                    continue
                order_skus.append({
                    "aggregation_count": int(sku.get("aggregation_count") or 0),
                    "aggregation_key": sku.get("aggregation_key") or "",
                    "bcm_standard_track": sku.get("bcm_standard_track") or {},
                    "biz_type": int(sku.get("biz_type") or 0),
                    "bundle_id": str(sku.get("bundle_id") or "0"),
                    "cart_item_id": str(sku.get("cart_item_id") or "0"),
                    "entrance_info": sku.get("entrance_info") or "",
                    "logistics_service_id": logistics_id,
                    "product_id": sku["product_id"],
                    "quantity": int(sku.get("sku_amount") or count),
                    "sku_card_style": sku.get("sku_card_style") or {},
                    "sku_id": sku["sku_id"],
                    "source": 6,
                    "source_info": sku.get("source_info") or "",
                })
        if not order_skus:
            raise ValueError("Respons bill tidak memuat SKU final.")
        result.append({
            "delivery_option": delivery_option if delivery_option is not None else 0,
            "order_sku": order_skus,
            "seller_id": seller_id,
        })
    return result



def _create_order_sku_price(value: Any) -> Any:
    if not isinstance(value, dict):
        return value
    result = json.loads(json.dumps(value))
    result.setdefault("discount_color", 15)
    result.setdefault("discount_font", 14)
    result.setdefault("original_price_color", 11)
    result.setdefault("original_price_font", 12)
    result.setdefault("front_load_discount", False)
    return result


def _create_order_user_right(value: Any) -> Any:
    if not isinstance(value, dict):
        return value
    result = json.loads(json.dumps(value))
    for detail in result.get("user_right_details") or []:
        if isinstance(detail, dict):
            detail.pop("da_info", None)
    return result

def build_create_order_shops_from_bill(
    bill_obj: dict[str, Any],
    count: int = 1,
    chain_key: str = "",
    bcm_chain: str = "",
) -> list[dict[str, Any]]:
    """Project final PackedSku records to native CreateOrderSku wire objects."""
    shops = (bill_obj.get("data") or {}).get("shop_orders_new")
    if not isinstance(shops, list) or not shops:
        raise ValueError("Respons bill tidak memuat shop_orders_new.")
    result: list[dict[str, Any]] = []
    for shop in shops:
        seller_id = shop.get("seller_id") or (shop.get("seller") or {}).get("seller_id")
        order_skus: list[dict[str, Any]] = []
        warehouse_id: Any = None
        logistics_id: Any = None
        delivery_option: Any = None
        shop_ins: Any = None
        for main_order in shop.get("main_order_infos") or []:
            warehouse_id = warehouse_id or main_order.get("warehouse_id")
            logistics_id = logistics_id or main_order.get("selected_logistics_service_id")
            shop_ins = shop_ins or main_order.get("selected_shipping_insurance_info")
            logistics = main_order.get("logistics") or []
            if logistics and isinstance(logistics[0], dict):
                logistics_id = logistics_id or logistics[0].get("logistics_service_id")
                delivery_option = delivery_option if delivery_option is not None else logistics[0].get("delivery_option")
            for sku in main_order.get("packed_skus") or []:
                if not isinstance(sku, dict) or not sku.get("product_id") or not sku.get("sku_id"):
                    continue
                projected: dict[str, Any] = {
                    "aggregation_count": int(sku.get("aggregation_count") or 0), "aggregation_key": sku.get("aggregation_key") or "",
                    "bundle_id": str(sku.get("bundle_id") or "0"), "cart_item_id": str(sku.get("cart_item_id") or "0"),
                    "chain_key": chain_key, "entrance_info": sku.get("entrance_info") or "",
                    "kol_id": str(sku.get("kol_id") or ""), "product_id": sku["product_id"],
                    "product_platform_level1": int(sku.get("product_platform_level1") or 0),
                    "quantity": int(sku.get("sku_amount") or count), "sku_id": sku["sku_id"],
                    "source": 6, "source_info": sku.get("source_info") or "",
                }
                if bcm_chain:
                    projected["bcm_chain"] = bcm_chain
                if sku.get("channel_reserve_key"):
                    projected["channel_reserve_key"] = sku["channel_reserve_key"]
                if sku.get("price") is not None:
                    projected["sku_price"] = _create_order_sku_price(sku["price"])
                if sku.get("user_right") is not None:
                    projected["user_right"] = _create_order_user_right(sku["user_right"])
                if sku.get("selected_shipping_insurance_info") is not None:
                    projected["selected_shipping_insurance_info"] = sku["selected_shipping_insurance_info"]
                    shop_ins = shop_ins or sku["selected_shipping_insurance_info"]
                order_skus.append(projected)
        if not seller_id or not warehouse_id or not logistics_id or not order_skus:
            raise ValueError("Respons bill tidak memuat shop/SKU/logistik create-order final.")
        shop_entry: dict[str, Any] = {
            "order_sku": order_skus, "delivery_option": delivery_option if delivery_option is not None else 0,
            "logistics_service_id": logistics_id, "seller_id": seller_id, "warehouse_id": warehouse_id,
        }
        if shop_ins is not None:
            shop_entry["selected_shipping_insurance_info"] = shop_ins
        result.append(shop_entry)
    return result


def project_bill_vouchers(vouchers: Optional[list[dict[str, Any]]]) -> list[dict[str, str]]:
    """Project internal voucher records to the two fields accepted by bill-info."""
    out: list[dict[str, str]] = []
    for voucher in vouchers or []:
        voucher_id = str(voucher.get("voucher_id") or "")
        voucher_type_id = str(voucher.get("voucher_type_id") or "")
        if voucher_id and voucher_type_id:
            out.append({"voucher_id": voucher_id, "voucher_type_id": voucher_type_id})
    return out


def project_order_vouchers(vouchers: Optional[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Project internal voucher records to the native four-field create-order DTO."""
    out: list[dict[str, Any]] = []
    for voucher in vouchers or []:
        voucher_id = str(voucher.get("voucher_id") or "")
        voucher_type_id = str(voucher.get("voucher_type_id") or "")
        if not voucher_id or not voucher_type_id:
            continue
        if voucher.get("claim_user_type") is None or voucher.get("cost_type") is None:
            raise ValueError(f"Metadata create-order voucher {voucher_id} tidak lengkap.")
        out.append({
            "voucher_id": voucher_id,
            "voucher_type_id": voucher_type_id,
            "claim_user_type": int(voucher["claim_user_type"]),
            "cost_type": int(voucher["cost_type"]),
        })
    return out


def build_bill_info_get_payload(
    product_id: str,
    sku_id: str,
    cart_item_id: str,
    buyer_addr_id: str = "",
    count: int = 1,
    seller_id: str = "",
    warehouse_id: str = "",
    selected_voucher_metas: Optional[list[dict[str, Any]]] = None,
    bill_info_server_params: str = "",
    order_request_params: Optional[dict[str, Any]] = None,
    page_source_info: str = "",
    pay_risk_control_param: Optional[dict[str, Any]] = None,
    payment_param: Optional[dict[str, Any]] = None,
    extra_info: Optional[dict[str, Any]] = None,
    claim_voucher_type_ids: Optional[list[str]] = None,
    logistics_service_id: str = "",
    chain_key: str = "",
    entrance_info: str = "",
    kol_id: str = "",
    traffic_source_list: Optional[list[int]] = None,
) -> str:
    del logistics_service_id
    order_sku: dict[str, Any] = {"chain_key": chain_key, "product_id": product_id, "quantity": count, "sku_id": sku_id, "source": 6}
    if cart_item_id and str(cart_item_id) != "0":
        order_sku["cart_item_id"] = str(cart_item_id)
    if entrance_info:
        order_sku["entrance_info"] = entrance_info
    if kol_id:
        order_sku["kol_id"] = kol_id
    if warehouse_id:
        order_sku["warehouse_id"] = warehouse_id
    shop_entry: dict[str, Any] = {"order_sku": [order_sku]}
    if seller_id:
        shop_entry["seller_id"] = seller_id
    payload: dict[str, Any] = {
        "bizType": "0", "buy_type": 0, "client_template": 0, "firstLoad": True, "is_from_follow": False,
        "is_new_payment": True, "need_addr_upgrade_exception": True, "order_request_params": order_request_params or {},
        "order_shop": [shop_entry], "payment_param": payment_param or {"retain_params_position": "order_submit"},
        "traffic_source_list": [int(value) for value in (traffic_source_list or [6])], "use_bonus_redeem": False,
        "with_address_input_item": True, "with_pre_risk_param": True, "with_product_info": True, "with_seller_info": True,
    }
    if buyer_addr_id:
        payload["buyer_addr_id"] = str(buyer_addr_id)
    if bill_info_server_params:
        payload["bill_info_server_params"] = bill_info_server_params
    if page_source_info:
        payload["page_source_info"] = page_source_info
    if pay_risk_control_param:
        payload["pay_risk_control_param"] = pay_risk_control_param
    if extra_info:
        payload["extra_info"] = extra_info
    if claim_voucher_type_ids:
        payload["claim_voucher_type_ids"] = [str(value) for value in claim_voucher_type_ids]
        payload["notice_voucher_type_id"] = str(claim_voucher_type_ids[-1])
    if selected_voucher_metas is not None:
        payload["selected_voucher_metas"] = project_bill_vouchers(selected_voucher_metas)
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


def build_bill_info_get_payload_multi(
    items: list[dict[str, Any]],
    *,
    pay_risk_control_param: Optional[dict[str, Any]] = None,
    traffic_source_list: Optional[list[int]] = None,
) -> str:
    """Build bill_info/get payload for one or more cart items grouped by seller_id."""
    if len(items) == 1:
        it, pdp, ctx = items[0], items[0].get("pdp_context") or {}, items[0].get("checkout_context") or {}
        return build_bill_info_get_payload(
            str(it["pid"]), str(it["sku_id"]), str(it.get("cart_item_id") or "0"),
            buyer_addr_id=str(pdp.get("buyer_addr_id") or ""), count=int(it.get("count") or 1),
            seller_id=str(pdp.get("seller_id") or ""), warehouse_id=str(pdp.get("warehouse_id") or ""),
            bill_info_server_params=str(pdp.get("bill_info_server_params") or ""),
            claim_voucher_type_ids=pdp.get("claim_voucher_type_ids") or None,
            logistics_service_id=str(pdp.get("logistics_service_id") or ""),
            chain_key=str(pdp.get("chain_key") or ""), entrance_info=str(ctx.get("entrance_info") or ""),
            kol_id=str(ctx.get("kol_id") or ""), page_source_info=str(ctx.get("page_source_info") or ""),
            pay_risk_control_param=pay_risk_control_param,
            extra_info=ctx.get("extra_info") if isinstance(ctx.get("extra_info"), dict) else None,
            traffic_source_list=traffic_source_list,
        )
    grouped: dict[str, list[dict[str, Any]]] = {}
    claim_ids: list[str] = []
    for it in items:
        pdp, ctx = it.get("pdp_context") or {}, it.get("checkout_context") or {}
        sid = str(pdp.get("seller_id") or "")
        sku_entry: dict[str, Any] = {
            "chain_key": str(pdp.get("chain_key") or ""), "product_id": str(it["pid"]),
            "quantity": int(it.get("count") or 1), "sku_id": str(it["sku_id"]), "source": 6,
        }
        for dst, src in (("cart_item_id", it.get("cart_item_id")), ("entrance_info", ctx.get("entrance_info")), ("kol_id", ctx.get("kol_id")), ("warehouse_id", pdp.get("warehouse_id"))):
            if src:
                sku_entry[dst] = str(src)
        grouped.setdefault(sid, []).append(sku_entry)
        for v in (pdp.get("claim_voucher_type_ids") or []):
            if str(v) not in claim_ids:
                claim_ids.append(str(v))
    payload: dict[str, Any] = {
        "bizType": "0", "buy_type": 0, "client_template": 0, "firstLoad": True,
        "is_from_follow": False, "is_new_payment": True, "need_addr_upgrade_exception": True,
        "order_request_params": {},
        "order_shop": [({"seller_id": sid, "order_sku": skus} if sid else {"order_sku": skus}) for sid, skus in grouped.items()],
        "payment_param": {"retain_params_position": "order_submit"}, "use_bonus_redeem": False,
        "traffic_source_list": [int(v) for v in (traffic_source_list or [6])],
        "with_address_input_item": True, "with_pre_risk_param": True, "with_product_info": True, "with_seller_info": True,
    }
    if pay_risk_control_param:
        payload["pay_risk_control_param"] = pay_risk_control_param
    if claim_ids:
        payload["claim_voucher_type_ids"] = claim_ids
        payload["notice_voucher_type_id"] = claim_ids[-1]
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


