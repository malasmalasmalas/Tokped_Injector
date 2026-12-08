"""Threaded interactive Telegram flows for Login, Registration, and Order Checkout."""

from __future__ import annotations

import os
import threading
from typing import Any, Optional

from ..addressing import auto_offline_address_setup, generate_address_identity, normalize_address_setup
from ..client import ChallengeBlockedError, FlowStepError, TokopediaClient, format_device_debug
from ..flows import DEFAULT_REGIS_VOUCHER_TYPE_IDS, generate_random_password
from ..menu.order_addr import _ensure_address, _setup_clean_device_for_account
from ..menu.ui import _email_to_session_name
from ..storage import SessionStore
from .api import ChatState, FlowPurgedError, TgApi, esc, is_proxy_error, mask_user_error
from .menus import show_account_detail


_WORKER_CTX = threading.local()


def _assert_worker_active(st: ChatState) -> None:
    if getattr(_WORKER_CTX, "st", None) is st and getattr(_WORKER_CTX, "gen", st.session_gen) != st.session_gen:
        raise FlowPurgedError()


def _panel(api: TgApi, st: ChatState, text: str, buttons: Optional[list[list[tuple[str, str]]]] = None) -> int:
    _assert_worker_active(st)
    pid = int(st.temp.get("panel_msg_id") or 0)
    pid = api.edit(st.chat_id, pid, text, buttons) if pid > 0 else api.send(st.chat_id, text, buttons)
    st.temp["panel_msg_id"] = pid
    return pid


def _wait_for_choice(
    api: TgApi,
    st: ChatState,
    kind: str,
    text: str,
    buttons: list[list[tuple[str, str]]],
    msg_id: int = 0,
) -> Any:
    _assert_worker_active(st)
    ev = st.begin_wait(kind)
    if msg_id > 0:
        st.temp["panel_msg_id"] = msg_id
    _panel(api, st, text, buttons)
    ev.wait()
    if st.wait_result == "__PURGE__":
        raise FlowPurgedError()
    _assert_worker_active(st)
    if st.wait_result == "__CANCEL__":
        raise FlowStepError("Dibatalkan oleh pengguna.")
    return st.wait_result


def ensure_tg_address(client: TokopediaClient) -> None:
    """Ensure buyer_addr_id exists without blocking on stdin input()."""
    if client.cfg.get("buyer_addr_id"):
        return
    if not client.store.get_address_setup().get("enabled"):
        client.store.set_address_setup(auto_offline_address_setup())
    _ensure_address(client)


def _auto_fill_tg_biodata(client: TokopediaClient) -> None:
    try:
        ensure_tg_address(client)
    except Exception as exc:
        print(f"[TG-ADDR-WARN] sess={client.session_name}: {exc}", flush=True)
def _otp_prompt_fn(api: TgApi, st: ChatState, label: str):
    def _prompt(email: str) -> str:
        res = _wait_for_choice(
            api, st, "otp",
            f"🔐 Masukkan <b>kode OTP {esc(label)}</b> untuk <code>{esc(email)}</code>:",
            [[("❌ Batal", "flow:cancel")]],
        )
        return str(res or "").strip()
    return _prompt


def start_worker(api: TgApi, store: SessionStore, st: ChatState, fn, *args: Any) -> None:
    if st.busy:
        api.send(st.chat_id, "⏳ Masih ada proses berjalan. Selesaikan atau klik Batal dulu.")
        return
    st.busy = True
    my_gen = st.session_gen
    db_path = store.db_path

    def _run() -> None:
        _WORKER_CTX.st = st
        _WORKER_CTX.gen = my_gen
        w_store = SessionStore(db_path)
        try:
            fn(api, w_store, st, *args)
        except FlowPurgedError:
            pass
        except ChallengeBlockedError as err:
            if st.session_gen == my_gen:
                print(f"[TG-CHALLENGE] chat={st.chat_id}: {err}", flush=True)
                btns = [[("⬅️ Kembali ke Akun", "act:detail"), ("🏠 Home", "menu:home")]] if st.temp.get("in_account_menu") and st.active_sess else [[("🏠 Home", "menu:home")]]
                try:
                    _panel(api, st, "🛑 Verifikasi keamanan diperlukan. Silakan coba lagi beberapa saat.", btns)
                except Exception:
                    pass
        except Exception as exc:
            if st.session_gen == my_gen:
                print(f"[TG-ERR] chat={st.chat_id}: {exc}", flush=True)
                btns = [[("⬅️ Kembali ke Akun", "act:detail"), ("🏠 Home", "menu:home")]] if st.temp.get("in_account_menu") and st.active_sess else [[("🏠 Home", "menu:home")]]
                if is_proxy_error(exc):
                    btns.insert(0, [("🌐 Pasang Proxy Sendiri", "set:proxy")])
                try:
                    _panel(api, st, mask_user_error(exc), btns)
                except Exception:
                    pass
        finally:
            _WORKER_CTX.st = None
            w_store.conn.close()
            if st.session_gen == my_gen:
                st.busy = False
                st.awaiting_text = ""
                st.wait_event = None
                st.wait_kind = ""

    threading.Thread(target=_run, daemon=True).start()


