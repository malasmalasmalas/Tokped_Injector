"""Telegram inline-button screens: Home, Accounts, Detail, My Order, and Settings."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from ..addressing import address_setup_label
from ..client import TokopediaClient
from ..menu.account import _device_setup_label
from ..proxy import mask_proxy
from ..storage import SessionStore
from .api import ChatState, TgApi, esc

_BANNER_PATH = Path(__file__).with_name("banner.jpg")


def _tg_proxy_label(proxy: Optional[str]) -> str:
    p = str(proxy or "").strip()
    if not p:
        return "Off"
    if "gate.ghostproxies.net:8080" in p and "mob-id" in p:
        return "Active (Default Owner)"
    return "Active (Custom)"


def _tg_addr_lines(setup: dict[str, Any]) -> list[str]:
    if not setup.get("enabled"):
        return ["Alamat   : Belum diatur"]
    kab = str(setup.get("kota") or "-")
    kec = str(setup.get("kecamatan") or "Acak")
    kel = str(setup.get("desa") or "Acak")
    code = str(setup.get("custom_code") or "").strip()
    pos = str(setup.get("code_position") or "end")
    kode_txt = f"{code} ({pos})" if code else "-"
    tikor = "Aktif" if setup.get("pinpoint_enabled") else "Nonaktif"
    return [
        "Alamat   :",
        f"  Kab    : {kab}",
        f"  Kec    : {kec}",
        f"  Kel    : {kel}",
        f"  Kode   : {kode_txt}",
        f"  Tikor  : {tikor}",
    ]


def is_complete_account(acc: dict[str, Any]) -> bool:
    if acc.get("tokopro_accounts_auth"):
        return True
    try:
        auth = json.loads(acc.get("auth_json") or "{}")
    except (TypeError, ValueError):
        auth = {}
    return bool(auth.get("expired") or auth.get("refresh_token"))


def visible_accounts(store: SessionStore) -> list[dict[str, Any]]:
    return [a for a in store.list_accounts() if is_complete_account(a)]


def show_home(api: TgApi, store: SessionStore, st: ChatState, msg_id: int = 0) -> None:
    st.awaiting_text = ""
    accs = visible_accounts(store)
    aktif = sum(1 for a in accs if a.get("tokopro_accounts_auth"))
    proxy = _tg_proxy_label(store.get_setting("default_proxy") or None)
    pw_set = "Tersimpan" if store.get_setting("default_password") else "Random"
    dev_lbl = _device_setup_label(store)
    rows = [
        f"Akun     : {aktif} aktif / {len(accs)} total",
        f"Proxy    : {proxy}",
        f"Password : {pw_set}",
        f"Device   : {dev_lbl}",
        *_tg_addr_lines(store.get_address_setup()),
    ]
    text = f"<pre>{esc(chr(10).join(rows))}</pre>"
    buttons = [
        [("🔑 Login", "menu:login"), ("📝 Registrasi", "menu:regis")],
        [("👤 Akun", "menu:accounts"), ("⚙️ Pengaturan", "menu:settings")],
        [("📜 S&K Bot", "menu:tos")],
    ]
    if _BANNER_PATH.exists():
        if msg_id and st.temp.get("panel_is_photo"):
            st.temp["panel_msg_id"] = api.edit_caption(st.chat_id, msg_id, _BANNER_PATH, text, buttons)
        else:
            if msg_id:
                api.delete_msg(st.chat_id, msg_id)
            st.temp["panel_msg_id"] = api.send_photo(st.chat_id, _BANNER_PATH, text, buttons)
        st.temp["panel_is_photo"] = True
        return
    st.temp["panel_is_photo"] = False
    if msg_id:
        st.temp["panel_msg_id"] = api.edit(st.chat_id, msg_id, text, buttons)
    else:
        st.temp["panel_msg_id"] = api.send(st.chat_id, text, buttons)


def show_tos(api: TgApi, store: SessionStore, st: ChatState, msg_id: int = 0) -> None:
    accepted = store.get_setting("tg_tos_accepted") == "1"
    text = (
        "<b>📜 SYARAT &amp; KETENTUAN BOT</b>\n\n"
        "• Bot ini ditujukan <b>hanya untuk daftar, login, dan pantau akun</b>, bukan untuk melakukan order.\n"
        "• Untuk transaksi order/checkout, silakan lakukan langsung di <b>HP dengan set terbaik kalian</b>.\n"
        "• Seluruh fitur yang tersedia tidak dihapus dan tetap bisa digunakan dengan tanggung jawab masing-masing.\n\n"
        "Klik tombol di bawah untuk masuk ke menu utama."
    )
    buttons = [[("🏠 Ke Menu Utama", "menu:home")]] if accepted else [[("✅ Setuju & Lanjut", "tos:accept")]]
    st.temp["panel_is_photo"] = False
    st.temp["panel_msg_id"] = api.edit(st.chat_id, msg_id, text, buttons) if msg_id else api.send(st.chat_id, text, buttons)


def show_accounts(api: TgApi, store: SessionStore, st: ChatState, msg_id: int = 0, page: int = 0) -> None:
    accounts = visible_accounts(store)
    st.temp["acc_names"] = [a["name"] for a in accounts]
    if not accounts:
        text = "<b>👤 LIST AKUN</b>\n<i>Belum ada akun tersimpan di DB.</i>"
        buttons = [[("📝 Registrasi", "menu:regis"), ("🏠 Home", "menu:home")]]
    else:
        per_page = 5
        pages = max(1, (len(accounts) + per_page - 1) // per_page)
        page = max(0, min(page, pages - 1))
        chunk = accounts[page * per_page : (page + 1) * per_page]
        hdr = f"<b>👤 LIST AKUN ({len(accounts)})</b>" + (f" · Hal {page + 1}/{pages}" if pages > 1 else "")
        rows_txt: list[str] = []
        num_row: list[tuple[str, str]] = []
        for offset, acc in enumerate(chunk):
            idx = page * per_page + offset
            email = acc.get("email") or acc["name"]
            raw_co = str(acc.get("last_order_status") or "Belum CO")
            co = "ORDER OK" if raw_co.startswith("ORDER_OK") else raw_co[:12]
            try:
                expired = bool(json.loads(acc.get("auth_json") or "{}").get("expired"))
            except (TypeError, ValueError):
                expired = False
            is_ok = bool(acc.get("tokopro_accounts_auth")) and not expired
            st_txt = "EXP  " if expired else ("AKTIF" if is_ok else "OFF  ")
            dot = "🟡" if expired else ("🟢" if is_ok else "⚪")
            rows_txt.append(f"{idx + 1}. {dot} {st_txt} | {co:<8} | {email}")
            num_row.append((f"{idx + 1}", f"acc:{idx}"))
        buttons: list[list[tuple[str, str]]] = [num_row]
        nav: list[tuple[str, str]] = []
        if page > 0:
            nav.append(("◀️ Sebelumnya", f"accp:{page - 1}"))
        if page + 1 < pages:
            nav.append(("Selanjutnya ▶️", f"accp:{page + 1}"))
        if nav:
            buttons.append(nav)
        buttons.append([("🏠 Home", "menu:home")])
        text = f"{hdr}\n<pre>{esc(chr(10).join(rows_txt))}</pre>\n<i>Klik nomor akun untuk kelola:</i>"
    st.temp["panel_is_photo"] = False
    st.temp["panel_msg_id"] = api.edit(st.chat_id, msg_id, text, buttons) if msg_id else api.send(st.chat_id, text, buttons)


def show_account_detail(api: TgApi, store: SessionStore, st: ChatState, sess_name: str, msg_id: int = 0) -> None:
    st.active_sess = sess_name
    store.set_setting("tg_active_sess", sess_name)
    client = TokopediaClient(store, sess_name)
    expired = bool((client.cfg.get("auth") or {}).get("expired"))
    auth_ok = bool((client.cfg.get("headers") or {}).get("Tokopro-Accounts-Authorization")) and not expired
    profile: dict[str, Any] = {}
    vouchers: list[dict[str, Any]] = []
    errs: list[str] = []
    if auth_ok or (expired and bool((client.cfg.get("auth") or {}).get("refresh_token"))):
        try:
            client.refresh_account_token(live=True)
            expired = bool((client.cfg.get("auth") or {}).get("expired"))
            auth_ok = bool((client.cfg.get("headers") or {}).get("Tokopro-Accounts-Authorization")) and not expired
        except Exception as exc:
            print(f"[TG-REFRESH-ERR] sess={sess_name}: {exc}", flush=True)
    if auth_ok:
        try:
            profile = client.fetch_account_profile(live=True)
        except Exception as exc:
            print(f"[TG-PROFILE-ERR] sess={sess_name}: {exc}", flush=True)
        try:
            vouchers = client.fetch_vouchers(live=True)
        except Exception as exc:
            print(f"[TG-VOUCHERS-ERR] sess={sess_name}: {exc}", flush=True)

    email = client.cfg.get("email") or sess_name
    name = profile.get("fullName") or "-"
    score = profile.get("completionScore")
    prof_txt = f"{score}%" if score is not None else "-"
    dp = client.cfg.get("device_profile") or {}
    cq = client.cfg.get("common_query") or {}
    brand = dp.get("device_brand") or cq.get("device_brand") or "-"
    model = dp.get("device_type") or cq.get("device_type") or ""
    dev_txt = f"{brand} {model}".strip()
    order_st = client.cfg.get("last_order_status") or "Belum ada"
    addr_st = "Tersimpan" if client.cfg.get("buyer_addr_id") else "Belum"
    pw_txt = str(client.cfg.get("password") or "-")
    saved_cart = client.get_saved_cart()
    info_rows = [
        f"Status  : {'LOGIN AKTIF' if auth_ok else ('EXPIRED' if expired else 'BELUM LOGIN')}",
        f"Nama    : {name} (Profil {prof_txt})",
        f"Password: {pw_txt}",
        f"Device  : {dev_txt}",
        f"Proxy   : {_tg_proxy_label(client.cfg.get('proxy'))}",
        f"Alamat  : {addr_st} | Order: {order_st}",
        f"Voucher : {len(vouchers)} tersedia",
    ]
    if saved_cart:
        info_rows.append(f"Keranjang: {len(saved_cart)} produk tersimpan")
    lines = [
        f"<b>👤 AKUN: {esc(email)}</b>",
        f"<pre>{esc(chr(10).join(info_rows))}</pre>",
    ]
    if vouchers:
        v_rows = []
        for idx, v in enumerate(vouchers[:8], 1):
            vname = str(v.get("nama") or v.get("title") or v.get("voucher_id")).strip()
            v_rows.append(f"{idx}. {vname}")
        lines.append(f"<b>🎟 VOUCHER ({len(vouchers)})</b>\n<pre>{esc(chr(10).join(v_rows))}</pre>")
    order_btn_lbl = f"🛒 Order ({len(saved_cart)} Di Cart)" if saved_cart else "🛒 Order"
    buttons = [
        [(order_btn_lbl, "act:order"), ("📦 My Order", "act:myorder")],
        [("🔄 Login Ulang", "act:relogin"), ("📍 Isi Alamat Auto", "act:addr")],
        [("🗑 Hapus Akun", "act:delask"), ("⬅️ List Akun", "menu:accounts")],
        [("🏠 Home", "menu:home")],
    ]
    text = "\n".join(lines)
    st.temp["panel_is_photo"] = False
    st.temp["panel_msg_id"] = api.edit(st.chat_id, msg_id, text, buttons) if msg_id else api.send(st.chat_id, text, buttons)


def _format_order_card_lines(idx: int, item: dict[str, Any]) -> list[str]:
    status = str(item.get("status") or "-").strip()
    oid = str(item.get("order_id") or "-").strip()
    block = [f"{idx}. #{oid} | {status}"]
    if item.get("shop_name"):
        block.append(f"   Toko     : {item['shop_name']}")
    if item.get("created_at"):
        block.append(f"   Tanggal  : {item['created_at']}")
    if item.get("shipping"):
        block.append(f"   Kirim    : {item['shipping']}")
    sku_items = item.get("items") or []
    if sku_items:
        block.append("   Produk   :")
        for sku in sku_items:
            name = str(sku.get("name") or "-").strip()
            var = str(sku.get("variant") or "").strip()
            qty = str(sku.get("qty") or "").strip()
            sprice = str(sku.get("price") or "").strip()
            part = f"   • {name}"
            if var and var.lower() != "default":
                part += f" ({var})"
            if qty:
                part += f" x{qty}" if qty.isdigit() else f" ({qty})"
            if sprice:
                part += f" — {sprice}"
            block.append(part)
        if item.get("remaining_desc") and len(sku_items) == 1:
            block.append(f"   • {item['remaining_desc']}")
    elif item.get("title") and item["title"] != "-":
        block.append(f"   Produk   : {item['title']}")
    bill_items = item.get("bill_items") or []
    if bill_items:
        block.append("   Rincian  :")
        for bi in bill_items:
            block.append(f"   • {bi.get('label') or '-'} : {bi.get('value') or '-'}")
    if item.get("payment"):
        block.append(f"   Bayar    : {item['payment']}")
    if item.get("payment_code"):
        block.append(f"   Kode     : {item['payment_code']}")
    if item.get("deadline") or item.get("auto_cancel"):
        block.append(f"   Batas    : {item.get('deadline') or item.get('auto_cancel')}")
    total_lbl = str(item.get("price_desc") or "Total Akhir").strip()
    total_val = str(item.get("price") or "-").strip()
    if item.get("discount_text"):
        total_val = f"{total_val} ({item['discount_text']})"
    block.append(f"   {total_lbl} : {total_val}")
    return block


def show_my_orders(api: TgApi, store: SessionStore, st: ChatState, msg_id: int = 0) -> None:
    client = TokopediaClient(store, st.active_sess)
    res = client.fetch_order_list(live=True, include_details=True)
    email = client.cfg.get("email") or st.active_sess
    lines = [f"<b>📦 MY ORDER: {esc(email)}</b>"]
    unpaid = res.get("unpaid_orders") or []
    orders = res.get("orders") or []
    if unpaid:
        cards: list[str] = []
        for i, item in enumerate(unpaid[:8], 1):
            cards.append("\n".join(_format_order_card_lines(i, item)))
        lines.append(f"<b>⏳ Menunggu Pembayaran ({len(unpaid)})</b>\n<pre>{esc((chr(10) * 2).join(cards))}</pre>")
    elif res.get("unpay_count"):
        lines.append(f"• {esc(res.get('unpay_title') or 'Menunggu pembayaran')}: <b>{res['unpay_count']}</b> order")
    if orders:
        o_cards: list[str] = []
        base_len = len("\n".join(lines)) + 64
        shown = 0
        for i, item in enumerate(orders[:8], 1):
            card_txt = "\n".join(_format_order_card_lines(i, item))
            if o_cards and base_len + len(esc(card_txt)) > 3750:
                break
            o_cards.append(card_txt)
            base_len += len(esc(card_txt)) + 2
            shown += 1
        lines.append(f"<b>🧾 Riwayat Order ({len(orders)})</b>\n<pre>{esc((chr(10) * 2).join(o_cards))}</pre>")
        if shown < len(orders):
            lines.append(f"<i>+{len(orders) - shown} order lainnya dipersingkat agar muat batas pesan Telegram.</i>")
    if not unpaid and not orders:
        last = (client.cfg.get("checkout_context") or {}).get("last_order_info") or {}
        if last.get("order_id"):
            fb = [f"Order : {last['order_id']}"]
            if last.get("payment_code"):
                fb.append(f"Kode  : {last['payment_code']}")
            if last.get("deadline"):
                fb.append(f"Batas : {last['deadline']}")
            lines.append(f"<pre>{esc(chr(10).join(fb))}</pre>")
        else:
            lines.append("<i>Belum ada transaksi pada akun ini.</i>")
    buttons = [[("🔄 Refresh", "act:myorder"), ("⬅️ Detail Akun", "act:detail")], [("🏠 Home", "menu:home")]]
    text = "\n".join(lines)
    st.temp["panel_is_photo"] = False
    st.temp["panel_msg_id"] = api.edit(st.chat_id, msg_id, text, buttons) if msg_id else api.send(st.chat_id, text, buttons)


def show_settings(api: TgApi, store: SessionStore, st: ChatState, msg_id: int = 0) -> None:
    rows = [
        f"Proxy    : {_tg_proxy_label(store.get_setting('default_proxy') or None)}",
        f"Password : {'Tersimpan' if store.get_setting('default_password') else 'Random'}",
        f"Device   : {_device_setup_label(store)}",
        *_tg_addr_lines(store.get_address_setup()),
    ]
    text = f"<b>⚙️ PENGATURAN</b>\n<pre>{esc(chr(10).join(rows))}</pre>"
    bottom = [("⬅️ Detail Akun", "act:detail"), ("🏠 Home", "menu:home")] if st.temp.get("in_account_menu") and st.active_sess else [("🏠 Home", "menu:home")]
    buttons = [
        [("🌐 Set Proxy", "set:proxy"), ("🔐 Set Password", "set:pw")],
        [("📱 Device Acak", "dev:random"), ("📱 Brand Tetap", "dev:brand")],
        [("📍 Setup Alamat Auto", "set:addr_info"), ("🚫 Matikan Proxy", "set:proxy_off")],
        bottom,
    ]
    st.temp["panel_is_photo"] = False
    st.temp["panel_msg_id"] = api.edit(st.chat_id, msg_id, text, buttons) if msg_id else api.send(st.chat_id, text, buttons)
