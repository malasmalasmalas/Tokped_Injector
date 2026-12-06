"""Pay-auth, bill_info get/refresh/render, and order/create mixin."""

from __future__ import annotations

import json, random, time
from pathlib import Path
from typing import Any, Callable, Optional

from ..flows import (
    build_bill_info_get_payload, build_bill_info_get_payload_multi, build_bill_info_refresh_payload, build_bill_info_render_payload,
    build_order_create_payload_from_bill, build_pay_risk_control_param, build_probe_sample_info_payload,
    extract_pay_auth_context, extract_payment_methods, parse_bill_info_chunks, validate_order_response,
)
from ..transport import TransportError
from .core import ChallengeBlockedError, FlowStepError

def _extract_applied_vouchers(bill: dict[str, Any], fallback: Optional[list[dict[str, Any]]] = None) -> list[dict[str, Any]]:
    pm = (bill.get("data") or {}).get("promotion_module") or {}
    vsi = pm.get("voucher_selected_info")
    if isinstance(vsi, list):
        return [
            v for v in vsi
            if isinstance(v, dict) and v.get("selected", True) and (v.get("voucher_id") or v.get("voucher_type_id"))
        ]
    return list(fallback or [])


def _extract_checkout_summary(
    bill: dict[str, Any],
    chosen_payment: dict[str, Any],
    selected_vouchers: Optional[list[dict[str, Any]]],
) -> dict[str, Any]:
    data = bill.get("data") or {}
    summary = data.get("summary") or {}
    raw_items = summary.get("bill_items") or []
    bill_items = []
    for it in raw_items:
        subs = [
            {"name": str(s.get("item_name") or ""), "price": str((s.get("item_price") or {}).get("price_str") or "")}
            for s in (it.get("sub_items") or []) if isinstance(s, dict)
        ]
        bill_items.append({
            "name": str(it.get("item_name") or ""),
            "price": str((it.get("item_price") or {}).get("price_str") or ""),
            "sub_items": subs,
        })
    da_raw = summary.get("da_info")
    try:
        da = json.loads(da_raw) if isinstance(da_raw, str) and da_raw else (da_raw if isinstance(da_raw, dict) else {})
    except ValueError:
        da = {}
    addr = ((data.get("shipping_address") or {}).get("shipping_address") or {})
    addr_line = ", ".join(str(x) for x in (addr.get("address"), addr.get("district"), addr.get("city"), addr.get("province")) if x)
    return {
        "total": str((summary.get("total") or {}).get("price_str") or ""),
        "bill_items": bill_items,
        "coupon_id": str(da.get("coupon_id") or ""),
        "coupon_name": str(da.get("coupon_name") or ""),
        "discount_price": str(da.get("discount_price") or ""),
        "selected_vouchers": list(selected_vouchers or []),
        "applied_vouchers": _extract_applied_vouchers(bill, selected_vouchers),
        "payment_name": str(chosen_payment.get("display_name") or chosen_payment.get("payment_method_id") or ""),
        "recipient": str(addr.get("name") or ""),
        "phone": str(addr.get("phone") or ""),
        "address": addr_line,
    }


