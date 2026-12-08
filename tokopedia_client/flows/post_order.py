"""Post-order, PIPO certificate, pay-result, and My Order payload/parser helpers."""

from __future__ import annotations

import base64
import ipaddress
import json
import urllib.parse
from typing import Any

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.x509.oid import NameOID


def _parse_public_ip(raw: Any) -> str:
    """Return the first valid public IPv4/IPv6 from a header or risk string."""
    for part in str(raw or "").split(","):
        cand = part.strip()
        if not cand:
            continue
        try:
            ip = ipaddress.ip_address(cand)
        except ValueError:
            continue
        if not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast):
            return str(ip)
    return ""


def _extract_client_ip_from_cashier(cashier: dict[str, Any]) -> str:
    sources: list[Any] = [cashier.get("risk_info")]
    nonce = str(cashier.get("nonce") or "")
    parts = nonce.split(".")
    if len(parts) >= 2 and parts[1]:
        try:
            padded = parts[1] + "=" * (-len(parts[1]) % 4)
            claims = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
            if isinstance(claims, dict):
                sources.append((claims.get("ex_m") or {}).get("risk_info"))
        except Exception:
            pass
    for src in sources:
        if isinstance(src, str) and src.strip():
            try:
                src = json.loads(src)
            except ValueError:
                src = None
        if isinstance(src, dict):
            ip = _parse_public_ip(src.get("ip_address") or src.get("forwarded"))
            if ip:
                return ip
    return ""


def extract_pay_auth_context(response: str | dict[str, Any]) -> dict[str, str]:
    """Extract live PIPO identifiers and edge client IP from pay/auth/get."""
    try:
        obj = json.loads(response) if isinstance(response, str) else response
        cashier = (obj.get("data") or {})["cashier"]
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Respons pay/auth/get tidak valid.") from exc
    context = {
        "merchant_id": str(cashier.get("merchant_id") or ""),
        "merchant_user_id": str(cashier.get("merchant_user_id") or ""),
        "locale": str(cashier.get("locale") or ""),
    }
    if not all(context.values()):
        raise ValueError("Respons pay/auth/get tidak memuat merchant_id/merchant_user_id/locale.")
    if cashier.get("nonce"):
        context["nonce"] = str(cashier["nonce"])
    client_ip = _extract_client_ip_from_cashier(cashier)
    if client_ip:
        context["client_ip"] = client_ip
    return context


def extract_bill_client_ip(bill_obj: dict[str, Any]) -> str:
    """Extract edge client IP from bill_info pre_risk_param.forwarded."""
    pre_risk = (bill_obj.get("data") or {}).get("pre_risk_param")
    if not isinstance(pre_risk, dict):
        return ""
    return _parse_public_ip(pre_risk.get("forwarded") or pre_risk.get("ip_address"))


def sync_risk_browser_ip(risk: Any, client_ip: str) -> Any:
    """Upgrade empty or private browser_ip on pay_risk_control_param to observed public IP."""
    clean_ip = _parse_public_ip(client_ip)
    if not clean_ip or not isinstance(risk, dict):
        return risk
    cur = str(risk.get("browser_ip") or "").strip()
    if cur:
        try:
            ip_obj = ipaddress.ip_address(cur)
            if not (ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local):
                return risk
        except ValueError:
            pass
    return {**risk, "browser_ip": clean_ip}


