"""Account dashboard, relogin, listing, proxy, and device configuration menus."""

from __future__ import annotations

import json
import re
import sys
from typing import Any, Optional

from ..client import TokopediaClient
from ..proxy import mask_proxy
from ..storage import SessionStore
from .order_addr import _ensure_address, _flow_order
from .ui import (
    _ask, _ask_password, _colored_status, _err, _option, _render_account_dashboard, _selected, _yellow_bold,
)

def _relogin_existing(client: TokopediaClient) -> None:
    email = str(client.cfg.get("email") or client.cfg.get("account_key") or "").strip().lower()
    if not email:
        raise ValueError("Email akun tidak tersimpan; gunakan menu Login.")
    password = sys.modules[__package__]._ask_password(str(client.cfg.get("password") or client.store.get_setting("default_password") or ""))
    if not password:
        raise ValueError("Password belum tersimpan.")
    preserved = {
        "device_pk": client.cfg.get("device_pk"),
        "device_profile": dict(client.cfg.get("device_profile") or {}),
        "common_query": dict(client.cfg.get("common_query") or {}),
        "proxy": client.cfg.get("proxy"),
        "buyer_addr_id": client.cfg.get("buyer_addr_id"),
        "checkout_context": dict(client.cfg.get("checkout_context") or {}),
    }
    client.flow_auth(email, password, live=True)
    for key, expected in preserved.items():
        if client.cfg.get(key) != expected:
            raise RuntimeError(f"Relogin mengubah konfigurasi sesi: {key}")
    _selected(f"Login ulang berhasil: {email}")


def _show_account_detail(store: SessionStore, sess_name: str) -> str:
    while True:
        client = TokopediaClient(store, sess_name)
        expired = bool((client.cfg.get("auth") or {}).get("expired"))
        authenticated = bool((client.cfg.get("headers") or {}).get("Tokopro-Accounts-Authorization")) and not expired
        profile: dict[str, Any] = {}
        vouchers: list[dict[str, Any]] = []
        errors: list[str] = []
        has_refresh = bool((client.cfg.get("auth") or {}).get("refresh_token"))
        if authenticated or (expired and has_refresh):
            try:
                client.refresh_account_token(live=True)
                expired = bool((client.cfg.get("auth") or {}).get("expired"))
                authenticated = bool((client.cfg.get("headers") or {}).get("Tokopro-Accounts-Authorization")) and not expired
            except Exception as exc:
                errors.append(f"Refresh token gagal: {exc}")
                authenticated = not bool((client.cfg.get("auth") or {}).get("expired"))
        if authenticated:
            try:
                profile = client.fetch_account_profile(live=True)
            except Exception as exc:
                errors.append(f"Profil gagal: {exc}")
                authenticated = not bool((client.cfg.get("auth") or {}).get("expired"))
            if authenticated:
                try:
                    vouchers = client.fetch_vouchers(live=True)
                except Exception as exc:
                    errors.append(f"Voucher gagal: {exc}")

        print("\n" + _render_account_dashboard(client, profile, vouchers, " | ".join(errors)))
        print("\nAKSI\n")
        print(_option("1", "Order"))
        print(_option("2", "Login ulang"))
        print(_option("3", "Biodata & alamat"))
        print(_option("4", "My Order"))
        print(_option("0", "Kembali"))
        sub = sys.modules[__package__]._ask("Pilih [0-4]")
        if sub == "0":
            return "back"
        try:
            if sub == "1":
                _flow_order(client)
            elif sub == "2":
                _relogin_existing(client)
            elif sub == "3":
                client.cfg["buyer_addr_id"] = ""
                _ensure_address(client)
            elif sub == "4":
                _show_my_orders(client)
            else:
                _err("Pilihan tidak valid. Masukkan angka 0-4.")
        except Exception as exc:
            _err(str(exc))


def _show_my_orders(client: TokopediaClient) -> None:
    res = client.fetch_order_list(live=True, include_details=True)
    print("\n--- MY ORDER ---")
    if res.get("unpay_count"):
        print(f"  {res.get('unpay_title') or 'Menunggu pembayaran'}: {res['unpay_count']} order")
    orders = res.get("orders") or []
    last = (client.cfg.get("checkout_context") or {}).get("last_order_info") or {}
    if last.get("order_id"):
        print(f"  Order terakhir (lokal): {last['order_id']}" + (f" | Kode Bayar: {last['payment_code']}" if last.get("payment_code") else ""))
    if not orders:
        print("  Tidak ada kartu order pada tab ini.")
    for i, item in enumerate(orders, 1):
        print(f"  {i}. #{item['order_id'] or '-'} [{item['status']}] {item['title']} | {item['price']}")
        for sku in item.get("items") or []:
            var = f" ({sku['variant']})" if sku.get("variant") and sku["variant"].lower() != "default" else ""
            qty = f" x{sku['qty']}" if str(sku.get("qty") or "").isdigit() else (f" ({sku['qty']})" if sku.get("qty") else "")
            sp = f" — {sku['price']}" if sku.get("price") else ""
            print(f"     • {sku['name']}{var}{qty}{sp}")
        for bi in item.get("bill_items") or []:
            print(f"     - {bi['label']}: {bi['value']}")
        if item.get("payment"):
            print(f"     Bayar: {item['payment']}")
    sys.modules[__package__]._ask("Tekan Enter untuk kembali", "")


