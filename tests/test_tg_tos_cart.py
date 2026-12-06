from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.common import FlowStepError, SessionStore, TokopediaClient
from tokopedia_client.menu.order_flow import run_order_flow
from tokopedia_client.tg.api import ChatState
from tokopedia_client.tg.bot import _handle_callback, _handle_text
from tokopedia_client.tg.flows import run_login_worker, run_regis_worker
from tokopedia_client.tg.menus import show_account_detail, visible_accounts
from tokopedia_client.tg.order_worker import run_order_worker


class _FakeTgApi:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, object]] = []
        self._next_id = 10

    def _rec(self, kind: str, text: str, buttons: object) -> int:
        self._next_id += 1
        self.calls.append((kind, text, buttons))
        return self._next_id

    def send(self, chat_id: int, text: str, buttons=None) -> int:
        return self._rec("send", text, buttons)

    def edit(self, chat_id: int, msg_id: int, text: str, buttons=None) -> int:
        return self._rec("edit", text, buttons)

    def send_photo(self, chat_id: int, photo_path: Path, caption: str, buttons=None) -> int:
        return self._rec("send_photo", caption, buttons)

    def edit_caption(self, chat_id: int, msg_id: int, photo_path: Path, caption: str, buttons=None) -> int:
        return self._rec("edit_caption", caption, buttons)

    def delete_msg(self, chat_id: int, msg_id: int) -> None:
        self.calls.append(("delete", str(msg_id), None))


def _fake_pdp(pid: str, sku_id: str, label: str, cid: str) -> tuple[dict[str, object], dict[str, object]]:
    info = {
        "pid": pid,
        "sku_id": sku_id,
        "resolved_url": f"https://example.test/{pid}",
        "pdp_context": {"product_id": pid, "sku_id": sku_id, "seller_id": "99", "warehouse_id": "88", "bill_info_server_params": "sp"},
        "skus": [
            {"sku_id": sku_id, "label": label, "stock": 5, "price_str": "Rp10.000"},
            {"sku_id": f"{sku_id}9", "label": f"{label} B", "stock": 3, "price_str": "Rp12.000"},
        ],
        "checkout_context": {"product_id": pid},
        "traffic_source_list": [6],
    }
    return info, {"data": {"cart_item_id": cid}}


