"""X-Argus v05.02.04 protobuf builder, cipher, and session extractor."""

from __future__ import annotations

import base64
import os
import struct
import time
from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import urlsplit

from .aes_proto import ProtoWriter, aes128_cbc_decrypt_nopad, aes128_cbc_encrypt_nopad, key4_from_rnd4, vm_checksum
from .legacy import AID_TOKOPEDIA, LC_ID_TOKOPEDIA
from .simon_sm3 import simon_128_256_decrypt_ecb, simon_128_256_encrypt_ecb, sm3

_M32 = 0xFFFFFFFF

@dataclass(frozen=True)
class ArgusKeyConfig:
    build: str = "com.tokopedia.tkpd v45.0.3 (libmetasec_ov.so v05.02.04-alpha.8-ov-android)"
    sign_key: Optional[bytes] = None
    aes_key: Optional[bytes] = None
    aes_iv: Optional[bytes] = None
    header: Optional[bytes] = None
    trailer: Optional[bytes] = None

    def require_complete(self) -> tuple[bytes, bytes, bytes, bytes, bytes]:
        missing = [
            name for name, val in (
                ("sign_key", self.sign_key),
                ("aes_key", self.aes_key),
                ("aes_iv", self.aes_iv),
                ("header", self.header),
                ("trailer", self.trailer),
            )
            if val is None
        ]
        if missing:
            raise ValueError(
                f"ArgusKeyConfig incomplete for {self.build}: missing {', '.join(missing)}. "
                "Hook libmetasec_ov.so 0x0d2000/0x0d2b10/0x05a0a4/0x059bec at runtime to extract them."
            )
        assert self.sign_key is not None and len(self.sign_key) == 32
        assert self.aes_key is not None and len(self.aes_key) == 16
        assert self.aes_iv is not None and len(self.aes_iv) == 16
        assert self.header is not None and len(self.header) == 9
        assert self.trailer is not None and len(self.trailer) == 13
        return self.sign_key, self.aes_key, self.aes_iv, self.header, self.trailer


TOKOPEDIA_ARGUS_KEYS = ArgusKeyConfig(
    build="com.tokopedia.tkpd v45.0.3 (libmetasec_ov.so v05.02.04-alpha.8-ov-android)",
    sign_key=bytes.fromhex("dc46b904fb1bd27360b23a0ecb3c1b1bb9d4a071f2bfa71dc166fd178f8854b8"),
    aes_key=bytes.fromhex("8021332382bd147a1f83d2699da90c03"),
    aes_iv=b"\x00" * 9 + bytes.fromhex("4b52f5c2c86a40"),
    header=bytes.fromhex("b00b5c9895488aada7"),
    trailer=bytes.fromhex("77dd76d9679d76da68a0805c0d"),
)


