"""Telegram interactive multi-product cart and checkout worker."""

from __future__ import annotations

from typing import Any, Optional

from ..client import FlowStepError, TokopediaClient
from ..storage import SessionStore
from .api import ChatState, FlowPurgedError, TgApi, esc, is_proxy_error, mask_user_error
from .flows import _assert_worker_active, _panel, ensure_tg_address
from .menus import show_account_detail


class _BackToCart(Exception):
    """Internal control flow signal to return to cart summary without losing items."""


def _ask_order_step(
    api: TgApi,
    st: ChatState,
    kind: str,
    text: str,
    buttons: list[list[tuple[str, str]]],
) -> Any:
    _assert_worker_active(st)
    ev = st.begin_wait(kind)
    _panel(api, st, text, buttons)
    ev.wait()
    if st.wait_result == "__PURGE__":
        raise FlowPurgedError()
    _assert_worker_active(st)
    return st.wait_result


def _format_cart_text(cart_items: list[dict[str, Any]], banner: str = "") -> str:
    hdr = banner or f"<b>🛒 KERANJANG AKUN ({len(cart_items)} produk)</b>"
    rows: list[str] = []
    for idx, it in enumerate(cart_items, 1):
        name = str(it.get("label") or f"Produk {it.get('pid')}").strip()
        qty = int(it.get("count") or 1)
        price = str(it.get("price_str") or "").strip()
        cid = str(it.get("cart_item_id") or "-")
        line = f"{idx}. {name} x{qty}"
        if price:
            line += f" ({price})"
        line += f" [{cid}]"
        rows.append(line)
    return f"{hdr}\n<pre>{esc(chr(10).join(rows))}</pre>"


def _add_single_product(
    api: TgApi,
    st: ChatState,
    client: TokopediaClient,
    link: str,
    has_cart: bool,
) -> Optional[dict[str, Any]]:
    back_label = "⬅️ Kembali ke Keranjang" if has_cart else "⬅️ Kembali ke Akun"
    _panel(api, st, "🔍 Mengambil detail produk & variasi...\n<i>Mohon tunggu, jangan chat/spam klik.</i>")
    info = client.inspect_pdp(link, live=True)
    skus = info.get("skus") or []
    if len(skus) > 1:
        btns: list[list[tuple[str, str]]] = []
        lines = ["<b>📦 PILIH VARIASI PRODUK</b>"]
        for i, s in enumerate(skus[:16]):
            st_txt = f"stok={s['stock']}" if s["stock"] > 0 else "HABIS"
            lines.append(f"{i + 1}. {esc(s['label'])} | {esc(s.get('price_str') or '-')} | {st_txt}")
            btns.append([(f"{i + 1}. {s['label'][:24]} ({st_txt})", f"btn:sku_{i}")])
        btns.append([(back_label, "btn:back")])
        picked = str(_ask_order_step(api, st, "btn", "\n".join(lines), btns))
        if picked in ("__CANCEL__", "back") or not picked.startswith("sku_"):
            return None
        idx = int(picked.split("_")[1])
        sku_id = str(skus[idx]["sku_id"])
        if sku_id != str(info["sku_id"]):
            info = client.inspect_pdp(link, sku_id=sku_id, live=True)
    qty_ans = str(_ask_order_step(
        api, st, "text",
        "🔢 Masukkan <b>jumlah</b> produk (atau klik tombol):",
        [[("1️⃣ Jumlah = 1", "btn:1"), ("2️⃣ Jumlah = 2", "btn:2")], [(back_label, "btn:back")]],
    ))
    if qty_ans in ("__CANCEL__", "back"):
        return None
    count = int(qty_ans) if qty_ans.isdigit() and int(qty_ans) > 0 else 1
    return client.add_to_cart(info, count=count, live=True)


