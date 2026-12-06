from __future__ import annotations

import base64
import hashlib
import hmac
import tempfile
import contextlib
import io
import json
import sqlite3
import urllib.parse
import unittest
from unittest import mock
from pathlib import Path

from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad

from tokopedia_client.akamai import AkamaiSensor, akamai_marker
from tokopedia_client.signatures import x_argus
from tokopedia_client.addressing import filter_region_options, generate_address_identity, normalize_address_setup, region_options
from tokopedia_client.client import FlowStepError, TokopediaClient, _safe_body_for_output
from tokopedia_client.menu import (
    _ask_password,
    _dashboard_card,
    _ensure_address,
    _option,
    _relogin_existing,
    _render_account_dashboard,
    _selected,
    _show_account_detail,
    _yellow_bold,
)
from tokopedia_client.flows import (
    GQL_TEMPLATES,
    build_gql_body,
    build_shipping_address_save_payload,
    build_bill_info_get_payload,
    build_bill_info_refresh_payload,
    build_bill_info_render_payload,
    build_create_order_shops_from_bill,
    build_discount_list_payload,
    build_order_create_payload_from_bill,
    build_order_shops_from_bill,
    build_pay_risk_control_param,
    build_probe_sample_info_payload,
    extract_bill_client_ip,
    extract_pay_auth_context,
    extract_payment_methods,
    extract_pdp_checkout_context,
    extract_vouchers,
    parse_bill_info_chunks,
    parse_product_link_details,
    project_bill_vouchers,
    project_order_vouchers,
    sync_risk_browser_ip,
    validate_order_response,
)
from tokopedia_client.storage import DEVICE_PROFILE_ONLY_KEYS, SessionStore, apply_device_to_cfg, random_device_profile
from tokopedia_client.transport import HttpClient, HttpResponse, TransportError


def security_bundle_for(client: TokopediaClient) -> dict[str, object]:
    profile = json.loads(json.dumps(client.cfg["device_profile"]))
    query = client.cfg["common_query"]
    sample = x_argus(
        "https://example.test/path?scope=test",
        None,
        1,
        nonce=1,
        rnd4=b"\x01\x02\x03\x04",
        device_id=str(query["device_id"]),
        model=str(query["device_type"]),
        channel=str(query["channel"]),
        device_token="bound-device-token",
    )
    return {
        "device_profile": profile,
        "sample_x_argus": sample,
        "headers": {
            "Cookie": "session-cookie",
            "Tokopro-Accounts-Authorization": "Bearer session-auth",
            "O-BRUC-NTID": "session-ntid",
            "Tokopro-SessionId": profile["tokopro_session_id"],
            "User-Agent": profile["user_agent"],
        },
    }


def _bill_shop() -> list[dict[str, object]]:
    return [{
        "seller_id": "3",
        "main_order_infos": [{
            "warehouse_id": "4",
            "selected_logistics_service_id": "L1",
            "logistics": [{"logistics_service_id": "L1", "delivery_option": 1}],
            "packed_skus": [{
                "aggregation_count": 1, "aggregation_key": "AGG", "bcm_standard_track": {},
                "biz_type": 0, "bundle_id": "0", "cart_item_id": "5", "entrance_info": "ENTRANCE",
                "kol_id": "3", "price": {"price_val": "100"}, "product_id": "1",
                "product_platform_level1": 1, "sku_amount": 1, "sku_card_style": {}, "sku_id": "2",
                "source_info": "SOURCE", "user_right": {"user_right_details": [{"id": "2", "da_info": "TRACK"}]}, 
            }],
        }],
    }]




__all__ = [name for name in globals() if not name.startswith("__")]
