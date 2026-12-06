"""Account, session, and request-log persistence mixin."""

from __future__ import annotations

import json
import urllib.parse
from typing import Any, Optional

from .crypto import _protect_secret, _unprotect_secret
from .devices import _now_iso

class StorageSessionsMixin:
    def list_accounts(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT s.id, s.name, s.email, s.device_pk, s.proxy, s.buyer_addr_id,
                   s.tokopro_accounts_auth, s.auth_json, s.last_order_status, s.last_order_at,
                   s.created_at, s.updated_at,
                   d.brand, d.model, d.os_version, d.device_id
            FROM sessions s
            LEFT JOIN devices d ON s.device_pk = d.id
            ORDER BY s.updated_at DESC
            """
        ).fetchall()
        accounts: list[dict[str, Any]] = []
        for row in rows:
            account = dict(row)
            account["proxy"] = _unprotect_secret(account["proxy"]) if account.get("proxy") else None
            account["auth_json"] = _unprotect_secret(account["auth_json"]) if account.get("auth_json") else "{}"
            account["tokopro_accounts_auth"] = bool(account.get("tokopro_accounts_auth"))
            accounts.append(account)
        return accounts

    def session_name_for_email(self, email: str) -> Optional[str]:
        account_key = email.strip().lower()
        row = self.conn.execute("SELECT name FROM sessions WHERE account_key = ?", (account_key,)).fetchone()
        return str(row["name"]) if row else None
    def delete_account(self, name: str) -> bool:
        row = self.conn.execute("SELECT device_pk FROM sessions WHERE name = ?", (name,)).fetchone()
        if not row:
            return False
        with self.conn:
            self.conn.execute("DELETE FROM request_logs WHERE session_name = ?", (name,))
            self.conn.execute("DELETE FROM sessions WHERE name = ?", (name,))
            if row["device_pk"] is not None:
                self.conn.execute("DELETE FROM devices WHERE id = ?", (row["device_pk"],))
        return True


    def save_session(self, name: str, device_pk: Optional[int], cfg: dict[str, Any]) -> None:
        outer_transaction = self.conn.in_transaction
        now = _now_iso()
        hdrs = cfg.get("headers") or {}
        email = str(cfg.get("email") or "").strip().lower()
        account_key = email or str(cfg.get("account_key") or "").strip().lower() or None
        self.conn.execute(
            """
            INSERT INTO sessions (
                name, account_key, email, password, device_pk, cookie, tokopro_accounts_auth, o_bruc_ntid,
                buyer_addr_id, last_order_status, last_order_at, sample_x_argus, proxy, auth_json,
                common_headers_json, gql_headers_json, common_query_json, checkout_context_json, native_state_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(name) DO UPDATE SET
                account_key=COALESCE(excluded.account_key, sessions.account_key),
                email=COALESCE(NULLIF(excluded.email, ''), sessions.email),
                password=COALESCE(NULLIF(excluded.password, ''), sessions.password),
                device_pk=excluded.device_pk,
                cookie=excluded.cookie,
                tokopro_accounts_auth=excluded.tokopro_accounts_auth,
                o_bruc_ntid=excluded.o_bruc_ntid,
                buyer_addr_id=excluded.buyer_addr_id,
                last_order_status=COALESCE(NULLIF(excluded.last_order_status, ''), sessions.last_order_status),
                last_order_at=COALESCE(NULLIF(excluded.last_order_at, ''), sessions.last_order_at),
                sample_x_argus=excluded.sample_x_argus,
                proxy=COALESCE(excluded.proxy, sessions.proxy),
                auth_json=excluded.auth_json,
                common_headers_json=excluded.common_headers_json,
                gql_headers_json=excluded.gql_headers_json,
                common_query_json=excluded.common_query_json,
                checkout_context_json=excluded.checkout_context_json,
                native_state_json=excluded.native_state_json,
                updated_at=excluded.updated_at
            """,
            (
                name, account_key, email, _protect_secret(str(cfg.get("password") or "")), device_pk,
                _protect_secret(str(hdrs.get("Cookie") or "")),
                _protect_secret(str(hdrs.get("Tokopro-Accounts-Authorization") or "")),
                _protect_secret(str(hdrs.get("O-BRUC-NTID") or "")), cfg.get("buyer_addr_id", ""),
                cfg.get("last_order_status", ""), cfg.get("last_order_at", ""),
                _protect_secret(str(cfg.get("sample_x_argus") or "")),
                _protect_secret(str(cfg.get("proxy") or "")) if cfg.get("proxy") else None,
                _protect_secret(json.dumps(cfg.get("auth") or {}, ensure_ascii=False)),
                _protect_secret(json.dumps(hdrs, ensure_ascii=False)),
                _protect_secret(json.dumps(cfg.get("gql_headers") or {}, ensure_ascii=False)),
                json.dumps(cfg.get("common_query") or {}, ensure_ascii=False),
                json.dumps(cfg.get("checkout_context") or {}, ensure_ascii=False),
                json.dumps({
                    "did_registered": bool(cfg.get("did_registered")),
                    "sdi_registered": bool(cfg.get("sdi_registered")),
                    "argus_meta": cfg.get("argus_meta") or {},
                    "saved_cart": cfg.get("saved_cart") or [],
                }, ensure_ascii=False),
                now, now,
            ),
        )
        if not outer_transaction:
            self.conn.commit()

    def save_security_bundle(self, name: str, device_pk: int, cfg: dict[str, Any]) -> None:
        """Persist one validated device/security bundle in a single transaction."""
        if self.conn.in_transaction:
            raise RuntimeError("Cannot replace security state inside another transaction")
        row = self.conn.execute("SELECT device_pk FROM sessions WHERE name = ?", (name,)).fetchone()
        if not row or row["device_pk"] != device_pk:
            raise ValueError("Session/device binding changed before security state update")
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            self.save_device(cfg["device_profile"], device_pk)
            self.save_session(name, device_pk, cfg)
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def load_session(self, name: str) -> Optional[dict[str, Any]]:
        row = self.conn.execute(
            """
            SELECT s.*, d.profile_json
            FROM sessions s
            LEFT JOIN devices d ON s.device_pk = d.id
            WHERE s.name = ?
            """,
            (name,),
        ).fetchone()
        if not row:
            return None
        auth_json = _unprotect_secret(row["auth_json"])
        common_headers_json = _unprotect_secret(row["common_headers_json"])
        gql_headers_json = _unprotect_secret(row["gql_headers_json"])
        native_state = json.loads(row["native_state_json"] or "{}") if "native_state_json" in row.keys() else {}
        return {
            "account_key": row["account_key"] or "",
            "email": row["email"] or "",
            "password": _unprotect_secret(row["password"]),
            "common_query": json.loads(row["common_query_json"]),
            "device_profile": json.loads(row["profile_json"] or "{}"),
            "headers": json.loads(common_headers_json),
            "gql_headers": json.loads(gql_headers_json),
            "buyer_addr_id": row["buyer_addr_id"] or "",
            "last_order_status": row["last_order_status"] or "",
            "last_order_at": row["last_order_at"] or "",
            "sample_x_argus": _unprotect_secret(row["sample_x_argus"]),
            "auth": json.loads(auth_json),
            "checkout_context": json.loads(row["checkout_context_json"] or "{}"),
            "proxy": _unprotect_secret(row["proxy"]) if row["proxy"] else None,
            "device_pk": row["device_pk"],
            "did_registered": bool(native_state.get("did_registered")),
            "sdi_registered": bool(native_state.get("sdi_registered")),
            "argus_meta": native_state.get("argus_meta") or {},
            "saved_cart": list(native_state.get("saved_cart") or []),
        }

    @staticmethod
    def _sanitize_body_for_log(text: Optional[str], limit: int = 2000) -> Optional[str]:
        if not text:
            return None
        import re
        masked = re.sub(
            r'("(?:password|access_token|refresh_token|cookie|secret|authorization|pin|otp|client_secret)"\s*:\s*)"[^"]*"',
            r'\1"***"',
            str(text),
            flags=re.IGNORECASE,
        )
        return masked[:limit]

    def log_request(
        self,
        session_name: str,
        flow_name: str,
        step_name: str,
        method: str,
        url: str,
        req_headers: dict[str, str],
        req_body: Optional[str],
        status_code: Optional[int],
        resp_body: Optional[str],
    ) -> int:
        parsed_url = urllib.parse.urlsplit(url)
        sanitized_url = urllib.parse.urlunsplit((parsed_url.scheme, parsed_url.netloc, parsed_url.path, "", ""))
        safe_req = self._sanitize_body_for_log(req_body)
        safe_resp = self._sanitize_body_for_log(resp_body)
        cur = self.conn.execute(
            """
            INSERT INTO request_logs (
                session_name, flow_name, step_name, method, url,
                req_headers_json, req_body, status_code, resp_body_preview, created_at
            ) VALUES (?, ?, ?, ?, ?, '{}', ?, ?, ?, ?)
            """,
            (session_name, flow_name, step_name, method, sanitized_url, safe_req, status_code, safe_resp, _now_iso()),
        )
        self.conn.commit()
        return int(cur.lastrowid)