def _configure_proxy(store: SessionStore, client: Optional[TokopediaClient] = None, as_default: bool = False) -> None:
    saved = store.list_proxies(limit=10)
    if saved:
        print("\nProxy tersimpan:")
        for row in saved:
            print(f"  #{row['id']} [{row['label'] or '-'}] {mask_proxy(row['normalized_url'])}")
    raw_p = sys.modules[__package__]._ask("Paste proxy (ip:port / ip:port:user:pass / user:pass@ip:port / socks5://... / nomor ID / off)", "")
    if not raw_p:
        return
    norm_val: Optional[str]
    id_tok = raw_p[1:] if raw_p.startswith("#") else raw_p
    if id_tok.isdigit():
        norm_val = store.get_proxy(int(id_tok))
        if norm_val is None:
            print("ID proxy tidak ditemukan.")
            return
    else:
        label = sys.modules[__package__]._ask("Label proxy (opsional, Enter skip)", "")
        if client is not None:
            norm_val = client.set_proxy(raw_p, label=label)
        else:
            from ..proxy import normalize_proxy
            norm_val = normalize_proxy(raw_p)
            if norm_val:
                store.save_proxy(raw_p, norm_val, label=label)
    if client is not None:
        client.set_proxy(norm_val)
    if as_default:
        store.set_setting("default_proxy", norm_val or "")
    print(f"Proxy aktif: {mask_proxy(norm_val)}")



def _menu_list_accounts(store: SessionStore) -> Optional[str]:
    while True:
        accounts = store.list_accounts()
        if not accounts:
            print("\nBelum ada akun tersimpan di DB.")
            return None
        print("\n--- LIST AKUN ---")
        print("  NO. EMAIL | DEVICE | DIBUAT | CO | STATUS")
        for i, acc in enumerate(accounts, 1):
            email = acc.get("email") or acc["name"]
            created = (acc.get("created_at") or "-")[:16].replace("T", " ")
            checkout_at = (acc.get("last_order_at") or "-")[:16].replace("T", " ") if acc.get("last_order_at") else "-"
            checkout_status = str(acc.get("last_order_status") or "Belum CO")
            device = " ".join(part for part in (acc.get("brand"), acc.get("model")) if part) or "Belum tersedia"
            try:
                expired = bool(json.loads(acc.get("auth_json") or "{}").get("expired"))
            except (TypeError, ValueError):
                expired = False
            login_active = bool(acc.get("tokopro_accounts_auth")) and not expired
            login_label = "SESI EXPIRED" if expired else ("LOGIN AKTIF" if login_active else "BELUM LOGIN")
            login_status = _colored_status(login_label, login_active)
            checkout_success = any(term in checkout_status.casefold() for term in ("sukses", "selesai", "pengemasan"))
            checkout_display = _colored_status(checkout_status, checkout_success)
            print(f"  {_yellow_bold(f'{i}.')} {email} | {device} | {created} | {checkout_at} {checkout_display} | {login_status}")
        print("\nAKSI\n")
        print(f"  {_yellow_bold('[nomor]')} Buka detail akun")
        print(f"  {_yellow_bold('H <nomor>')} Hapus akun")
        pick = _ask("Pilih akun (Enter = kembali)", "")
        delete_match = re.fullmatch(r"[hH]\s*(\d+)", pick)
        if delete_match:
            index = int(delete_match.group(1))
            if not 1 <= index <= len(accounts):
                print("Nomor akun tidak valid.")
                continue
            account = accounts[index - 1]
            label = account.get("email") or account["name"]
            if _ask(f"Ketik HAPUS untuk menghapus '{label}'") != "HAPUS":
                print("Penghapusan dibatalkan.")
                continue
            store.delete_account(account["name"])
            print(f"Akun '{label}' beserta device dan log lokal dihapus.")
            continue
        if pick.isdigit() and 1 <= int(pick) <= len(accounts):
            chosen = accounts[int(pick) - 1]["name"]
            _show_account_detail(store, chosen)
            return chosen
        return None


def _device_setup_label(store: SessionStore) -> str:
    if store.get_setting("device_mode", "random") != "brand":
        return "Acak penuh per akun"
    return f"{store.get_setting('device_brand').title()} | model, sistem + ID acak"


def _configure_device_setup(store: SessionStore) -> None:
    print("\n--- SETUP DEVICE ---\n")
    print(_option("1", "Acak penuh: brand, model, sistem, serial, Android ID"))
    print(_option("2", "Brand tetap: model, sistem, serial, Android ID acak per akun"))
    mode = _ask("Pilih mode", "1")
    if mode == "1":
        store.set_device_setup("random")
    elif mode == "2":
        brand = _ask("Brand (mis. samsung/xiaomi/oppo/vivo/realme)")
        store.set_device_setup("brand", brand=brand)
    else:
        raise ValueError("Pilihan setup device tidak valid.")
    print(f"Setup device tersimpan: {_device_setup_label(store)}")
