"""Interactive order flow: immediate PDP variation fetch, multi-product cart, and checkout."""

from __future__ import annotations

from typing import Any, Callable, Optional

from ..client import TokopediaClient
from ..flows import format_voucher_grid_2x2
from .ui import _ask, _info, _ok, _option, _selected


def _choose_voucher_cb(vouchers: list[dict[str, Any]]) -> Optional[list[dict[str, Any]]]:
    if not vouchers:
        print("\nTidak ada voucher tersedia untuk checkout ini (lanjut tanpa voucher).")
        return None
    print("\n--- PILIH VOUCHER ---\n")
    print(format_voucher_grid_2x2(vouchers))
    pick = _ask("Pilih nomor voucher (pisah koma jika >1, Enter = tanpa voucher)", "")
    if not pick:
        return None
    chosen: list[dict[str, Any]] = []
    for tok in pick.split(","):
        tok = tok.strip()
        if tok.isdigit() and 1 <= int(tok) <= len(vouchers):
            voucher = vouchers[int(tok) - 1]
            if voucher.get("claim_user_type") is None or voucher.get("cost_type") is None:
                raise ValueError(f"Metadata voucher {voucher.get('voucher_id') or '?'} tidak lengkap.")
            chosen.append({
                "voucher_id": voucher["voucher_id"],
                "voucher_type_id": voucher["voucher_type_id"],
                "claim_user_type": voucher["claim_user_type"],
                "cost_type": voucher["cost_type"],
            })
    if chosen:
        _selected(", ".join(str(item["voucher_id"]) for item in chosen))
    return chosen or None


def _choose_sku_cb(skus: list[dict[str, Any]]) -> Optional[str]:
    print("\n--- PILIH VARIASI PRODUK ---\n")
    for i, s in enumerate(skus, 1):
        stock_txt = f"stok={s['stock']}" if s["stock"] > 0 else "HABIS"
        price_txt = f" | {s['price_str']}" if s.get("price_str") else ""
        print(_option(str(i), f"{s['label']}{price_txt} | {stock_txt}"))
    pick = _ask("Pilih nomor variasi (Enter = default pertama)", "")
    if pick.isdigit() and 1 <= int(pick) <= len(skus):
        picked = skus[int(pick) - 1]
        _selected(f"{picked['label']} ({picked['sku_id']})")
        return str(picked["sku_id"])
    return None