def _run_checkout(
    api: TgApi,
    st: ChatState,
    client: TokopediaClient,
    cart_items: list[dict[str, Any]],
) -> int:
    def _choose_pm(pms: list[dict[str, Any]]) -> dict[str, Any]:
        btns = [[(f"{i + 1}. {m['display_name'][:28]}", f"btn:pm_{i}")] for i, m in enumerate(pms[:16])]
        btns.append([("⬅️ Kembali ke Keranjang", "btn:back")])
        ans = str(_ask_order_step(api, st, "btn", "<b>💳 PILIH METODE PEMBAYARAN</b>", btns))
        if ans in ("__CANCEL__", "back") or not ans.startswith("pm_"):
            raise _BackToCart()
        return pms[int(ans.split("_")[1])]["payload"]

    def _choose_voucher(vouchers: list[dict[str, Any]]) -> Optional[list[dict[str, Any]]]:
        usable = [v for v in vouchers if v.get("selectable", True)]
        if not usable:
            _panel(api, st, "ℹ️ Tidak ada voucher berlaku untuk produk ini; lanjut tanpa voucher.")
            return None
        vouchers, selected = usable, set()
        while True:
            lines = ["<b>🎟 PILIH VOUCHER (klik untuk toggle)</b>"]
            btns: list[list[tuple[str, str]]] = []
            for i, v in enumerate(vouchers[:12]):
                mark = "✅" if i in selected else "⬜"
                title = v.get("nama") or v.get("title") or v.get("voucher_id")
                lines.append(f"{mark} {i + 1}. {esc(title)}")
                btns.append([(f"{mark} {i + 1}. {str(title)[:26]}", f"btn:vt_{i}")])
            next_lbl = f"➡️ Lanjut ({len(selected)} Voucher)" if selected else "➡️ Lanjut Tanpa Voucher"
            btns.append([(next_lbl, "btn:vdone"), ("⬅️ Kembali ke Keranjang", "btn:back")])
            ans = str(_ask_order_step(api, st, "btn", "\n".join(lines), btns))
            if ans in ("__CANCEL__", "back"):
                raise _BackToCart()
            if ans == "vdone":
                break
            if ans.startswith("vt_"):
                selected.symmetric_difference_update({int(ans.split("_")[1])})
        if not selected:
            return None
        out = []
        for idx in sorted(selected):
            v = vouchers[idx]
            if v.get("claim_user_type") is None or v.get("cost_type") is None:
                continue
            out.append({
                "voucher_id": v["voucher_id"],
                "voucher_type_id": v["voucher_type_id"],
                "claim_user_type": v["claim_user_type"],
                "cost_type": v["cost_type"],
            })
        return out or None

    confirm_calls = [0]

    def _confirm(summary: dict[str, Any]) -> bool:
        confirm_calls[0] += 1
        v_cnt = len(summary.get("applied_vouchers") or [])
        hdr = "<b>⚠️ VOUCHER TIDAK BERLAKU — CO TANPA VOUCHER?</b>" if confirm_calls[0] > 1 else "<b>🧾 RINGKASAN SEBELUM CO</b>"
        rows: list[str] = []
        rec = str(summary.get("recipient") or "").strip()
        if rec and rec != "-":
            rows.append(f"Penerima  : {rec} | {summary.get('phone') or '-'}")
        rows.append(f"Pembayaran: {summary.get('payment_name') or '-'}")
        rows.append(f"Voucher   : {v_cnt} terpasang" if v_cnt else "Voucher   : Tanpa voucher")
        for it in summary.get("bill_items") or []:
            rows.append(f"{it['name']}: {it['price']}")
        rows.append(f"TOTAL BAYAR: {summary.get('total') or '-'}")
        ok_lbl = "✅ CO Tanpa Voucher" if (confirm_calls[0] > 1 or not v_cnt) else f"✅ CO ({v_cnt} Voucher)"
        ans = str(_ask_order_step(
            api, st, "btn",
            f"{hdr}\n<pre>{esc(chr(10).join(rows))}</pre>",
            [[(ok_lbl, "btn:yes"), ("⬅️ Kembali ke Keranjang", "btn:back")]],
        ))
        return ans == "yes"

    _panel(api, st, "⏳ Memproses bill & checkout...\n<i>Mohon tunggu, jangan chat/spam klik.</i>")
    return client.checkout_cart_items(
        cart_items, choose_voucher=_choose_voucher, choose_payment=_choose_pm, confirm_order=_confirm, live=True,
    )


