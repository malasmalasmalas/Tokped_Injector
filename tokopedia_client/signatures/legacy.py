"""Legacy native request signing helpers (Gorgon, Ladon, SS-STUB, OEC-CS, TKPDROID)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import struct
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import urlsplit

AID_TOKOPEDIA = "573733"
LC_ID_TOKOPEDIA = "608303368"
GORGON_VERSION_45 = b"\x20\x04\x02\x05"  # 0x05020420 LE (0x0292b9)
TKPDROID_HMAC_KEY = "Akfiew834298POinv"  # X.M0H.LIZ (verified 72/72 GQL captures)
_M64 = (1 << 64) - 1
_WIB_TZ = timezone(timedelta(hours=7))


def ss_stub(body: str) -> str:
    return hashlib.md5(body.encode("utf-8")).hexdigest().upper()


def khronos(now: Optional[int] = None) -> int:
    return int(now if now is not None else time.time())


def _rbit8(x: int) -> int:
    x = ((x & 0x55) << 1) | ((x >> 1) & 0x55)
    x = ((x & 0x33) << 2) | ((x >> 2) & 0x33)
    return ((x & 0x0F) << 4) | ((x >> 4) & 0x0F)


def _nibswap(x: int) -> int:
    return ((x & 0x0F) << 4) | ((x >> 4) & 0x0F)


def x_gorgon(
    url: str,
    stub_hex: Optional[str],
    khronos_val: int,
    seed_bytes: Optional[bytes] = None,
    cookie_md5_4: bytes = b"\x00\x00\x00\x00",
) -> str:
    if seed_bytes is None:
        raw_rand = os.urandom(2)
        b2, b3, b4, b5 = raw_rand[0], raw_rand[1], 0, 0
    else:
        if len(seed_bytes) != 4:
            raise ValueError("seed_bytes must be 4 bytes")
        b2, b3, b4, b5 = seed_bytes[0], seed_bytes[1], seed_bytes[2], seed_bytes[3]

    query = urlsplit(url).query
    q_md5 = hashlib.md5(query.encode("utf-8")).digest()[:4] if query else b"\x00\x00\x00\x00"
    s_md5 = bytes.fromhex(stub_hex)[:4] if stub_hex else b"\x00\x00\x00\x00"
    ts = int(khronos_val).to_bytes(4, "big")
    m = bytearray(q_md5 + s_md5 + cookie_md5_4 + GORGON_VERSION_45 + ts)

    k = [0x1E, b4, 0xE0, b3, 0x93, 0x45, b5, b2]
    S = list(range(256))
    j = 0
    for i in range(256):
        j = (j + S[i] + k[i & 7]) & 0xFF
        S[i] = S[j]

    i = 0
    j = 0
    ks = bytearray(20)
    for n in range(20):
        i = (i + 1) & 0xFF
        j = (j + S[i]) & 0xFF
        S[i] = S[j]
        ks[n] = S[(S[i] + S[j]) & 0xFF]

    for n in range(20):
        m[n] ^= ks[n]
    for n in range(20):
        v = _nibswap(m[n]) ^ m[(n + 1) % 20]
        m[n] = (~(_rbit8(v) ^ 20)) & 0xFF

    return (bytes([0x04, 0x04, b2, b3, b4, b5]) + bytes(m)).hex()


def _ror64(x: int, n: int) -> int:
    return ((x >> n) | (x << (64 - n))) & _M64


def _ladon_encrypt_block(d0: int, d1: int, md5_ascii: bytes) -> tuple[int, int]:
    h = [int.from_bytes(md5_ascii[i * 8:(i + 1) * 8], "little") for i in range(4)]
    h0 = h[0]
    for r in range(0x22):
        d1 = (_ror64(d1, 8) + d0) & _M64
        d1 ^= h0
        d0 = (_ror64(d0, 61) ^ d1) & _M64
        idx = r % 3 + 1
        hi = (_ror64(h[idx], 8) + h0) & _M64
        hi ^= r
        h0 = (_ror64(h0, 61) ^ hi) & _M64
        h[idx] = hi
    return d0, d1


def x_ladon(
    khronos_val: int,
    lc_id: str = LC_ID_TOKOPEDIA,
    aid: str = AID_TOKOPEDIA,
    rand4: Optional[bytes] = None,
) -> str:
    if rand4 is None:
        rand4 = os.urandom(4)
    elif len(rand4) != 4:
        raise ValueError("rand4 must be 4 bytes")

    seed_hex = hashlib.md5(rand4 + aid.encode("utf-8")).hexdigest().encode("utf-8")
    msg = f"{int(khronos_val)}-{lc_id}-{aid}".encode("utf-8")
    pad = 16 - (len(msg) % 16)
    msg_padded = msg + bytes([pad]) * pad

    out = bytearray(rand4)
    for off in range(0, len(msg_padded), 16):
        b0 = int.from_bytes(msg_padded[off:off + 8], "little")
        b1 = int.from_bytes(msg_padded[off + 8:off + 16], "little")
        c0, c1 = _ladon_encrypt_block(b0, b1, seed_hex)
        out.extend(c0.to_bytes(8, "little"))
        out.extend(c1.to_bytes(8, "little"))
    return base64.b64encode(bytes(out)).decode("ascii")


def oec_cs_si_a() -> str:
    return "1"


def oec_cs_sdk_version() -> str:
    return "v10.01.17-ov-android_V27"


def oec_cs_si_b() -> str:
    return "1"


def tkpdroid_auth(
    method: str,
    path: str,
    body: str = "",
    content_type: str = "application/json",
    date_str: Optional[str] = None,
) -> tuple[str, str, str]:
    """Compute (Authorization, Date, Content-MD5) for gql.tokopedia.com (TkpdAuthInterceptorTTNet)."""
    md5_hex = hashlib.md5(body.encode("utf-8")).hexdigest()
    dt = date_str or datetime.now(_WIB_TZ).strftime("%a, %d %b %Y %H:%M:%S +0700")
    msg = f"{method.upper()}\n{md5_hex}\n{content_type}\n{dt}\n{path}"
    sig = base64.b64encode(
        hmac.new(TKPDROID_HMAC_KEY.encode("utf-8"), msg.encode("utf-8"), hashlib.sha1).digest()
    ).decode("ascii")
    return f"TKPDROID AndroidApps:{sig}", dt, md5_hex


def make_tt_trace_id() -> str:
    """Generate per-request W3C traceparent x-tt-trace-id used by TTNet."""
    return f"00-{uuid.uuid4().hex}-{os.urandom(8).hex()}-01"