_MAX_DEVICE_WORKERS = max(1, int(os.environ.get("TOKOPEDIA_MAX_WORKERS") or "3"))
_DEVICE_SEM = threading.BoundedSemaphore(_MAX_DEVICE_WORKERS)


def _setup_device_queued(
    api: TgApi, store: SessionStore, st: ChatState, sess_name: str, email: str, notice: str,
) -> TokopediaClient:
    if not _DEVICE_SEM.acquire(blocking=False):
        _panel(api, st, f"⏳ Antrean penyiapan device penuh (maks {_MAX_DEVICE_WORKERS} paralel), menunggu giliran...\n<i>Mohon tunggu.</i>")
        _DEVICE_SEM.acquire()
    try:
        _panel(api, st, notice)
        return _setup_clean_device_for_account(store, sess_name, email=email)
    finally:
        _DEVICE_SEM.release()


def _session_has_account(cfg: Optional[dict[str, Any]]) -> bool:
    if not isinstance(cfg, dict):
        return False
    if (cfg.get("headers") or {}).get("Tokopro-Accounts-Authorization"):
        return True
    auth = cfg.get("auth") or {}
    return bool(auth.get("expired") or auth.get("refresh_token"))


def _cleanup_unfinished_session(store: SessionStore, sess_name: str, had_account: bool) -> None:
    if had_account:
        return
    cur = store.load_session(sess_name)
    if cur is not None and not _session_has_account(cur):
        store.delete_account(sess_name)


def run_login_worker(api: TgApi, store: SessionStore, st: ChatState, email: str) -> None:
    email = email.strip().lower()
    sess_name = store.session_name_for_email(email) or _email_to_session_name(email)
    had_account = _session_has_account(store.load_session(sess_name))
    try:
        client = _setup_device_queued(
            api, store, st, sess_name, email,
            f"⚙️ Menyiapkan device & sesi untuk <code>{esc(email)}</code>...\n<i>Mohon tunggu, jangan chat/spam klik.</i>",
        )
        pw = str(client.cfg.get("password") or store.get_setting("default_password") or "")
        if not pw:
            pw = str(_wait_for_choice(api, st, "text", "🔑 Masukkan password akun:", [[("❌ Batal", "flow:cancel")]]))
        client.flow_auth(email, pw, live=True, otp_prompt=_otp_prompt_fn(api, st, "login"))
        _auto_fill_tg_biodata(client)
        show_account_detail(api, store, st, sess_name, msg_id=int(st.temp.get("panel_msg_id") or 0))
    finally:
        _cleanup_unfinished_session(store, sess_name, had_account)