class TestTgTosAndCartPersistence(unittest.TestCase):
    def test_new_user_start_shows_tos_until_accepted_and_keeps_menus(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = SessionStore(Path(td) / "chat.db")
            try:
                api = _FakeTgApi()
                st = ChatState(chat_id=101)

                _handle_text(api, store, st, "/start", msg_id=1)
                kind, txt, btns = api.calls[-1]
                self.assertEqual(kind, "send")
                self.assertIn("daftar, login, dan pantau", txt.lower())
                self.assertIn("hp dengan set terbaik", txt.lower())
                self.assertEqual(btns, [[("✅ Setuju & Lanjut", "tos:accept")]])

                _handle_callback(api, store, st, "tos:accept", msg_id=11)
                self.assertEqual(store.get_setting("tg_tos_accepted"), "1")
                _k2, _t2, home_btns = api.calls[-1]
                flat_cb = [cb for row in (home_btns or []) for _lbl, cb in row]
                self.assertIn("menu:login", flat_cb)
                self.assertIn("menu:regis", flat_cb)
                self.assertIn("menu:accounts", flat_cb)
                self.assertIn("menu:settings", flat_cb)
                self.assertIn("menu:tos", flat_cb)

                api.calls.clear()
                _handle_text(api, store, st, "/start", msg_id=2)
                _k3, _t3, home_btns2 = api.calls[-1]
                flat_cb2 = [cb for row in (home_btns2 or []) for _lbl, cb in row]
                self.assertIn("menu:login", flat_cb2)
            finally:
                store.conn.close()

    def test_add_to_cart_persists_across_back_cancel_and_account_detail(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "cart.db"
            store = SessionStore(db)
            try:
                client = TokopediaClient(store, "buyer1")
                client.cfg["buyer_addr_id"] = "ADDR1"
                client.cfg["auth"] = {"expired": False}
                client.cfg["headers"]["Tokopro-Accounts-Authorization"] = "Bearer ok"
                client.save()

                pdp1, resp1 = _fake_pdp("1001", "2001", "Varian A", "CART_1")
                with mock.patch.object(TokopediaClient, "inspect_pdp", return_value=pdp1), mock.patch.object(
                    TokopediaClient, "dispatch", return_value=(0, json.dumps(resp1))
                ):
                    added = client.add_to_cart(pdp1, count=2, live=True)
                self.assertEqual(added["cart_item_id"], "CART_1")

                reloaded = TokopediaClient(store, "buyer1").get_saved_cart()
                self.assertEqual(len(reloaded), 1)
                self.assertEqual(reloaded[0]["cart_item_id"], "CART_1")
                self.assertEqual(reloaded[0]["count"], 2)
                self.assertEqual(reloaded[0]["label"], "Varian A")

                # CLI: selecting back (0) must NOT delete saved_cart
                with mock.patch("builtins.input", return_value="0"):
                    run_order_flow(TokopediaClient(store, "buyer1"), lambda _c: None)
                self.assertEqual(len(TokopediaClient(store, "buyer1").get_saved_cart()), 1)

                # Telegram: add 2nd item, click Back before finishing 2nd item, then Back to Account Detail -> CART_1 stays
                api = _FakeTgApi()
                st = ChatState(chat_id=55, active_sess="buyer1")
                st.temp["panel_msg_id"] = 20

                def _driver() -> None:
                    for _ in range(100):
                        if st.wait_event is not None:
                            break
                        time.sleep(0.01)
                    st.resolve_wait("more")
                    for _ in range(100):
                        if st.wait_event is not None:
                            break
                        time.sleep(0.01)
                    st.resolve_wait("back")
                    for _ in range(100):
                        if st.wait_event is not None:
                            break
                        time.sleep(0.01)
                    st.resolve_wait("back_acc")

                t = threading.Thread(target=_driver, daemon=True)
                t.start()
                with mock.patch.object(TokopediaClient, "refresh_account_token"), mock.patch.object(
                    TokopediaClient, "fetch_account_profile", return_value={}
                ), mock.patch.object(TokopediaClient, "fetch_vouchers", return_value=[]):
                    run_order_worker(api, store, st, "")
                t.join(timeout=2)

                still_saved = TokopediaClient(store, "buyer1").get_saved_cart()
                self.assertEqual(len(still_saved), 1)
                self.assertEqual(still_saved[0]["cart_item_id"], "CART_1")
                last_kind, last_txt, last_btns = api.calls[-1]
                self.assertEqual(last_kind, "edit")
                self.assertIn("1 produk tersimpan", last_txt)
                self.assertEqual(last_btns[0][0], ("🛒 Order (1 Di Cart)", "act:order"))

                # Successful order finalization clears saved_cart
                c2 = TokopediaClient(store, "buyer1")
                with mock.patch.object(c2, "fetch_pay_result", return_value={"payment_code": "VA123"}):
                    c2._finalize_order_success(json.dumps({"code": 0, "data": {"main_order_id": ["ORD1"], "combo_id": "CMB1"}}))
                self.assertEqual(TokopediaClient(store, "buyer1").get_saved_cart(), [])
            finally:
                store.conn.close()

    def test_unfinished_registration_removed_from_db_while_existing_kept(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = SessionStore(Path(td) / "reg.db")
            try:
                api = _FakeTgApi()
                st = ChatState(chat_id=77)
                st.temp["panel_msg_id"] = 30

                def _setup(s: SessionStore, sess_name: str, email: str = "") -> TokopediaClient:
                    c = TokopediaClient(s, sess_name)
                    c.cfg["email"] = email
                    c.cfg["account_key"] = email
                    c.save()
                    return c

                with mock.patch("tokopedia_client.tg.flows._setup_clean_device_for_account", side_effect=_setup), mock.patch.object(
                    TokopediaClient, "check_register_email", return_value={"is_exist": False, "is_valid": True, "error": "", "enc_pwd": "e", "h_val": "h"}
                ), mock.patch.object(TokopediaClient, "flow_register", side_effect=FlowStepError("OTP gagal")):
                    with self.assertRaises(FlowStepError):
                        run_regis_worker(api, store, st, "gagal@mail.test")

                self.assertIsNone(store.load_session("gagal_at_mail_dot_test"))
                self.assertEqual(visible_accounts(store), [])

                # Unfinished orphan left in DB is also hidden by visible_accounts
                orphan = TokopediaClient(store, "orphan")
                orphan.cfg["email"] = "orphan@mail.test"
                orphan.save()
                self.assertEqual(visible_accounts(store), [])

                # Existing expired account is NOT deleted if relogin fails
                existing = TokopediaClient(store, "aktif_lama")
                existing.cfg["email"] = "lama@mail.test"
                existing.cfg["account_key"] = "lama@mail.test"
                existing.cfg["password"] = "secret"
                existing.cfg["auth"] = {"expired": True}
                existing.save()
                self.assertEqual([a["name"] for a in visible_accounts(store)], ["aktif_lama"])

                with mock.patch("tokopedia_client.tg.flows._setup_clean_device_for_account", side_effect=_setup), mock.patch.object(
                    TokopediaClient, "flow_auth", side_effect=FlowStepError("batal")
                ):
                    with self.assertRaises(FlowStepError):
                        run_login_worker(api, store, st, "lama@mail.test")

                self.assertIsNotNone(store.load_session("aktif_lama"))
            finally:
                store.conn.close()


if __name__ == "__main__":
    unittest.main()
