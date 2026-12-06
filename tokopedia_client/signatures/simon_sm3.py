"""Simon-128/256 and SM3 primitives for X-Argus."""

from __future__ import annotations

import struct

_M32 = 0xFFFFFFFF
_M64 = (1 << 64) - 1


def _ror64(x: int, n: int) -> int:
    return ((x >> n) | (x << (64 - n))) & _M64
_SIMON_Z4 = 0x3DC94C3A046D678B
_SM3_IV = (
    0x7380166F, 0x4914B2B9, 0x172442D7, 0xDA8A0600,
    0xA96F30BC, 0x163138AA, 0xE38DEE4D, 0xB0FB0E4E,
)

def _rol32(x: int, n: int) -> int:
    n &= 31
    return ((x << n) | (x >> (32 - n))) & _M32 if n else x & _M32


def _rol64(x: int, n: int) -> int:
    n &= 63
    return ((x << n) | (x >> (64 - n))) & _M64 if n else x & _M64


def simon_128_256_key_schedule(key32: bytes) -> list[int]:
    if len(key32) != 32:
        raise ValueError("Simon-128/256 requires a 32-byte key")
    rk = [int.from_bytes(key32[i * 8:(i + 1) * 8], "little") for i in range(4)]
    for i in range(4, 72):
        tmp = _ror64(rk[i - 1], 3) ^ rk[i - 3]
        tmp ^= _ror64(tmp, 1)
        z_bit = (_SIMON_Z4 >> ((i - 4) % 62)) & 1
        rk.append((~rk[i - 4] ^ tmp ^ z_bit ^ 3) & _M64)
    return rk


def simon_128_256_encrypt_block(rk: list[int], block16: bytes) -> bytes:
    y = int.from_bytes(block16[:8], "little")
    x = int.from_bytes(block16[8:16], "little")
    for k in rk:
        tmp = ((_rol64(x, 1) & _rol64(x, 8)) ^ _rol64(x, 2) ^ y ^ k) & _M64
        y, x = x, tmp
    return y.to_bytes(8, "little") + x.to_bytes(8, "little")


def simon_128_256_decrypt_block(rk: list[int], block16: bytes) -> bytes:
    y = int.from_bytes(block16[:8], "little")
    x = int.from_bytes(block16[8:16], "little")
    for k in reversed(rk):
        x_old = y
        y = (x ^ (_rol64(x_old, 1) & _rol64(x_old, 8)) ^ _rol64(x_old, 2) ^ k) & _M64
        x = x_old
    return y.to_bytes(8, "little") + x.to_bytes(8, "little")


def simon_128_256_encrypt_ecb(key32: bytes, plaintext: bytes) -> bytes:
    rk = simon_128_256_key_schedule(key32)
    pad = 16 - (len(plaintext) % 16)
    padded = plaintext + bytes([pad]) * pad
    out = bytearray()
    for off in range(0, len(padded), 16):
        out.extend(simon_128_256_encrypt_block(rk, padded[off:off + 16]))
    return bytes(out)


def simon_128_256_decrypt_ecb(key32: bytes, ciphertext: bytes) -> bytes:
    if len(ciphertext) == 0 or len(ciphertext) % 16 != 0:
        raise ValueError("Simon-128/256 ciphertext must be non-empty 16-byte blocks")
    rk = simon_128_256_key_schedule(key32)
    out = bytearray()
    for off in range(0, len(ciphertext), 16):
        out.extend(simon_128_256_decrypt_block(rk, ciphertext[off:off + 16]))
    pad = out[-1]
    if pad == 0 or pad > 16 or pad > len(out) or out[-pad:] != bytes([pad]) * pad:
        raise ValueError("invalid PKCS#7 padding in Simon-128/256 plaintext")
    return bytes(out[:-pad])


def sm3(data: bytes) -> bytes:
    bit_len = (len(data) * 8) & _M64
    padded = bytearray(data)
    padded.append(0x80)
    while len(padded) % 64 != 56:
        padded.append(0)
    padded.extend(struct.pack(">Q", bit_len))

    state = list(_SM3_IV)
    for offset in range(0, len(padded), 64):
        w = list(struct.unpack(">16I", padded[offset:offset + 64])) + [0] * 52
        for j in range(16, 68):
            x = w[j - 16] ^ w[j - 9] ^ _rol32(w[j - 3], 15)
            p1 = x ^ _rol32(x, 15) ^ _rol32(x, 23)
            w[j] = p1 ^ _rol32(w[j - 13], 7) ^ w[j - 6]
        w1 = [w[j] ^ w[j + 4] for j in range(64)]

        a, b, c, d, e, f, g, h = state
        for j in range(64):
            tj = 0x79CC4519 if j < 16 else 0x7A879D8A
            ss1 = _rol32((_rol32(a, 12) + e + _rol32(tj, j)) & _M32, 7)
            ss2 = ss1 ^ _rol32(a, 12)
            if j < 16:
                ff = a ^ b ^ c
                gg = e ^ f ^ g
            else:
                ff = (a & b) | (a & c) | (b & c)
                gg = (e & f) | ((~e & _M32) & g)
            tt1 = (ff + d + ss2 + w1[j]) & _M32
            tt2 = (gg + h + ss1 + w[j]) & _M32
            d = c
            c = _rol32(b, 9)
            b = a
            a = tt1
            h = g
            g = _rol32(f, 19)
            f = e
            e = tt2 ^ _rol32(tt2, 9) ^ _rol32(tt2, 17)
        state = [(s ^ v) & _M32 for s, v in zip(state, (a, b, c, d, e, f, g, h))]

    return struct.pack(">8I", *state)


