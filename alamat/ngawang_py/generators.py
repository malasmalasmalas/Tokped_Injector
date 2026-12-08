"""Name, phone, username, and altercase generators ported from Ngawang 2.0."""

from __future__ import annotations

import random
import re
from typing import Optional

from .config import AddressConfig
from .constants import FIRST_NAMES_FEMALE, FIRST_NAMES_MALE, LAST_NAMES, PHONE_PREFIXES


def to_altercase(text: str, start_with_upper: bool = False) -> str:
    if not text:
        return text
    out: list[str] = []
    upper = start_with_upper
    for ch in text:
        if ch.isalpha():
            out.append(ch.upper() if upper else ch.lower())
            upper = not upper
        else:
            out.append(ch)
    return "".join(out)


def generate_name(settings: Optional[AddressConfig] = None) -> str:
    cfg = settings or AddressConfig()
    g = cfg.name_gender.lower()
    wc = max(1, min(3, cfg.name_word_count))

    if g in ("female", "wanita"):
        pool = FIRST_NAMES_FEMALE
    elif g in ("male", "pria"):
        pool = FIRST_NAMES_MALE
    else:
        pool = FIRST_NAMES_FEMALE if random.random() < 0.5 else FIRST_NAMES_MALE

    first = random.choice(pool)
    if wc == 1:
        return first
    if wc == 2:
        return f"{first} {random.choice(LAST_NAMES)}"

    mid_pool = pool if random.random() < 0.5 else LAST_NAMES
    mid = random.choice(mid_pool)
    while mid.lower() == first.lower():
        mid = random.choice(mid_pool)
    last = random.choice(LAST_NAMES)
    while last.lower() == mid.lower():
        last = random.choice(LAST_NAMES)
    return f"{first} {mid} {last}"


def generate_phone() -> str:
    prefix = random.choice(PHONE_PREFIXES)
    length = 7 if random.random() < 0.5 else 8
    digits = "".join(str(random.randint(0, 9)) for _ in range(length))
    return f"{prefix}{digits}"


def _name_seeds() -> list[str]:
    raw = FIRST_NAMES_MALE + FIRST_NAMES_FEMALE + LAST_NAMES
    seen: set[str] = set()
    seeds: list[str] = []
    for item in raw:
        cleaned = re.sub(r"[^a-z]", "", item.lower())
        if 3 <= len(cleaned) < 9 and cleaned not in seen:
            seen.add(cleaned)
            seeds.append(cleaned)
    return seeds


_NAME_SEEDS = _name_seeds()


def generate_username(settings: Optional[AddressConfig] = None) -> str:
    cfg = settings or AddressConfig()
    min_len = max(cfg.user_min_length, 4)
    max_len = max(cfg.user_max_length, min_len)

    s1 = random.choice(_NAME_SEEDS)
    s2 = random.choice(_NAME_SEEDS)
    while s2 == s1:
        s2 = random.choice(_NAME_SEEDS)

    dot = "." if (cfg.user_allow_dots and random.random() < 0.5) else ""
    base = f"{s1}{dot}{s2}" if random.random() < 0.5 else s1
    num = str(random.randint(10, 9998))
    res = f"{base}{num}"
    if len(res) > max_len:
        res = f"{base[:max(max_len - len(num), 2)]}{num}"
    if len(res) < min_len:
        res = f"{res}{random.randint(100, 998)}"[:max_len]
    return res.lower().replace("..", ".")
