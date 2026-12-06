from __future__ import annotations

from .common import *


class AkamaiAuthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = apply_device_to_cfg({}, random_device_profile())

    def test_sensor_envelope_round_trip_and_hmac(self) -> None:
        sensor = AkamaiSensor(self.cfg)
        prefix, encoded, timings, token_a, token_b = sensor.build().split("$")
        prefix_parts = prefix.split(",")
        encrypted = base64.b64decode(encoded)

        self.assertEqual(prefix_parts[:2], ["2", "a"])
        self.assertEqual([len(base64.b64decode(x)) for x in prefix_parts[2:]], [128, 128])
        self.assertEqual(len(timings.split(",")), 3)
        self.assertEqual((token_a, token_b), ("", ""))
        self.assertEqual(encrypted[-32:], hmac.new(sensor._hmac_key, encrypted[:-32], hashlib.sha256).digest())

        iv, ciphertext = encrypted[:16], encrypted[16:-32]
        plaintext = unpad(AES.new(sensor._aes_key, AES.MODE_CBC, iv).decrypt(ciphertext), 16)
        self.assertTrue(plaintext.startswith(b"3.1.0-1,2,-94,-100,"))
        plain_text = plaintext.decode("utf-8")
        profile = self.cfg["device_profile"]
        for selected_value in (
            profile["device_type"], profile["brand"], profile["os_version"],
            profile["build_id"], profile["build_fingerprint"], profile["openudid"],
        ):
            self.assertIn(str(selected_value).replace(" ", "%20"), plain_text)
        self.assertIn("do_en,dm_en,t_en", plain_text)
        self.assertIn(f"-1,2,-94,-112,{profile['akamai_performance']}", plain_text)

    def test_auth_endpoint_markers(self) -> None:
        expected = {
            "registercheck": "rgsc",
            "loginemailv2": "login",
            "otprequest": "otp",
            "otpvalidate": "otp",
            "loginaftersq": "login",
        }
        for endpoint, marker in expected.items():
            self.assertEqual(akamai_marker(f"/ttgraphql/{endpoint}"), marker)
        self.assertIsNone(akamai_marker("/ttgraphql/profile"))

    def test_device_change_rebuilds_akamai_identity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "test")
                initial_pk = client.cfg["device_pk"]
                first = client.randomize_device(brand="xiaomi")
                first_info = client._akamai._system_info()
                second = client.randomize_device(brand="samsung")
                second_info = client._akamai._system_info()
                reloaded = TokopediaClient(store, "test")
                self.assertEqual((initial_pk, first["device_pk"], second["device_pk"]), (initial_pk,) * 3)
                self.assertEqual(store.conn.execute("SELECT count(*) FROM devices").fetchone()[0], 1)
                self.assertIn(first["model"].replace(" ", "%20"), first_info)
                self.assertIn(second["model"].replace(" ", "%20"), second_info)
                self.assertEqual(second_info, reloaded._akamai._system_info())
                self.assertNotEqual(first_info, second_info)
            finally:
                store.conn.close()

    def test_client_injects_and_persists_final_auth(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            client = TokopediaClient(store, "test")
            body = "[]"
            url = client.build_url("https://gql.tokopedia.com/ttgraphql/loginaftersq", ts_sec=1)
            headers = client.build_headers(url, "POST", body, "application/json")
            self.assertEqual(headers["X-TKPD-AKAMAI"], "login")
            self.assertTrue(headers["X-acf-sensor-data"].startswith("2,a,"))

            client.cfg["auth"] = {"access_token": "access", "refresh_token": "refresh"}
            client.save()
            self.assertEqual(store.load_session("test")["auth"]["refresh_token"], "refresh")
            store.conn.close()
    def test_oec_headers_include_persisted_bruc_ntid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            client = TokopediaClient(store, "test")
            client.apply_security_bundle(security_bundle_for(client))

            restored = TokopediaClient(store, "test")
            url = restored.build_url("https://oec16-normal-alisg.tokopediax.com/api/v2/shop/tokopro_pdp/get", ts_sec=1)
            headers = restored.build_headers(url, "POST", "{}", "application/json", kh_val=1)

            self.assertEqual(headers["O-BRUC-NTID"], "session-ntid")
            self.assertEqual(restored._argus_kwargs()["device_token"], "bound-device-token")
            store.conn.close()

    def test_argus_device_mismatch_is_rejected_before_request(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "test")
                client.cfg["sample_x_argus"] = security_bundle_for(client)["sample_x_argus"]
                client.cfg["common_query"]["device_id"] += "-other"
                url = client.build_url("https://oec16-normal-alisg.tokopediax.com/api/v2/shop/tokopro_pdp/get", ts_sec=1)
                with self.assertRaisesRegex(FlowStepError, "Identitas X-Argus"):
                    client.build_headers(url, "POST", "{}", "application/json", kh_val=1)
            finally:
                store.conn.close()

    def test_malformed_argus_is_rejected_before_request(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "test")
                client.cfg["sample_x_argus"] = "not-an-argus-token"
                url = client.build_url("https://oec16-normal-alisg.tokopediax.com/api/v2/shop/tokopro_pdp/get", ts_sec=1)
                with self.assertRaisesRegex(FlowStepError, "sample X-Argus"):
                    client.build_headers(url, "POST", "{}", "application/json", kh_val=1)
            finally:
                store.conn.close()

    def test_partial_security_state_is_rejected_before_request(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "test")
                client.cfg["headers"]["Tokopro-Accounts-Authorization"] = "Bearer partial"
                url = client.build_url("https://oec16-normal-alisg.tokopediax.com/api/v2/shop/tokopro_pdp/get", ts_sec=1)
                with self.assertRaisesRegex(FlowStepError, "belum lengkap"):
                    client.build_headers(url, "POST", "{}", "application/json", kh_val=1)
            finally:
                store.conn.close()

    def test_security_binding_rejects_partial_header_replacement(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "test")
                client.apply_security_bundle(security_bundle_for(client))
                client.cfg["headers"]["O-BRUC-NTID"] = "other-session-ntid"
                url = client.build_url("https://oec16-normal-alisg.tokopediax.com/api/v2/shop/tokopro_pdp/get", ts_sec=1)
                with self.assertRaisesRegex(FlowStepError, "bundle atomik"):
                    client.build_headers(url, "POST", "{}", "application/json", kh_val=1)
            finally:
                store.conn.close()

    def test_auth_skips_otp_when_login_token_is_final(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "direct@example.com")
                calls: list[str] = []

                def fake_gql(flow: str, op_key: str, variables: dict[str, object], **_: object) -> tuple[int, object]:
                    calls.append(op_key)
                    responses: dict[str, object] = {
                        "registercheck": [],
                        "generatekey": [{"data": {"generate_key": {"key": "unused", "h": "3fec"}}}],
                        "loginemailv2": [{"data": {"login_token_v2": {
                            "access_token": "final-access",
                            "refresh_token": "final-refresh",
                            "expires_in": 5184000,
                            "token_type": "Bearer",
                            "sq_check": False,
                            "errors": [],
                        }}}],
                    }
                    return 0, responses[op_key]

                client.gql = fake_gql  # type: ignore[method-assign]
                with mock.patch("tokopedia_client.client.rsa_encrypt_password", return_value="encrypted"):
                    rc = client.flow_auth("direct@example.com", "password", live=True)
                self.assertEqual(rc, 0)
                self.assertEqual(calls, ["registercheck", "generatekey", "loginemailv2"])
                self.assertEqual(client.cfg["auth"]["refresh_token"], "final-refresh")
                self.assertEqual(client.cfg["headers"]["Tokopro-Accounts-Authorization"], "Bearer final-access")
                persisted = store.load_session("direct@example.com")
                self.assertEqual(persisted["auth"]["access_token"], "final-access")
            finally:
                store.conn.close()

    def test_relogin_replays_auth_with_identical_device_identity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "replay@example.com")
                client.cfg["email"] = "replay@example.com"
                client.cfg["account_key"] = "replay@example.com"
                client.save()
                row_id = store.conn.execute("SELECT id FROM sessions WHERE name = ?", (client.session_name,)).fetchone()[0]
                identity_before = {
                    "device_pk": client.cfg["device_pk"],
                    "device_profile": json.loads(json.dumps(client.cfg["device_profile"])),
                    "common_query": json.loads(json.dumps(client.cfg["common_query"])),
                    "Tokopro-SessionId": client.cfg["gql_headers"]["Tokopro-SessionId"],
                    "Tkpd-SessionId": client.cfg["gql_headers"]["Tkpd-SessionId"],
                    "bd-device-id": client.cfg["gql_headers"]["bd-device-id"],
                    "Fingerprint-Data": client.cfg["gql_headers"]["Fingerprint-Data"],
                    "Fingerprint-Hash": client.cfg["gql_headers"]["Fingerprint-Hash"],
                }
                login_count = 0

                def fake_gql(flow: str, op_key: str, variables: dict[str, object], **_: object) -> tuple[int, object]:
                    nonlocal login_count
                    if op_key == "registercheck":
                        return 0, []
                    if op_key == "generatekey":
                        return 0, [{"data": {"generate_key": {"key": "unused", "h": "3fec"}}}]
                    if op_key == "loginemailv2":
                        login_count += 1
                        return 0, [{"data": {"login_token_v2": {
                            "access_token": f"access-{login_count}",
                            "refresh_token": f"refresh-{login_count}",
                            "expires_in": 5184000,
                            "token_type": "Bearer",
                            "sq_check": False,
                            "errors": [],
                        }}}]
                    self.fail(f"Endpoint relogin tidak ada di capture auth: {op_key}")

                client.gql = fake_gql  # type: ignore[method-assign]
                with mock.patch("tokopedia_client.client.rsa_encrypt_password", side_effect=["rsa-1", "rsa-2"]) as encrypt:
                    client.flow_auth("replay@example.com", "password", live=True)
                    client.flow_auth("replay@example.com", "password", live=True)

                reloaded = TokopediaClient(store, "replay@example.com")
                self.assertEqual(encrypt.call_count, 2)
                self.assertEqual(store.conn.execute("SELECT id FROM sessions WHERE name = ?", (client.session_name,)).fetchone()[0], row_id)
                self.assertEqual(reloaded.cfg["auth"]["access_token"], "access-2")
                self.assertEqual(reloaded.cfg["headers"]["Tokopro-Accounts-Authorization"], "Bearer access-2")
                identity_after = {
                    "device_pk": reloaded.cfg["device_pk"],
                    "device_profile": reloaded.cfg["device_profile"],
                    "common_query": reloaded.cfg["common_query"],
                    "Tokopro-SessionId": reloaded.cfg["gql_headers"]["Tokopro-SessionId"],
                    "Tkpd-SessionId": reloaded.cfg["gql_headers"]["Tkpd-SessionId"],
                    "bd-device-id": reloaded.cfg["gql_headers"]["bd-device-id"],
                    "Fingerprint-Data": reloaded.cfg["gql_headers"]["Fingerprint-Data"],
                    "Fingerprint-Hash": reloaded.cfg["gql_headers"]["Fingerprint-Hash"],
                }
                self.assertEqual(identity_after, identity_before)
            finally:
                store.conn.close()

    def test_otp_mode_query_matches_captured_persisted_operation(self) -> None:
        md5_hex, query = GQL_TEMPLATES["otpmodelist"]
        self.assertEqual(md5_hex, "7c3fde4338c21aed089bf08859ceb017")
        self.assertEqual(
            query,
            "query otp_mode_list($otpType: String!, $userId: String, $msisdn: String, $email: String, $Timeunix: String, $AuthenticitySignature: String){\n    OTPModeList(otpType: $otpType, userID: $userId, msisdn: $msisdn, email:  $email, Timeunix: $Timeunix, AuthenticitySignature: $AuthenticitySignature) {\n        success\n        message\n        errorMessage\n        otpDigit\n        linkType\n        enableTicker\n        tickerTrouble\n        defaultMode\n        defaultBehaviorMode\n        switchAlternativeMethodTime\n        pinVerifyID\n        pinVerifyInfo\n        modeLists {\n            modeCode\n            modeText\n            otpListText\n            afterOtpListText\n            afterOtpListTextHtml\n            otpListImgUrl\n            usingPopUp\n            popUpHeader\n            popUpBody\n            countdown\n            directRequest\n            otpDigit\n        }\n    }\n}",
        )
        body = json.loads(build_gql_body("otpmodelist", {
            "otpType": "134",
            "userId": "",
            "msisdn": "",
            "email": "user@example.com",
            "Timeunix": "1796305665558",
            "AuthenticitySignature": "26fe365775a535c2b37860b158ebb9443ec6f7a12de1b3e3cb97d9f7891f7e5c",
        }))[0]
        self.assertEqual(body["md5"], md5_hex)
        self.assertEqual(body["query"], query)

    def test_auth_otp_signature_and_failure_guards(self) -> None:
        expected_time = "1234567"
        expected_signature = hashlib.sha256(expected_time.encode("ascii")).hexdigest()
        for rejected_step in ("otpmodelist", "otprequest"):
            with self.subTest(rejected_step=rejected_step), tempfile.TemporaryDirectory() as tmp:
                store = SessionStore(Path(tmp) / "sessions.db")
                try:
                    client = TokopediaClient(store, f"{rejected_step}@example.com")
                    calls: list[tuple[str, dict[str, object]]] = []

                    def fake_gql(flow: str, op_key: str, variables: dict[str, object], **_: object) -> tuple[int, object]:
                        calls.append((op_key, variables))
                        responses: dict[str, object] = {
                            "registercheck": [],
                            "generatekey": [{"data": {"generate_key": {"key": "unused", "h": "3fec"}}}],
                            "loginemailv2": [{"data": {"login_token_v2": {"access_token": "temporary", "errors": []}}}],
                            "otpmodelist": [{"data": {"OTPModeList": {"success": rejected_step != "otpmodelist", "errorMessage": "invalid request" if rejected_step == "otpmodelist" else ""}}}],
                            "otprequest": [{"data": {"OTPRequestV2": {"success": False, "errorMessage": "request rejected"}}}],
                        }
                        return 0, responses[op_key]

                    client.gql = fake_gql  # type: ignore[method-assign]
                    with mock.patch("tokopedia_client.client.time.time", return_value=1234.567), \
                         mock.patch("tokopedia_client.client.rsa_encrypt_password", return_value="encrypted"):
                        with self.assertRaisesRegex(FlowStepError, rejected_step):
                            client.flow_auth(f"{rejected_step}@example.com", "secret", live=True)

                    mode_vars = next(variables for operation, variables in calls if operation == "otpmodelist")
                    self.assertEqual(mode_vars["Timeunix"], expected_time)
                    self.assertEqual(mode_vars["AuthenticitySignature"], expected_signature)
                    self.assertEqual(any(op == "otprequest" for op, _ in calls), rejected_step == "otprequest")
                finally:
                    store.conn.close()