def build_argus_protobuf(
    url: str,
    stub_hex: Optional[str],
    khronos_val: int,
    nonce: int,
    *,
    app_id: str = AID_TOKOPEDIA,
    license_id: str = LC_ID_TOKOPEDIA,
    app_version: str = "45.0.3",
    sdk_version: str = "v05.02.04-ov-android",
    sdk_version_code: int = 0x05020420,
    device_id: str = "",
    device_token: str = "",
    model: str = "Android",
    channel: str = "googleplay",
    dyn_seed: str = "",
    f10_flags: int = 0,
    f15_counter: int = 4,
    f15_session_const: int = 0,
    f25: int = 6,
    f26_tail: Sequence[tuple[int, bytes]] = (),
    f28: int = 10,
    f29: int = 4,
    f31: int = 0,
    session_blob: bytes = b"",
    f34: int = 0,
    f35: int = 0,
    f36: int = 0,
) -> bytes:
    query = urlsplit(url).query
    body_stub = bytes.fromhex(stub_hex) if stub_hex else b""

    writer = ProtoWriter()
    writer.field_varint(1, 0x2020_0929 << 1)
    writer.field_varint(2, 2)
    writer.field_varint(3, (nonce & _M32) << 1)
    writer.field_bytes(4, app_id.encode("utf-8"))
    if device_id:
        writer.field_bytes(5, device_id.encode("utf-8"))
    writer.field_bytes(6, str(license_id).encode("utf-8"))
    writer.field_bytes(7, app_version.encode("utf-8"))
    writer.field_bytes(8, sdk_version.encode("utf-8"))
    writer.field_varint(9, sdk_version_code << 1)
    writer.field_bytes(10, f10_flags.to_bytes(8, "little"))
    writer.field_varint(12, int(khronos_val) << 1)
    writer.field_bytes(13, sm3(body_stub)[:6])
    writer.field_bytes(14, sm3(query.encode("utf-8"))[:6])

    nested = ProtoWriter()
    nested.field_varint(1, f15_counter)
    nested.field_varint(5, 4)
    nested.field_varint(6, 6)
    if f15_session_const:
        nested.field_varint(7, f15_session_const)
    writer.nested(15, nested)

    if device_token:
        writer.field_bytes(16, device_token.encode("utf-8"))
    writer.field_varint(17, int(khronos_val) << 1)
    writer.field_bytes(20, b"none")
    writer.field_varint(21, 738)

    dev = ProtoWriter()
    dev.field_bytes(1, model.encode("utf-8"))
    dev.field_varint(2, 12)
    dev.field_bytes(3, channel.encode("utf-8"))
    dev.field_varint(4, 268_533_760)
    dev.field_varint(5, 20_971_520)
    writer.nested(23, dev)

    if dyn_seed:
        writer.field_bytes(24, dyn_seed.encode("utf-8"))
    writer.field_varint(25, f25)
    for algorithm, output in f26_tail:
        item = ProtoWriter()
        item.field_varint(1, algorithm)
        item.field_bytes(2, output)
        writer.nested(26, item)
    if device_id:
        writer.field_varint(27, (int(khronos_val) - 971) << 1)
    writer.field_varint(28, f28)
    writer.field_varint(29, f29)
    writer.field_varint(30, 6)
    writer.field_varint(31, f31)
    if session_blob:
        writer.field_bytes(32, session_blob)
    writer.field_varint(33, 4)
    if f34:
        writer.field_varint(34, f34)
    if f35:
        writer.field_varint(35, f35)
    if f36:
        writer.field_varint(36, f36)
    return bytes(writer.buf)


def encrypt_argus(
    protobuf: bytes,
    keys: ArgusKeyConfig = TOKOPEDIA_ARGUS_KEYS,
    rnd4: Optional[bytes] = None,
    key4: Optional[bytes] = None,
) -> str:
    sign_key, aes_key, aes_iv, header, trailer = keys.require_complete()
    resolved_rnd4 = rnd4 if rnd4 is not None else os.urandom(4)
    if len(resolved_rnd4) != 4:
        raise ValueError("rnd4 must be 4 bytes")
    resolved_key4 = key4 if key4 is not None else key4_from_rnd4(resolved_rnd4)
    if len(resolved_key4) != 4:
        raise ValueError("key4 must be 4 bytes")

    simon_key = sm3(sign_key + resolved_rnd4 + sign_key)
    simon_ct = simon_128_256_encrypt_ecb(simon_key, protobuf)
    buf = bytearray(reversed(simon_ct)) + bytearray(8)
    for i in range(len(buf)):
        buf[i] ^= resolved_key4[i % 4]
    pre = header + bytes(buf) + resolved_rnd4[2:] + trailer
    ciphertext = aes128_cbc_encrypt_nopad(pre, aes_key, aes_iv)
    return base64.b64encode(resolved_rnd4[:2] + ciphertext).decode("ascii")


def decrypt_argus(
    token_b64: str,
    keys: ArgusKeyConfig = TOKOPEDIA_ARGUS_KEYS,
) -> bytes:
    sign_key, aes_key, aes_iv, _header, _trailer = keys.require_complete()
    token = base64.b64decode(token_b64)
    if len(token) < 34:
        raise ValueError("Argus token is too short")
    plaintext = aes128_cbc_decrypt_nopad(token[2:], aes_key, aes_iv)
    if len(plaintext) < 32:
        raise ValueError("Argus plaintext is too short")
    buf = plaintext[9:len(plaintext) - 15]
    if len(buf) < 8:
        raise ValueError("Argus buffer is too short")
    rnd4 = token[:2] + plaintext[len(plaintext) - 15:len(plaintext) - 13]
    key4 = buf[-8:-4]
    unxored = bytes(b ^ key4[i % 4] for i, b in enumerate(buf))
    if unxored[-8:] != b"\x00" * 8:
        raise ValueError("Argus trailing zero bytes missing")
    reversed_simon = bytes(reversed(unxored[:-8]))
    simon_key = sm3(sign_key + rnd4 + sign_key)
    return simon_128_256_decrypt_ecb(simon_key, reversed_simon)


