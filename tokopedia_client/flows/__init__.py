"""GraphQL templates, RSA encryption, checkout payload builders, and gameplay parsers."""

from __future__ import annotations

from ..proxy import build_opener
from .address_pay import (
    build_district_list_payload,
    build_pay_risk_control_param,
    build_probe_sample_info_payload,
    build_shipping_address_save_payload,
    extract_pdp_checkout_context,
    extract_pdp_skus,
)
from .bill_render import (
    build_bill_info_refresh_payload,
    build_bill_info_render_payload,
    build_cart_guess_like_payload,
    build_discount_list_payload,
    build_recommend_impression_payload,
    run_cart_scroll_warmup,
)
from .bill_shops import (
    build_bill_info_get_payload,
    build_bill_info_get_payload_multi,
    build_create_order_shops_from_bill,
    build_order_shops_from_bill,
    project_bill_vouchers,
    project_order_vouchers,
)
from .gql_crypto import (
    GQL_TEMPLATES,
    build_gql_body,
    parse_product_link,
    parse_product_link_details,
    rsa_encrypt_password,
)
from .order_create import (
    build_order_create_payload_from_bill,
    extract_payment_methods,
    parse_bill_info_chunks,
    validate_order_response,
)
from .post_order import (
    build_order_detail_payload,
    build_order_list_payload,
    build_pay_result_payload,
    build_pipo_cert_payload,
    extract_bill_client_ip,
    extract_order_create_info,
    extract_pay_auth_context,
    parse_order_detail_response,
    parse_order_list_response,
    parse_pay_result_response,
    sync_risk_browser_ip,
)
from .vouchers_gameplay import (
    DEFAULT_REGIS_VOUCHER_TYPE_ID,
    DEFAULT_REGIS_VOUCHER_TYPE_IDS,
    build_check_and_refresh_token_payload,
    build_claim_incentive_payload,
    build_seasonal_gameplay_claim_visit_payload,
    build_seasonal_gameplay_landing_payload,
    build_seasonal_gameplay_prize_payload,
    build_seasonal_gameplay_referral_refresh_payload,
    extract_vouchers,
    format_voucher_grid_2x2,
    parse_seasonal_gameplay_landing,
)

__all__ = [
    "GQL_TEMPLATES", "build_gql_body", "rsa_encrypt_password",
    "parse_product_link_details", "parse_product_link",
    "build_shipping_address_save_payload", "build_district_list_payload",
    "extract_pdp_checkout_context", "extract_pdp_skus", "extract_pay_auth_context", "build_pay_risk_control_param", "build_probe_sample_info_payload",
    "build_order_shops_from_bill", "build_create_order_shops_from_bill",
    "project_bill_vouchers", "project_order_vouchers", "build_bill_info_get_payload", "build_bill_info_get_payload_multi",
    "build_bill_info_refresh_payload", "build_bill_info_render_payload", "build_discount_list_payload",
    "build_cart_guess_like_payload", "build_recommend_impression_payload", "run_cart_scroll_warmup",
    "build_order_create_payload_from_bill", "parse_bill_info_chunks",
    "extract_payment_methods", "extract_bill_client_ip", "sync_risk_browser_ip", "validate_order_response",
    "build_pipo_cert_payload", "extract_order_create_info", "build_pay_result_payload",
    "parse_pay_result_response", "build_order_list_payload", "parse_order_list_response",
    "build_order_detail_payload", "parse_order_detail_response",
    "extract_vouchers", "format_voucher_grid_2x2",
    "DEFAULT_REGIS_VOUCHER_TYPE_ID", "DEFAULT_REGIS_VOUCHER_TYPE_IDS", "build_claim_incentive_payload",
    "build_seasonal_gameplay_landing_payload", "build_seasonal_gameplay_claim_visit_payload",
    "build_seasonal_gameplay_prize_payload", "build_seasonal_gameplay_referral_refresh_payload",
    "build_check_and_refresh_token_payload", "parse_seasonal_gameplay_landing",
    "generate_random_password",
]


def generate_random_password(length: int = 12) -> str:
    """Generate a random alphanumeric password with upper, lower, and digit characters."""
    import secrets
    import string

    n = max(8, length)
    chars = [
        secrets.choice(string.ascii_uppercase),
        secrets.choice(string.ascii_lowercase),
        secrets.choice(string.digits),
    ]
    pool = string.ascii_letters + string.digits
    chars.extend(secrets.choice(pool) for _ in range(n - len(chars)))
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)
