"""Interactive Telegram wizard matching CLI _configure_address_setup."""

from __future__ import annotations

from typing import Any

from ..addressing import (
    address_setup_label,
    auto_offline_address_setup,
    normalize_address_setup,
)
from ..client import FlowStepError, TokopediaClient
from ..storage import SessionStore
from .api import ChatState, TgApi, esc
from .flows import _wait_for_choice
from .menus import show_settings

_PAGE_SIZE = 16


def _pick_from_list(
    api: TgApi,
    st: ChatState,
    title: str,
    names: list[str],
    allow_random: bool = False,
    allow_offline: bool = False,
) -> str:
    filtered = list(names)
    page = 0
    while True:
        total = len(filtered)
        pages = max(1, (total + _PAGE_SIZE - 1) // _PAGE_SIZE)
        page = max(0, min(page, pages - 1))
        chunk = filtered[page * _PAGE_SIZE : (page + 1) * _PAGE_SIZE]
        buttons: list[list[tuple[str, str]]] = []
        if allow_offline:
            buttons.append([("🎲 Acak Provinsi & Kota (Offline)", "btn:__OFFLINE__")])
        if allow_random:
            buttons.append([(f"🎲 Acak {title}", "btn:__RANDOM__")])
        row: list[tuple[str, str]] = []
        for idx, name in enumerate(chunk):
            real_idx = page * _PAGE_SIZE + idx
            row.append((name[:28], f"btn:idx:{real_idx}"))
            if len(row) == 2:
                buttons.append(row)
                row = []
        if row:
            buttons.append(row)
        nav: list[tuple[str, str]] = []
        if page > 0:
            nav.append(("◀️ Prev", "btn:__PREV__"))
        if page + 1 < pages:
            nav.append(("▶️ Next", "btn:__NEXT__"))
        if nav:
            buttons.append(nav)
        if len(filtered) != len(names):
            buttons.append([("🔄 Reset Filter", "btn:__RESET__")])
        buttons.append([("❌ Batal", "flow:cancel")])

        w_msg_id = int(st.temp.get("wizard_msg_id") or 0)
        hint = f" (hal {page + 1}/{pages}, total {total})" if pages > 1 else f" ({total})"
        ans = str(_wait_for_choice(
            api, st, "addr_pick",
            f"📍 Pilih <b>{esc(title)}</b>{hint}:\n<i>Klik tombol atau ketik nama untuk mencari.</i>",
            buttons,
            msg_id=w_msg_id,
        ) or "").strip()

        if ans == "__OFFLINE__":
            return "__OFFLINE__"
        if ans == "__RANDOM__":
            return ""
        if ans == "__PREV__":
            page = max(0, page - 1)
            continue
        if ans == "__NEXT__":
            page = min(pages - 1, page + 1)
            continue
        if ans == "__RESET__":
            filtered = list(names)
            page = 0
            continue
        if ans.startswith("idx:"):
            try:
                i = int(ans[4:])
                if 0 <= i < len(filtered):
                    return filtered[i]
            except ValueError:
                pass
            continue
        q = ans.casefold()
        matches = [n for n in names if q in n.casefold()]
        if len(matches) == 1:
            return matches[0]
        if matches:
            filtered = matches
            page = 0
        else:
            api.send(st.chat_id, f"⚠️ Tidak ada {esc(title.lower())} yang cocok dengan <code>{esc(ans)}</code>.")


def _pick_api_region(
    api: TgApi,
    st: ChatState,
    client: TokopediaClient,
    label: str,
    geo_ids: list[str],
    level: int,
    allow_random: bool = False,
    allow_offline: bool = False,
) -> tuple[str, str]:
    w_msg_id = int(st.temp.get("wizard_msg_id") or 0)
    if w_msg_id > 0 and level > 1:
        api.edit(st.chat_id, w_msg_id, f"⏳ Mengambil daftar <b>{esc(label)}</b> dari API Tokopedia...\n<i>Mohon tunggu, jangan chat/spam klik.</i>")
    rows = client.fetch_tokopedia_districts(geo_ids, level=level, live=True)
    names = [str(r.get("name") or "") for r in rows if r.get("name")]
    if not names:
        raise FlowStepError(f"Daftar {label} dari API Tokopedia kosong.")
    chosen = _pick_from_list(api, st, label, names, allow_random=allow_random, allow_offline=allow_offline)
    if chosen == "__OFFLINE__":
        return "__OFFLINE__", ""
    if not chosen:
        return "", ""
    gid = next((str(r["geoname_id"]) for r in rows if r.get("name") == chosen), "")
    return chosen, gid


def run_addr_setup_worker(api: TgApi, store: SessionStore, st: ChatState) -> None:
    """Interactive Telegram setup for Alamat Otomatis (API Tokopedia / Offline)."""
    prev = store.get_address_setup()
    prev_code = str(prev.get("custom_code") or "")
    prev_pos = str(prev.get("code_position") or "random")

    w_msg_id = int(st.temp.get("wizard_msg_id") or 0)
    if w_msg_id > 0:
        w_msg_id = api.edit(st.chat_id, w_msg_id, "⏳ Mengambil daftar Provinsi dari API Tokopedia...\n<i>Mohon tunggu, jangan chat/spam klik.</i>")
    else:
        w_msg_id = api.send(st.chat_id, "⏳ Mengambil daftar Provinsi dari API Tokopedia...\n<i>Mohon tunggu, jangan chat/spam klik.</i>")
    st.temp["wizard_msg_id"] = w_msg_id
    region_client = TokopediaClient(store, "__region_cache__")
    default_proxy = store.get_setting("default_proxy")
    if default_proxy and not region_client.cfg.get("proxy"):
        region_client.set_proxy(default_proxy)

    try:
        province, l1_id = _pick_api_region(
            api, st, region_client, "Provinsi", ["1643084"], 1, allow_offline=True
        )
        if province == "__OFFLINE__":
            setup = auto_offline_address_setup()
            store.set_address_setup(setup)
            show_settings(api, store, st, msg_id=int(st.temp.get("wizard_msg_id") or 0))
            return

        city, l2_id = _pick_api_region(api, st, region_client, "Kabupaten/Kota", ["1643084", l1_id], 2)
        district, l3_id = _pick_api_region(
            api, st, region_client, "Kecamatan", ["1643084", l1_id, l2_id], 3, allow_random=True
        )
        village, l4_id = ("", "")
        if district and l3_id:
            village, l4_id = _pick_api_region(
                api, st, region_client, "Desa/Kelurahan", ["1643084", l1_id, l2_id, l3_id], 4, allow_random=True
            )
    finally:
        store.delete_account("__region_cache__")

    pin_ans = str(_wait_for_choice(
        api, st, "addr_pin",
        "📍 Pilih mode <b>Pinpoint Koordinat</b>:",
        [
            [("📍 Aktif (acak sekitar kelurahan)", "btn:1")],
            [("🏢 Nonaktif (koordinat server)", "btn:2")],
            [("❌ Batal", "flow:cancel")],
        ],
        msg_id=int(st.temp.get("wizard_msg_id") or 0),
    ) or "1").strip()
    pinpoint_enabled = pin_ans != "2"

    code_btns: list[list[tuple[str, str]]] = [[("⏭ Tanpa Kode", "btn:__NONE__")]]
    if prev_code:
        code_btns.insert(0, [(f"📌 Pakai Tersimpan ({prev_code})", f"btn:{prev_code}")])
    code_btns.append([("❌ Batal", "flow:cancel")])
    raw_code = str(_wait_for_choice(
        api, st, "addr_code",
        "🏷 Kirim <b>kode tambahan alamat</b> (atau pilih tombol):",
        code_btns,
        msg_id=int(st.temp.get("wizard_msg_id") or 0),
    ) or "").strip()
    code = "" if raw_code in ("", "-", "__NONE__") else raw_code

    position = prev_pos
    if code:
        position = str(_wait_for_choice(
            api, st, "addr_pos",
            "📐 Pilih <b>Posisi Kode Alamat</b>:",
            [
                [("⬅️ Depan", "btn:start"), ("↔️ Tengah", "btn:middle")],
                [("➡️ Belakang", "btn:end"), ("🎲 Acak", "btn:random")],
                [("❌ Batal", "flow:cancel")],
            ],
            msg_id=int(st.temp.get("wizard_msg_id") or 0),
        ) or "random").strip()
        if position not in {"start", "middle", "end", "random"}:
            position = "random"

    setup = normalize_address_setup({
        "source": "tokopedia_api",
        "provinsi": province,
        "kota": city,
        "kecamatan": district,
        "desa": village,
        "l1_id": l1_id,
        "l2_id": l2_id,
        "l3_id": l3_id,
        "l4_id": l4_id,
        "custom_code": code,
        "code_position": position,
        "pinpoint_enabled": pinpoint_enabled,
    })
    store.set_address_setup(setup)
    show_settings(api, store, st, msg_id=int(st.temp.get("wizard_msg_id") or 0))
