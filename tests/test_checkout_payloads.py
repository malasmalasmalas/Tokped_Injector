from __future__ import annotations

from .common import *


class CheckoutPayloadsTests(unittest.TestCase):
    def test_bill_chunks_preserve_snapshot_and_deep_merge(self) -> None:
        snapshot = '{"shop_orders":[{"order_sku":[{"product_id":1}]}],"signature":"opaque"}'
        text = "\n".join((
            json.dumps({"code": 0, "data": {"request_id": "REQ", "nested": {"a": 1}}}),
            json.dumps({"code": 0, "data": {"nested": {"b": 2}, "create_order_info_from_bill": snapshot}}),
        ))
        parsed = parse_bill_info_chunks(text)
        self.assertEqual(parsed["data"]["nested"], {"a": 1, "b": 2})
        self.assertEqual(parsed["data"]["create_order_info_from_bill"], snapshot)
        self.assertEqual(len(parsed["chunks"]), 2)

    def test_voucher_projections_keep_native_metadata(self) -> None:
        voucher = {"voucher_id": "V1", "voucher_type_id": "T1", "claim_user_type": 8, "cost_type": 2}
        self.assertEqual(project_bill_vouchers([voucher]), [{"voucher_id": "V1", "voucher_type_id": "T1"}])
        self.assertEqual(project_order_vouchers([voucher]), [voucher])
        with self.assertRaisesRegex(ValueError, "tidak lengkap"):
            project_order_vouchers([{"voucher_id": "V1", "voucher_type_id": "T1"}])
        extracted = extract_vouchers({"data": {"vouchers": [voucher]}})
        self.assertEqual((extracted[0]["claim_user_type"], extracted[0]["cost_type"]), (8, 2))

    def test_bill_refresh_and_discount_put_vouchers_at_root(self) -> None:
        initial = json.loads(build_bill_info_get_payload("1", "2", "3", buyer_addr_id="A"))
        voucher = {"voucher_id": "V", "voucher_type_id": "T", "claim_user_type": 8, "cost_type": 1}
        bill = {"data": {
            "request_id": "REQ1",
            "bill_info_server_params": "opaque-server-state",
            "payment_methods": {
                "consultation_id": "C1",
                "payment_param": {"retain": "x"},
                "pay_track_info": {"main_track_id": "TRACK", "noise": "drop"},
            },
            "shop_orders_new": _bill_shop(),
        }}
        refreshed = json.loads(build_bill_info_refresh_payload(
            initial, bill, [voucher], {"payment_method_id": "PAY"}, "A",
        ))
        self.assertEqual(refreshed["selected_voucher_metas"], [{"voucher_id": "V", "voucher_type_id": "T"}])
        self.assertNotIn("promotion_info", refreshed)
        self.assertNotIn("pay_risk_control_param", refreshed)
        self.assertEqual(refreshed["change_info"]["pre_bill_info_log_id"], "REQ1")
        self.assertFalse(refreshed["use_user_selection"])
        self.assertEqual(set(refreshed["order_shop"][0]), {"delivery_option", "order_sku", "seller_id"})
        self.assertEqual(refreshed["payment_param"], {
            "retain": "x", "first_checkout_consultation_id": "C1", "retain_params_position": "order_submit",
        })
        self.assertEqual(refreshed["pay_track_info"], {"main_track_id": "TRACK", "render_time": 2})
        discount = json.loads(build_discount_list_payload([voucher], "PAY"))
        self.assertEqual(discount["selected_payment_method_id"], "PAY")
        self.assertEqual(discount["selected_voucher_metas"], refreshed["selected_voucher_metas"])

    def test_render_payload_has_exact_native_root_fields(self) -> None:
        bill = {"data": {"bill_info_server_params": "state", "payment_methods": {
            "consultation_id": "C", "independent_pricing_param": {"k": "v"},
            "payment_methods": [{
                "payment_method_id": "pm_pi_cci_all", "noise": "drop",
                "sub_payment_methods": [{"payment_method_id": "pm_pi_cci_card", "payment_unit_id": "U", "noise": 1}],
            }],
        }}}
        risk = {"target": "0"}
        payload = json.loads(build_bill_info_render_payload(bill, risk))
        self.assertEqual(set(payload), {"bill_info_server_params", "payment_params"})
        params = payload["payment_params"]
        self.assertEqual(params["consultation_id"], "C")
        self.assertEqual(params["payment_methods_data"]["independent_pricing_param"], {"k": "v"})
        self.assertEqual(params["pay_risk_control_param"], risk)
        self.assertNotIn("noise", params["payment_methods"][0])
        self.assertEqual(set(params["payment_methods"][0]["sub_payment_methods"][0]), {
            "payment_method_id", "payment_unit_id", "sub_payment_methods",
        })

    def test_create_order_copies_server_snapshot_and_validates_result(self) -> None:
        snapshot = json.dumps({"shop_orders": [{"warehouse_id": 7, "logistics_service_id": 9, "order_sku": []}]}, separators=(",", ":"))
        bill = {"data": {
            "request_id": "REQ-FINAL",
            "create_order_info_from_bill": snapshot,
            "summary": {"bill_items": [], "total": {"price_val": "100"}, "payment_before_pay_promotion": {}},
            "shipping_address": {"shipping_address": {"id": "REFRESH", "address_id": "CREATE", "address_base": {"gen_id_l0": 1, "latitude": "x", "longitude": "y"}}},
            "shop_orders_new": _bill_shop(),
            "payment_methods": {"consultation_id": "CF", "payment_param": {"render_time": 2}},
        }}
        checkout = {"buy_type": 0, "traffic_source_list": [6], "page_source_info": "PAGE", "payment_param": {"old": "keep"}}
        payment = {
            "payment_method_id": "pipo_payin_payment_banktransfer_ID155",
            "_payment_method_second_type": "BANK_TRANSFER", "_commute_type": "2",
        }
        auth = {"merchant_id": "MID", "merchant_user_id": "MUID", "locale": "id-ID"}
        body = json.loads(build_order_create_payload_from_bill(
            bill, checkout, [], payment, buyer_addr_id="STALE", pay_auth_context=auth,
        ))
        self.assertEqual(body["create_order_info_from_bill"], snapshot)
        self.assertEqual(body["bill_info_logid"], "REQ-FINAL")
        self.assertEqual(body["buyer_addr_id"], "CREATE")
        self.assertEqual(body["order_shop"], build_create_order_shops_from_bill(bill))
        self.assertEqual(body["order_shop"][0]["order_sku"][0]["sku_price"]["discount_color"], 15)
        self.assertNotIn("da_info", body["order_shop"][0]["order_sku"][0]["user_right"]["user_right_details"][0])
        self.assertNotIn("latitude", body["shipping_address"]["address_base"])
        self.assertNotIn("post_order_schema_params", body)
        self.assertRegex(body["pay_request_id"], r"^[0-9a-f-]{36}$")
        self.assertEqual(body["payment_param"]["render_time"], "2")
        self.assertEqual(json.loads(body["payment_param"]["interaction_configuration"]), {"use_fe_land_page_callback": False})
        self.assertEqual(json.loads(body["pipo_error_code_params"])["mid"], "MID")
        self.assertEqual(validate_order_response({"code": 0, "data": {"order_ids": [123]}}), "123")
        with self.assertRaisesRegex(ValueError, "ditolak"):
            validate_order_response({"code": 10007120, "message": "Promo tidak berlaku"})
        with self.assertRaisesRegex(ValueError, "snapshot"):
            build_order_create_payload_from_bill({"data": {"request_id": "REQ"}}, checkout, [], payment, "ADDR")
        with self.assertRaisesRegex(ValueError, "pay/auth/get"):
            build_order_create_payload_from_bill(bill, checkout, [], payment, "ADDR")
        with self.assertRaisesRegex(ValueError, "Konteks post-order"):
            build_order_create_payload_from_bill(
                bill, checkout, [], payment, "ADDR", pay_auth_context=auth, post_order_context={"action_type": "click"},
            )

    def test_pay_auth_risk_and_recursive_payment_projection(self) -> None:
        self.assertEqual(extract_pay_auth_context({"data": {"cashier": {
            "merchant_id": "MID", "merchant_user_id": "MUID", "locale": "id-ID",
        }}}), {"merchant_id": "MID", "merchant_user_id": "MUID", "locale": "id-ID"})
        risk = build_pay_risk_control_param({"resolution": "1080*2400"})
        self.assertEqual((risk["browser_screen_width"], risk["browser_screen_height"]), ("1080", "2400"))
        methods = extract_payment_methods({"data": {"payment_methods": {
            "consultation_id": "C", "payment_methods": [{
                "payment_method_id": "parent", "sub_payment_methods": [{
                    "payment_method_id": "pipo_payin_payment_banktransfer_ID155",
                    "payment_method_second_type": "BANK_TRANSFER",
                    "supported_pay_commute_types": [{"supported_commute_type": 2}],
                }],
            }],
        }}})
        nested = next(item for item in methods if item["payment_method_id"].endswith("ID155"))
        self.assertEqual(nested["payload"]["consultation_id"], "C")
        self.assertEqual(nested["payload"]["_commute_type"], "2")

    def test_pdp_context_and_server_shop_projection(self) -> None:
        pdp = {"data": {"goda_protocol_v2": {
            "extension": {"service": {"sku_panel_service": {"item_data": {"sku_panel_data": {"bill_params": "SIGNED-STATE"}}}}},
            "data": {"cta_item": {"item_data": {"action_params": {"add_to_cart_params": {
                "product_id": "1", "seller_id": "3", "default_address_id": "A",
                "logistic_service_id": "L1", "chain_key": "CHAIN",
                "sku_info": {"sku_id": "2", "warehouse_id": "4", "real_price_value": "100", "voucher_info_best_voucher_type_ids": ["V1"]},
            }}}}},
        }}}
        context = extract_pdp_checkout_context(pdp)
        self.assertEqual(context["bill_info_server_params"], "SIGNED-STATE")
        self.assertEqual(context["claim_voucher_type_ids"], ["V1"])
        shops = build_order_shops_from_bill({"data": {"shop_orders_new": _bill_shop()}})
        self.assertEqual((shops[0]["seller_id"], shops[0]["delivery_option"]), ("3", 1))
        self.assertEqual(shops[0]["order_sku"][0]["source_info"], "SOURCE")
        with self.assertRaisesRegex(ValueError, "GODA"):
            extract_pdp_checkout_context({"data": {}})

    def test_buy_link_persists_real_context_and_does_not_leak_between_products(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "link-context")
                seen: list[tuple[str, dict[str, object]]] = []

                def fake_dispatch(flow: str, step: str, method: str, url: str, **kwargs: object) -> tuple[int, str]:
                    body = json.loads(str(kwargs.get("body") or "{}"))
                    seen.append((step, body))
                    if step == "pdp":
                        product_id = str(body["product_id"])
                        sku_id = "2" if product_id == "1" else "10"
                        return 0, json.dumps({"code": 0, "data": {"goda_protocol_v2": {
                            "extension": {"service": {"sku_panel_service": {"item_data": {"sku_panel_data": {"bill_params": "state"}}}}},
                            "data": {"cta_item": {"item_data": {"action_params": {"add_to_cart_params": {
                                "product_id": product_id, "seller_id": "3", "default_address_id": "ADDR",
                                "logistic_service_id": "L1", "sku_info": {
                                    "sku_id": sku_id, "warehouse_id": "4", "real_price_value": "100",
                                },
                            }}}}},
                        }}})
                    if step == "cart-add":
                        return 0, '{"code":0,"data":{"cart_item_id":"5"}}'
                    if step == "cart":
                        return 0, '{"code":0}'
                    raise AssertionError(step)

                client.dispatch = fake_dispatch  # type: ignore[method-assign]
                link = (
                    "https://example.test/product?product_id=1"
                    "&page_source_info=%7B%22page_source_list%22%3A%5B%5D%7D"
                    "&entrance_info=%7B%22action_type%22%3A%22click%22%7D"
                    "&bcm_chain=REAL-BCM&kol_id=REAL-KOL"
                )
                self.assertEqual(client.buy_link(link, auto_order=False), 0)
                first_add = next(body for step, body in seen if step == "cart-add")
                first_cart = next(body for step, body in seen if step == "cart")
                self.assertEqual((first_add["product_id"], first_add["sku_id"]), ("1", "2"))
                self.assertEqual(first_add["seller_id"], "3")
                self.assertEqual(first_add["warehouse_id"], "4")
                self.assertEqual(first_add["page_source_info"], '{"page_source_list":[]}')
                self.assertEqual(first_add["entrance_info"], '{"action_type":"click"}')
                self.assertEqual(first_add["bcm_chain"], "REAL-BCM")
                self.assertEqual(first_add["kol_id"], "REAL-KOL")
                self.assertEqual(first_cart["page_source_info"], '{"page_source_list":[]}')

                restored = TokopediaClient(store, "link-context")
                self.assertEqual(restored.cfg["checkout_context"]["product_id"], "1")
                self.assertEqual(restored.cfg["checkout_context"]["sku_id"], "2")
                restored.dispatch = fake_dispatch  # type: ignore[method-assign]
                seen.clear()
                self.assertEqual(restored.buy_link("https://example.test/product?product_id=9", auto_order=False), 0)
                second_add = next(body for step, body in seen if step == "cart-add")
                self.assertEqual((second_add["product_id"], second_add["sku_id"]), ("9", "10"))
                self.assertTrue({"page_source_info", "entrance_info", "bcm_chain"}.isdisjoint(second_add))
                self.assertNotIn("page_source_info", next(body for step, body in seen if step == "cart"))
            finally:
                store.conn.close()

    def test_checkout_context_column_migrates_existing_database(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "sessions.db"
            store = SessionStore(db_path)
            client = TokopediaClient(store, "migration")
            client.cfg["checkout_context"] = {"product_id": "1", "page_source_info": "PAGE"}
            client.save()
            store.conn.close()

            conn = sqlite3.connect(db_path)
            conn.execute("ALTER TABLE sessions RENAME COLUMN checkout_context_json TO old_checkout_context_json")
            conn.commit()
            conn.close()

            migrated = SessionStore(db_path)
            try:
                columns = {row[1] for row in migrated.conn.execute("PRAGMA table_info(sessions)")}
                self.assertIn("checkout_context_json", columns)
                self.assertEqual(TokopediaClient(migrated, "migration").cfg["checkout_context"], {})
            finally:
                migrated.conn.close()

    def test_risk_client_ip_sync_and_mobile_probe_eth_ip(self) -> None:
        hdr = base64.urlsafe_b64encode(b'{"alg":"HS256"}').decode().rstrip("=")
        claims = json.dumps({"ex_m": {"risk_info": json.dumps({"ip_address": "210.87.83.154"})}}).encode()
        nonce = f"{hdr}.{base64.urlsafe_b64encode(claims).decode().rstrip('=')}.sig"
        ctx = extract_pay_auth_context({"data": {"cashier": {
            "merchant_id": "M", "merchant_user_id": "U", "locale": "id-ID", "nonce": nonce,
        }}})
        self.assertEqual(ctx["client_ip"], "210.87.83.154")
        self.assertEqual(extract_bill_client_ip({"data": {"pre_risk_param": {"forwarded": "103.10.66.7, 10.0.0.1"}}}), "103.10.66.7")

        risk_4g = build_pay_risk_control_param({"device_id": "7715", "resolution": "1080*2340"}, net_type="MOBILE_4G")
        _, body_4g = build_probe_sample_info_payload({"common_query": {"device_id": "7715", "ac": "4g"}})
        snap_4g = json.loads(json.loads(body_4g)["data"])["snapshot"]
        self.assertTrue(snap_4g["eth_ip"].startswith("10."))
        self.assertEqual(risk_4g["browser_ip"], snap_4g["eth_ip"])
        self.assertEqual(snap_4g["android_id"], "")
        self.assertEqual(snap_4g["net_type"], "MOBILE_4G")

        risk_wifi = build_pay_risk_control_param({"device_id": "7715", "resolution": "1080*2340"}, net_type="WIFI")
        _, body_wifi = build_probe_sample_info_payload({"common_query": {"device_id": "7715", "ac": "wifi"}})
        snap_wifi = json.loads(json.loads(body_wifi)["data"])["snapshot"]
        self.assertTrue(snap_wifi["eth_ip"].startswith("192.168.1."))
        self.assertEqual(risk_wifi["browser_ip"], snap_wifi["eth_ip"])

    def test_checkout_keeps_local_nic_ip_matching_apk_m07_and_probe_eth_ip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "ip-sync")
                bill_obj = {"code": 0, "data": {
                    "request_id": "R1", "bill_info_server_params": "SIGNED",
                    "create_order_info_from_bill": json.dumps({"shop_orders": [{"order_sku": []}]}),
                    "shipping_address": {"shipping_address": {"address_id": "ADDR", "id": "ADDR", "name": "Budi", "phone": "0812"}},
                    "summary": {"total": {"price_str": "Rp10.000"}}, "shop_orders_new": _bill_shop(),
                    "payment_methods": {"consultation_id": "C", "payment_methods": [{"payment_method_id": "pm_pi_cci_all", "payment_method_second_type": "CARD"}]},
                }}
                seen_ips: list[tuple[str, str]] = []

                def fake_dispatch(flow: str, step: str, method: str, url: str, **kwargs: object) -> tuple[int, str]:
                    body = json.loads(str(kwargs.get("body") or "{}"))
                    if step in ("bill-get-initial", "order-create"):
                        seen_ips.append((step, str((body.get("pay_risk_control_param") or {}).get("browser_ip") or "")))
                    responses = {
                        "pdp": json.dumps({"code": 0, "data": {"goda_protocol_v2": {"extension": {"service": {"sku_panel_service": {"item_data": {"sku_panel_data": {"bill_params": "state"}}}}}, "data": {"cta_item": {"item_data": {"action_params": {"add_to_cart_params": {"product_id": "1", "seller_id": "3", "default_address_id": "ADDR", "logistic_service_id": "L1", "sku_info": {"sku_id": "2", "warehouse_id": "4"}}}}}}}}}),
                        "cart-add": '{"code":0,"data":{"cart_item_id":"5"}}', "cart": '{"code":0}',
                        "pay-auth": json.dumps({"code": 0, "data": {"cashier": {"merchant_id": "M", "merchant_user_id": "U", "locale": "id-ID", "risk_info": json.dumps({"ip_address": "210.87.83.154"})}}}),
                        "bill-get-initial": json.dumps(bill_obj), "bill-render-initial": '{"code":0}',
                        "discount-list": '{"code":0,"data":{"sections":[]}}',
                        "bill-get-final": json.dumps(bill_obj), "bill-render-final": '{"code":0}',
                        "order-create": '{"code":0,"data":{"order_ids":["ORD1"],"jump_schema_url":"toko://x"}}',
                    }
                    return 0, responses[step]

                client.dispatch = fake_dispatch  # type: ignore[method-assign]
                self.assertEqual(client.buy_link("1", sku_id="2", choose_payment=lambda ms: ms[0]["payload"]), 0)
                _, probe_body = build_probe_sample_info_payload(client.cfg)
                expected_eth_ip = json.loads(json.loads(probe_body)["data"])["snapshot"]["eth_ip"]
                self.assertEqual(seen_ips, [("bill-get-initial", expected_eth_ip), ("order-create", expected_eth_ip)])
            finally:
                store.conn.close()

    def test_order_detail_payload_parser_and_list_enrichment(self) -> None:
        from tokopedia_client.flows import build_order_detail_payload, parse_order_detail_response

        req = json.loads(build_order_detail_payload("9001"))
        self.assertEqual(req, {"fe_version": "2", "main_order_id": "9001", "request_type": "init_data"})

        detail_resp = {
            "code": 0,
            "data": {"data": [
                {"features": {"type": "ORDER_STATUS_DESC"}, "render_data": {"view_data": {"title": "Menunggu Konfirmasi"}}},
                {"features": {"type": "ORDER_META_INFO"}, "render_data": {"view_data": {
                    "order_info": {"main_order_id": "9001"},
                    "info_items": [
                        {"title": "Tanggal Pembelian", "content_infos": [{"content": {"text": "08 Des 2026"}}]},
                        {"title": "Batas Batal", "content_infos": [{"content": {"elements": [{"text": "09 Des 2026"}]}}]},
                    ],
                }}},
                {"features": {"type": "SHOP_ORDER_CARD"}, "render_data": {"view_data": {
                    "shop_info": {"shop_name": "Toko Resmi"},
                    "sku_card_infos": [{
                        "sku_info": {"name": "Kabel USB-C", "sale_props_str": "1m"},
                        "quantity_info": {"quantity_desc": "2"},
                        "price_info": {"sku_price": {"price_format_text": "Rp25.000"}},
                    }],
                }}},
                {"features": {"type": "LOGISTICS_CARD"}, "render_data": {"view_data": {
                    "sub_items": [{"title": "Pengiriman", "content": {"elements": [{"text": "Reguler\nJNE"}]}}],
                }}},
                {"features": {"type": "ORDER_BILL_INFO"}, "render_data": {"view_data": {
                    "info_items": [{"title": "Ongkir", "content": "Rp10.000"}],
                    "total_info": {"title": "Total Belanja", "content": "Rp60.000"},
                    "payment_info": {"content": "BCA Virtual Account"},
                }}},
            ]},
        }
        parsed = parse_order_detail_response(detail_resp)
        self.assertEqual(parsed["order_id"], "9001")
        self.assertEqual(parsed["status"], "Menunggu Konfirmasi")
        self.assertEqual(parsed["shop_name"], "Toko Resmi")
        self.assertEqual(parsed["created_at"], "08 Des 2026")
        self.assertEqual(parsed["auto_cancel"], "09 Des 2026")
        self.assertEqual(parsed["shipping"], "Reguler | JNE")
        self.assertEqual(parsed["payment_method"], "BCA Virtual Account")
        self.assertEqual(parsed["items"], [{"name": "Kabel USB-C", "variant": "1m", "qty": "2", "price": "Rp25.000"}])

        list_resp = {"code": 0, "data": {"data": [{
            "features": {"type": "ORDER_CARD"},
            "render_data": {"view_data": {"shop_order_card_infos": [{"main_order_id": "9001"}]}},
        }]}}
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "orders")

                def fake_dispatch(_flow: str, step: str, _m: str, _u: str, **_: object) -> tuple[int, str]:
                    return 0, json.dumps(detail_resp if step == "order-detail" else list_resp)

                client.dispatch = fake_dispatch  # type: ignore[method-assign]
                out = client.fetch_order_list(include_details=True)
                self.assertEqual(out["orders"][0]["shop_name"], "Toko Resmi")
                self.assertEqual(out["orders"][0]["price"], "Rp60.000")
            finally:
                store.conn.close()