def build_pipo_cert_payload(cashier_ctx: dict[str, Any]) -> tuple[str, str]:
    """Generate an Ed25519 keypair + CSR matching libpipo-security-sdk.so and build /payment/v1/cert body."""
    cashier = cashier_ctx.get("cashier") if isinstance(cashier_ctx.get("cashier"), dict) else cashier_ctx
    merchant_id = str(cashier.get("merchant_id") or "").strip()
    muid = str(cashier.get("merchant_user_id") or cashier.get("muid") or "").strip()
    nonce = str(cashier.get("nonce") or "").strip()
    if not (merchant_id and muid and nonce):
        raise ValueError("Data cashier (merchant_id, muid, nonce) tidak lengkap untuk /payment/v1/cert.")

    priv = ed25519.Ed25519PrivateKey.generate()
    csr = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"{merchant_id}_sep_{muid}")]))
        .sign(priv, None)
    )
    priv_pem = priv.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")
    csr_pem = csr.public_bytes(serialization.Encoding.PEM).decode("ascii")
    body = json.dumps(
        {"csr": csr_pem, "merchant_id": merchant_id, "muid": muid, "nonce": nonce},
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return priv_pem, body


def extract_order_create_info(response: str | dict[str, Any]) -> dict[str, str]:
    """Extract order_id, combo_id, and jump_schema_url from /api/v1/trade/order/create response."""
    obj = json.loads(response) if isinstance(response, str) else (response or {})
    data = obj.get("data") or {}
    identities = data.get("order_ids")
    order_id = ""
    if isinstance(identities, list) and identities:
        order_id = ",".join(str(v) for v in identities if v is not None)
    if not order_id:
        for key in ("main_order_id", "combo_id", "order_id"):
            if data.get(key) not in (None, ""):
                order_id = str(data[key])
                break
    combo_id = str(data.get("combo_id") or "")
    jump_url = str(data.get("jump_schema_url") or "")
    if not combo_id and jump_url and "?" in jump_url:
        qs = urllib.parse.parse_qs(jump_url.split("?", 1)[1])
        cashier_raw = (qs.get("cashier") or [""])[0]
        if cashier_raw:
            try:
                cashier_obj = json.loads(cashier_raw)
                combo_id = str(cashier_obj.get("combo_id") or "")
            except (TypeError, ValueError):
                pass
    return {"order_id": order_id, "combo_id": combo_id, "jump_schema_url": jump_url}


def build_pay_result_payload(main_order_id: str, combo_id: str = "") -> str:
    """Build POST /api/v1/trade/bff/pay_result/get payload."""
    source_info = json.dumps(
        {
            "source_channel": 4,
            "is_follower": False,
            "entrance_channels": [4],
            "source_channels": [4],
            "page_source_info": "{}",
        },
        separators=(",", ":"),
    )
    return json.dumps(
        {
            "fe_version": "1",
            "main_order_id": str(main_order_id),
            "combo_id": str(combo_id or main_order_id),
            "pay_source": "ordersubmit",
            "pay_route": "h5",
            "page_name": "order_pay_success",
            "enter_from": "goods_search",
            "source_page_type": "goods_search",
            "pay_to_mall_tab": 1,
            "source_info": [source_info],
            "traffic_source_list": [6],
            "height_percent": "100",
            "request_type": "init_data",
        },
        separators=(",", ":"),
        ensure_ascii=False,
    )


def parse_pay_result_response(response: str | dict[str, Any]) -> dict[str, str]:
    """Extract payment code, combine_pay_order_id, and deadline from pay_result/get."""
    obj = json.loads(response) if isinstance(response, str) else (response or {})
    if obj.get("code") not in (None, 0):
        return {}
    cards = (obj.get("data") or {}).get("data") or []
    for item in cards:
        if not isinstance(item, dict):
            continue
        card_type = str((item.get("features") or {}).get("type") or "")
        if "PAYMENT_INFO" not in card_type:
            continue
        raw_prd = ((item.get("render_data") or {}).get("view_data") or {}).get("payment_result_data")
        if not raw_prd:
            continue
        try:
            prd = json.loads(raw_prd) if isinstance(raw_prd, str) else raw_prd
        except (TypeError, ValueError):
            continue
        basic = prd.get("page_basic_info") or {}
        order_info = prd.get("order_info") or {}
        p_code_info = (order_info.get("payment_info") or {}).get("payment_code_info") or {}
        return {
            "combo_id": str(order_info.get("combo_id") or ""),
            "combine_pay_order_id": str(order_info.get("combine_pay_order_id") or ""),
            "payment_code": str(p_code_info.get("payment_code") or ""),
            "title": str(basic.get("title") or ""),
            "deadline": str(basic.get("description") or ""),
        }
    return {}


def build_order_list_payload(tab: int = 0, page_size: int = 10, scene: str = "") -> str:
    """Build POST /api/v1/trade/bff/order_list/get payload (My Order / unpay_list)."""
    if scene:
        payload: dict[str, Any] = {
            "fe_version": "2",
            "page_size": int(page_size),
            "scene": scene,
            "request_type": "init_data",
            "filter_info": {},
        }
        return json.dumps(payload, separators=(",", ":"))
    payload = {
        "fe_version": "2",
        "page_size": int(page_size),
        "container_type": "transaction_tab",
        "request_type": "init_data" if int(tab) == 0 else "init_tab_data",
        "filter_info": {},
    }
    if int(tab) != 0:
        payload["tab"] = int(tab)
    return json.dumps(payload, separators=(",", ":"))


def _join_elements_text(content: Any) -> str:
    """Concatenate rich-text element strings from Tokopedia BFF view_data nodes."""
    if isinstance(content, list):
        return "".join(_join_elements_text(x) for x in content if x is not None).strip()
    if not isinstance(content, dict):
        return str(content or "").strip()
    elems = content.get("elements")
    if isinstance(elems, list):
        parts = [str(el.get("text") or "") for el in elems if isinstance(el, dict) and el.get("text") is not None]
        return "".join(parts).strip()
    return str(content.get("text") or "").strip()


def _clean_order_status(raw: Any, has_unpaid: bool = False) -> str:
    val = str(raw or "").strip()
    if not val or val.startswith("SEA_") or (val.isupper() and val.count("_") >= 2):
        return "Menunggu Pembayaran" if has_unpaid else "-"
    return val


def _extract_sku_items(sku_cards: Any) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    if not isinstance(sku_cards, list):
        return out
    for sc in sku_cards:
        if not isinstance(sc, dict):
            continue
        sku_info = sc.get("sku_info") or {}
        name = str(sku_info.get("name") or sku_info.get("title") or "").strip()
        variant = str(sku_info.get("sale_props_str") or sku_info.get("sku_desc") or "").strip()
        qty = str(((sc.get("quantity_info") or {}).get("quantity_desc")) or "").strip()
        price = str((((sc.get("price_info") or {}).get("sku_price") or {}).get("price_format_text")) or "").strip()
        if name or price or qty:
            out.append({"name": name or "-", "variant": variant, "qty": qty, "price": price})
    return out


def build_order_detail_payload(main_order_id: str) -> str:
    """Build POST /api/v1/trade/bff/order_detail/get payload."""
    return json.dumps(
        {
            "fe_version": "2",
            "main_order_id": str(main_order_id),
            "request_type": "init_data",
        },
        separators=(",", ":"),
    )


def parse_order_detail_response(response: str | dict[str, Any]) -> dict[str, Any]:
    """Extract full SKUs, status, shop, shipping summary, and bill breakdown from order_detail/get."""
    obj = json.loads(response) if isinstance(response, str) else (response or {})
    if obj.get("code") not in (None, 0):
        raise ValueError(f"[order-detail] API error code={obj.get('code')}: {obj.get('message') or ''}")
    cards = (obj.get("data") or {}).get("data") or []
    detail: dict[str, Any] = {
        "order_id": "",
        "status": "",
        "shop_name": "",
        "created_at": "",
        "auto_cancel": "",
        "items": [],
        "bill_items": [],
        "total_title": "",
        "total_price": "",
        "payment_method": "",
        "shipping": "",
    }
    for item in cards:
        if not isinstance(item, dict):
            continue
        ctype = str((item.get("features") or {}).get("type") or "")
        view = (item.get("render_data") or {}).get("view_data") or {}
        if "ORDER_STATUS_DESC" in ctype:
            detail["status"] = _clean_order_status(view.get("title"))
        elif "ORDER_META_INFO" in ctype:
            oid = str(((view.get("order_info") or {}).get("main_order_id")) or "").strip()
            if oid:
                detail["order_id"] = oid
            for mi in view.get("info_items") or []:
                if not isinstance(mi, dict):
                    continue
                k = str(mi.get("title") or "").strip().lower()
                val = " ".join(
                    _join_elements_text(ci.get("content"))
                    for ci in (mi.get("content_infos") or [])
                    if isinstance(ci, dict)
                ).strip()
                if not val:
                    continue
                if "pembelian" in k or "tanggal" in k:
                    detail["created_at"] = val
                elif "batal" in k:
                    detail["auto_cancel"] = val
        elif "SHOP_ORDER_CARD" in ctype:
            detail["shop_name"] = str(((view.get("shop_info") or {}).get("shop_name")) or "").strip()
            skus = _extract_sku_items(view.get("sku_card_infos"))
            if skus:
                detail["items"] = skus
        elif "LOGISTICS_CARD" in ctype:
            for si in view.get("sub_items") or []:
                if not isinstance(si, dict):
                    continue
                if str(si.get("title") or "").strip().lower() == "pengiriman":
                    raw_lines = [ln.strip() for ln in _join_elements_text(si.get("content")).splitlines() if ln.strip()]
                    if raw_lines:
                        detail["shipping"] = " | ".join(raw_lines[:2])
                    break
        elif "ORDER_BILL_INFO" in ctype:
            bill_rows: list[dict[str, str]] = []
            for bi in view.get("info_items") or []:
                if not isinstance(bi, dict):
                    continue
                label = str(bi.get("title") or "").strip()
                val = str(bi.get("content") or "").strip()
                if label or val:
                    bill_rows.append({"label": label or "-", "value": val or "-"})
            detail["bill_items"] = bill_rows
            total_info = view.get("total_info") or {}
            detail["total_title"] = str(total_info.get("title") or "Total belanja").strip()
            detail["total_price"] = str(total_info.get("content") or "").strip()
            pay_info = view.get("payment_info") or {}
            detail["payment_method"] = str(pay_info.get("content") or "").strip()
    return detail


def parse_order_list_response(response: str | dict[str, Any]) -> dict[str, Any]:
    """Extract unpaid entry count and order cards from /api/v1/trade/bff/order_list/get."""
    obj = json.loads(response) if isinstance(response, str) else (response or {})
    if obj.get("code") not in (None, 0):
        raise ValueError(f"[order-list] API error code={obj.get('code')}: {obj.get('message') or ''}")
    cards = (obj.get("data") or {}).get("data") or []
    unpay_count = 0
    unpay_title = ""
    orders: list[dict[str, Any]] = []
    for item in cards:
        if not isinstance(item, dict):
            continue
        ctype = str((item.get("features") or {}).get("type") or "")
        view = (item.get("render_data") or {}).get("view_data") or {}
        if "UNPAY_ENTRY" in ctype:
            unpay_title = str(view.get("title") or "Menunggu pembayaran")
            txt = str(((view.get("red_dot") or {}).get("text")) or "0")
            unpay_count = int(txt) if txt.isdigit() else 0
        elif any(k in ctype for k in ("NAVBAR", "FILTER_INFO", "EMPTY_CARD", "DIVIDER", "ANNOUNCEMENT", "RECOMMEND")):
            continue
        else:
            item_data = item.get("item_data") or {}
            shop_cards = view.get("shop_order_card_infos")
            created_at = str(view.get("order_create_time_text") or "").strip()
            combo_id = str(view.get("combo_id") or "").strip()
            if isinstance(shop_cards, list) and shop_cards:
                for sc in shop_cards:
                    if not isinstance(sc, dict):
                        continue
                    oid = str(sc.get("main_order_id") or item_data.get("item_id") or item_data.get("main_order_id") or item_data.get("order_id") or combo_id or "")
                    unpaid = ((sc.get("payment_info") or {}).get("unpaid_payment_info") or (view.get("payment_info") or {}).get("unpaid_payment_info") or {})
                    price_sum = ((sc.get("price_info") or {}).get("price_summary") or (view.get("price_info") or {}).get("price_summary") or {})
                    status_info = sc.get("order_status_info") or view.get("order_status_info") or {}
                    sku_items = _extract_sku_items(sc.get("sku_card_infos"))
                    remaining_desc = str(((sc.get("quantity_info") or {}).get("remaining_sku_desc")) or "").strip()
                    disc_parts = [_join_elements_text(d) for d in ((sc.get("discount_info") or {}).get("discount_text") or [])]
                    discount_text = " ".join(p for p in disc_parts if p).strip()
                    title = sku_items[0]["name"] if sku_items else str(view.get("title") or view.get("product_name") or item_data.get("title") or "-")
                    if remaining_desc and title != "-":
                        title = f"{title} ({remaining_desc})"
                    status = _clean_order_status(
                        status_info.get("order_status_title") or view.get("status_text") or view.get("order_status") or item_data.get("status"),
                        has_unpaid=bool(unpaid),
                    )
                    price = str(price_sum.get("price_format_text") or view.get("total_price") or view.get("price") or item_data.get("price") or "-")
                    payment = str(unpaid.get("payment_method_text") or "")
                    pay_code = str(unpaid.get("payment_code") or "")
                    deadline = str((unpaid.get("payment_expire_info") or {}).get("time_text") or "")
                    if oid or pay_code or title != "-":
                        orders.append({
                            "order_id": oid,
                            "combo_id": combo_id,
                            "status": status,
                            "title": title,
                            "price": price,
                            "price_desc": str(price_sum.get("price_desc") or "Total belanja"),
                            "discount_text": discount_text,
                            "created_at": created_at or str(sc.get("payment_time") or "").strip(),
                            "remaining_desc": remaining_desc,
                            "items": sku_items,
                            "payment": payment,
                            "payment_code": pay_code,
                            "deadline": deadline,
                        })
                continue
            oid = str(item_data.get("main_order_id") or item_data.get("order_id") or combo_id or item_data.get("item_id") or view.get("order_id") or "")
            unpaid = (view.get("payment_info") or {}).get("unpaid_payment_info") or {}
            price_sum = (view.get("price_info") or {}).get("price_summary") or {}
            payment = str(unpaid.get("payment_method_text") or "")
            pay_code = str(unpaid.get("payment_code") or "")
            deadline = str((unpaid.get("payment_expire_info") or {}).get("time_text") or "")
            status = _clean_order_status(
                view.get("status_text") or view.get("order_status") or item_data.get("status"),
                has_unpaid=bool(unpaid),
            )
            title = str(view.get("title") or view.get("product_name") or item_data.get("title") or "-")
            price = str(price_sum.get("price_format_text") or view.get("total_price") or view.get("price") or item_data.get("price") or "-")
            if oid or pay_code or title != "-":
                orders.append({
                    "order_id": oid,
                    "combo_id": combo_id,
                    "status": status,
                    "title": title,
                    "price": price,
                    "price_desc": str(price_sum.get("price_desc") or "Total belanja"),
                    "discount_text": "",
                    "created_at": created_at,
                    "remaining_desc": "",
                    "items": [],
                    "payment": payment,
                    "payment_code": pay_code,
                    "deadline": deadline,
                })
    return {"unpay_count": unpay_count, "unpay_title": unpay_title, "orders": orders}