class OrderCheckoutMixin:
    def _buy_link_checkout(
        self, *, rc: int, pid: str, use_sku: str, count: int, cart_item_id: str,
        pdp_context: dict[str, Any], checkout_context: dict[str, Any], checkpoint: dict[str, Any],
        selected_voucher_metas: Optional[list[dict[str, Any]]],
        choose_voucher: Optional[Callable[[list[dict[str, Any]]], Optional[list[dict[str, Any]]]]],
        choose_payment: Optional[Callable[[list[dict[str, Any]]], Optional[dict[str, Any]]]],
        bill_file: Optional[str], order_file: Optional[str], risk: str,
        traffic_source_list: list[int], auto_order: bool, live: bool,
        cart_items: Optional[list[dict[str, Any]]] = None,
        confirm_order: Optional[Callable[[dict[str, Any]], bool]] = None,
    ) -> int:
        pay_auth_context: dict[str, str] = {}
        pay_auth_trace = str(int(time.time() * 1000))
        pay_auth_url = self.build_url(
            "https://oec16-normal-alisg.tokopediax.com/api/v1/pay/auth/get",
            extra_query={"need_token": "false", "source_page_name": "order_submit", "sale_region": "ID", "_rticket": pay_auth_trace},
        )
        r_auth, pay_auth_text = self.dispatch("buy-link", "pay-auth", "GET", pay_auth_url, live=live, quiet=True, max_retries=2)
        rc |= r_auth
        if live:
            try:
                pay_auth_context = extract_pay_auth_context(pay_auth_text or "")
            except ValueError as exc:
                raise FlowStepError(f"[buy-link/pay-auth] {exc}") from exc

        initial_body = (
            Path(bill_file).read_text(encoding="utf-8")
            if bill_file
            else (
                build_bill_info_get_payload_multi(
                    cart_items, pay_risk_control_param=risk, traffic_source_list=traffic_source_list
                )
                if cart_items
                else build_bill_info_get_payload(
                    pid, use_sku or pid, cart_item_id or "0",
                    buyer_addr_id=str(pdp_context.get("buyer_addr_id") or self.cfg.get("buyer_addr_id") or ""),
                    count=count, seller_id=str(pdp_context.get("seller_id") or ""),
                    warehouse_id=str(pdp_context.get("warehouse_id") or ""),
                    bill_info_server_params=str(pdp_context.get("bill_info_server_params") or ""),
                    claim_voucher_type_ids=pdp_context.get("claim_voucher_type_ids") or None,
                    logistics_service_id=str(pdp_context.get("logistics_service_id") or ""),
                    chain_key=str(pdp_context.get("chain_key") or ""),
                    entrance_info=str(checkout_context.get("entrance_info") or ""),
                    kol_id=str(checkout_context.get("kol_id") or ""),
                    page_source_info=str(checkout_context.get("page_source_info") or ""),
                    pay_risk_control_param=risk,
                    extra_info=checkout_context.get("extra_info") if isinstance(checkout_context.get("extra_info"), dict) else None,
                    traffic_source_list=traffic_source_list,
                )
            )
        )
        if live and "dispatch" not in self.__dict__: time.sleep(random.uniform(1.2, 2.5))
        bill_url = self.build_url("https://oec16-normal-alisg.tokopediax.com/api/v2/shop/bill_info/get")
        r_bill, initial_text = self.dispatch("buy-link", "bill-get-initial", "POST", bill_url, body=initial_body, live=live, quiet=True, max_retries=2)
        rc |= r_bill
        if not live:
            return 1 if rc else 0
        initial_bill = parse_bill_info_chunks(initial_text or "")
        if initial_bill.get("code") not in (None, 0):
            raise FlowStepError(f"[buy-link/bill-get-initial] API error code={initial_bill.get('code')}: {initial_bill.get('message') or ''}")

        render_url = self.build_url("https://oec16-normal-alisg.tokopediax.com/api/v1/shop/bill_info/render")
        initial_render = build_bill_info_render_payload(initial_bill, risk)
        rc |= self.dispatch("buy-link", "bill-render-initial", "POST", render_url, body=initial_render, live=True, quiet=True, max_retries=2)[0]

        payment_methods = extract_payment_methods(initial_bill)
        probe_headers: Optional[dict[str, str]] = None
        if hasattr(self, "ensure_pipo_cert") and isinstance(pay_auth_context, dict):
            self.ensure_pipo_cert(pay_auth_context)
        probe_id, probe_body = build_probe_sample_info_payload(self.cfg)
        probe_url = self.build_url(
            "https://pay.tokopediax.com/security/v1/psd/sample_info",
            extra_query={"priority_region": "ID", "send_request_timestamp": str(int(time.time() * 1000)), "tz_name": "Asia/Jakarta"},
        )
        try:
            r_probe, probe_txt = self.dispatch("buy-link", "probe-sample", "POST", probe_url, body=probe_body, live=True, quiet=True, max_retries=1)
            if r_probe == 0 and probe_txt and (json.loads(probe_txt).get("result_code") == "success"):
                probe_headers = {"rpc-persist-probe-id": probe_id}
        except Exception:
            probe_headers = None
        if not payment_methods:
            raise FlowStepError("[buy-link/payment] Metode pembayaran tidak tersedia.")
        chosen_payment = choose_payment(payment_methods) if choose_payment is not None else payment_methods[0]["payload"]
        if not chosen_payment or not chosen_payment.get("payment_method_id"):
            raise FlowStepError("[buy-link/payment] Metode pembayaran belum dipilih.")

        use_vouchers = selected_voucher_metas
        if use_vouchers is None and choose_voucher is not None:
            available = self.fetch_checkout_vouchers(
                selected_payment_method_id=str(chosen_payment["payment_method_id"]),
                live=True,
            ) or self.fetch_vouchers(live=True)
            use_vouchers = choose_voucher(available)
        if use_vouchers:
            self.fetch_checkout_vouchers(
                selected_vouchers=use_vouchers,
                selected_payment_method_id=str(chosen_payment["payment_method_id"]),
                live=True,
            )

        try:
            initial_payload = json.loads(initial_body)
        except (TypeError, ValueError) as exc:
            raise FlowStepError("[buy-link/bill-get-initial] Payload bill awal bukan JSON valid.") from exc
        shipping_address = ((initial_bill.get("data") or {}).get("shipping_address") or {}).get("shipping_address") or {}
        refresh_addr_id = str(shipping_address.get("id") or pdp_context.get("buyer_addr_id") or self.cfg.get("buyer_addr_id") or "")
        try:
            refresh_body = build_bill_info_refresh_payload(initial_payload, initial_bill, use_vouchers, chosen_payment, refresh_addr_id)
            if use_vouchers:
                refresh_body = json.dumps({**json.loads(refresh_body), "use_user_selection": True}, separators=(",", ":"), ensure_ascii=False)
        except ValueError as exc:
            raise FlowStepError(f"[buy-link/bill-refresh] {exc}") from exc
        if "dispatch" not in self.__dict__: time.sleep(random.uniform(1.0, 2.2))
        r_refresh, final_text = self.dispatch("buy-link", "bill-get-final", "POST", bill_url, body=refresh_body, live=True, quiet=True, max_retries=2)
        rc |= r_refresh
        final_bill = parse_bill_info_chunks(final_text or "")
        if final_bill.get("code") not in (None, 0):
            raise FlowStepError(f"[buy-link/bill-get-final] API error code={final_bill.get('code')}: {final_bill.get('message') or ''}")
        final_render = build_bill_info_render_payload(final_bill, risk)
        rc |= self.dispatch("buy-link", "bill-render-final", "POST", render_url, body=final_render, live=True, quiet=True, max_retries=2)[0]

        if confirm_order is not None:
            if not confirm_order(_extract_checkout_summary(final_bill, chosen_payment, use_vouchers)):
                return 2

        if order_file:
            order_body = Path(order_file).read_text(encoding="utf-8")
        else:
            post_order_context = checkout_context.get("post_order_schema_context")
            if not isinstance(post_order_context, dict):
                post_order_context = None
            try:
                order_body = build_order_create_payload_from_bill(
                    final_bill,
                    json.loads(refresh_body),
                    _extract_applied_vouchers(final_bill, use_vouchers),
                    chosen_payment,
                    buyer_addr_id=str(self.cfg.get("buyer_addr_id") or ""),
                    pay_risk_control_param=risk,
                    pay_auth_context=pay_auth_context,
                    post_order_context=post_order_context,
                    chain_key=str(pdp_context.get("chain_key") or ""),
                    bcm_chain=str(checkout_context.get("bcm_chain") or ""),
                    trace_id=pay_auth_trace,
                    experiment_value=int(checkout_context.get("ecom_pay_before_real_order") or 0),
                    app_scheme=str(checkout_context.get("app_scheme") or "snssdk573733"),
                    use_fe_land_page_callback=bool(checkout_context.get("use_fe_land_page_callback")),
                )
            except ValueError as exc:
                raise FlowStepError(f"[buy-link/order-build] {exc}") from exc

        if "dispatch" not in self.__dict__: time.sleep(random.uniform(1.5, 3.0))
        order_url = self.build_url("https://oec16-normal-alisg.tokopediax.com/api/v1/trade/order/create")
        checkpoint["stage"] = "ORDER_SUBMITTING"
        checkout_context["checkpoint"] = checkpoint
        self.save()
        try:
            r_order, order_text = self.dispatch("buy-link", "order-create", "POST", order_url, body=order_body, live=True, quiet=True, max_retries=0, ambiguous_on_server_error=True, extra_headers=probe_headers)
            rc |= r_order
            self._finalize_order_success(order_text or "")
            return 1 if rc else 0
        except (ChallengeBlockedError, FlowStepError) as exc:
            if "code=10007120" not in str(exc) or order_file or not use_vouchers:
                checkpoint["stage"] = "CART_CONFIRMED"
                self.save()
                self.store.set_session_order_status(self.session_name, "ORDER_FAILED")
                raise
            try:
                no_promo_obj = json.loads(build_bill_info_refresh_payload(
                    initial_payload, initial_bill, [], chosen_payment, refresh_addr_id,
                ))
                no_promo_obj["use_user_selection"] = True
                no_promo_body = json.dumps(no_promo_obj, separators=(",", ":"), ensure_ascii=False)
                r_ref2, final_text2 = self.dispatch("buy-link", "bill-get-nopromo", "POST", bill_url, body=no_promo_body, live=True, quiet=True, max_retries=2)
                rc |= r_ref2
                final_bill2 = parse_bill_info_chunks(final_text2 or "")
                if final_bill2.get("code") not in (None, 0):
                    raise exc
                rc |= self.dispatch("buy-link", "bill-render-nopromo", "POST", render_url, body=build_bill_info_render_payload(final_bill2, risk), live=True, quiet=True, max_retries=2)[0]
                if confirm_order is not None and not confirm_order(_extract_checkout_summary(final_bill2, chosen_payment, [])):
                    return 2
                order_body2 = build_order_create_payload_from_bill(
                    final_bill2, no_promo_obj, _extract_applied_vouchers(final_bill2, []), chosen_payment,
                    buyer_addr_id=str(self.cfg.get("buyer_addr_id") or ""), pay_risk_control_param=risk,
                    pay_auth_context=pay_auth_context, post_order_context=post_order_context,
                    chain_key=str(pdp_context.get("chain_key") or ""), bcm_chain=str(checkout_context.get("bcm_chain") or ""),
                    trace_id=pay_auth_trace, experiment_value=int(checkout_context.get("ecom_pay_before_real_order") or 0),
                    app_scheme=str(checkout_context.get("app_scheme") or "snssdk573733"),
                    use_fe_land_page_callback=bool(checkout_context.get("use_fe_land_page_callback")),
                )
                r_o2, o_txt2 = self.dispatch("buy-link", "order-create-nopromo", "POST", order_url, body=order_body2, live=True, quiet=True, max_retries=0, ambiguous_on_server_error=True, extra_headers=probe_headers)
                rc |= r_o2
                self._finalize_order_success(o_txt2 or "")
                return 1 if rc else 0
            except (ChallengeBlockedError, FlowStepError):
                checkpoint["stage"] = "CART_CONFIRMED"
                self.save()
                self.store.set_session_order_status(self.session_name, "ORDER_FAILED")
                raise
            except ValueError as exc2:
                checkpoint["stage"] = "CART_CONFIRMED"
                self.save()
                self.store.set_session_order_status(self.session_name, "ORDER_FAILED")
                raise FlowStepError(f"[buy-link/order-create] {exc2}") from exc2
            except TransportError as exc2:
                checkpoint["stage"] = "ORDER_UNKNOWN"
                self.save()
                self.store.set_session_order_status(self.session_name, "ORDER_UNKNOWN")
                raise FlowStepError("[buy-link/order-create] Status order tidak pasti; jangan kirim ulang otomatis.") from exc2
        except ValueError as exc:
            checkpoint["stage"] = "CART_CONFIRMED"
            self.save()
            self.store.set_session_order_status(self.session_name, "ORDER_FAILED")
            raise FlowStepError(f"[buy-link/order-create] {exc}") from exc
        except TransportError as exc:
            checkpoint["stage"] = "ORDER_UNKNOWN"
            self.save()
            self.store.set_session_order_status(self.session_name, "ORDER_UNKNOWN")
            raise FlowStepError("[buy-link/order-create] Status order tidak pasti; jangan kirim ulang otomatis.") from exc

