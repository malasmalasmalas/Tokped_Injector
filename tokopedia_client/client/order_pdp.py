"""PDP inspection, cart add/confirm, and buy_link orchestrator mixin."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, urlparse

from ..flows import build_pay_risk_control_param, extract_pdp_checkout_context, extract_pdp_skus, parse_product_link_details, run_cart_scroll_warmup
from ..transport import TransportError
from .core import FlowStepError, _find_cart_item_id

class OrderPdpMixin:
    def _build_pdp_payload(
        self, pid: str, use_sku: str, context: dict[str, Any], traffic_source_list: list[int]
    ) -> dict[str, Any]:
        width, height = (self.cfg.get("device_profile") or {})["resolution"].split("*", 1)
        payload: dict[str, Any] = {
            "ab_img": False,
            "product_id": pid,
            "product_source_info": {pid: traffic_source_list[0]},
            "traffic_source_list": traffic_source_list,
            "traffic_signature": '{"scene":"Default.Sea_Mall.Homepage_Feeds.Common"}',
            "request_scene": 1,
            "biz_template": 0,
            "ship_to_addr": context.get("ship_to_addr") or [],
            "preselect_spec_ids": context.get("preselect_spec_ids") or [],
            "promotion_response_style": 1,
            "partial_refresh_scenario": 0,
            "goda_v2_params": {"client_screen": {"height": float(height), "is_pad": False, "scale": 1.0, "width": float(width)}},
            "product_enter_context": {
                pid: {
                    "req_type": 1, "is_from_selection_scenarios": False,
                    "source_page_type": "mall", "first_source_page": "mall",
                    "enter_from_info": "mall", "previous_page": "mall",
                    "enter_from": "mall", "page_name": "product_detail",
                }
            },
        }
        for key in ("product_enter_context", "page_source_info", "experiment", "kol_id"):
            if context.get(key) not in (None, ""):
                payload[key] = context[key]
        if use_sku:
            payload["selected_sku_id"] = use_sku
        return payload

    def _resolve_pdp_link(
        self, link_or_id: str, live: bool
    ) -> tuple[str, str, str, dict[str, Any]]:
        raw = (link_or_id or "").strip()
        if live and raw.lower().startswith(("http://", "https://")):
            try:
                lp_url = self.build_url("https://oec16-normal-alisg.tokopediax.com/linkparse/v1/parse")
                _, lp_txt = self.dispatch("buy-link", "linkparse", "POST", lp_url, body=json.dumps({"url": raw}), live=True, quiet=True, max_retries=1)
                landing = str(json.loads(lp_txt or "{}").get("landing_url") or "")
                rp_raw = (parse_qs(urlparse(landing).query).get("requestParams") or [""])[0]
                rp = json.loads(rp_raw) if rp_raw else {}
                pids = rp.get("product_id")
                lp_pid = str(pids[0] if isinstance(pids, list) and pids else (pids or ""))
                if lp_pid.isdigit():
                    lp_sku = str(rp.get("sku_id") or "")
                    return lp_pid, lp_sku, raw, {"product_id": lp_pid, "source_url": raw}
            except Exception:
                pass
        return parse_product_link_details(link_or_id, resolve_redirect=live, proxy_url=self.cfg.get("proxy"))

    def buy_link(
        self,
        link_or_id: str,
        sku_id: str = "",
        count: int = 1,
        selected_voucher_metas: Optional[list[dict[str, Any]]] = None,
        choose_sku: Optional[Callable[[list[dict[str, Any]]], Optional[str]]] = None,
        choose_voucher: Optional[Callable[[list[dict[str, Any]]], Optional[list[dict[str, Any]]]]] = None,
        choose_payment: Optional[Callable[[list[dict[str, Any]]], Optional[dict[str, Any]]]] = None,
        bill_file: Optional[str] = None,
        order_file: Optional[str] = None,
        auto_order: bool = True,
        live: bool = True,
    ) -> int:
        pid, parsed_sku, resolved_url, link_context = self._resolve_pdp_link(link_or_id, live)
        use_sku = sku_id or parsed_sku
        rc = 0
        persisted_context = self.cfg.get("checkout_context") or {}
        if not isinstance(persisted_context, dict):
            raise FlowStepError("[buy-link/context] checkout_context bukan object.")
        checkout_context = (
            dict(persisted_context)
            if str(persisted_context.get("product_id") or "") == pid
            else {}
        )
        checkout_context.update(link_context)
        checkout_context["product_id"] = pid
        checkpoint = checkout_context.get("checkpoint")
        if not isinstance(checkpoint, dict) or str(checkpoint.get("product_id") or "") != pid or int(checkpoint.get("count") or 0) != count or (use_sku and str(checkpoint.get("sku_id") or "") != use_sku):
            checkpoint = {}
            checkout_context.pop("checkpoint", None)
        checkpoint_stage = str(checkpoint.get("stage") or "")
        if checkpoint_stage in {"ORDER_SUBMITTING", "ORDER_UNKNOWN"}:
            raise FlowStepError("[buy-link/order-create] Status order tidak pasti; pengiriman ulang otomatis diblokir.")
        self.cfg["checkout_context"] = checkout_context
        self.save()
        traffic_source_list = [int(value) for value in (checkout_context.get("traffic_source_list") or [6])]
        risk = self._build_checkout_risk(str(checkout_context.get("browser_ip") or ""), str(checkout_context.get("app_verify_result") or ""))

        pdp_url = self.build_url("https://oec16-normal-alisg.tokopediax.com/api/v2/shop/tokopro_pdp/get")
        pdp_payload = self._build_pdp_payload(pid, use_sku, checkout_context, traffic_source_list)
        pdp_context = dict(checkpoint.get("pdp_context") or {})
        cart_item_id = str(checkpoint.get("cart_item_id") or "")
        if checkpoint_stage not in {"PDP_OK", "CART_ADDED", "CART_CONFIRMED", "CART_ADD_UNKNOWN"}:
            r_pdp, pdp_txt = self.dispatch("buy-link", "pdp", "POST", pdp_url, body=json.dumps(pdp_payload, separators=(",", ":")), live=live, max_retries=2)
            rc |= r_pdp
            if live and pdp_txt:
                try:
                    pdp_context = extract_pdp_checkout_context(pdp_txt)
                except ValueError as exc:
                    raise FlowStepError(f"[buy-link/pdp] {exc}") from exc
                if str(pdp_context["product_id"]) != pid:
                    raise FlowStepError("[buy-link/pdp] product_id respons berbeda dari input.")
                if not use_sku and choose_sku is not None:
                    skus = extract_pdp_skus(pdp_txt)
                    if len(skus) > 1:
                        picked_sku = choose_sku(skus)
                        if picked_sku and str(picked_sku) != str(pdp_context["sku_id"]):
                            pdp_payload["selected_sku_id"] = str(picked_sku)
                            r_pdp2, pdp_txt2 = self.dispatch("buy-link", "pdp_sku", "POST", pdp_url, body=json.dumps(pdp_payload, separators=(",", ":")), live=live, max_retries=2)
                            rc |= r_pdp2
                            if pdp_txt2:
                                pdp_context = extract_pdp_checkout_context(pdp_txt2)
                            use_sku = str(picked_sku)
                if use_sku and str(pdp_context["sku_id"]) != use_sku:
                    raise FlowStepError("[buy-link/pdp] selected_sku_id respons berbeda dari input.")
                use_sku = str(pdp_context["sku_id"])
                checkout_context.update(pdp_context)
                checkpoint = {"product_id": pid, "sku_id": use_sku, "count": count, "source_url": resolved_url, "stage": "PDP_OK", "pdp_context": pdp_context}
                checkout_context["checkpoint"] = checkpoint
                self.cfg["checkout_context"] = checkout_context
                self.save()
        else:
            use_sku = str(checkpoint.get("sku_id") or use_sku)
        if live and not use_sku:
            raise FlowStepError("[buy-link/pdp] sku_id tidak ditemukan.")

        add_url = self.build_url("https://oec16-normal-alisg.tokopediax.com/api/v1/shop/tokopro_cart/add_item_to_cart")
        add_payload: dict[str, Any] = {
            "from_add_cart_service": True,
            "add_count": count,
            "add_item_source_page": 25,
            "buyer_addr_id": pdp_context.get("buyer_addr_id") or self.cfg.get("buyer_addr_id", ""),
            "chain_key": pdp_context.get("chain_key") or "",
            "claim_voucher_type_ids": pdp_context.get("claim_voucher_type_ids") or [],
            "logistics_service_id": pdp_context.get("logistics_service_id") or "",
            "seller_id": pdp_context.get("seller_id") or "",
            "sku_id": use_sku or pid,
            "sku_price": pdp_context.get("sku_price") or "",
            "source": 6,
            "warehouse_id": pdp_context.get("warehouse_id") or "",
            "product_id": pid,
        }
        for key in ("entrance_info", "page_source_info", "bcm_chain", "kol_id"):
            if checkout_context.get(key) not in (None, ""):
                add_payload[key] = checkout_context[key]
        add_body = json.dumps(add_payload, separators=(",", ":"), ensure_ascii=False)
        if checkpoint_stage not in {"CART_ADDED", "CART_CONFIRMED", "CART_ADD_UNKNOWN"}:
            add_txt: Optional[str] = None
            try:
                r_add, add_txt = self.dispatch("buy-link", "cart-add", "POST", add_url, body=add_body, live=live, quiet=True, max_retries=0, ambiguous_on_server_error=True)
                rc |= r_add
            except TransportError:
                checkpoint.update({"stage": "CART_ADD_UNKNOWN", "cart_item_id": ""})
            if live and add_txt:
                try:
                    cart_item_id = str((json.loads(add_txt).get("data") or {}).get("cart_item_id") or "")
                except (TypeError, ValueError):
                    pass
            if live:
                checkpoint.update({"stage": "CART_ADDED" if cart_item_id else "CART_ADD_UNKNOWN", "cart_item_id": cart_item_id})
                checkout_context["checkpoint"] = checkpoint
                self.save()

        cart_url = self.build_url("https://oec16-normal-alisg.tokopediax.com/api/v1/shop/tokopro_cart/get_cart")
        cart_payload: dict[str, Any] = {
            "traffic_source_list": traffic_source_list,
            "is_first_screen": True,
            "selected_cart_item_ids": [cart_item_id] if cart_item_id else [],
            "buyer_addr_id": pdp_context.get("buyer_addr_id") or self.cfg.get("buyer_addr_id", ""),
        }
        if checkout_context.get("page_source_info"):
            cart_payload["page_source_info"] = checkout_context["page_source_info"]
        cart_body = json.dumps(cart_payload, separators=(",", ":"), ensure_ascii=False)
        r_cart, cart_txt = self.dispatch("buy-link", "cart", "POST", cart_url, body=cart_body, content_type="application/json", live=live, quiet=True, max_retries=2)
        rc |= r_cart
        if live and not cart_item_id and cart_txt:
            try:
                cart_item_id = _find_cart_item_id(json.loads(cart_txt), use_sku)
            except (TypeError, ValueError):
                cart_item_id = ""
        if live and not cart_item_id:
            raise FlowStepError("[buy-link/cart] Item checkout tidak ditemukan; cart/add tidak dikirim ulang untuk mencegah duplikasi.")
        if live:
            checkpoint.update({"stage": "CART_CONFIRMED", "cart_item_id": cart_item_id})
            checkout_context["checkpoint"] = checkpoint
            self.save()
        if not auto_order and bill_file is None:
            return 1 if rc else 0
        if live and "dispatch" not in self.__dict__:
            run_cart_scroll_warmup(self, pid, pdp_context, use_sku, count)

        return self._buy_link_checkout(
            rc=rc, pid=pid, use_sku=use_sku, count=count, cart_item_id=cart_item_id,
            pdp_context=pdp_context, checkout_context=checkout_context, checkpoint=checkpoint,
            selected_voucher_metas=selected_voucher_metas, choose_voucher=choose_voucher,
            choose_payment=choose_payment, bill_file=bill_file, order_file=order_file,
            risk=risk, traffic_source_list=traffic_source_list, auto_order=auto_order, live=live,
        )

    def inspect_pdp(self, link_or_id: str, sku_id: str = "", live: bool = True) -> dict[str, Any]:
        """Resolve link and fetch tokopro_pdp/get, returning variants and checkout context."""
        pid, parsed_sku, resolved_url, link_context = self._resolve_pdp_link(link_or_id, live)
        use_sku = sku_id or parsed_sku
        traffic_source_list = [int(v) for v in (link_context.get("traffic_source_list") or [6])]
        pdp_url = self.build_url("https://oec16-normal-alisg.tokopediax.com/api/v2/shop/tokopro_pdp/get")
        pdp_payload = self._build_pdp_payload(pid, use_sku, link_context, traffic_source_list)
        _, pdp_txt = self.dispatch("buy-link", "pdp", "POST", pdp_url, body=json.dumps(pdp_payload, separators=(",", ":")), live=live, quiet=True, max_retries=2)
        pdp_context = extract_pdp_checkout_context(pdp_txt) if (live and pdp_txt) else {"product_id": pid, "sku_id": use_sku or pid}
        return {
            "pid": pid, "sku_id": str(pdp_context.get("sku_id") or use_sku or pid),
            "resolved_url": resolved_url, "pdp_context": pdp_context,
            "skus": extract_pdp_skus(pdp_txt) if pdp_txt else [],
            "checkout_context": link_context, "traffic_source_list": traffic_source_list,
        }

    def add_to_cart(self, pdp_info: dict[str, Any], count: int = 1, live: bool = True) -> dict[str, Any]:
        """Add an inspected PDP item into the Tokopedia cart and return the cart item record."""
        pid, use_sku = str(pdp_info["pid"]), str(pdp_info["sku_id"])
        pdp_context, ctx = pdp_info["pdp_context"], pdp_info["checkout_context"]
        add_url = self.build_url("https://oec16-normal-alisg.tokopediax.com/api/v1/shop/tokopro_cart/add_item_to_cart")
        add_payload: dict[str, Any] = {
            "from_add_cart_service": True, "add_count": count, "add_item_source_page": 25,
            "buyer_addr_id": pdp_context.get("buyer_addr_id") or self.cfg.get("buyer_addr_id", ""),
            "chain_key": pdp_context.get("chain_key") or "",
            "claim_voucher_type_ids": pdp_context.get("claim_voucher_type_ids") or [],
            "logistics_service_id": pdp_context.get("logistics_service_id") or "",
            "seller_id": pdp_context.get("seller_id") or "",
            "sku_id": use_sku, "sku_price": pdp_context.get("sku_price") or "",
            "source": 6, "warehouse_id": pdp_context.get("warehouse_id") or "", "product_id": pid,
        }
        for key in ("entrance_info", "page_source_info", "bcm_chain", "kol_id"):
            if ctx.get(key) not in (None, ""):
                add_payload[key] = ctx[key]
        _, add_txt = self.dispatch("buy-link", "cart-add", "POST", add_url, body=json.dumps(add_payload, separators=(",", ":"), ensure_ascii=False), live=live, quiet=True, max_retries=0, ambiguous_on_server_error=True)
        cart_item_id = str((json.loads(add_txt).get("data") or {}).get("cart_item_id") or "") if (live and add_txt) else ""
        if live and not cart_item_id:
            raise FlowStepError("[buy-link/cart-add] Gagal memasukkan produk ke keranjang (cart_item_id kosong).")
        added = {**pdp_info, "count": count, "cart_item_id": cart_item_id}
        if cart_item_id or not live:
            self.save_cart_item(added)
        return added

    def _build_checkout_risk(self, browser_ip: str = "", app_verify_result: str = "") -> dict[str, Any]:
        cq = self.cfg.get("common_query") or {}
        dev_risk = {**(self.cfg.get("device_profile") or {}), "device_id": str(cq.get("device_id") or (self.cfg.get("device_profile") or {}).get("device_id") or "")}
        net_type = "MOBILE_4G" if str(cq.get("ac") or "").lower() in ("4g", "5g", "lte", "3g") else "WIFI"
        return self.cfg.get("pay_risk_control_param") or build_pay_risk_control_param(
            dev_risk, timezone_name=str(cq.get("timezone_name") or "Asia/Jakarta"), browser_ip=browser_ip, app_verify_result=app_verify_result, net_type=net_type,
        )

    def checkout_cart_items(
        self, items: list[dict[str, Any]], *,
        choose_voucher: Optional[Callable[[list[dict[str, Any]]], Optional[list[dict[str, Any]]]]] = None,
        choose_payment: Optional[Callable[[list[dict[str, Any]]], Optional[dict[str, Any]]]] = None,
        confirm_order: Optional[Callable[[dict[str, Any]], bool]] = None,
        auto_order: bool = True, live: bool = True,
    ) -> int:
        """Run get_cart + bill_info + order/create for one or more cart items together."""
        if not items:
            raise FlowStepError("[buy-link/cart] Keranjang kosong.")
        first = items[0]
        traffic = first.get("traffic_source_list") or [6]
        risk = self._build_checkout_risk()
        cart_url = self.build_url("https://oec16-normal-alisg.tokopediax.com/api/v1/shop/tokopro_cart/get_cart")
        cart_payload = {
            "traffic_source_list": traffic, "is_first_screen": True,
            "selected_cart_item_ids": [str(it["cart_item_id"]) for it in items if it.get("cart_item_id")],
            "buyer_addr_id": first["pdp_context"].get("buyer_addr_id") or self.cfg.get("buyer_addr_id", ""),
        }
        rc, _ = self.dispatch("buy-link", "cart", "POST", cart_url, body=json.dumps(cart_payload, separators=(",", ":"), ensure_ascii=False), content_type="application/json", live=live, quiet=True, max_retries=2)
        return self._buy_link_checkout(
            rc=rc, pid=str(first["pid"]), use_sku=str(first["sku_id"]), count=int(first["count"]),
            cart_item_id=str(first["cart_item_id"]), pdp_context=first["pdp_context"],
            checkout_context=first["checkout_context"], checkpoint={},
            selected_voucher_metas=None, choose_voucher=choose_voucher, choose_payment=choose_payment,
            confirm_order=confirm_order,
            bill_file=None, order_file=None, risk=risk, traffic_source_list=traffic,
            auto_order=auto_order, live=live, cart_items=items,
        )
