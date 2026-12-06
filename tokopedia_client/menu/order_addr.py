"""Clean device setup, address selection, and order checkout menu flows."""

from __future__ import annotations

import re
from typing import Any, Optional

from ..addressing import (
    address_setup_label, filter_region_options, generate_address_identity,
    normalize_address_setup, region_options,
)
from ..client import FlowStepError, TokopediaClient
from ..proxy import assign_sticky_sid
from ..storage import SessionStore
from .order_flow import run_order_flow
from .ui import _ask, _cyan_bold, _dim, _err, _info, _ok, _option, _print_device_detail, _section, _selected, _yellow_bold

def _setup_clean_device_for_account(store: SessionStore, sess_name: str, email: str = "") -> TokopediaClient:
    existing = store.load_session(sess_name) is not None
    client = TokopediaClient(store, sess_name)
    if existing:
        print("\n[Device akun digunakan kembali]")
    else:
        print(f"\n[Device baru dibuat dari pengaturan #{client.cfg['device_pk']}]")
    if email:
        client.cfg["email"] = email.strip().lower()
        client.cfg["account_key"] = email.strip().lower()
    default_proxy = store.get_setting("default_proxy")
    cur_proxy = str(client.cfg.get("proxy") or "")
    if not cur_proxy and default_proxy:
        client.set_proxy(assign_sticky_sid(default_proxy))
    elif cur_proxy and "gate.ghostproxies.net" in cur_proxy:
        client.set_proxy(assign_sticky_sid(cur_proxy, refresh=True))
    if not client.cfg.get("did_registered"):
        try:
            reg = client.flow_device_register(live=True)
            _ok(f"Device registered: did={reg['device_id']} iid={reg['iid']}")
        except Exception as exc:
            _err(f"Device register gagal (lanjut tanpa register): {exc}")
    if client.cfg.get("did_registered") and not client.cfg.get("sdi_registered"):
        try:
            sdi = client.flow_sdi_token(live=True)
            _ok(f"Device SDI token siap: {sdi['device_token']}")
        except Exception as exc:
            _err(f"Device SDI token dilewati ({exc})")
    client.save()
    _print_device_detail(client)
    return client


def _fallback_tokopedia_setup(client: TokopediaClient, setup: dict[str, Any]) -> dict[str, Any]:
    import random
    eff = dict(setup)
    eff["source"] = "tokopedia_api"
    geo = ["1643084"]
    keys = (("provinsi", "l1_id"), ("kota", "l2_id"), ("kecamatan", "l3_id"), ("desa", "l4_id"))
    for lvl, (name_k, id_k) in enumerate(keys, start=1):
        rows = client.fetch_tokopedia_districts(geo, level=lvl, live=True)
        locked = str(setup.get(name_k) or "").strip()
        picked = None
        if locked:
            tk = client._district_match_key(locked)
            picked = next((r for r in rows if client._district_match_key(str(r.get("name") or "")) == tk), None)
        if picked is None:
            picked = random.choice(rows)
        eff[name_k] = str(picked["name"])
        eff[id_k] = str(picked["geoname_id"])
        geo = [eff[id_k]]
    return eff


