"""Core production TokopediaClient assembled from modular flow mixins."""

from __future__ import annotations

import time
from ..flows import rsa_encrypt_password
from ..transport import HttpClient
from .auth_login import AuthLoginMixin
from .auth_register import AuthRegisterMixin
from .core import (
    DEFAULT_COMMON_QUERY,
    DEVICE_QUERY_KEYS,
    ChallengeBlockedError,
    FlowStepError,
    _safe_body_for_output,
    classify_host_profile,
    format_device_debug,
)
from .device_flows import DeviceFlowsMixin
from .gameplay_flows import GameplayFlowsMixin
from .order_checkout import OrderCheckoutMixin
from .order_pdp import OrderPdpMixin
from .order_post import OrderPostMixin
from .profile_flows import ProfileFlowsMixin
from .transport_base import TokopediaClientBase


class TokopediaClient(
    AuthLoginMixin,
    AuthRegisterMixin,
    DeviceFlowsMixin,
    ProfileFlowsMixin,
    OrderPdpMixin,
    OrderCheckoutMixin,
    OrderPostMixin,
    GameplayFlowsMixin,
    TokopediaClientBase,
):
    """Production client for Tokopedia Android APIs."""


__all__ = [
    "DEFAULT_COMMON_QUERY",
    "DEVICE_QUERY_KEYS",
    "ChallengeBlockedError",
    "FlowStepError",
    "_safe_body_for_output",
    "classify_host_profile",
    "format_device_debug",
    "TokopediaClient",
]
