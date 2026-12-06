"""Terminal formatting, prompts, and dashboard rendering helpers."""

from __future__ import annotations

import getpass
import os
import re
import sys
import textwrap
from typing import Any

from ..client import TokopediaClient, format_device_debug
from ..flows import format_voucher_grid_2x2
from ..proxy import mask_proxy

def _ansi(code: str, text: str) -> str:
    if not sys.stdout.isatty() or os.environ.get("NO_COLOR") is not None:
        return text
    return f"\033[{code}m{text}\033[0m"


def _yellow_bold(text: str) -> str:
    return _ansi("1;33", text)


def _cyan_bold(text: str) -> str:
    return _ansi("1;36", text)


def _green_bold(text: str) -> str:
    return _ansi("1;32", text)


def _red_bold(text: str) -> str:
    return _ansi("1;31", text)


def _dim(text: str) -> str:
    return _ansi("2", text)


def _section(title: str) -> None:
    print(f"\n{_cyan_bold(f'=== {title.upper()} ===')}\n")


def _ok(msg: str) -> None:
    print(f"\n{_green_bold('[OK]')} {msg}")


def _info(msg: str) -> None:
    print(f"\n{_cyan_bold('[INFO]')} {msg}")


def _err(msg: str) -> None:
    print(f"\n{_red_bold('[GAGAL]')} {msg}")


def _option(key: str, text: str) -> str:
    return f"  {_yellow_bold(f'[{key}]')} {text}"


def _selected(text: str) -> None:
    print(f"\n{_yellow_bold(f'Dipilih: {text}')}\n")


def _ask(prompt: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    print()
    val = input(_yellow_bold(f"{prompt}{suffix}: ")).strip()
    print()
    return val if val else default
def _ask_password(default: str = "") -> str:
    hint = " (Enter = password tersimpan)" if default else ""
    print()
    value = sys.modules[__package__].getpass.getpass(_yellow_bold(f"Password{hint}: "))
    print()
    return value or default




def _email_to_session_name(email: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._@-]+", "_", email.strip().lower()) or "akun_1"


def _print_device_detail(client: TokopediaClient) -> None:
    print(format_device_debug(client.cfg, html_mode=False))

def _dashboard_card(title: str, rows: list[tuple[str, str]], width: int = 70) -> str:
    inner = width - 2
    label_width = 12
    value_width = inner - label_width - 3
    lines = [f"+ {title.upper()} ".ljust(width - 1, "-") + "+"]
    for label, value in rows:
        wrapped = textwrap.wrap(str(value), width=value_width, break_long_words=True, break_on_hyphens=False) or [""]
        for index, part in enumerate(wrapped):
            shown_label = label if index == 0 else ""
            content = f"{shown_label:<{label_width}} {part}"
            lines.append(f"| {content:<{inner - 2}} |")
    lines.append("+" + "-" * inner + "+")
    return "\n".join(lines)

def _colored_status(value: str, success: bool) -> str:
    if not sys.stdout.isatty() or os.environ.get("NO_COLOR") is not None:
        return value
    color = "\033[32m" if success else "\033[31m"
    return f"{color}{value}\033[0m"


def _render_account_dashboard(client: TokopediaClient, profile: dict[str, Any], vouchers: list[dict[str, Any]], error: str = "") -> str:
    cq = client.cfg.get("common_query") or {}
    expired = bool((client.cfg.get("auth") or {}).get("expired"))
    authenticated = bool((client.cfg.get("headers") or {}).get("Tokopro-Accounts-Authorization")) and not expired
    status = "SESI EXPIRED" if expired else ("LOGIN AKTIF" if authenticated else "BELUM LOGIN")
    cards = [
        _dashboard_card("Akun", [
            ("Status", status),
            ("Email", str(client.cfg.get("email") or client.session_name)),
            ("Nama", str(profile.get("fullName") or "-")),
            ("Profil", f"{profile.get('completionScore', '-')}% | Biodata: {'Lengkap' if profile.get('isBiodataDone') else 'Belum'}"),
        ]),
        _dashboard_card("Device & Koneksi", [
            ("Perangkat", f"{cq.get('device_brand', '?')} {cq.get('device_type', '?')}"),
            ("Sistem", f"Android {cq.get('os_version', '?')} | API {cq.get('os_api', '?')}"),
            ("Layar", f"{cq.get('resolution', '?')} @ {cq.get('dpi', '?')} dpi"),
            ("Proxy", mask_proxy(client.cfg.get("proxy"))),
        ]),
        _dashboard_card("Transaksi", [
            ("Alamat", "Tersimpan" if client.cfg.get("buyer_addr_id") else "Belum diisi"),
            ("Order", str(client.cfg.get("last_order_status") or "Belum ada")),
            ("Voucher", f"{len(vouchers)} tersedia" if authenticated else "Login diperlukan"),
        ]),
    ]
    if error:
        cards.append(_dashboard_card("Info", [("Sinkronisasi", error)]))
    if vouchers:
        cards.extend(("VOUCHER TERSEDIA\n" + format_voucher_grid_2x2(vouchers),))
    return "\n\n".join(cards)