def _ensure_address(client: TokopediaClient) -> None:
    if client.cfg.get("buyer_addr_id"):
        return
    setup = client.store.get_address_setup()
    if setup.get("enabled"):
        eff_setup = dict(setup)
        if setup.get("source") == "tokopedia_api" and setup.get("l1_id") and setup.get("l2_id"):
            import random
            l1_id, l2_id = str(setup["l1_id"]), str(setup["l2_id"])
            l3_id, l3_name = str(setup.get("l3_id") or ""), str(setup.get("kecamatan") or "")
            l4_id, l4_name = str(setup.get("l4_id") or ""), str(setup.get("desa") or "")
            if not l3_name or not l3_id:
                l3_row = random.choice(client.fetch_tokopedia_districts(["1643084", l1_id, l2_id], level=3, live=True))
                l3_id, l3_name = str(l3_row["geoname_id"]), str(l3_row["name"])
            if not l4_name or not l4_id:
                l4_row = random.choice(client.fetch_tokopedia_districts(["1643084", l1_id, l2_id, l3_id], level=4, live=True))
                l4_id, l4_name = str(l4_row["geoname_id"]), str(l4_row["name"])
            eff_setup.update({"kecamatan": l3_name, "desa": l4_name, "l3_id": l3_id, "l4_id": l4_id})
            region_names = (str(setup["provinsi"]), str(setup["kota"]), l3_name, l4_name)
            generated = generate_address_identity(eff_setup)
        else:
            generated = generate_address_identity(eff_setup)
            region_names = tuple(
                str(generated[key]) for key in ("provinsi", "kota", "kecamatan", "desa")
            )
        print("\n[Alamat otomatis]")
        print(f"  Penerima : {generated['name']} | {generated['phone']}")
        print(f"  Wilayah  : {' > '.join(region_names)}")
        print(f"  Alamat   : {generated['address']}")
        try:
            client.flow_profile(
                generated["name"], int(generated["gender"]), generated["birthdate"],
                generated["name"], generated["phone"], generated["address"],
                label=generated["label"], district_names=region_names,
                pinpoint_enabled=bool(generated["pinpoint_enabled"]), live=True,
            )
        except FlowStepError as exc:
            if "Wilayah tidak ditemukan tepat" not in str(exc) or setup.get("source") == "tokopedia_api":
                raise
            eff_setup = _fallback_tokopedia_setup(client, setup)
            generated = generate_address_identity(eff_setup)
            region_names = tuple(str(eff_setup[k]) for k in ("provinsi", "kota", "kecamatan", "desa"))
            print(f"  [Fallback wilayah API] {' > '.join(region_names)}")
            client.flow_profile(
                generated["name"], int(generated["gender"]), generated["birthdate"],
                generated["name"], generated["phone"], generated["address"],
                label=generated["label"], district_names=region_names,
                pinpoint_enabled=bool(generated["pinpoint_enabled"]), live=True,
            )
        print(f"Alamat tersimpan (buyer_addr_id={client.cfg.get('buyer_addr_id')}).")
        return
    print("\n[Alamat belum diatur] Atur Pengaturan > Alamat, atau isi manual:")
    name = _ask("Nama lengkap")
    g_str = _ask("Gender (1=Laki-laki, 2=Perempuan)", "1")
    gender = int(g_str) if g_str in ("1", "2") else 1
    dob = _ask("Tanggal lahir (YYYY-MM-DD)", "2000-11-01")
    phone = _ask("Nomor HP penerima")
    addr = _ask("Alamat lengkap")
    reg = _ask("Wilayah (Provinsi,Kab/Kota,Kecamatan,Kelurahan - opsional)", "")
    label = _ask("Label alamat", "Rumah")
    d_names = tuple(x.strip() for x in reg.split(",") if x.strip()) if reg else None
    client.flow_profile(name, gender, dob, name, phone, addr, label=label, district_names=d_names, live=True)
    print(f"Alamat tersimpan (buyer_addr_id={client.cfg.get('buyer_addr_id')}).")


def _flow_order(client: TokopediaClient) -> None:
    run_order_flow(client, _ensure_address)



def _print_region_grid(items: list[str], cols: int = 3) -> None:
    if not items:
        return
    plain = [f"[{i}] {name}" for i, name in enumerate(items, 1)]
    col_w = max(22, min(32, max(len(s) for s in plain) + 2))
    rows = (len(items) + cols - 1) // cols
    for r in range(rows):
        parts: list[str] = []
        for c in range(cols):
            idx = r + c * rows
            if idx < len(items):
                num = idx + 1
                cell = f"{_yellow_bold(f'[{num}]')} {items[idx]}"
                pad = max(1, col_w - len(plain[idx]))
                parts.append(cell + (" " * pad if c < cols - 1 else ""))
        print("  " + "".join(parts))


def _select_region(label: str, options: list[str], allow_random: bool = False) -> str:
    if not options:
        raise ValueError(f"Daftar {label.casefold()} kosong untuk wilayah terpilih.")
    current = list(options)
    while True:
        _section(f"Pilih {label} ({len(current)})")
        if allow_random:
            print(_option("0", "Acak dalam wilayah induk"))
        _print_region_grid(current, cols=3)
        print(f"\n  {_dim('Petunjuk: pilih nomor [1-N], ketik kata cari, * untuk reset, atau ketik batal.')}")
        hint = "Pilih nomor / cari (Enter atau 0 = acak)" if allow_random else "Pilih nomor / cari"
        pick = _ask(hint, "").strip()
        if pick.lower() in {"batal", "cancel", "back"}:
            raise ValueError(f"Pemilihan {label.casefold()} dibatalkan.")
        if allow_random and pick in {"", "0"}:
            _selected(f"{label} acak dalam wilayah induk")
            return ""
        if pick.isdigit() and 1 <= int(pick) <= len(current):
            selected = current[int(pick) - 1]
            _selected(selected)
            return selected
        if pick in {"*", "all", "reset"}:
            current = list(options)
            continue
        if not pick or pick.isdigit():
            _err("Nomor tidak valid. Pilih nomor di daftar atau ketik kata untuk cari.")
            continue
        matches = filter_region_options(options, pick)
        if not matches:
            _err(f"Tidak ada {label.casefold()} yang cocok dengan '{pick}'.")
            continue
        current = matches