def _choose_payment_cb(pms: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
    print("\n--- PILIH METODE PEMBAYARAN ---\n")
    for i, m in enumerate(pms, 1):
        print(_option(str(i), f"{m['display_name']} ({m['payment_method_id']})"))
    pick = _ask("Pilih nomor metode pembayaran", "1")
    idx = int(pick) if pick.isdigit() and 1 <= int(pick) <= len(pms) else 1
    _selected(str(pms[idx - 1]["display_name"]))
    return pms[idx - 1]["payload"]


def _confirm_order_cb(summary: dict[str, Any]) -> bool:
    print("\n+ RINGKASAN SEBELUM CO ----------------------------------------------+")
    if summary.get("recipient") or summary.get("address"):
        print(f"| Penerima   : {summary.get('recipient') or '-'} | {summary.get('phone') or '-'}")
        if summary.get("address"):
            print(f"| Alamat     : {summary['address']}")
    print(f"| Pembayaran : {summary.get('payment_name') or '-'}")
    sel = summary.get("selected_vouchers") or []
    applied = summary.get("applied_vouchers") or []
    sel_ids = {str(v.get("voucher_id") or v.get("voucher_type_id") or "") for v in sel}
    c_name = summary.get("coupon_name") or ""
    c_id = summary.get("coupon_id") or ""
    if applied:
        print(f"| Voucher    : TERPASANG ({len(applied)} voucher)")
        for v in applied:
            vid = str(v.get("voucher_id") or "-")
            vtid = str(v.get("voucher_type_id") or "-")
            tag = "dipilih" if (vid in sel_ids or vtid in sel_ids) else "otomatis"
            label = str(v.get("discount_text") or v.get("cost_type_text") or "Promo").replace("\xa0", " ")
            thr = str(v.get("threshold_text") or "").strip()
            extra = f" ({thr})" if thr else ""
            print(f"|   - [{tag}] {label}{extra} | id={vid} | type={vtid}")
    elif sel or c_name or c_id:
        v_desc = c_name or ", ".join(str(v.get("voucher_id") or v.get("voucher_type_id") or "") for v in sel)
        print(f"| Voucher    : TERPASANG ({v_desc}) | id={c_id or '-'}")
    else:
        print("| Voucher    : TIDAK ADA VOUCHER DIPILIH (hanya promo otomatis jika ada)")
    print("+--------------------------------------------------------------------+")
    for item in summary.get("bill_items") or []:
        print(f"  {item['name']:<34} {item['price']:>18}")
        for sub in item.get("sub_items") or []:
            print(f"    - {sub['name']:<30} {sub['price']:>18}")
    print("+--------------------------------------------------------------------+")
    print(f"  {'TOTAL BAYAR':<34} {summary.get('total') or '-':>18}")
    print("+--------------------------------------------------------------------+")
    ans = _ask("Lanjut buat order (CO)? [Y/n]", "Y").strip().lower()
    return ans in ("", "y", "yes", "ya")


def run_order_flow(client: TokopediaClient, ensure_address_fn: Callable[[TokopediaClient], None]) -> None:
    ensure_address_fn(client)
    cart_items = client.get_saved_cart()
    if cart_items:
        _info(f"Keranjang masih menyimpan {len(cart_items)} produk:")
        for i, it in enumerate(cart_items, 1):
            print(f"  {i}. {it.get('label') or it.get('pid')} x{it.get('count', 1)} [{it.get('cart_item_id') or '-'}]")
        print(_option("1", "Tambah produk lain ke keranjang"))
        print(_option("2", f"Lanjut checkout ({len(cart_items)} produk)"))
        print(_option("3", "Kosongkan keranjang"))
        print(_option("0", "Kembali (keranjang tetap tersimpan)"))
        first_act = _ask("Pilih aksi [0-3]", "2").strip()
        if first_act == "0":
            return
        if first_act == "3":
            client.clear_saved_cart()
            cart_items = []
        if first_act == "2" and cart_items:
            _do_checkout(client, cart_items)
            return

    while True:
        link = _ask("Paste link produk / product_id (Enter/0 = kembali)")
        if not link or link.strip().lower() in ("0", "back", "cancel", "batal", "kembali"):
            return
        _info("Mengambil detail produk & variasi...")
        info = client.inspect_pdp(link, live=True)
        skus = info.get("skus") or []
        if len(skus) > 1:
            picked = _choose_sku_cb(skus)
            if picked and picked != str(info["sku_id"]):
                info = client.inspect_pdp(link, sku_id=picked, live=True)
        elif len(skus) == 1:
            s0 = skus[0]
            _info(f"Variasi tunggal: {s0['label']} | {s0.get('price_str') or '-'} | stok={s0['stock']}")
        cnt_s = _ask("Jumlah (0/batal = kembali)", "1").strip().lower()
        if cnt_s in ("0", "back", "cancel", "batal", "kembali"):
            continue
        count = int(cnt_s) if cnt_s.isdigit() and int(cnt_s) > 0 else 1
        added = client.add_to_cart(info, count=count, live=True)
        cart_items = client.get_saved_cart()
        _ok(f"Masuk keranjang (cart_item_id={added['cart_item_id']}, total={len(cart_items)} produk).")
        print(_option("1", "Tambah produk lain ke keranjang"))
        print(_option("2", f"Lanjut checkout ({len(cart_items)} produk)"))
        print(_option("3", "Kosongkan keranjang"))
        print(_option("0", "Kembali (keranjang tetap tersimpan)"))
        act = _ask("Pilih aksi [0-3]", "2").strip()
        if act == "1":
            continue
        if act == "3":
            client.clear_saved_cart()
            cart_items = []
            continue
        if act == "0":
            return
        break
    if cart_items:
        _do_checkout(client, cart_items)


def _do_checkout(client: TokopediaClient, cart_items: list[dict[str, Any]]) -> None:
    result = client.checkout_cart_items(
        cart_items,
        choose_voucher=_choose_voucher_cb,
        choose_payment=_choose_payment_cb,
        confirm_order=_confirm_order_cb,
        live=True,
    )
    if result in (0, 1):
        info = (client.cfg.get("checkout_context") or {}).get("last_order_info") or {}
        print("\n[DONE] Order berhasil dibuat.")
        for label, key in (("Order ID", "order_id"), ("Combo ID", "combo_id"), ("Kode Bayar", "payment_code"), ("Batas Bayar", "deadline")):
            if info.get(key):
                print(f"  {label:<11}: {info[key]}")
    elif result == 2:
        _info("Checkout dibatalkan sebelum buat order (keranjang tetap tersimpan).")
