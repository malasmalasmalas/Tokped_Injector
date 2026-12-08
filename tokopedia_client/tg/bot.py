"""Telegram Bot main router and long-polling runner."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

from ..addressing import auto_offline_address_setup, normalize_address_setup
from ..client import TokopediaClient
from ..menu.account import _configure_proxy
from ..proxy import mask_proxy, normalize_proxy
from ..storage import DEFAULT_DB_PATH, SessionStore
from .addr_wizard import run_addr_setup_worker
from .api import BUSY_MSG, ChatState, TgApi, esc
from .cleanup import ChatCleanupTracker
from .flows import run_login_worker, run_regis_worker, start_worker
from .menus import show_account_detail, show_accounts, show_home, show_my_orders, show_settings, show_tos, visible_accounts
from .order_worker import run_order_worker


def _handle_callback(api: TgApi, store: SessionStore, st: ChatState, data: str, msg_id: int) -> None:
    print(f"[TG-CB] chat={st.chat_id} data={data} busy={st.busy} wait={st.wait_kind}", flush=True)
    if msg_id:
        st.temp["panel_msg_id"] = msg_id
    if data == "flow:cancel":
        st.awaiting_text = ""
        if not st.resolve_wait("__CANCEL__"):
            if st.temp.get("in_account_menu") and st.active_sess:
                api.edit(st.chat_id, msg_id, BUSY_MSG)
                start_worker(api, store, st, lambda a, ws, s: show_account_detail(a, ws, s, s.active_sess, int(s.temp.get("panel_msg_id") or 0)))
            else:
                show_home(api, store, st, msg_id)
        elif msg_id:
            api.edit(st.chat_id, msg_id, "ℹ️ <b>Kembali...</b>\n<i>Mohon tunggu.</i>")
        return
    if data.startswith("btn:") and st.wait_event is not None:
        if msg_id and not data.startswith("btn:vt_"):
            api.edit(st.chat_id, msg_id, BUSY_MSG)
        st.resolve_wait(data[4:])
        return
    if st.busy:
        return
    if data in ("menu:home", "menu:accounts", "menu:settings", "menu:tos", "tos:accept", "menu:login", "menu:regis"):
        st.awaiting_text = ""
        st.temp["in_account_menu"] = False
    if data == "menu:home":
        if store.get_setting("tg_tos_accepted") != "1":
            show_tos(api, store, st, msg_id)
        else:
            show_home(api, store, st, msg_id)
    elif data == "menu:tos":
        show_tos(api, store, st, msg_id)
    elif data == "tos:accept":
        store.set_setting("tg_tos_accepted", "1")
        show_home(api, store, st, msg_id)
    elif data == "menu:accounts":
        show_accounts(api, store, st, msg_id)
    elif data == "menu:settings":
        show_settings(api, store, st, msg_id)
    elif data == "menu:login":
        st.awaiting_text = "login_email"
        st.temp["panel_msg_id"] = api.edit(st.chat_id, msg_id, "🔑 Masukkan <b>email</b> untuk login:", [[("❌ Batal", "flow:cancel")]])
    elif data == "menu:regis":
        st.awaiting_text = "reg_email"
        st.temp["panel_msg_id"] = api.edit(st.chat_id, msg_id, "📝 Masukkan <b>email baru</b> untuk registrasi:", [[("❌ Batal", "flow:cancel")]])
    elif data.startswith("accp:"):
        show_accounts(api, store, st, msg_id, page=int(data.split(":")[1]))
    elif data.startswith("acc:"):
        names = st.temp.get("acc_names") or [a["name"] for a in visible_accounts(store)]
        st.temp["acc_names"] = names
        idx = int(data.split(":")[1])
        if 0 <= idx < len(names):
            sess = names[idx]
            st.temp["in_account_menu"] = True
            api.edit(st.chat_id, msg_id, BUSY_MSG)
            start_worker(api, store, st, lambda a, ws, s: show_account_detail(a, ws, s, sess, int(s.temp.get("panel_msg_id") or 0)))
    elif data.startswith("act:"):
        saved_sess = store.get_setting("tg_active_sess")
        if saved_sess and st.active_sess == "akun_1":
            st.active_sess = saved_sess
        st.temp["in_account_menu"] = True
        if data == "act:detail":
            api.edit(st.chat_id, msg_id, BUSY_MSG)
            start_worker(api, store, st, lambda a, ws, s: show_account_detail(a, ws, s, s.active_sess, int(s.temp.get("panel_msg_id") or 0)))
        elif data == "act:myorder":
            api.edit(st.chat_id, msg_id, BUSY_MSG)
            start_worker(api, store, st, lambda a, ws, s: show_my_orders(a, ws, s, int(s.temp.get("panel_msg_id") or 0)))
        elif data == "act:order":
            saved_cart = TokopediaClient(store, st.active_sess).get_saved_cart()
            if saved_cart:
                api.edit(st.chat_id, msg_id, BUSY_MSG)
                start_worker(api, store, st, run_order_worker, "")
            else:
                st.awaiting_text = "order_link"
                st.temp["panel_msg_id"] = api.edit(
                    st.chat_id, msg_id,
                    "🛒 Paste <b>link produk / product_id</b>:",
                    [[("⬅️ Kembali ke Akun", "act:detail")]],
                )
        elif data == "act:relogin":
            client = TokopediaClient(store, st.active_sess)
            email = str(client.cfg.get("email") or client.cfg.get("account_key") or "").strip().lower()
            if not email:
                api.edit(st.chat_id, msg_id, "❌ Email akun tidak tersimpan.", [[("🏠 Home", "menu:home")]])
                return
            api.edit(st.chat_id, msg_id, BUSY_MSG)
            start_worker(api, store, st, run_login_worker, email)
        elif data == "act:addr":
            def _do_addr(_api: TgApi, w_store: SessionStore, _st: ChatState) -> None:
                from .flows import ensure_tg_address
                c = TokopediaClient(w_store, _st.active_sess)
                c.cfg["buyer_addr_id"] = ""
                ensure_tg_address(c)
                show_account_detail(_api, w_store, _st, _st.active_sess, int(_st.temp.get("panel_msg_id") or 0))
            api.edit(st.chat_id, msg_id, "📍 <b>Mengisi alamat otomatis...</b>\n<i>Mohon tunggu, jangan chat/spam klik.</i>")
            start_worker(api, store, st, _do_addr)
        elif data == "act:delask":
            api.edit(st.chat_id, msg_id, f"⚠️ Yakin hapus akun <code>{esc(st.active_sess)}</code>?", [
                [("🗑 Ya, Hapus Permanen", "act:delok"), ("❌ Batal", "act:detail")],
            ])
        elif data == "act:delok":
            store.delete_account(st.active_sess)
            store.set_setting("tg_active_sess", "")
            show_accounts(api, store, st, msg_id)
    elif data == "set:proxy":
        st.awaiting_text = "set_proxy"
        st.temp["panel_msg_id"] = api.edit(st.chat_id, msg_id, "🌐 Kirim proxy (<code>http://user:pass@ip:port</code>, <code>ip:port:user:pass</code>, atau <code>off</code>):", [[("❌ Batal", "flow:cancel")]])
    elif data == "set:proxy_off":
        store.set_setting("default_proxy", "")
        if st.active_sess and store.load_session(st.active_sess):
            TokopediaClient(store, st.active_sess).set_proxy(None)
        show_settings(api, store, st, msg_id)
    elif data == "set:pw":
        st.awaiting_text = "set_pw"
        st.temp["panel_msg_id"] = api.edit(st.chat_id, msg_id, "🔐 Kirim <b>password default</b> baru:", [[("❌ Batal", "flow:cancel")]])
    elif data == "dev:random":
        store.set_device_setup("random")
        show_settings(api, store, st, msg_id)
    elif data == "dev:brand":
        st.awaiting_text = "set_brand"
        st.temp["panel_msg_id"] = api.edit(st.chat_id, msg_id, "📱 Kirim nama <b>brand</b> (mis. <code>realme</code>, <code>xiaomi</code>, <code>samsung</code>):", [[("❌ Batal", "flow:cancel")]])
    elif data == "set:addr_info":
        st.temp["wizard_msg_id"] = msg_id
        start_worker(api, store, st, run_addr_setup_worker)


def _handle_text(api: TgApi, store: SessionStore, st: ChatState, text: str, msg_id: int = 0) -> None:
    if text in ("/start", "/menu", "/home"):
        st.awaiting_text = ""
        api.delete_msg(st.chat_id, msg_id)
        if store.get_setting("tg_tos_accepted") != "1":
            show_tos(api, store, st)
        else:
            show_home(api, store, st)
        return
    if text == "/sk":
        st.awaiting_text = ""
        api.delete_msg(st.chat_id, msg_id)
        show_tos(api, store, st)
        return
    if st.wait_event is not None:
        api.delete_msg(st.chat_id, msg_id)
        pid = int(st.temp.get("panel_msg_id") or 0)
        if pid > 0:
            api.edit(st.chat_id, pid, BUSY_MSG)
        st.resolve_wait(text)
        return
    if st.busy:
        api.delete_msg(st.chat_id, msg_id)
        return
    mode = st.awaiting_text
    st.awaiting_text = ""
    pid = int(st.temp.get("panel_msg_id") or 0)
    if mode:
        api.delete_msg(st.chat_id, msg_id)
    if mode == "login_email":
        if pid > 0:
            api.edit(st.chat_id, pid, BUSY_MSG)
        start_worker(api, store, st, run_login_worker, text)
    elif mode == "reg_email":
        if pid > 0:
            api.edit(st.chat_id, pid, BUSY_MSG)
        start_worker(api, store, st, run_regis_worker, text)
    elif mode == "order_link":
        if pid > 0:
            api.edit(st.chat_id, pid, BUSY_MSG)
        start_worker(api, store, st, run_order_worker, text)
    elif mode == "set_proxy":
        off_val = text.lower() in ("off", "none", "hapus")
        try:
            norm = None if off_val else normalize_proxy(text)
        except ValueError:
            norm = None
        if not off_val and not norm:
            api.edit(st.chat_id, pid, "❌ Format proxy tidak valid.", [[("🔄 Coba Lagi", "set:proxy"), ("⬅️ Pengaturan", "menu:settings")]])
            return
        if norm:
            store.save_proxy(text, norm, label="tg")
        store.set_setting("default_proxy", norm or "")
        if st.active_sess and store.load_session(st.active_sess):
            TokopediaClient(store, st.active_sess).set_proxy(norm)
        show_settings(api, store, st, pid)
    elif mode == "set_pw":
        store.set_setting("default_password", text)
        show_settings(api, store, st, pid)
    elif mode == "set_brand":
        store.set_device_setup("brand", brand=text.strip().lower())
        show_settings(api, store, st, pid)
    else:
        if store.get_setting("tg_tos_accepted") != "1":
            show_tos(api, store, st)
        else:
            show_home(api, store, st)


def _safe_err_reply(api: TgApi, chat_id: int) -> None:
    try: api.send(chat_id, "⚠️ Terjadi kendala, silakan coba lagi.", [[("🏠 Home", "menu:home")]])
    except Exception: pass

def _get_user_store(stores: dict[int, SessionStore], db_dir: Path, chat_id: int) -> SessionStore:
    if chat_id not in stores:
        db_dir.mkdir(parents=True, exist_ok=True)
        stores[chat_id] = SessionStore(db_dir / f"{chat_id}.db")
    return stores[chat_id]


def run_telegram_bot(token: str, allowed_ids: Optional[set[int]] = None, db_path: Path = DEFAULT_DB_PATH) -> int:
    db_dir = db_path.parent / "db_users"
    stores: dict[int, SessionStore] = {}
    tracker = ChatCleanupTracker(db_dir / "_cleanup_state.json", db_dir=db_dir)
    api = TgApi(token, tracker=tracker)
    me = api.call("getMe").get("result") or {}
    print(f"[TG] Bot aktif: @{me.get('username') or '?'} (multi-user isolated, allowed_ids={sorted(allowed_ids) if allowed_ids else 'SEMUA'})")
    states: dict[int, ChatState] = {}
    offset = 0
    try:
        while True:
            try:
                updates = api.get_updates(offset=offset, timeout=25)
            except KeyboardInterrupt:
                return 0
            except Exception as exc:
                print(f"[TG] Polling error: {exc}", flush=True)
                time.sleep(3)
                continue
            for upd in updates:
                offset = max(offset, int(upd["update_id"]) + 1)
                if "callback_query" in upd:
                    cb = upd["callback_query"]
                    cid = int(((cb.get("message") or {}).get("chat") or {}).get("id") or 0)
                    uid = int((cb.get("from") or {}).get("id") or 0)
                    if allowed_ids and uid not in allowed_ids and cid not in allowed_ids:
                        api.answer_cb(cb["id"], "Akses ditolak.")
                        continue
                    st = states.setdefault(cid, ChatState(cid))
                    cb_data = str(cb.get("data") or "")
                    if st.busy and cb_data != "flow:cancel" and not (cb_data.startswith("btn:") and st.wait_event is not None):
                        api.answer_cb(cb["id"], "⏳ Sedang proses, mohon tunggu...")
                        continue
                    cb_mid = int((cb.get("message") or {}).get("message_id") or 0)
                    tracker.record(cid, cb_mid)
                    api.answer_cb(cb["id"])
                    user_store = _get_user_store(stores, db_dir, cid)
                    try:
                        _handle_callback(api, user_store, st, cb_data, cb_mid)
                    except Exception as exc:
                        print(f"[TG-CB-ERR] chat={cid}: {exc}", flush=True)
                        _safe_err_reply(api, cid)
                elif "message" in upd:
                    msg = upd["message"]
                    cid = int((msg.get("chat") or {}).get("id") or 0)
                    uid = int((msg.get("from") or {}).get("id") or 0)
                    if allowed_ids and uid not in allowed_ids and cid not in allowed_ids:
                        continue
                    in_mid = int(msg.get("message_id") or 0)
                    tracker.record(cid, in_mid)
                    txt = str(msg.get("text") or "").strip()
                    if not txt:
                        continue
                    st = states.setdefault(cid, ChatState(cid))
                    user_store = _get_user_store(stores, db_dir, cid)
                    try:
                        _handle_text(api, user_store, st, txt, in_mid)
                    except Exception as exc:
                        print(f"[TG-MSG-ERR] chat={cid}: {exc}", flush=True)
                        _safe_err_reply(api, cid)
            tracker.run_tick(api, states)
    except KeyboardInterrupt:
        return 0
    finally:
        for s in stores.values():
            try:
                s.conn.close()
            except Exception:
                pass