def _pick_api_region(
    client: TokopediaClient, label: str, geo_ids: list[str], level: int, allow_random: bool = False
) -> tuple[str, str]:
    rows = client.fetch_tokopedia_districts(geo_ids, level=level, live=True)
    names = [str(r.get("name") or "") for r in rows if r.get("name")]
    chosen = _select_region(label, names, allow_random=allow_random)
    if not chosen:
        return "", ""
    gid = next((str(r["geoname_id"]) for r in rows if r.get("name") == chosen), "")
    return chosen, gid


def _configure_address_setup(store: SessionStore) -> None:
    prev = store.get_address_setup()
    prev_code = str(prev.get("custom_code") or "")
    prev_pos = str(prev.get("code_position") or "random")
    prev_pin = "1" if prev.get("pinpoint_enabled", True) else "2"
    _section("Setup Alamat Otomatis (API Tokopedia)")
    region_client = TokopediaClient(store, "__region_cache__")
    default_proxy = store.get_setting("default_proxy")
    if default_proxy and not region_client.cfg.get("proxy"):
        region_client.set_proxy(default_proxy)
    try:
        province, l1_id = _pick_api_region(region_client, "Provinsi", ["1643084"], 1)
        city, l2_id = _pick_api_region(region_client, "Kabupaten/kota", ["1643084", l1_id], 2)
        district, l3_id = _pick_api_region(region_client, "Kecamatan", ["1643084", l1_id, l2_id], 3, allow_random=True)
        village, l4_id = ("", "")
        if district and l3_id:
            village, l4_id = _pick_api_region(region_client, "Desa/kelurahan", ["1643084", l1_id, l2_id, l3_id], 4, allow_random=True)
        else:
            _info("Desa/kelurahan otomatis mengikuti kecamatan acak yang terpilih.")
    except ValueError as exc:
        _info(str(exc))
        return
    finally:
        store.delete_account("__region_cache__")
    _section("Pinpoint Koordinat")
    print(_option("1", "Aktif — acak kecil sekitar kelurahan"))
    print(_option("2", "Nonaktif — gunakan koordinat server"))
    print(_option("0", "Kembali"))
    while True:
        pinpoint_pick = _ask("Pilih pinpoint [0-2]", prev_pin).strip()
        if pinpoint_pick == "0":
            _info("Setup alamat dibatalkan.")
            return
        if pinpoint_pick in {"1", "2"}:
            break
        _err("Pilihan pinpoint tidak valid. Masukkan 0, 1, atau 2.")
    pinpoint_enabled = pinpoint_pick == "1"
    _selected(f"Pinpoint {'aktif' if pinpoint_enabled else 'nonaktif'}")
    code_hint = "Kode tambahan alamat (Enter = pakai tersimpan, '-' = hapus)" if prev_code else "Kode tambahan alamat (Enter = tanpa kode)"
    raw_code = _ask(code_hint, prev_code).strip()
    code = "" if raw_code == "-" else raw_code
    position = prev_pos
    if code:
        pos_default = {"start": "1", "middle": "2", "end": "3", "random": "4"}.get(prev_pos, "4")
        _section("Posisi Kode Alamat")
        print(_option("1", "Depan"))
        print(_option("2", "Tengah"))
        print(_option("3", "Belakang"))
        print(_option("4", "Acak"))
        print(_option("0", "Kembali"))
        while True:
            pos_pick = _ask("Pilih posisi [0-4]", pos_default).strip()
            if pos_pick == "0":
                _info("Setup alamat dibatalkan.")
                return
            position = {"1": "start", "2": "middle", "3": "end", "4": "random"}.get(pos_pick)
            if position is not None:
                break
            _err("Pilihan posisi tidak valid. Masukkan angka 0-4.")
        _selected(f"Posisi kode {position}")
    setup = normalize_address_setup({
        "source": "tokopedia_api",
        "provinsi": province, "kota": city, "kecamatan": district, "desa": village,
        "l1_id": l1_id, "l2_id": l2_id, "l3_id": l3_id, "l4_id": l4_id,
        "custom_code": code, "code_position": position, "pinpoint_enabled": pinpoint_enabled,
    })
    store.set_address_setup(setup)
    _ok(f"Setup alamat tersimpan: {address_setup_label(setup)}")
    print(f"  {_dim('Nama, nomor HP, biodata, dan detail alamat dibuat otomatis sesuai pengaturan.')}\n")




