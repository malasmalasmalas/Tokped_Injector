from __future__ import annotations

import gzip
import hashlib
import time
from unittest import mock

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from .common import *
from tokopedia_client.signatures.tt_encrypt import _TT_SECRET_64, tt_encrypt


class DeviceRegisterTests(unittest.TestCase):
    def test_tt_encrypt_matches_libencryptor_wire_format(self) -> None:
        payload = b'{"test":1}'
        rand32 = b"\x44" * 32
        with mock.patch("tokopedia_client.signatures.tt_encrypt.os.urandom", return_value=rand32):
            enc = tt_encrypt(payload)

        self.assertTrue(enc.startswith(b"tc\x05\x10\x00\x00" + rand32))
        k_iv = hashlib.sha512(hashlib.sha512(rand32).digest() + _TT_SECRET_64).digest()
        dec = Cipher(algorithms.AES(k_iv[:16]), modes.CBC(k_iv[16:32])).decryptor()
        padded = dec.update(enc[38:]) + dec.finalize()
        unpad = padding.PKCS7(128).unpadder()
        plain = unpad.update(padded) + unpad.finalize()
        self.assertEqual(plain[:64], hashlib.sha512(payload).digest())
        self.assertEqual(plain[64:], payload)

    def test_flow_device_register_updates_ids_cookies_and_allows_oec_headers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "devreg-test")
                captured: dict[str, object] = {}

                class FakeHttpClient:
                    def __init__(self, **_: object) -> None:
                        pass

                    def request(self, method: str, url: str, headers: dict[str, str], body: object) -> HttpResponse:
                        captured["method"] = method
                        captured["url"] = url
                        captured["headers"] = dict(headers)
                        captured["body"] = body
                        payload_json = json.dumps({"device_id": 7715430522273236501, "install_id": 7715431871979210517})
                        return HttpResponse(
                            200,
                            {"_set_cookies": "install_id=7715431871979210517; Path=/\nttreq=1$abcd; Path=/"},
                            payload_json,
                            raw_bytes=gzip.compress(payload_json.encode("utf-8")),
                        )

                with mock.patch("tokopedia_client.client.device_flows.HttpClient", FakeHttpClient):
                    res = client.flow_device_register(live=True)

                self.assertEqual(res, {"device_id": "7715430522273236501", "iid": "7715431871979210517"})
                self.assertEqual(captured["method"], "POST")
                self.assertIn("/service/2/device_register/", str(captured["url"]))
                self.assertIn("tt_data=a", str(captured["url"]))
                self.assertIsInstance(captured["body"], bytes)
                self.assertTrue(bytes(captured["body"]).startswith(b"tc\x05\x10\x00\x00"))
                self.assertTrue(client.cfg.get("did_registered"))
                self.assertEqual(client.cfg["common_query"]["device_id"], "7715430522273236501")
                self.assertEqual(client.cfg["common_query"]["iid"], "7715431871979210517")
                self.assertIn("install_id=7715431871979210517", client.cfg["headers"]["Cookie"])
                self.assertIn("ttreq=1$abcd", client.cfg["headers"]["Cookie"])

                oec_url = client.build_url("https://oec16-normal-alisg.tokopediax.com/api/v2/shop/tokopro_pdp/get", ts_sec=1)
                oec_hdrs = client.build_headers(oec_url, "POST", "{}", "application/json", kh_val=1)
                self.assertIn("X-Argus", oec_hdrs)
            finally:
                store.conn.close()

    def test_flow_sdi_token_stores_device_token_in_argus_meta(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "sdi-test")
                client.cfg["common_query"]["device_id"] = "7715430522273236501"
                client.cfg["common_query"]["iid"] = "7715431871979210517"

                class FakeResp:
                    def __enter__(self) -> "FakeResp":
                        return self

                    def __exit__(self, *_: object) -> None:
                        pass

                    def read(self) -> bytes:
                        return json.dumps({
                            "ok": True,
                            "device_id": "7715430522273236501",
                            "iid": "7715431871979210517",
                            "device_token": "AOJZDNjf1l1ZhMgSbxZtcDf1p",
                        }).encode("utf-8")

                class FakeOpener:
                    def open(self, *_: object, **__: object) -> FakeResp:
                        return FakeResp()

                with mock.patch("tokopedia_client.client.device_flows.urllib.request.build_opener", return_value=FakeOpener()):
                    res = client.flow_sdi_token(live=True, signer_url="http://127.0.0.1:18080")

                self.assertEqual(res["device_token"], "AOJZDNjf1l1ZhMgSbxZtcDf1p")
                self.assertTrue(client.cfg.get("sdi_registered"))
                self.assertEqual(client._argus_kwargs().get("device_token"), "AOJZDNjf1l1ZhMgSbxZtcDf1p")

                client.cfg["did_registered"] = True
                client.cfg["headers"]["Tokopro-Accounts-Authorization"] = "Bearer live-token"
                oec_url = client.build_url("https://oec16-normal-alisg.tokopediax.com/api/v2/shop/tokopro_pdp/get", ts_sec=1)
                oec_hdrs = client.build_headers(oec_url, "POST", "{}", "application/json", kh_val=1)
                self.assertIn("X-Argus", oec_hdrs)
            finally:
                store.conn.close()

    def test_access_and_nt_match_ac_and_akamai_event_tag_feistel(self) -> None:
        from tokopedia_client.akamai import AkamaiSensor, _feistel_tag

        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "net-test")
                client.cfg["common_query"]["ac"] = "4g"
                reqs: list[tuple[str, bytes]] = []

                class FakeHttpClient:
                    def __init__(self, **_: object) -> None:
                        pass

                    def request(self, method: str, url: str, headers: dict[str, str], body: bytes) -> HttpResponse:
                        reqs.append((url, bytes(body)))
                        txt = json.dumps({"device_id": 7715430522273236501, "install_id": 7715431871979210517, "e": 0})
                        return HttpResponse(200, {}, txt, raw_bytes=gzip.compress(txt.encode("utf-8")))

                with mock.patch("tokopedia_client.client.device_flows.HttpClient", FakeHttpClient):
                    client.flow_device_register(live=True)
                    self.assertTrue(client.send_app_log("launch_app", live=True))

                reg_url, reg_body = reqs[0]
                self.assertIn("/service/2/device_register/", reg_url)
                k_iv = hashlib.sha512(hashlib.sha512(reg_body[6:38]).digest() + _TT_SECRET_64).digest()
                dec = Cipher(algorithms.AES(k_iv[:16]), modes.CBC(k_iv[16:32])).decryptor()
                unpad = padding.PKCS7(128).unpadder()
                reg_plain = unpad.update(dec.update(reg_body[38:]) + dec.finalize()) + unpad.finalize()
                reg_obj = json.loads(gzip.decompress(reg_plain[64:]).decode("utf-8"))
                self.assertEqual(reg_obj["header"]["access"], "4g")
                self.assertEqual(reg_obj["header"]["cpu_abi"], "armeabi-v7a")
                fp_hdr = json.loads(base64.b64decode(client.cfg["gql_headers"]["Fingerprint-Data"]).decode("utf-8"))
                self.assertEqual(fp_hdr["cpuAbi"], "armeabi-v7a")
                from tokopedia_client.client import format_device_debug
                dbg_txt = format_device_debug(client.cfg, html_mode=True)
                self.assertIn("armeabi-v7a", dbg_txt)
                self.assertIn(client.cfg["device_profile"]["build_fingerprint"], dbg_txt)

                log_url, log_body = reqs[1]
                self.assertIn("/service/2/app_log/", log_url)
                app_log = json.loads(gzip.decompress(log_body).decode("utf-8"))
                self.assertEqual(app_log["event_v3"][0]["nt"], 5)

                sensor = AkamaiSensor(client.cfg)
                plain = sensor._plaintext()
                sys_block = plain.split("3.1.0-1,2,-94,-100,", 1)[1].split("-1,2,-94,-101,", 1)[0]
                self.assertEqual(int(sys_block.rsplit(",", 1)[1]), sensor._started_ms // 2)
                for tag in ("-117,", "-111,", "-109,", "-144,", "-142,", "-145,", "-143,", "-103,"):
                    seg = plain.split(f"-1,2,-94,{tag}", 1)[1].split("-1,2,-94,", 1)[0]
                    self.assertTrue(len(seg) > 0, tag)
                tag_str = plain.split("-1,2,-94,-115,", 1)[1].split("-1,2,-94,", 1)[0]
                parts = [int(x) for x in tag_str.split(",")]
                self.assertEqual(len(parts), 16)
                self.assertGreaterEqual(parts[5], 6000)
                self.assertGreater(parts[4], 0)
                self.assertGreater(parts[7] + parts[8] + parts[9], 0)
                self.assertEqual(parts[12], 1)
                self.assertEqual(parts[13], _feistel_tag(parts[5], event_duration=parts[4], event_count=parts[6] + parts[7] + parts[8] + parts[9]))
                meta = client._unidbg_device_meta()
                self.assertLessEqual(meta["boot_time"], int(time.time()) - 1800)
                self.assertEqual(meta["build_fingerprint"], client.cfg["device_profile"]["build_fingerprint"])
            finally:
                store.conn.close()
