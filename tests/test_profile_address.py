from __future__ import annotations

from .common import *


class ProfileAddressTests(unittest.TestCase):
    def test_address_setup_randomizes_unlocked_scope_and_persists(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                setup = normalize_address_setup({
                    "provinsi": "Jawa Tengah",
                    "kota": "Purbalingga",
                    "kecamatan": "",
                    "desa": "",
                    "custom_code": "KODE-7",
                    "code_position": "random",
                    "pinpoint_enabled": True,
                })
                store.set_address_setup(setup)
                generated = generate_address_identity(store.get_address_setup())
                self.assertEqual((generated["provinsi"], generated["kota"]), ("Jawa Tengah", "Kabupaten Purbalingga"))
                self.assertTrue(generated["kecamatan"])
                self.assertTrue(generated["desa"])
                self.assertIn("KODE-7", generated["address"])
                self.assertRegex(generated["phone"], r"^08\d{9,10}$")
                self.assertIn(generated["gender"], (1, 2))
                self.assertEqual(store.get_address_setup(), setup)
                with self.assertRaisesRegex(ValueError, "tidak ditemukan"):
                    normalize_address_setup({"provinsi": "Tidak Ada", "kota": "X"})
                for position in ("start", "middle", "end", "random"):
                    positioned = generate_address_identity({**setup, "code_position": position})["address"]
                    self.assertEqual(positioned.count("KODE-7"), 1)
                    if position == "start":
                        self.assertTrue(positioned.startswith("KODE-7 "))
                    elif position == "middle":
                        self.assertFalse(positioned.startswith("KODE-7 "))
                        self.assertFalse(positioned.endswith(" KODE-7"))
                    elif position == "end":
                        self.assertTrue(positioned.endswith(" KODE-7"))
                provinces = filter_region_options(region_options("province"), "jawa teng")
                self.assertEqual(provinces, ["Jawa Tengah"])
                cities = filter_region_options(region_options("city", province=provinces[0]), "purbalingga")
                self.assertEqual(cities, ["Kabupaten Purbalingga"])
                districts = region_options("district", province=provinces[0], city=cities[0])
                self.assertIn("Kalimanah", districts)
                villages = region_options(
                    "village", province=provinces[0], city=cities[0], district="Kalimanah"
                )
                self.assertIn("Kalikabong", villages)
                self.assertNotIn("Kalikabong", region_options(
                    "village", province=provinces[0], city=cities[0], district="Bobotsari"
                ))
            finally:
                store.conn.close()
    def test_city_normalization_preserves_exact_kabupaten_or_kota(self) -> None:
        kabupaten = normalize_address_setup({
            "provinsi": "Jawa Tengah", "kota": "Kabupaten Tegal",
            "kecamatan": "", "desa": "",
        })
        kota = normalize_address_setup({
            "provinsi": "Jawa Tengah", "kota": "Kota Tegal",
            "kecamatan": "", "desa": "",
        })
        self.assertEqual(kabupaten["kota"], "Kabupaten Tegal")
        self.assertEqual(kota["kota"], "Kota Tegal")
        with self.assertRaisesRegex(ValueError, "ambigu"):
            normalize_address_setup({"provinsi": "Jawa Tengah", "kota": "Tegal"})

    def test_account_profile_read_uses_safe_retry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "profile-retry")
                options: dict[str, object] = {}

                def fake_dispatch(flow: str, step: str, method: str, url: str, **kwargs: object) -> tuple[int, str]:
                    options.update(kwargs)
                    return 0, '[{"data":{"userProfileCompletion":{"fullName":"Nama"}}}]'

                client.dispatch = fake_dispatch  # type: ignore[method-assign]
                self.assertEqual(client.fetch_account_profile()["fullName"], "Nama")
                self.assertEqual(options["max_retries"], 2)
            finally:
                store.conn.close()
    def test_saved_address_setup_uses_automatic_profile_flow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                store.set_address_setup(normalize_address_setup({
                    "provinsi": "Jawa Tengah", "kota": "Kabupaten Tegal",
                    "kecamatan": "", "desa": "", "pinpoint_enabled": True,
                }))
                client = TokopediaClient(store, "automatic-address")
                captured: dict[str, object] = {}

                def fake_flow_profile(*args: object, **kwargs: object) -> int:
                    captured["args"] = args
                    captured.update(kwargs)
                    client.cfg["buyer_addr_id"] = "ADDR"
                    return 0

                client.flow_profile = fake_flow_profile  # type: ignore[method-assign]
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    _ensure_address(client)
                self.assertIn("[Alamat otomatis]", output.getvalue())
                self.assertEqual(client.cfg["buyer_addr_id"], "ADDR")
                self.assertEqual(captured["district_names"][:2], ("Jawa Tengah", "Kabupaten Tegal"))
                self.assertIs(captured["pinpoint_enabled"], True)
            finally:
                store.conn.close()

    def test_profile_partial_failure_still_saves_address(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "partial-profile")
                gql_calls: list[str] = []
                dispatch_calls: list[str] = []

                def fake_gql(flow: str, op: str, variables: dict[str, object], **_: object) -> tuple[int, object]:
                    gql_calls.append(op)
                    if op == "changegender":
                        raise FlowStepError("server error")
                    return 0, []

                def fake_dispatch(flow: str, step: str, method: str, url: str, **_: object) -> tuple[int, str]:
                    dispatch_calls.append(step)
                    return 0, '{"code":0,"data":{"id":"ADDR-1"}}'

                client.gql = fake_gql  # type: ignore[method-assign]
                client.dispatch = fake_dispatch  # type: ignore[method-assign]
                client.resolve_district_rows = lambda *args, **kwargs: []  # type: ignore[method-assign]
                with mock.patch("tokopedia_client.client.profile_flows.time.sleep"):
                    with contextlib.redirect_stderr(io.StringIO()) as warnings:
                        rc = client.flow_profile(
                            "Nama", 2, "1995-01-01", "Nama", "081234567890", "Alamat",
                            district_names=("Jawa Tengah", "Kabupaten Tegal", "Slawi", "Procot"),
                        )
                self.assertEqual(rc, 1)
                self.assertEqual(gql_calls, ["changename", "changegender", "addbod", "userProfileInfo"])
                self.assertEqual(dispatch_calls, ["shipping_address_save"])
                self.assertEqual(client.cfg["buyer_addr_id"], "ADDR-1")
                self.assertEqual(TokopediaClient(store, "partial-profile").cfg["buyer_addr_id"], "ADDR-1")
                self.assertIn("Biodata parsial gagal", warnings.getvalue())
            finally:
                store.conn.close()

    def test_tui_selection_has_plain_text_fallback(self) -> None:
        with mock.patch.dict("os.environ", {"NO_COLOR": "1"}):
            self.assertEqual(_yellow_bold("[1]"), "[1]")
            self.assertEqual(_option("1", "Aktif"), "  [1] Aktif")
            with contextlib.redirect_stdout(io.StringIO()) as output:
                _selected("Kabupaten Tegal")
            self.assertEqual(output.getvalue(), "\nDipilih: Kabupaten Tegal\n\n")



    def test_region_resolver_keeps_server_coordinates_and_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "region")
                responses = {
                    "district_l1": {"name": "Jawa Tengah", "geoname_id": "1", "latitude": "-7.0", "longitude": "110.0"},
                    "district_l2": {"name": "Kab. Purbalingga", "geoname_id": "2", "latitude": "-7.1", "longitude": "109.4"},
                    "district_l3": {"name": "Kalimanah", "geoname_id": "3", "latitude": "-7.4", "longitude": "109.3"},
                    "district_l4": {"name": "Kalikabong", "geoname_id": "4", "latitude": "-7.4012", "longitude": "109.3524"},
                }

                def fake_dispatch(flow: str, step: str, method: str, url: str, **_: object) -> tuple[int, str]:
                    districts = [responses[step]]
                    if step == "district_l2":
                        districts.append({"name": "Kota Purbalingga", "geoname_id": "other"})
                    return 0, json.dumps({"code": 0, "data": {"districts": districts}})

                client.dispatch = fake_dispatch  # type: ignore[method-assign]
                exact_rows = client.resolve_district_rows(
                    "Jawa Tengah", "Kabupaten Purbalingga", "Kalimanah", "Kalikabong",
                    pinpoint_enabled=False,
                )
                rows = client.resolve_district_rows(
                    "Jawa Tengah", "Kabupaten Purbalingga", "Kalimanah", "Kalikabong",
                    pinpoint_enabled=True,
                )
                self.assertEqual([row["geoname_id"] for row in rows], ["1", "2", "3", "4"])
                self.assertEqual(exact_rows[-1]["latitude"], "-7.4012")
                self.assertEqual(exact_rows[-1]["longitude"], "109.3524")
                self.assertEqual(rows[:-1], exact_rows[:-1])
                self.assertLessEqual(abs(float(rows[-1]["latitude"]) - -7.4012), 0.0025)
                self.assertLessEqual(abs(float(rows[-1]["longitude"]) - 109.3524), 0.0025)
                payload = json.loads(build_shipping_address_save_payload(
                    "Nama", "081234567890", "Alamat", district_rows=rows,
                ))
                self.assertEqual(payload["shipping_address"]["districts"], rows)
                with self.assertRaisesRegex(FlowStepError, "tidak ditemukan tepat"):
                    client.resolve_district_rows("Bukan Jawa")
            finally:
                store.conn.close()

    def test_profile_retries_changename_when_completion_fullname_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "retry-name")
                calls: list[str] = []

                def fake_gql(flow: str, op: str, variables: dict[str, object], **_: object) -> tuple[int, object]:
                    calls.append(op)
                    if op == "changename" and calls.count("changename") == 1:
                        return 0, [{"data": {"userProfileUpdate": {"isSuccess": 0, "errors": ["temp"]}}}]
                    if op == "userProfileInfo":
                        return 0, [{"data": {"userProfileCompletion": {"fullName": ""}}}]
                    return 0, [{"data": {"userProfileUpdate": {"isSuccess": 1, "errors": []}}}]

                client.gql = fake_gql  # type: ignore[method-assign]
                client.dispatch = lambda *a, **kw: (0, '{"code":0,"data":{"id":"A1"}}')  # type: ignore[method-assign]
                client.resolve_district_rows = lambda *a, **kw: []  # type: ignore[method-assign]
                with mock.patch("tokopedia_client.client.profile_flows.time.sleep"):
                    with contextlib.redirect_stderr(io.StringIO()):
                        client.flow_profile("Budi Santoso", 1, "1998-05-05", None, None, None)
                self.assertEqual(calls, ["changename", "changegender", "addbod", "userProfileInfo", "changename"])
            finally:
                store.conn.close()
