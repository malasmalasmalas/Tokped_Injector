#!/usr/bin/env python3
"""Telegram Bot entrypoint for Tokopedia v45.0.3."""

from __future__ import annotations

import argparse
import getpass
import os
import sys

from tokopedia_client.storage import DEFAULT_DB_PATH, SessionStore
from tokopedia_client.tg import run_telegram_bot


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Tokopedia Telegram Bot UI")
    ap.add_argument("--token", default="", help="Telegram Bot Token (atau env TELEGRAM_BOT_TOKEN)")
    ap.add_argument("--allow", default="", help="Daftar user/chat ID dipisah koma (atau env TELEGRAM_ALLOWED_IDS)")
    args = ap.parse_args(argv)

    store = SessionStore(DEFAULT_DB_PATH)
    try:
        token = (args.token or os.environ.get("TELEGRAM_BOT_TOKEN") or store.get_setting("tg_bot_token") or "").strip()
        if not token:
            token = getpass.getpass("Masukkan Telegram Bot Token (disimpan ke DB): ").strip()
            if not token:
                print("[ERROR] Token Telegram wajib diisi.", file=sys.stderr)
                return 2
            store.set_setting("tg_bot_token", token)
        elif args.token:
            store.set_setting("tg_bot_token", token)

        raw_allow = (args.allow or os.environ.get("TELEGRAM_ALLOWED_IDS") or store.get_setting("tg_allowed_ids") or "").strip()
        if args.allow:
            store.set_setting("tg_allowed_ids", raw_allow)
        allowed = {int(x.strip()) for x in raw_allow.split(",") if x.strip().lstrip("-").isdigit()} or None
    finally:
        store.conn.close()

    return run_telegram_bot(token=token, allowed_ids=allowed, db_path=DEFAULT_DB_PATH)


if __name__ == "__main__":
    raise SystemExit(main())
