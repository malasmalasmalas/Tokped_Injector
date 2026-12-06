from __future__ import annotations

from .common import *


class MenuReloginTests(unittest.TestCase):
    def test_auth_output_redacts_tokens(self) -> None:
        output = _safe_body_for_output(json.dumps({
            "data": {"login_token": {"access_token": "secret-access", "refresh_token": "secret-refresh"}},
            "validateToken": "secret-validate",
        }))
        self.assertNotIn("secret-", output)
        self.assertEqual(json.loads(output)["data"]["login_token"]["access_token"], "***")
        self.assertEqual(json.loads(output)["validateToken"], "***")

    def test_dashboard_card_wraps_without_losing_error_text(self) -> None:
        message = "Voucher gagal: API error code=98001004: Anda telah mengisi bidang dengan salah"
        card = _dashboard_card("Info", [("Sinkronisasi", message)])
        normalized = " ".join(card.replace("|", " ").split())
        self.assertIn("98001004", normalized)
        self.assertIn("Anda telah mengisi bidang dengan salah", normalized)
    def test_401_marks_session_expired_without_changing_account_context(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "expired@example.com")
                client.cfg.update({
                    "email": "expired@example.com",
                    "proxy": "http://127.0.0.1:8080",
                    "buyer_addr_id": "ADDR-1",
                    "checkout_context": {"checkpoint": "BILL_READY"},
                    "auth": {"access_token": "old", "refresh_token": "old-refresh"},
                })
                client.cfg["headers"].update({
                    "Cookie": "session=old",
                    "Tokopro-Accounts-Authorization": "Bearer old",
                    "O-BRUC-NTID": "old-ntid",
                })
                client.cfg["gql_headers"].update({
                    "Accounts-Authorization": "Bearer old",
                    "Authorization": "Bearer old",
                    "X-User-ID": "1",
                })
                client.save()
                preserved = {
                    key: json.loads(json.dumps(client.cfg.get(key)))
                    for key in ("device_pk", "device_profile", "common_query", "proxy", "buyer_addr_id", "checkout_context")
                }

                class ExpiredHttpClient:
                    def __init__(self, **_: object) -> None:
                        pass

                    def request(self, *_: object) -> HttpResponse:
                        return HttpResponse(401, {}, '{"message":"your session has expired, please login again"}')

                with mock.patch("tokopedia_client.client.HttpClient", ExpiredHttpClient):
                    with self.assertRaisesRegex(FlowStepError, "HTTP 401"):
                        client.dispatch("profile", "account", "GET", "https://example.test", quiet=True)

                reloaded = store.load_session("expired@example.com")
                self.assertIsNotNone(reloaded)
                assert reloaded is not None
                self.assertEqual(reloaded["auth"], {"expired": True, "refresh_token": "old-refresh"})
                self.assertTrue({"Cookie", "Tokopro-Accounts-Authorization", "O-BRUC-NTID"}.isdisjoint(reloaded["headers"]))
                self.assertTrue({"Accounts-Authorization", "Authorization", "X-User-ID"}.isdisjoint(reloaded["gql_headers"]))
                for key, expected in preserved.items():
                    self.assertEqual(reloaded[key], expected)
                account = store.list_accounts()[0]
                self.assertTrue(json.loads(account["auth_json"])["expired"])
                self.assertFalse(account["tokopro_accounts_auth"])
            finally:
                store.conn.close()

    def test_relogin_replaces_only_auth_on_same_session(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "same-row")
                client.cfg.update({
                    "account_key": "user@example.com",
                    "email": "user@example.com",
                    "password": "stored-secret",
                    "proxy": "http://127.0.0.1:8080",
                    "buyer_addr_id": "ADDR-1",
                    "checkout_context": {"checkpoint": "BILL_READY", "request_id": "REQ"},
                    "auth": {"expired": True},
                })
                client.save()
                row_id = store.conn.execute("SELECT id FROM sessions WHERE name = ?", (client.session_name,)).fetchone()[0]
                device_count = store.conn.execute("SELECT count(*) FROM devices").fetchone()[0]
                preserved = {
                    key: json.loads(json.dumps(client.cfg.get(key)))
                    for key in ("device_pk", "device_profile", "common_query", "proxy", "buyer_addr_id", "checkout_context")
                }

                def fake_auth(email: str, password: str, live: bool) -> int:
                    self.assertEqual((email, password, live), ("user@example.com", "stored-secret", True))
                    client.cfg["auth"] = {"access_token": "new-token"}
                    client.cfg["headers"]["Tokopro-Accounts-Authorization"] = "Bearer new-token"
                    client.cfg["gql_headers"]["Accounts-Authorization"] = "Bearer new-token"
                    client.save()
                    return 0

                with mock.patch("tokopedia_client.menu._ask_password", return_value="stored-secret"), mock.patch.object(client, "flow_auth", side_effect=fake_auth):
                    with contextlib.redirect_stdout(io.StringIO()):
                        _relogin_existing(client)

                reloaded = store.load_session("same-row")
                self.assertIsNotNone(reloaded)
                assert reloaded is not None
                self.assertEqual(store.conn.execute("SELECT id FROM sessions WHERE name = ?", (client.session_name,)).fetchone()[0], row_id)
                self.assertEqual(store.conn.execute("SELECT count(*) FROM devices").fetchone()[0], device_count)
                self.assertEqual(reloaded["auth"], {"access_token": "new-token"})
                self.assertEqual(reloaded["headers"]["Tokopro-Accounts-Authorization"], "Bearer new-token")
                for key, expected in preserved.items():
                    self.assertEqual(reloaded[key], expected)
            finally:
                store.conn.close()

    def test_failed_relogin_keeps_non_auth_session_context(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "failed-relogin")
                client.cfg.update({
                    "email": "user@example.com",
                    "password": "stored-secret",
                    "proxy": "socks5://127.0.0.1:1080",
                    "buyer_addr_id": "ADDR-2",
                    "checkout_context": {"checkpoint": "CART_ADDED"},
                    "auth": {"expired": True},
                })
                client.save()
                preserved = {
                    key: json.loads(json.dumps(client.cfg.get(key)))
                    for key in ("device_pk", "device_profile", "common_query", "proxy", "buyer_addr_id", "checkout_context")
                }

                def fail_auth(*_: object, **__: object) -> int:
                    client.cfg["auth"] = {}
                    client.cfg["headers"].pop("Tokopro-Accounts-Authorization", None)
                    client.save()
                    raise FlowStepError("login ditolak")

                with mock.patch("tokopedia_client.menu._ask_password", return_value="stored-secret"), mock.patch.object(client, "flow_auth", side_effect=fail_auth):
                    with self.assertRaisesRegex(FlowStepError, "login ditolak"):
                        _relogin_existing(client)

                reloaded = store.load_session("failed-relogin")
                self.assertIsNotNone(reloaded)
                assert reloaded is not None
                self.assertEqual(reloaded["auth"], {})
                for key, expected in preserved.items():
                    self.assertEqual(reloaded[key], expected)
            finally:
                store.conn.close()

    def test_expired_detail_relogin_uses_hidden_saved_password_and_returns_active(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "menu-relogin")
                client.cfg.update({
                    "email": "user@example.com",
                    "password": "stored-secret",
                    "auth": {"expired": True},
                })
                client.cfg["headers"].pop("Tokopro-Accounts-Authorization", None)
                client.save()

                def fake_auth(active: TokopediaClient, *_: object, **__: object) -> int:
                    active.cfg["auth"] = {"access_token": "new-token"}
                    active.cfg["headers"]["Tokopro-Accounts-Authorization"] = "Bearer new-token"
                    active.save()
                    return 0

                output = io.StringIO()
                with mock.patch("tokopedia_client.menu._ask", side_effect=["2", "0"]), \
                     mock.patch("tokopedia_client.menu.getpass.getpass", return_value="") as hidden, \
                     mock.patch.object(TokopediaClient, "flow_auth", autospec=True, side_effect=fake_auth), \
                     mock.patch.object(TokopediaClient, "fetch_account_profile", return_value={}), \
                     mock.patch.object(TokopediaClient, "fetch_vouchers", return_value=[]), \
                     contextlib.redirect_stdout(output):
                    self.assertEqual(_show_account_detail(store, "menu-relogin"), "back")

                rendered = output.getvalue()
                self.assertIn("SESI EXPIRED", rendered)
                self.assertIn("LOGIN AKTIF", rendered)
                self.assertNotIn("stored-secret", rendered)
                hidden.assert_called_once()
                self.assertEqual(store.load_session("menu-relogin")["password"], "stored-secret")
                self.assertEqual(store.conn.execute("SELECT count(*) FROM sessions").fetchone()[0], 1)
                self.assertIn("Tokopro-Accounts-Authorization", store.load_session("menu-relogin")["headers"])
            finally:
                store.conn.close()

    def test_password_prompt_never_prints_saved_password(self) -> None:
        output = io.StringIO()
        with mock.patch("tokopedia_client.menu.getpass.getpass", return_value="") as hidden, contextlib.redirect_stdout(output):
            self.assertEqual(_ask_password("stored-secret"), "stored-secret")
        self.assertNotIn("stored-secret", output.getvalue())
        self.assertIn("password tersimpan", hidden.call_args.args[0])

    def test_voucher_list_sends_capture_required_query(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "voucher")
                seen: dict[str, str] = {}

                def fake_dispatch(flow: str, step: str, method: str, url: str, **_: object) -> tuple[int, str]:
                    seen["url"] = url
                    return 0, '{"code":0,"message":"success","data":{"vouchers":[]}}'

                client.dispatch = fake_dispatch  # type: ignore[method-assign]
                self.assertEqual(client.fetch_vouchers(), [])
                query = urllib.parse.parse_qs(urllib.parse.urlsplit(seen["url"]).query)
                self.assertEqual(
                    {key: query[key] for key in ("current_tab", "offset", "count", "status")},
                    {"current_tab": ["0"], "offset": ["0"], "count": ["15"], "status": ["1"]},
                )
            finally:
                store.conn.close()

    def test_failed_voucher_claim_hides_voucher_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "voucher-fail")
                vid = "7707535787918673671"

                def fake_dispatch(*_: object, **__: object) -> tuple[int, str]:
                    return 0, json.dumps({
                        "code": 0,
                        "message": "success",
                        "data": {"voucher_info": {"succeed_vouchers": {}, "failed_vouchers": {vid: {"reason": "Kuota habis"}}}},
                    })

                client.dispatch = fake_dispatch  # type: ignore[method-assign]
                res = client.claim_incentive(vid, live=True)
                self.assertFalse(res["ok"])
                self.assertEqual(res["claimed_ids"], [])
                self.assertEqual(res["failed_vouchers"], {})
                self.assertNotIn(vid, json.dumps(res))
                self.assertIn("Kuota habis", res["detail"])
            finally:
                store.conn.close()

