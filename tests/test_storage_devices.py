from __future__ import annotations

from .common import *


class StorageDevicesTests(unittest.TestCase):
    def test_database_encrypts_secrets_and_sanitizes_logs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "secure@example.com")
                client.cfg.update({
                    "email": "secure@example.com",
                    "password": "password-secret",
                    "proxy": "http://proxy-user:proxy-secret@127.0.0.1:8080",
                    "sample_x_argus": "argus-secret",
                    "auth": {"access_token": "access-secret", "refresh_token": "refresh-secret"},
                })
                client.cfg["headers"].update({
                    "Cookie": "cookie-secret",
                    "Tokopro-Accounts-Authorization": "Bearer access-secret",
                    "O-BRUC-NTID": "ntid-secret",
                })
                client.cfg["gql_headers"]["Accounts-Authorization"] = "Bearer access-secret"
                client.save()
                store.set_setting("default_password", "default-password-secret")
                store.set_setting("default_proxy", "http://default-user:default-secret@127.0.0.1:8081")
                proxy_id = store.save_proxy(
                    "proxy-user:proxy-secret@127.0.0.1:8080",
                    "http://proxy-user:proxy-secret@127.0.0.1:8080",
                    label="secure",
                )
                store.log_request(
                    client.session_name,
                    "auth",
                    "login",
                    "POST",
                    "https://example.test/login?access_token=query-secret",
                    {"Authorization": "Bearer header-secret", "Cookie": "cookie-secret"},
                    '{"password":"body-secret"}',
                    200,
                    '{"access_token":"response-secret"}',
                )

                row = store.conn.execute("SELECT * FROM sessions WHERE name = ?", (client.session_name,)).fetchone()
                secret_columns = (
                    "password", "cookie", "tokopro_accounts_auth", "o_bruc_ntid", "sample_x_argus",
                    "proxy", "auth_json", "common_headers_json", "gql_headers_json",
                )
                stored = "\n".join(str(row[key] or "") for key in secret_columns)
                for secret in ("password-secret", "proxy-secret", "argus-secret", "access-secret", "refresh-secret", "cookie-secret", "ntid-secret"):
                    self.assertNotIn(secret, stored)
                self.assertTrue(all(str(row[key] or "").startswith("dpapi:v1:") for key in secret_columns))
                settings_raw = "\n".join(row[0] for row in store.conn.execute(
                    "SELECT value FROM settings WHERE key IN ('default_password', 'default_proxy')"
                ))
                self.assertNotIn("default-password-secret", settings_raw)
                self.assertNotIn("default-secret", settings_raw)
                proxy_row = store.conn.execute("SELECT raw_input, normalized_url FROM proxies WHERE id = ?", (proxy_id,)).fetchone()
                self.assertNotIn("proxy-secret", "\n".join(proxy_row))
                log = store.conn.execute("SELECT url, req_headers_json, req_body, resp_body_preview FROM request_logs ORDER BY id DESC LIMIT 1").fetchone()
                self.assertEqual((log[0], log[1]), ("https://example.test/login", "{}"))
                self.assertNotIn("body-secret", str(log[2] or ""))
                self.assertNotIn("response-secret", str(log[3] or ""))

                reloaded = store.load_session(client.session_name)
                self.assertIsNotNone(reloaded)
                assert reloaded is not None
                self.assertEqual(reloaded["password"], "password-secret")
                self.assertEqual(reloaded["auth"]["refresh_token"], "refresh-secret")
                self.assertEqual(reloaded["headers"]["Cookie"], "cookie-secret")
                self.assertEqual(reloaded["proxy"], "http://proxy-user:proxy-secret@127.0.0.1:8080")
                self.assertEqual(store.get_setting("default_password"), "default-password-secret")
                self.assertEqual(store.get_proxy(proxy_id), "http://proxy-user:proxy-secret@127.0.0.1:8080")
            finally:
                store.conn.close()

    def test_plaintext_database_secrets_migrate_in_place(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "sessions.db"
            store = SessionStore(db_path)
            client = TokopediaClient(store, "legacy")
            client.save()
            store.conn.execute(
                "UPDATE sessions SET password = ?, auth_json = ?, common_headers_json = ?, gql_headers_json = ?, proxy = ? WHERE name = ?",
                (
                    "legacy-password",
                    '{"access_token":"legacy-token"}',
                    '{"Cookie":"legacy-cookie"}',
                    '{"Accounts-Authorization":"Bearer legacy-token"}',
                    "http://legacy-user:legacy-proxy@127.0.0.1:8080",
                    "legacy",
                ),
            )
            store.conn.execute("INSERT INTO settings(key, value) VALUES ('default_password', 'legacy-default')")
            store.conn.execute(
                "INSERT INTO request_logs(session_name, flow_name, step_name, method, url, req_headers_json, req_body, status_code, resp_body_preview, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("legacy", "auth", "login", "POST", "https://example.test?q=legacy-query", '{"Cookie":"legacy-cookie"}', "legacy-body", 200, "legacy-response", "now"),
            )
            store.conn.commit()
            store.conn.close()

            migrated = SessionStore(db_path)
            try:
                cfg = migrated.load_session("legacy")
                self.assertIsNotNone(cfg)
                assert cfg is not None
                self.assertEqual(cfg["password"], "legacy-password")
                self.assertEqual(cfg["auth"]["access_token"], "legacy-token")
                self.assertEqual(cfg["headers"]["Cookie"], "legacy-cookie")
                self.assertEqual(cfg["proxy"], "http://legacy-user:legacy-proxy@127.0.0.1:8080")
                self.assertEqual(migrated.get_setting("default_password"), "legacy-default")
                row = migrated.conn.execute("SELECT password, auth_json, common_headers_json, gql_headers_json, proxy FROM sessions WHERE name = 'legacy'").fetchone()
                self.assertTrue(all(value.startswith("dpapi:v1:") for value in row))
                log = migrated.conn.execute("SELECT url, req_headers_json, req_body, resp_body_preview FROM request_logs LIMIT 1").fetchone()
                self.assertEqual(tuple(log), ("https://example.test", "{}", "legacy-body", "legacy-response"))
            finally:
                migrated.conn.close()

    def test_fixed_model_randomizes_system_and_identity_per_account(self) -> None:
        first = random_device_profile(brand="xiaomi")
        second = random_device_profile(brand="xiaomi", model=first["model"])
        self.assertEqual(first["model"], second["model"])
        self.assertEqual(first["codename"], second["codename"])
        self.assertNotEqual(first["build_id"], second["build_id"])
        self.assertNotEqual(first["build_fingerprint"], second["build_fingerprint"])
        self.assertNotEqual(first["vendor_fingerprint"], second["vendor_fingerprint"])
        self.assertNotEqual(first["serial_number"], second["serial_number"])
        self.assertNotEqual(first["device_id"], second["device_id"])
        self.assertNotEqual(first["openudid"], second["openudid"])
        self.assertNotEqual(first["user_agent"], second["user_agent"])

    def test_saved_brand_setup_applies_only_to_new_accounts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                setup = store.set_device_setup("brand", "xiaomi")
                first = TokopediaClient(store, "first@example.com")
                first_snapshot = dict(first.cfg["device_profile"])
                reloaded = TokopediaClient(store, "first@example.com")
                second = TokopediaClient(store, "second@example.com")

                self.assertEqual(setup, {"mode": "brand", "brand": "xiaomi"})
                self.assertEqual(first.cfg["device_profile"]["brand"].lower(), "xiaomi")
                self.assertEqual(second.cfg["device_profile"]["brand"].lower(), "xiaomi")
                self.assertEqual(reloaded.cfg["device_profile"], first_snapshot)
                for key in ("build_id", "serial_number", "openudid", "device_id", "iid", "user_agent"):
                    self.assertNotEqual(first.cfg["device_profile"][key], second.cfg["device_profile"][key])
                self.assertEqual(store.conn.execute("SELECT count(*) FROM devices").fetchone()[0], 2)
            finally:
                store.conn.close()

    def test_saved_random_setup_creates_complete_independent_profiles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                store.set_device_setup("random")
                first = TokopediaClient(store, "random-1")
                second = TokopediaClient(store, "random-2")
                required = {"brand", "model", "build_id", "build_fingerprint", "vendor_fingerprint", "serial_number", "openudid", "device_id", "iid", "user_agent"}
                self.assertTrue(required.issubset(first.cfg["device_profile"]))
                self.assertTrue(required.issubset(second.cfg["device_profile"]))
                self.assertNotEqual(first.cfg["device_profile"]["serial_number"], second.cfg["device_profile"]["serial_number"])
                self.assertNotEqual(first.cfg["device_profile"]["user_agent"], second.cfg["device_profile"]["user_agent"])
            finally:
                store.conn.close()

    def test_account_reuse_query_whitelist_and_clean_replacement(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "user@example.com")
                first_pk = client.cfg["device_pk"]
                with contextlib.redirect_stdout(io.StringIO()):
                    client.flow_auth(" User@Example.com ", "secret", live=False)
                    TokopediaClient(store, "user@example.com").flow_auth("user@example.com", "secret", live=False)
                self.assertEqual(store.conn.execute("SELECT count(*) FROM sessions").fetchone()[0], 1)
                self.assertEqual(store.conn.execute("SELECT count(*) FROM devices").fetchone()[0], 1)
                self.assertEqual(store.load_session("user@example.com")["device_pk"], first_pk)
                self.assertEqual(store.session_name_for_email(" USER@EXAMPLE.COM "), "user@example.com")

                other = TokopediaClient(store, "other@example.com")
                with contextlib.redirect_stdout(io.StringIO()):
                    other.flow_auth("other@example.com", "secret", live=False)
                self.assertNotEqual(client.cfg["common_query"]["device_id"], other.cfg["common_query"]["device_id"])
                self.assertEqual(store.conn.execute("SELECT count(*) FROM devices").fetchone()[0], 2)

                client.cfg["common_query"].update({key: f"private-{key}" for key in DEVICE_PROFILE_ONLY_KEYS})
                query = urllib.parse.parse_qs(urllib.parse.urlsplit(client.build_url("https://example.test/path", ts_sec=1)).query)
                self.assertTrue(DEVICE_PROFILE_ONLY_KEYS.isdisjoint(query))

                client.cfg["auth"] = {"access_token": "old"}
                client.cfg["headers"].update({"Cookie": "old", "Tokopro-Accounts-Authorization": "old", "O-BRUC-NTID": "old"})
                old_pk = client.cfg["device_pk"]
                client.cfg["sample_x_argus"] = "old-argus"
                client.cfg["argus_meta"] = {"device_token": "old-token"}
                client.randomize_device(brand="xiaomi", keep_ids=False)
                self.assertEqual(client.cfg["device_pk"], old_pk)
                self.assertEqual(client.cfg["auth"], {})
                self.assertTrue({"Cookie", "Tokopro-Accounts-Authorization", "O-BRUC-NTID"}.isdisjoint(client.cfg["headers"]))
                self.assertNotIn("sample_x_argus", client.cfg)
                self.assertNotIn("argus_meta", client.cfg)
            finally:
                store.conn.close()

    def test_security_bundle_update_rolls_back_device_and_session_together(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "atomic")
                before = store.load_session("atomic")
                self.assertIsNotNone(before)
                store.conn.execute(
                    "CREATE TRIGGER reject_security_update BEFORE UPDATE ON sessions "
                    "WHEN NEW.name = 'atomic' BEGIN SELECT RAISE(ABORT, 'forced rollback'); END"
                )
                store.conn.commit()
                bundle = security_bundle_for(client)
                bundle["device_profile"]["marketing_name"] = "must-roll-back"

                with self.assertRaises(sqlite3.IntegrityError):
                    client.apply_security_bundle(bundle)

                after = store.load_session("atomic")
                self.assertIsNotNone(after)
                assert before is not None and after is not None
                self.assertEqual(after["device_profile"], before["device_profile"])
                self.assertFalse({"Cookie", "Tokopro-Accounts-Authorization", "O-BRUC-NTID"} & after["headers"].keys())
                self.assertFalse(after.get("sample_x_argus"))
            finally:
                store.conn.close()

    def test_fingerprint_and_akamai_share_persisted_profile(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "profile")
                client.randomize_device(brand="xiaomi")
                reloaded = TokopediaClient(store, "profile")
                profile = reloaded.cfg["device_profile"]
                fingerprint = json.loads(base64.b64decode(reloaded.cfg["gql_headers"]["Fingerprint-Data"]))
                self.assertEqual(fingerprint["androidId"], profile["openudid"])
                self.assertEqual(fingerprint["device_model"], profile["model"])
                system_info = reloaded._akamai._system_info()
                self.assertIn(profile["openudid"], system_info)
                self.assertIn(profile["build_fingerprint"].replace(" ", "%20"), system_info)
            finally:
                store.conn.close()

    def test_legacy_duplicate_accounts_and_shared_devices_are_migrated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "sessions.db"
            store = SessionStore(db_path)
            alpha = TokopediaClient(store, "alpha")
            beta = TokopediaClient(store, "beta")
            gamma = TokopediaClient(store, "gamma")
            alpha_pk = alpha.cfg["device_pk"]
            beta_pk = beta.cfg["device_pk"]
            gamma_pk = gamma.cfg["device_pk"]
            store.conn.close()

            conn = sqlite3.connect(db_path)
            conn.execute("DROP INDEX sessions_account_key_unique")
            conn.execute("DROP INDEX sessions_device_unique")
            legacy_query = json.dumps({"device_id": "legacy", "build_fingerprint": "private", "battery_level": 77})
            conn.execute("UPDATE sessions SET email = ' DUP@example.com ', account_key = NULL WHERE name IN ('alpha', 'beta')")
            conn.execute("UPDATE sessions SET email = 'other@example.com', account_key = NULL, device_pk = ? WHERE name = 'gamma'", (beta_pk,))
            conn.execute("UPDATE sessions SET common_query_json = ? WHERE name = 'beta'", (legacy_query,))
            conn.commit()
            conn.close()

            migrated = SessionStore(db_path)
            try:
                rows = migrated.conn.execute("SELECT name, account_key, device_pk, common_query_json FROM sessions ORDER BY name").fetchall()
                self.assertEqual(len(rows), 2)
                self.assertEqual({row["account_key"] for row in rows}, {"dup@example.com", "other@example.com"})
                self.assertEqual(len({row["device_pk"] for row in rows}), 2)
                self.assertEqual(migrated.conn.execute("SELECT count(*) FROM devices").fetchone()[0], 2)
                dup_row = next(row for row in rows if row["account_key"] == "dup@example.com")
                self.assertTrue(DEVICE_PROFILE_ONLY_KEYS.isdisjoint(json.loads(dup_row["common_query_json"])))
                self.assertNotIn(alpha_pk, {row["device_pk"] for row in rows})
                self.assertNotIn(gamma_pk, {row["device_pk"] for row in rows})
            finally:
                migrated.conn.close()