def _parse_protobuf(buf: bytes) -> dict[int, list[Any]]:
    def read_varint(idx: int) -> tuple[int, int]:
        value = 0
        shift = 0
        while idx < len(buf):
            byte = buf[idx]
            idx += 1
            value |= (byte & 0x7F) << shift
            if not (byte & 0x80):
                return value, idx
            shift += 7
            if shift > 63:
                raise ValueError("Argus protobuf varint is too large")
        raise ValueError("Argus protobuf varint is truncated")

    idx = 0
    out: dict[int, list[Any]] = {}
    while idx < len(buf):
        tag, idx = read_varint(idx)
        field_number, wire_type = tag >> 3, tag & 7
        if not field_number:
            raise ValueError("Argus protobuf field number is invalid")
        if wire_type == 0:
            value, idx = read_varint(idx)
        elif wire_type == 2:
            length, idx = read_varint(idx)
            end = idx + length
            if end > len(buf):
                raise ValueError("Argus protobuf field is truncated")
            value = buf[idx:end]
            idx = end
        else:
            raise ValueError(f"Unsupported Argus protobuf wire type: {wire_type}")
        out.setdefault(field_number, []).append(value)
    return out


def extract_argus_state(
    token_b64: str,
    keys: ArgusKeyConfig = TOKOPEDIA_ARGUS_KEYS,
) -> dict[str, dict[str, Any]]:
    """Extract identity and session metadata from one captured X-Argus token."""
    fields = _parse_protobuf(decrypt_argus(token_b64, keys=keys))
    device = _parse_protobuf(bytes(fields[23][0])) if 23 in fields else {}
    identity = {
        "device_id": bytes(fields.get(5, [b""])[0]).decode("utf-8"),
        "app_version": bytes(fields.get(7, [b""])[0]).decode("utf-8"),
        "model": bytes(device.get(1, [b""])[0]).decode("utf-8"),
        "channel": bytes(device.get(3, [b""])[0]).decode("utf-8"),
    }
    if not identity["device_id"] or not identity["model"]:
        raise ValueError("Argus identity fields are missing")

    meta: dict[str, Any] = {}
    if 16 in fields:
        meta["device_token"] = bytes(fields[16][0]).decode("utf-8")
    if 24 in fields:
        meta["dyn_seed"] = bytes(fields[24][0]).decode("utf-8")
    if 15 in fields:
        f15 = _parse_protobuf(bytes(fields[15][0]))
        if 7 in f15:
            meta["f15_session_const"] = int(f15[7][0])
    if 26 in fields:
        tail: list[tuple[int, bytes]] = []
        for item in fields[26]:
            sub = _parse_protobuf(bytes(item))
            if 1 in sub and 2 in sub:
                tail.append((int(sub[1][0]), bytes(sub[2][0])))
        if tail:
            meta["f26_tail"] = tail
    if 32 in fields:
        meta["session_blob"] = bytes(fields[32][0])
    for field_number, key in ((34, "f34"), (35, "f35"), (36, "f36")):
        if field_number in fields:
            meta[key] = int(fields[field_number][0])
    return {"identity": identity, "session": meta}


def extract_argus_identity(token_b64: str, keys: ArgusKeyConfig = TOKOPEDIA_ARGUS_KEYS) -> dict[str, Any]:
    return extract_argus_state(token_b64, keys=keys)["identity"]


def extract_argus_session(token_b64: str, keys: ArgusKeyConfig = TOKOPEDIA_ARGUS_KEYS) -> dict[str, Any]:
    return extract_argus_state(token_b64, keys=keys)["session"]


def x_argus(
    url: str, stub_hex: Optional[str], khronos_val: int,
    keys: ArgusKeyConfig = TOKOPEDIA_ARGUS_KEYS, nonce: Optional[int] = None,
    rnd4: Optional[bytes] = None, **proto_kwargs: Any,
) -> str:
    resolved_nonce = nonce if nonce is not None else int.from_bytes(os.urandom(4), "big")
    pb = build_argus_protobuf(url, stub_hex, khronos_val, resolved_nonce, **proto_kwargs)
    return encrypt_argus(pb, keys=keys, rnd4=rnd4)
