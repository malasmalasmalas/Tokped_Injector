"""Login, registration, and seasonal gameplay menu flows."""

from __future__ import annotations

from ..client import FlowStepError, TokopediaClient
from ..flows import DEFAULT_REGIS_VOUCHER_TYPE_IDS, generate_random_password
from ..storage import SessionStore
from .account import _show_account_detail
from .order_addr import _ensure_address, _setup_clean_device_for_account
from .ui import _ask, _ask_password, _cyan_bold, _email_to_session_name, _err, _green_bold, _info, _ok, _section

_CANCEL_TOKENS = {"0", "back", "cancel", "batal"}


def _auto_fill_biodata(store: SessionStore, client: TokopediaClient) -> None:
    if not client.cfg.get("buyer_addr_id") and store.get_address_setup().get("enabled"):
        try:
            _ensure_address(client)
        except Exception as exc:
            _err(f"Auto isi biodata & alamat dilewati ({exc})")


def _has_saved_auth(store: SessionStore, sess_name: str) -> bool:
    cfg = store.load_session(sess_name)
    if not isinstance(cfg, dict):
        return False
    if (cfg.get("headers") or {}).get("Tokopro-Accounts-Authorization"):
        return True
    auth = cfg.get("auth") or {}
    return bool(auth.get("expired") or auth.get("refresh_token"))


def _menu_login(store: SessionStore) -> str:
    _section("Login Akun")
    while True:
        email = _ask("Email akun (Enter atau 0 = kembali)").strip().lower()
        if not email or email in _CANCEL_TOKENS:
            return "akun_1"
        sess_name = store.session_name_for_email(email) or _email_to_session_name(email)
        had_account = _has_saved_auth(store, sess_name)
        try:
            client = _setup_clean_device_for_account(store, sess_name, email=email)
            default_pw = store.get_setting("default_password")
            password = _ask_password(default_pw)
            client.flow_auth(email, password, live=True)
        except FlowStepError as exc:
            if not had_account and not _has_saved_auth(store, sess_name):
                store.delete_account(sess_name)
            _err(f"{exc}\n  Silakan ulangi input email atau ketik 0 untuk kembali.")
            continue
        except BaseException:
            if not had_account and not _has_saved_auth(store, sess_name):
                store.delete_account(sess_name)
            raise
        _ok(f"Login berhasil. Sesi '{sess_name}' tersimpan di DB.")
        _auto_fill_biodata(store, client)
        act = _show_account_detail(store, sess_name)
        if act != "login_again":
            return sess_name


def _run_gameplay_prompt(client: TokopediaClient) -> None:
    referral_code = _ask("Kode referral game (Enter = tanpa referral, 0/cancel = lewati)", "").strip()
    if referral_code.lower() in _CANCEL_TOKENS:
        return
    try:
        game_res = client.flow_seasonal_gameplay(referral_code=referral_code, live=True)
        print(
            f"\n{_cyan_bold('[GAME]')} {game_res['title']} | "
            f"Energi: {_green_bold(str(game_res['initial_points']))} -> {_green_bold(str(game_res['final_points']))}"
        )
        if game_res["checkin_day"] is not None:
            print(
                f"  Check-in hari #{game_res['checkin_day']}: +{game_res['checkin_reward_points']} "
                f"({game_res['checkin_message'] or 'sukses'})"
            )
        else:
            print("  Check-in hari ini sudah selesai / tidak aktif.")
        if game_res["claimed_milestones"]:
            print(f"  Milestone diklaim: {game_res['claimed_milestones']}")
    except Exception as exc:
        _err(f"Flow game gagal: {exc}")


def _menu_regis(store: SessionStore) -> str:
    _section("Registrasi & Game")
    while True:
        email = _ask("Email untuk registrasi (Enter atau 0 = kembali)").strip().lower()
        if not email or email in _CANCEL_TOKENS:
            return "akun_1"
        sess_name = store.session_name_for_email(email) or _email_to_session_name(email)
        had_account = _has_saved_auth(store, sess_name)
        try:
            client = _setup_clean_device_for_account(store, sess_name, email=email)
            default_pw = store.get_setting("default_password")
            if default_pw:
                password = default_pw
                _info("Menggunakan password default dari Pengaturan.")
            else:
                password = _ask_password("")
                if not password:
                    password = generate_random_password()
                    _info("Password kosong -> menggunakan password acak otomatis.")
            chk = client.check_register_email(email, password, live=True)
            if chk["is_exist"]:
                _info(f"Email sudah terdaftar ({chk['error'] or 'terdeteksi di server'}).")
                act = _ask("Pilih aksi [1=Login dengan email ini, 2=Ulangi email, 0=Kembali]", "1").strip()
                if act in _CANCEL_TOKENS:
                    if not had_account and not _has_saved_auth(store, sess_name):
                        store.delete_account(sess_name)
                    return "akun_1"
                if act == "2":
                    if not had_account and not _has_saved_auth(store, sess_name):
                        store.delete_account(sess_name)
                    continue
                client.flow_auth(email, password, live=True)
            elif not chk["is_valid"]:
                if not had_account and not _has_saved_auth(store, sess_name):
                    store.delete_account(sess_name)
                _err(f"{chk['error'] or 'Email atau password tidak valid.'}\n  Silakan ulangi atau ketik 0 untuk kembali.")
                continue
            else:
                _info("Email valid & belum terdaftar. Lanjut registrasi + OTP.")
                client.flow_register(
                    email,
                    password,
                    fullname="",
                    live=True,
                    skip_register_check=True,
                    validated_key=(chk["enc_pwd"], chk["h_val"]),
                )
                _ok(f"Registrasi berhasil. Sesi '{sess_name}' tersimpan di DB.")
        except FlowStepError as exc:
            if not had_account and not _has_saved_auth(store, sess_name):
                store.delete_account(sess_name)
            _err(f"{exc}\n  Silakan ulangi atau ketik 0 untuk kembali.")
            continue
        except BaseException:
            if not had_account and not _has_saved_auth(store, sess_name):
                store.delete_account(sess_name)
            raise
        _auto_fill_biodata(store, client)
        _run_gameplay_prompt(client)
        for idx, v_type_id in enumerate(DEFAULT_REGIS_VOUCHER_TYPE_IDS, 1):
            try:
                claim_res = client.claim_incentive(v_type_id, live=True)
                claimed_ids = claim_res.get("claimed_ids") or []
                if claim_res.get("ok") and claimed_ids:
                    print(f"{_green_bold('[VOUCHER]')} Klaim Type ID {v_type_id}: masuk (kode={claimed_ids})")
                else:
                    detail = claim_res.get("detail") or "succeed_vouchers kosong"
                    _err(f"Klaim voucher #{idx} tidak masuk: {detail}")
            except Exception as exc:
                _err(f"Klaim voucher #{idx} gagal: {exc}")
        _show_account_detail(store, sess_name)
        return sess_name


