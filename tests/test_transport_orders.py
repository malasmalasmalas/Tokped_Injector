from __future__ import annotations

from .common import *


class TransportOrdersTests(unittest.TestCase):
    def test_transport_retry_policy_and_proxy_coverage(self) -> None:
        class Headers:
            def items(self) -> list[tuple[str, str]]:
                return []

            def get_all(self, _: str) -> list[str]:
                return []

            def get(self, _: str, default: str = "") -> str:
                return default

        class Response:
            status = 200
            headers = Headers()

            def __enter__(self) -> "Response":
                return self

            def __exit__(self, *_: object) -> None:
                return None

            def read(self) -> bytes:
                return b'{"code":0}'

        class FlakyOpener:
            def __init__(self, failures: int) -> None:
                self.failures = failures
                self.calls = 0

            def open(self, *_: object, **__: object) -> Response:
                self.calls += 1
                if self.calls <= self.failures:
                    raise OSError("temporary")
                return Response()

        safe = HttpClient(max_retries=2)
        safe.opener = FlakyOpener(2)  # type: ignore[assignment]
        with mock.patch("tokopedia_client.transport.time.sleep"):
            self.assertEqual(safe.request("GET", "https://example.test", {}).status_code, 200)
        self.assertEqual(safe.opener.calls, 3)  # type: ignore[attr-defined]
        unsafe = HttpClient(max_retries=0)
        unsafe.opener = FlakyOpener(1)  # type: ignore[assignment]
        with self.assertRaises(TransportError):
            unsafe.request("POST", "https://example.test", {}, "{}")
        self.assertEqual(unsafe.opener.calls, 1)  # type: ignore[attr-defined]

        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "proxy")
                client.cfg["proxy"] = "http://user:pass@127.0.0.1:8080"
                created: list[tuple[object, int]] = []

                class CapturingHttpClient:
                    def __init__(self, proxy_url: object, max_retries: int) -> None:
                        created.append((proxy_url, max_retries))

                    def request(self, *_: object) -> HttpResponse:
                        return HttpResponse(200, {}, '{"code":0}')

                with mock.patch("tokopedia_client.client.HttpClient", CapturingHttpClient):
                    client.dispatch("test", "proxy", "GET", "https://example.test", live=True, quiet=True, max_retries=2)
                self.assertEqual(created, [(client.cfg["proxy"], 2)])

                class RedirectResponse(Response):
                    def geturl(self) -> str:
                        return "https://shop.test/p?product_id=123&sku_id=456"

                redirect_opener = FlakyOpener(0)
                redirect_opener.open = lambda *_args, **_kwargs: RedirectResponse()  # type: ignore[method-assign]
                with mock.patch("tokopedia_client.flows.build_opener", return_value=redirect_opener) as build:
                    self.assertEqual(parse_product_link_details(
                        "https://vt.tokopedia.com/abc", resolve_redirect=True, proxy_url=client.cfg["proxy"]
                    )[:2], ("123", "456"))
                build.assert_called_once_with(client.cfg["proxy"])
            finally:
                store.conn.close()

    def test_checkout_resume_skips_pdp_and_cart_add(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "resume")
                seen: list[tuple[str, object]] = []

                def fake_dispatch(flow: str, step: str, method: str, url: str, **kwargs: object) -> tuple[int, str]:
                    seen.append((step, kwargs.get("max_retries")))
                    responses = {
                        "pdp": json.dumps({"code": 0, "data": {"goda_protocol_v2": {
                            "extension": {"service": {"sku_panel_service": {"item_data": {"sku_panel_data": {"bill_params": "state"}}}}},
                            "data": {"cta_item": {"item_data": {"action_params": {"add_to_cart_params": {
                                "product_id": "1", "seller_id": "3", "default_address_id": "ADDR",
                                "logistic_service_id": "L1", "sku_info": {"sku_id": "2", "warehouse_id": "4"},
                            }}}}},
                        }}}),
                        "cart-add": '{"code":0,"data":{"cart_item_id":"5"}}',
                        "cart": '{"code":0}',
                    }
                    return 0, responses[step]

                client.dispatch = fake_dispatch  # type: ignore[method-assign]
                self.assertEqual(client.buy_link("1", sku_id="2", auto_order=False), 0)
                self.assertEqual(dict(seen), {"pdp": 2, "cart-add": 0, "cart": 2})
                seen.clear()
                restored = TokopediaClient(store, "resume")
                restored.dispatch = fake_dispatch  # type: ignore[method-assign]
                self.assertEqual(restored.buy_link("1", sku_id="2", auto_order=False), 0)
                self.assertEqual(seen, [("cart", 2)])
            finally:
                store.conn.close()

    def test_ambiguous_cart_add_reconciles_without_resend(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "cart-unknown")
                calls: list[str] = []

                def fake_dispatch(flow: str, step: str, method: str, url: str, **_: object) -> tuple[int, str]:
                    calls.append(step)
                    if step == "cart-add":
                        raise TransportError("timeout")
                    if step == "cart":
                        return 0, '{"code":0,"data":{"items":[{"sku_id":"2","cart_item_id":"5"}]}}'
                    return 0, json.dumps({"code": 0, "data": {"goda_protocol_v2": {
                        "extension": {"service": {"sku_panel_service": {"item_data": {"sku_panel_data": {"bill_params": "state"}}}}},
                        "data": {"cta_item": {"item_data": {"action_params": {"add_to_cart_params": {
                            "product_id": "1", "seller_id": "3", "default_address_id": "ADDR",
                            "logistic_service_id": "L1", "sku_info": {"sku_id": "2", "warehouse_id": "4"},
                        }}}}},
                    }}})

                client.dispatch = fake_dispatch  # type: ignore[method-assign]
                self.assertEqual(client.buy_link("1", sku_id="2", auto_order=False), 0)
                self.assertEqual(calls.count("cart-add"), 1)
                calls.clear()
                self.assertEqual(client.buy_link("1", sku_id="2", auto_order=False), 0)
                self.assertNotIn("cart-add", calls)
                self.assertEqual(calls, ["cart"])
            finally:
                store.conn.close()
    def test_failed_order_never_persists_order_ok(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "sessions.db")
            try:
                client = TokopediaClient(store, "order-failure")
                client.cfg["buyer_addr_id"] = "ADDR"
                client.cfg["checkout_context"] = {
                    "page_source_info": "PAGE", "entrance_info": "{}", "bcm_chain": "BCM",
                    "post_order_schema_context": {
                        "action_type": "click", "enter_from_info": "goods_search", "entrance_info": "{}",
                        "source_page_type": "goods_search", "mall_schema_params": {"back_btn_enable": 1},
                    },
                }
                snapshot = json.dumps({"shop_orders": [{"warehouse_id": 7, "logistics_service_id": 9, "order_sku": []}]})
                bill = "\n".join((
                    json.dumps({"code": 0, "data": {"request_id": "REQ", "summary": {"bill_items": [], "total": {}, "payment_before_pay_promotion": {}}}}),
                    json.dumps({"code": 0, "data": {
                        "bill_info_server_params": "state", "create_order_info_from_bill": snapshot,
                        "shipping_address": {"shipping_address": {"id": "REFRESH", "address_id": "ADDR", "address_base": {}}},
                        "shop_orders_new": _bill_shop(),
                        "payment_methods": {
                            "consultation_id": "C", "independent_pricing_param": {}, "payment_param": {"render_time": 2},
                            "payment_methods": [{"payment_method_id": "pm_pi_cci_all", "payment_method_second_type": "CARD"}],
                        },
                    }}),
                ))

                dispatch_options: dict[str, object] = {}
                order_state = {"transport_error": False, "attempts": 0}
                steps_seen: list[str] = []

                def fake_dispatch(flow: str, step: str, method: str, url: str, **kwargs: object) -> tuple[int, str]:
                    steps_seen.append(step)
                    if step == "order-create":
                        dispatch_options.update(kwargs)
                        order_state["attempts"] += 1
                        if order_state["transport_error"]:
                            raise TransportError("timeout")
                    responses = {
                        "pdp": json.dumps({"code": 0, "data": {"goda_protocol_v2": {
                            "extension": {"service": {"sku_panel_service": {"item_data": {"sku_panel_data": {"bill_params": "state"}}}}},
                            "data": {"cta_item": {"item_data": {"action_params": {"add_to_cart_params": {
                                "product_id": "1", "seller_id": "3", "default_address_id": "ADDR",
                                "logistic_service_id": "L1", "sku_info": {"sku_id": "2", "warehouse_id": "4"},
                            }}}}},
                        }}}),
                        "cart-add": '{"code":0,"data":{"cart_item_id":"5"}}',
                        "pay-auth": '{"code":0,"data":{"cashier":{"merchant_id":"MID","merchant_user_id":"MUID","locale":"id-ID"}}}',
                        "cart": '{"code":0}',
                        "bill-get-initial": bill,
                        "bill-render-initial": '{"code":0}',
                        "probe-sample": '{"result_code":"success"}',
                        "bill-get-final": bill,
                        "bill-render-final": '{"code":0}',
                        "order-create": '{"code":10007120,"message":"Promo tidak berlaku"}',
                    }
                    return 0, responses[step]

                client.dispatch = fake_dispatch  # type: ignore[method-assign]
                with self.assertRaisesRegex(Exception, "Promo tidak berlaku"):
                    client.buy_link("1", sku_id="2", choose_payment=lambda methods: methods[0]["payload"])
                self.assertIn("probe-sample", steps_seen)
                self.assertLess(steps_seen.index("probe-sample"), steps_seen.index("bill-get-final"))
                self.assertIn("rpc-persist-probe-id", dispatch_options.get("extra_headers") or {})
                status = store.conn.execute("SELECT last_order_status FROM sessions WHERE name = ?", ("order-failure",)).fetchone()[0]
                self.assertEqual(status, "ORDER_FAILED")
                self.assertEqual(dispatch_options["max_retries"], 0)
                self.assertIs(dispatch_options["ambiguous_on_server_error"], True)
                order_state["transport_error"] = True
                with self.assertRaisesRegex(FlowStepError, "Status order tidak pasti"):
                    client.buy_link("1", sku_id="2", choose_payment=lambda methods: methods[0]["payload"])
                unknown = store.conn.execute("SELECT last_order_status FROM sessions WHERE name = ?", ("order-failure",)).fetchone()[0]
                self.assertEqual(unknown, "ORDER_UNKNOWN")
                self.assertEqual(order_state["attempts"], 2)
                with self.assertRaisesRegex(FlowStepError, "pengiriman ulang otomatis diblokir"):
                    client.buy_link("1", sku_id="2", choose_payment=lambda methods: methods[0]["payload"])
                self.assertEqual(order_state["attempts"], 2)
            finally:
                store.conn.close()


