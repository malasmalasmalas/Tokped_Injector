"""Post-order client mixin: PIPO cert, pay_result/get, and My Order (order_list/get)."""

from __future__ import annotations

import json
import time
from typing import Any, Optional

from ..flows import (
    build_order_detail_payload,
    build_order_list_payload,
    build_pay_result_payload,
    build_pipo_cert_payload,
    extract_order_create_info,
    parse_order_detail_response,
    parse_order_list_response,
    parse_pay_result_response,
    validate_order_response,
)


class OrderPostMixin:
    def ensure_pipo_cert(self, pay_auth_context: dict[str, Any]) -> dict[str, str]:
        """Request PIPO client certificate via POST /payment/v1/cert using Ed25519 CSR."""
        if hasattr(self, "send_app_log"):
            self.send_app_log("enter_order_submit", {"page_name": "order_submit"}, live=True)
        if not isinstance(pay_auth_context, dict) or not pay_auth_context:
            return {}
        try:
            _priv_pem, body = build_pipo_cert_payload(pay_auth_context)
        except ValueError:
            return {}
        url = self.build_url("https://pay.tokopediax.com/payment/v1/cert", extra_query={"is_tts_base": "1"})
        try:
            rc, txt = self.dispatch("buy-link", "pipo-cert", "POST", url, body=body, live=True, quiet=True, max_retries=1)
            if rc != 0 or not txt:
                return {}
            obj = json.loads(txt)
            cert = str(obj.get("cert") or "")
            if str(obj.get("error_code") or "") == "0" and cert:
                ctx = self.cfg.setdefault("checkout_context", {})
                ctx["pipo_cert"] = cert
                ctx["pipo_cert_at"] = int(time.time())
                self.save()
                return {"cert": cert}
        except Exception:
            return {}
        return {}

    def fetch_pay_result(self, main_order_id: str, combo_id: str = "") -> dict[str, str]:
        """Fetch post-order payment code / VA / deadline from trade/bff/pay_result/get."""
        url = self.build_url("https://oec16-normal-alisg.tokopediax.com/api/v1/trade/bff/pay_result/get")
        body = build_pay_result_payload(main_order_id, combo_id)
        rc, txt = self.dispatch("buy-link", "pay-result", "POST", url, body=body, live=True, quiet=True, max_retries=1)
        if rc != 0 or not txt:
            return {}
        return parse_pay_result_response(txt)

    def fetch_order_detail(self, main_order_id: str, live: bool = True) -> dict[str, Any]:
        """Fetch full product list and payment breakdown from trade/bff/order_detail/get."""
        if not live or not str(main_order_id or "").strip():
            return {}
        url = self.build_url("https://oec16-normal-alisg.tokopediax.com/api/v1/trade/bff/order_detail/get")
        body = build_order_detail_payload(str(main_order_id))
        rc, txt = self.dispatch("my-order", "order-detail", "POST", url, body=body, live=True, quiet=True, max_retries=1)
        if rc != 0 or not txt:
            return {}
        return parse_order_detail_response(txt)

    def _enrich_order_details(self, rows: list[dict[str, Any]], max_items: int = 8) -> None:
        for row in rows[:max_items]:
            oid = str(row.get("order_id") or "").strip()
            if not oid:
                continue
            try:
                det = self.fetch_order_detail(oid, live=True)
            except Exception:
                continue
            if not det:
                continue
            if det.get("status") and det["status"] != "-":
                row["status"] = det["status"]
            if det.get("items"):
                row["items"] = det["items"]
            if det.get("shop_name"):
                row["shop_name"] = det["shop_name"]
            if det.get("bill_items"):
                row["bill_items"] = det["bill_items"]
            if det.get("total_title"):
                row["price_desc"] = det["total_title"]
            if det.get("total_price"):
                row["price"] = det["total_price"]
            if det.get("payment_method") and not row.get("payment"):
                row["payment"] = det["payment_method"]
            if det.get("created_at"):
                row["created_at"] = det["created_at"]
            if det.get("auto_cancel"):
                row["auto_cancel"] = det["auto_cancel"]
            if det.get("shipping"):
                row["shipping"] = det["shipping"]

    def fetch_order_list(self, tab: int = 0, page_size: int = 10, live: bool = True, include_details: bool = False) -> dict[str, Any]:
        """Fetch buyer My Order list from trade/bff/order_list/get (including unpay_list)."""
        url = self.build_url("https://oec16-normal-alisg.tokopediax.com/api/v1/trade/bff/order_list/get")
        body = build_order_list_payload(tab=tab, page_size=page_size)
        _rc, txt = self.dispatch("my-order", "order-list", "POST", url, body=body, live=live, quiet=True, max_retries=1)
        if not live:
            return {"unpay_count": 0, "unpay_title": "", "orders": [], "unpaid_orders": []}
        res = parse_order_list_response(txt or "{}")
        unpaid_orders: list[dict[str, Any]] = []
        if res.get("unpay_count"):
            ubody = build_order_list_payload(page_size=page_size, scene="unpay_list")
            _rc2, utxt = self.dispatch("my-order", "unpay-list", "POST", url, body=ubody, live=live, quiet=True, max_retries=1)
            unpaid_orders = parse_order_list_response(utxt or "{}").get("orders") or []
        if include_details:
            self._enrich_order_details(unpaid_orders)
            self._enrich_order_details(res.get("orders") or [])
        res["unpaid_orders"] = unpaid_orders
        return res

    def _finalize_order_success(self, order_text: str) -> dict[str, str]:
        """Validate order/create response, fetch payment code if available, and persist summary."""
        order_id = validate_order_response(order_text or "")
        info = extract_order_create_info(order_text or "{}")
        main_id = (info.get("order_id") or order_id).split(",")[0].strip()
        combo_id = info.get("combo_id") or ""
        pay_info: dict[str, str] = {}
        try:
            pay_info = self.fetch_pay_result(main_id, combo_id)
        except Exception:
            pay_info = {}
        summary = {
            "order_id": order_id,
            "combo_id": pay_info.get("combo_id") or combo_id,
            "combine_pay_order_id": pay_info.get("combine_pay_order_id") or "",
            "payment_code": pay_info.get("payment_code") or "",
            "title": pay_info.get("title") or "",
            "deadline": pay_info.get("deadline") or "",
        }
        ctx = self.cfg.setdefault("checkout_context", {})
        ctx["last_order_info"] = summary
        ctx.pop("checkpoint", None)
        self.cfg.pop("saved_cart", None)
        self.save()
        self.store.set_session_order_status(self.session_name, f"ORDER_OK ({order_id})")
        return summary

    def get_saved_cart(self) -> list[dict[str, Any]]:
        """Return persisted cart items saved on this session."""
        raw = self.cfg.get("saved_cart")
        if not isinstance(raw, list):
            return []
        return [dict(it) for it in raw if isinstance(it, dict) and it.get("pid")]

    def save_cart_item(self, item: dict[str, Any]) -> list[dict[str, Any]]:
        """Persist an added cart item in session config so back/cancel never loses it."""
        sku_id = str(item.get("sku_id") or "")
        label = str(item.get("label") or "")
        price_str = str(item.get("price_str") or "")
        if not label:
            for sku in item.get("skus") or []:
                if isinstance(sku, dict) and str(sku.get("sku_id") or "") == sku_id:
                    label = str(sku.get("label") or "")
                    price_str = price_str or str(sku.get("price_str") or "")
                    break
        compact = {
            "pid": str(item["pid"]),
            "sku_id": sku_id,
            "count": max(1, int(item.get("count") or 1)),
            "cart_item_id": str(item.get("cart_item_id") or ""),
            "resolved_url": str(item.get("resolved_url") or ""),
            "pdp_context": dict(item.get("pdp_context") or {}),
            "checkout_context": dict(item.get("checkout_context") or {}),
            "traffic_source_list": list(item.get("traffic_source_list") or [6]),
            "label": label,
            "price_str": price_str,
        }
        cart = self.get_saved_cart()
        cid = compact["cart_item_id"]
        merged = False
        for existing in cart:
            same_cid = bool(cid and existing.get("cart_item_id") == cid)
            same_sku = not cid and not existing.get("cart_item_id") and existing.get("pid") == compact["pid"] and existing.get("sku_id") == sku_id
            if same_cid or same_sku:
                existing["count"] = int(existing.get("count") or 0) + compact["count"]
                for k in ("resolved_url", "pdp_context", "checkout_context", "traffic_source_list", "label", "price_str"):
                    if compact.get(k):
                        existing[k] = compact[k]
                merged = True
                break
        if not merged:
            cart.append(compact)
        self.cfg["saved_cart"] = cart
        self.save()
        return cart

    def clear_saved_cart(self) -> None:
        """Remove persisted cart items from this session."""
        if "saved_cart" in self.cfg:
            self.cfg.pop("saved_cart", None)
            self.save()
