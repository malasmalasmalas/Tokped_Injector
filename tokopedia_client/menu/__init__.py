"""Interactive production menu for Tokopedia v45.0.3."""

from __future__ import annotations

import getpass
import os
import webbrowser
from pathlib import Path

from ..addressing import address_setup_label
from ..client import ChallengeBlockedError, FlowStepError, TokopediaClient
from ..proxy import mask_proxy
from ..transport import ProxyError
from ..storage import DEFAULT_DB_PATH, SessionStore
from .account import (
    _configure_device_setup, _configure_proxy, _device_setup_label, _menu_list_accounts, _relogin_existing, _show_account_detail,
)
from .auth_regis import _menu_login, _menu_regis, _run_gameplay_prompt
from .order_addr import _configure_address_setup, _ensure_address, _setup_clean_device_for_account
from .ui import (
    _ask, _ask_password, _cyan_bold, _dashboard_card, _email_to_session_name, _err, _info, _ok, _option, _render_account_dashboard, _section, _selected, _yellow_bold,
)

def _menu_setting(store: SessionStore, active_sess: str) -> None:
    while True:
        cfg = store.load_session(active_sess)
        client = TokopediaClient(store, active_sess) if cfg else None
        _section("Pengaturan")
        print(_option("1", f"Proxy    : {mask_proxy(store.get_setting('default_proxy') or None)}"))
        print(_option("2", f"Password : {'Tersimpan' if store.get_setting('default_password') else 'Belum'}"))
        print(_option("3", f"Device   : {_device_setup_label(store)}"))
        print(_option("4", f"Alamat   : {address_setup_label(store.get_address_setup())}"))
        print(_option("0", "Kembali"))
        sub = _ask("Pilih menu [0-4]")
        if sub == "0":
            return
        if sub == "1":
            if client:
                target = _ask("Terapkan ke [1=Akun aktif + Default baru, 2=Akun aktif saja, 0=Batal]", "1")
                if target == "0":
                    continue
                _configure_proxy(store, client=client, as_default=(target == "1"))
            else:
                _configure_proxy(store, as_default=True)
        elif sub == "2":
            pw = _ask("Masukkan password default (Enter/0 = batal)")
            if pw and pw != "0":
                store.set_setting("default_password", pw)
                if client:
                    client.cfg["password"] = pw
                    store.set_session_password(active_sess, pw)
                _ok("Password default tersimpan di DB.")
        elif sub == "3":
            _configure_device_setup(store)
        elif sub == "4":
            _configure_address_setup(store)
        else:
            _err("Pilihan tidak valid. Masukkan angka 0-4.")


def _render_home(store: SessionStore) -> str:
    proxy = store.get_setting("default_proxy")
    password_set = bool(store.get_setting("default_password"))
    settings: list[tuple[str, str]] = []
    if proxy:
        settings.append(("Proxy", mask_proxy(proxy)))
    if password_set:
        settings.append(("Password", "Tersimpan"))
    settings.append(("Device", _device_setup_label(store)))
    settings.append(("Alamat", address_setup_label(store.get_address_setup())))
    if not settings:
        settings.append(("Status", "Belum ada pengaturan"))

    logo = (
        "                ▄\n"
        "       █▓▄▄     █▓▄\n"
        "       ▐▓███▓▓▓▓▀▀▀▀▀▀══▄\n"
        "        ▀▓██▓▓╢╣▌  ╦▄▄▄▄▄▄█▌\n"
        "        ╓█▓▓▓▓▓╢▓    ▀▌▄██▀▀▀═▄▄▄▄▄▄▄\n"
        "     ▀██▓▓▓▓╢╢╢▓╙                 ▀██▌\n"
        "     ▄█▓▓▓▓▓╢▓          ╓▄▄▄╖     ╓█▀\n"
        "     ▀▐▓▓▓▓╣╣▓▓       ╓█████▓▓▀█▀▓─\n"
        "      █▓█▓▓▓╣▓█▀ ║   ╓█████\n"
        "      ▀█▐▓▓▓╣▓▌  ▐▄╖   ███▓█┌\n"
        "         █▓█▓▓▄   ▒▒▀▄╖  ▀█▓█▄\n"
        "          █ ▀▓█╖  ▒▓▀▀ ▀▀▄ ▀███\n"
        "              ▀█▄╫▀       ▀▀▀\n"
        "                 ▀"
    )
    return "\n".join((
        logo,
        "                         TOKOPEDIA v45.0.3",
        "+----------------------------------------------------------------------+",
        _dashboard_card("Pengaturan Aktif", settings),
        "",
        f"  {_yellow_bold('[1]')} Login       {_yellow_bold('[2]')} Registrasi       {_yellow_bold('[3]')} Akun",
        f"  {_yellow_bold('[4]')} Pengaturan  {_yellow_bold('[0]')} Keluar",
    ))


def run_interactive_menu(db_path: Path = DEFAULT_DB_PATH, clear_screen: bool = False) -> int:
    store = SessionStore(db_path)
    accounts = store.list_accounts()
    active_sess = accounts[0]["name"] if accounts else "akun_1"

    try:
        try:
            while True:
                if clear_screen:
                    os.system("cls" if os.name == "nt" else "clear")
                print("\n" + _render_home(store))
                choice = _ask("Pilih menu [0-4]")
                try:
                    if choice == "0":
                        return 0
                    if choice == "1":
                        active_sess = _menu_login(store)
                    elif choice == "2":
                        active_sess = _menu_regis(store)
                    elif choice == "3":
                        chosen = _menu_list_accounts(store)
                        if chosen:
                            active_sess = chosen
                    elif choice == "4":
                        _menu_setting(store, active_sess)
                except ChallengeBlockedError as err:
                    print(f"\n[STOP] {err}")
                    if err.verify_payload or err.verify_raw:
                        print(f"[VERIFIKASI MANUAL] Detail Oec-Verify: {err.verify_payload or err.verify_raw}")
                        v_url = str(err.verify_payload.get("url") or err.verify_payload.get("verify_url") or "").strip()
                        if v_url.startswith(("http://", "https://")):
                            webbrowser.open(v_url)
                except ProxyError:
                    print("\n[PROXY ERROR] Proxy gagal terhubung / autentikasi ditolak. Pasang proxy sendiri di menu [4] Pengaturan -> Proxy.")
                except (FlowStepError, RuntimeError, ValueError) as err:
                    print(f"\n[STOP] {err}")
        except (KeyboardInterrupt, EOFError):
            print("\n\nKeluar. Data tersimpan.")
            return 130
    finally:
        store.conn.close()

__all__ = [
    "run_interactive_menu", "_menu_login", "_menu_regis", "_menu_list_accounts",
    "_menu_setting", "_render_home", "_show_account_detail", "_run_gameplay_prompt",
]
