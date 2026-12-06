"""CLI entrypoint for Tokopedia v45.0.3 client (menu when called with no args)."""

from __future__ import annotations

import argparse
import os
import json
import sys
from pathlib import Path

from .client import TokopediaClient
from .menu import run_interactive_menu
from .proxy import mask_proxy
from .storage import DEFAULT_DB_PATH, SessionStore


def main() -> int:
    if len(sys.argv) == 1:
        production = os.environ.get("TOKOPEDIA_PRODUCTION", "").strip().lower() in {"1", "true", "yes"}
        return run_interactive_menu(clear_screen=production)

    p = argparse.ArgumentParser(description="Tokopedia v45.0.3 Production CLI")
    p.add_argument("--db", default=str(DEFAULT_DB_PATH))
    p.add_argument("--account", "--db-session", dest="account", default="akun_1", help="Nama/email akun (1 akun = 1 device = 1 sesi)")
    p.add_argument("--random-device", action="store_true")
    p.add_argument("--brand", default=None)
    p.add_argument("--model", default=None)
    p.add_argument("--keep-ids", action="store_true")
    p.add_argument("--proxy", default=None)
    p.add_argument("--dry-run", action="store_true", help="Do not send live HTTP requests")

    sub = p.add_subparsers(dest="cmd", required=True)
    sp_pset = sub.add_parser("proxy-set")
    sp_pset.add_argument("proxy")
    sp_pset.add_argument("--label", default="")

    sp_dr = sub.add_parser("device-random")
    sp_dr.add_argument("--brand", default=None)
    sp_dr.add_argument("--model", default=None)
    sp_dr.add_argument("--keep-ids", action="store_true")

    sub.add_parser("db-accounts")
    sub.add_parser("db-proxies")
    sp_logs = sub.add_parser("db-logs")
    sp_logs.add_argument("--limit", type=int, default=20)

    sp_fa = sub.add_parser("flow-auth")
    sp_fa.add_argument("--email", required=True)
    sp_fa.add_argument("--password", required=True)
    sp_fa.add_argument("--otp", default=None)

    sp_fp = sub.add_parser("flow-profile")
    sp_fp.add_argument("--name", required=True)
    sp_fp.add_argument("--gender", type=int, default=1)
    sp_fp.add_argument("--birthdate", default="2000-11-01")
    sp_fp.add_argument("--phone", default=None)
    sp_fp.add_argument("--address", default=None)
    sp_fp.add_argument("--region", default="", help="Provinsi,Kabupaten/Kota,Kecamatan,Kelurahan (dipisah koma)")

    sp_bl = sub.add_parser("buy-link")
    sp_bl.add_argument("link")
    sp_bl.add_argument("--sku-id", default="")
    sp_bl.add_argument("--count", type=int, default=1)
    sp_bl.add_argument("--bill-file", default=None)
    sp_bl.add_argument("--order-file", default=None)
    sp_bl.add_argument("--no-auto-order", action="store_true")

    args = p.parse_args()
    store = SessionStore(Path(args.db))
    live = not args.dry_run

    if args.cmd == "db-accounts":
        for acc in store.list_accounts():
            acc["proxy"] = mask_proxy(acc.get("proxy"))
            acc["auth"] = bool(acc.pop("tokopro_accounts_auth", None))
            print(acc)
        return 0
    if args.cmd == "db-proxies":
        for proxy in store.list_proxies():
            proxy["normalized_url"] = mask_proxy(proxy["normalized_url"])
            print(proxy)
        return 0
    if args.cmd == "db-logs":
        for r in store.conn.execute("SELECT id, session_name, flow_name, step_name, method, status_code, created_at FROM request_logs ORDER BY id DESC LIMIT ?", (args.limit,)):
            print(dict(r))
        return 0

    session_name = args.account
    if args.cmd == "flow-auth":
        normalized_email = args.email.strip().lower()
        session_name = store.session_name_for_email(normalized_email) or normalized_email
    client = TokopediaClient(store, session_name)
    if args.proxy is not None:
        client.set_proxy(args.proxy)
    if args.random_device:
        client.randomize_device(brand=args.brand, model=args.model, keep_ids=args.keep_ids)

    if args.cmd == "proxy-set":
        norm = client.set_proxy(args.proxy, label=args.label)
        print(f"Proxy set: {mask_proxy(norm)}")
        return 0
    if args.cmd == "device-random":
        dev = client.randomize_device(brand=args.brand, model=args.model, keep_ids=args.keep_ids)
        print(json.dumps(dev, indent=2, ensure_ascii=False))
        return 0
    if args.cmd == "flow-auth":
        return client.flow_auth(normalized_email, args.password, otp_code=args.otp, live=live)
    if args.cmd == "flow-profile":
        d_names = tuple(x.strip() for x in args.region.split(",") if x.strip()) if args.region else None
        return client.flow_profile(args.name, args.gender, args.birthdate, args.name, args.phone, args.address, district_names=d_names, live=live)
    if args.cmd == "buy-link":
        return client.buy_link(args.link, sku_id=args.sku_id, count=args.count, bill_file=args.bill_file, order_file=args.order_file, auto_order=not args.no_auto_order, live=live)
    return 2