def run_order_worker(api: TgApi, store: SessionStore, st: ChatState, first_link: str = "") -> None:
    client = TokopediaClient(store, st.active_sess)
    if not client.cfg.get("buyer_addr_id"):
        _panel(api, st, "📍 Mengisi alamat otomatis sebelum ambil produk...\n<i>Mohon tunggu, jangan chat/spam klik.</i>")
    ensure_tg_address(client)
    cart_items = client.get_saved_cart()
    banner = ""

    if first_link:
        added = _add_single_product(api, st, client, first_link, bool(cart_items))
        cart_items = client.get_saved_cart()
        if added is None:
            if not cart_items:
                show_account_detail(api, store, st, st.active_sess, msg_id=int(st.temp.get("panel_msg_id") or 0))
                return
        else:
            banner = f"✅ Masuk keranjang (<code>{esc(added['cart_item_id'])}</code>, total {len(cart_items)} produk)."

    while True:
        cart_items = client.get_saved_cart()
        if not cart_items:
            link_raw = str(_ask_order_step(
                api, st, "text",
                "🛒 Paste <b>link produk / product_id</b>:",
                [[("⬅️ Kembali ke Akun", "btn:back_acc")]],
            ))
            if link_raw in ("__CANCEL__", "back_acc"):
                show_account_detail(api, store, st, st.active_sess, msg_id=int(st.temp.get("panel_msg_id") or 0))
                return
            added = _add_single_product(api, st, client, link_raw, False)
            cart_items = client.get_saved_cart()
            if added is None and not cart_items:
                show_account_detail(api, store, st, st.active_sess, msg_id=int(st.temp.get("panel_msg_id") or 0))
                return
            banner = f"✅ Masuk keranjang (<code>{esc(added['cart_item_id'])}</code>, total {len(cart_items)} produk)." if added else ""
            continue

        act = str(_ask_order_step(
            api, st, "btn",
            _format_cart_text(cart_items, banner),
            [
                [("➕ Tambah Produk", "btn:more"), (f"💳 Checkout ({len(cart_items)})", "btn:co")],
                [("🗑 Kosongkan", "btn:clear"), ("⬅️ Kembali ke Akun", "btn:back_acc")],
            ],
        ))
        banner = ""
        if act in ("__CANCEL__", "back_acc"):
            show_account_detail(api, store, st, st.active_sess, msg_id=int(st.temp.get("panel_msg_id") or 0))
            return
        if act == "clear":
            client.clear_saved_cart()
            continue
        if act == "more":
            link_next = str(_ask_order_step(
                api, st, "text",
                "🔗 Paste <b>link produk berikutnya</b>:",
                [[("⬅️ Kembali ke Keranjang", "btn:back")]],
            ))
            if link_next in ("__CANCEL__", "back"):
                continue
            try:
                added = _add_single_product(api, st, client, link_next, True)
            except FlowStepError as exc:
                if is_proxy_error(exc):
                    _panel(api, st, f"{mask_user_error(exc)}\n\n<i>Keranjang tetap aman ({len(cart_items)} produk).</i>", [[("🌐 Pasang Proxy Sendiri", "set:proxy")], [("🛒 Buka Keranjang", "act:order"), ("⬅️ Kembali ke Akun", "act:detail")]])
                    return
                _ask_order_step(
                    api, st, "btn",
                    f"{mask_user_error(exc)}\n\n<i>Produk sebelumnya tetap aman di keranjang.</i>",
                    [[("⬅️ Kembali ke Keranjang", "btn:back")]],
                )
                continue
            cart_items = client.get_saved_cart()
            if added:
                banner = f"✅ Masuk keranjang (<code>{esc(added['cart_item_id'])}</code>, total {len(cart_items)} produk)."
            continue
        if act == "co":
            try:
                rc = _run_checkout(api, st, client, cart_items)
            except _BackToCart:
                banner = f"ℹ️ Kembali ke keranjang ({len(cart_items)} produk tetap tersimpan)."
                continue
            if rc == 2:
                banner = f"ℹ️ Checkout dibatalkan; {len(cart_items)} produk tetap tersimpan di keranjang."
                continue
            if rc in (0, 1):
                oi = (client.cfg.get("checkout_context") or {}).get("last_order_info") or {}
                rows_o = [f"{lbl:<11}: {esc(oi[k])}" for lbl, k in (("Order ID", "order_id"), ("Combo ID", "combo_id"), ("Kode Bayar", "payment_code"), ("Batas Bayar", "deadline")) if oi.get(k)]
                msg = ["🎉 <b>Order berhasil dibuat!</b>", "<pre>", *rows_o, "</pre>"]
                _panel(api, st, "\n".join(msg), [[("📦 My Order", "act:myorder"), ("🏠 Home", "menu:home")]])
            else:
                _panel(api, st, "⚠️ Proses order gagal diselesaikan. Keranjang tetap tersimpan.", [[("🛒 Buka Keranjang", "act:order"), ("⬅️ Kembali ke Akun", "act:detail")]])
            return
