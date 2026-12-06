"""ByteDance ttEncrypt (libEncryptor.so v45.0.3) pure-Python implementation."""

from __future__ import annotations

import hashlib
import os
from typing import Optional

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

_TT_MAGIC = b"tc\x05\x10\x00\x00"
_TT_SECRET_64 = bytes.fromhex(
    "4dd4c2e6b83162090e52b3c7a6733ba41cb2462b829ab58a196b39db57177524"
    "f49baf7f08e8d68d26a72e37c1a95a2f1f05a51892aef2949732b62a38aadd58"
)


def tt_encrypt(data: bytes, rand32: Optional[bytes] = None) -> bytes:
    """Encrypt gzipped/raw bytes with libEncryptor.so tc\\x05\\x10\\x00\\x00 envelope."""
    salt = rand32 if (rand32 is not None and len(rand32) == 32) else os.urandom(32)
    h1 = hashlib.sha512(salt).digest()
    k_iv = hashlib.sha512(h1 + _TT_SECRET_64).digest()
    pt = hashlib.sha512(data).digest() + data
    padder = padding.PKCS7(128).padder()
    padded = padder.update(pt) + padder.finalize()
    enc = Cipher(algorithms.AES(k_iv[:16]), modes.CBC(k_iv[16:32])).encryptor()
    return _TT_MAGIC + salt + enc.update(padded) + enc.finalize()