def run_regis_worker(api: TgApi, store: SessionStore, st: ChatState, email: str) -> None:
    email = email.strip().lower()
    sess_name = store.session_name_for_email(email) or _email_to_session_name(email)
    had_account = _session_has_account(store.load_session(sess_name))
    try:
        client = _setup_device_queued(
            api, store, st, sess_name, email,
            f"⚙️ Menyiapkan device baru & register device untuk <code>{esc(email)}</code>...\n<i>Mohon tunggu, jangan chat/spam klik.</i>",
        )
        dbg = format_device_debug(client.cfg, html_mode=True)
        _panel(api, st, f"🔍 Cek email & menyiapkan Akamai sensor untuk <code>{esc(email)}</code>...\n\n<b>Detail Device Aktif:</b>\n{dbg}")
        pw = str(client.cfg.get("password") or store.get_setting("default_password") or "")
        if not pw:
            pw = generate_random_password()
        chk = client.check_register_email(email, pw, live=True)
        if chk["is_exist"]:
            act = _wait_for_choice(
                api, st, "btn",
                f"ℹ️ Email <code>{esc(email)}</code> sudah terdaftar. Lanjut login?\n\n{dbg}",
                [[("🔑 Login Email Ini", "btn:login"), ("❌ Batal", "flow:cancel")]],
            )
            if act != "login":
                return
            client.flow_auth(email, pw, live=True, otp_prompt=_otp_prompt_fn(api, st, "login"))
        elif not chk["is_valid"]:
            raise FlowStepError(chk["error"] or "Email atau password tidak valid.")
        else:
            _panel(api, st, f"📨 Email valid & belum terdaftar. Mengirim OTP registrasi...\n\n<b>Detail Device Aktif:</b>\n{dbg}")
            client.flow_register(
                email, pw, fullname="", live=True,
                skip_register_check=True, validated_key=(chk["enc_pwd"], chk["h_val"]),
                otp_prompt=_otp_prompt_fn(api, st, "registrasi"),
            )
        ref = str(_wait_for_choice(
            api, st, "text",
            f"✅ Registrasi berhasil!\n📧 Email: <code>{esc(email)}</code>\n🔑 Password: <code>{esc(pw)}</code>\n\n{dbg}\n\n🎮 Masukkan <b>kode referral game</b> (atau klik Lewati):",
            [[("⏭ Lewati Referral", "btn:skip_ref"), ("❌ Batal Flow", "flow:cancel")]],
        ) or "")
        if ref == "skip_ref":
            ref = ""
        game_txt = ""
        if ref != "skip_all":
            _panel(api, st, "🎮 Menjalankan sesi game...\n<i>Mohon tunggu, jangan chat/spam klik.</i>")
            try:
                g = client.flow_seasonal_gameplay(referral_code=ref, live=True)
                game_txt = f"\n🎮 {esc(g['title'])} | Energi: {g['initial_points']} → {g['final_points']}"
            except Exception as exc:
                print(f"[TG-GAME-ERR] chat={st.chat_id}: {exc}", flush=True)
        _panel(api, st, "🎟 Mengklaim voucher akun baru...\n<i>Mohon tunggu, jangan chat/spam klik.</i>")
        claimed_ids: set[str] = set()
        failed_claims: list[str] = []
        for idx, v_tid in enumerate(DEFAULT_REGIS_VOUCHER_TYPE_IDS, 1):
            try:
                cres = client.claim_incentive(v_tid, live=True)
                if cres.get("ok"):
                    claimed_ids.update(str(x) for x in (cres.get("claimed_ids") or []))
                else:
                    reasons = [str(r) for r in (cres.get("failed_reasons") or []) if r]
                    msg = "; ".join(dict.fromkeys(reasons)) or str(cres.get("detail") or cres.get("message") or "gagal klaim")
                    failed_claims.append(f"Voucher #{idx}: {msg}")
            except Exception as exc:
                print(f"[TG-VOUCHER-ERR] chat={st.chat_id} idx={idx}: {exc}", flush=True)
                failed_claims.append(f"Voucher #{idx}: {mask_user_error(exc)}")
        v_rows = client.fetch_vouchers(live=True) if claimed_ids else []
        v_names = [str(v.get("nama") or v.get("title") or v.get("voucher_id")) for v in v_rows if not claimed_ids or str(v.get("voucher_id")) in claimed_ids]
        if not v_names and v_rows:
            v_names = [str(v.get("nama") or v.get("title") or v.get("voucher_id")) for v in v_rows]
        v_block = f"<pre>{esc(chr(10).join(f'{i}. {n}' for i, n in enumerate(v_names, 1)))}</pre>" if v_names else "<i>Tidak ada voucher tersedia</i>"
        f_block = f"\n\n<b>⚠️ Gagal Klaim Voucher ({len(failed_claims)})</b>\n<pre>{esc(chr(10).join(f'• {x}' for x in failed_claims))}</pre>" if failed_claims else ""
        fill = _wait_for_choice(api, st, "btn", f"✅ <b>Registrasi &amp; Klaim Selesai!</b>\n<pre>Email    : {esc(email)}\nPassword : {esc(pw)}</pre>{game_txt}\n\n<b>🎟 Voucher Terklaim ({len(v_names)})</b>\n{v_block}{f_block}\n\nIsi alamat otomatis sekarang?", [[("📍 Isi Alamat Auto", "btn:yes_addr"), ("⏭ Lewati Alamat", "btn:no_addr")]])
        if fill == "yes_addr":
            _panel(api, st, "📍 Mengisi biodata & alamat otomatis...\n<i>Mohon tunggu, jangan chat/spam klik.</i>")
            _auto_fill_tg_biodata(client)
        show_account_detail(api, store, st, sess_name, msg_id=int(st.temp.get("panel_msg_id") or 0))
    finally:
        _cleanup_unfinished_session(store, sess_name, had_account)

