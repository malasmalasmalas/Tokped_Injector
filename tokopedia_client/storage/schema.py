"""SQLite schema initialization and DPAPI secret migration."""

from __future__ import annotations

import json
import sqlite3
import urllib.parse
from pathlib import Path
from typing import Any

from .crypto import DEFAULT_DB_PATH, _SECRET_PREFIX, _SENSITIVE_SETTINGS, _protect_secret, _proxy_hash, _unprotect_secret
from .devices import DEVICE_PROFILE_ONLY_KEYS, _now_iso

class StorageSchemaMixin:
    def __init__(self, db_path: Path = DEFAULT_DB_PATH) -> None:
        self.db_path = db_path
        self.conn = sqlite3.connect(str(db_path))
        self.conn.execute("PRAGMA secure_delete = ON")
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS devices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                brand TEXT NOT NULL,
                model TEXT NOT NULL,
                marketing_name TEXT,
                codename TEXT,
                device_type TEXT NOT NULL,
                os_version TEXT NOT NULL,
                os_api TEXT NOT NULL,
                build_id TEXT NOT NULL,
                resolution TEXT NOT NULL,
                dpi TEXT NOT NULL,
                device_id TEXT NOT NULL,
                iid TEXT NOT NULL,
                cdid TEXT NOT NULL,
                openudid TEXT NOT NULL,
                tokopro_session_id TEXT NOT NULL,
                user_agent TEXT NOT NULL,
                profile_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS proxies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                label TEXT,
                raw_input TEXT NOT NULL,
                normalized_url TEXT UNIQUE NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                account_key TEXT,
                email TEXT,
                password TEXT,
                device_pk INTEGER REFERENCES devices(id),
                cookie TEXT,
                tokopro_accounts_auth TEXT,
                o_bruc_ntid TEXT,
                buyer_addr_id TEXT,
                last_order_status TEXT,
                last_order_at TEXT,
                sample_x_argus TEXT,
                proxy TEXT,
                auth_json TEXT NOT NULL DEFAULT '{}',
                common_headers_json TEXT NOT NULL,
                gql_headers_json TEXT NOT NULL,
                common_query_json TEXT NOT NULL,
                checkout_context_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            );

            CREATE TABLE IF NOT EXISTS request_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_name TEXT,
                flow_name TEXT,
                step_name TEXT,
                method TEXT NOT NULL,
                url TEXT NOT NULL,
                req_headers_json TEXT NOT NULL,
                req_body TEXT,
                status_code INTEGER,
                resp_body_preview TEXT,
                created_at TEXT NOT NULL
            );
            """
        )
        session_cols = {r[1] for r in self.conn.execute("PRAGMA table_info(sessions)").fetchall()}
        if "proxy" not in session_cols:
            self.conn.execute("ALTER TABLE sessions ADD COLUMN proxy TEXT")
        if "email" not in session_cols:
            self.conn.execute("ALTER TABLE sessions ADD COLUMN email TEXT")
        if "password" not in session_cols:
            self.conn.execute("ALTER TABLE sessions ADD COLUMN password TEXT")
        if "last_order_status" not in session_cols:
            self.conn.execute("ALTER TABLE sessions ADD COLUMN last_order_status TEXT")
        if "last_order_at" not in session_cols:
            self.conn.execute("ALTER TABLE sessions ADD COLUMN last_order_at TEXT")
        if "auth_json" not in session_cols:
            self.conn.execute("ALTER TABLE sessions ADD COLUMN auth_json TEXT NOT NULL DEFAULT '{}'")
        if "account_key" not in session_cols:
            self.conn.execute("ALTER TABLE sessions ADD COLUMN account_key TEXT")
        if "checkout_context_json" not in session_cols:
            self.conn.execute("ALTER TABLE sessions ADD COLUMN checkout_context_json TEXT NOT NULL DEFAULT '{}'")
        if "native_state_json" not in session_cols:
            self.conn.execute("ALTER TABLE sessions ADD COLUMN native_state_json TEXT NOT NULL DEFAULT '{}'")
        device_cols = {r[1] for r in self.conn.execute("PRAGMA table_info(devices)").fetchall()}
        if "profile_json" not in device_cols:
            self.conn.execute("ALTER TABLE devices ADD COLUMN profile_json TEXT NOT NULL DEFAULT '{}'")
        proxy_cols = {r[1] for r in self.conn.execute("PRAGMA table_info(proxies)").fetchall()}
        if "proxy_hash" not in proxy_cols:
            self.conn.execute("ALTER TABLE proxies ADD COLUMN proxy_hash TEXT")
        self.conn.execute("DROP INDEX IF EXISTS sessions_account_key_unique")
        self.conn.execute("DROP INDEX IF EXISTS sessions_device_unique")
        self.conn.execute("UPDATE sessions SET account_key = lower(trim(email)) WHERE coalesce(trim(email), '') != ''")
        duplicate_keys = self.conn.execute(
            "SELECT account_key FROM sessions WHERE coalesce(account_key, '') != '' GROUP BY account_key HAVING count(*) > 1"
        ).fetchall()
        for duplicate_key in duplicate_keys:
            rows = self.conn.execute(
                "SELECT id, name FROM sessions WHERE account_key = ? ORDER BY updated_at DESC, id DESC",
                (duplicate_key["account_key"],),
            ).fetchall()
            keeper = rows[0]
            for duplicate in rows[1:]:
                self.conn.execute("UPDATE request_logs SET session_name = ? WHERE session_name = ?", (keeper["name"], duplicate["name"]))
                self.conn.execute("DELETE FROM sessions WHERE id = ?", (duplicate["id"],))

        duplicate_devices = self.conn.execute(
            "SELECT device_pk FROM sessions WHERE device_pk IS NOT NULL GROUP BY device_pk HAVING count(*) > 1"
        ).fetchall()
        for duplicate_device in duplicate_devices:
            owners = self.conn.execute(
                "SELECT id FROM sessions WHERE device_pk = ? ORDER BY updated_at DESC, id DESC",
                (duplicate_device["device_pk"],),
            ).fetchall()
            for owner in owners[1:]:
                cur = self.conn.execute(
                    """
                    INSERT INTO devices (
                        brand, model, marketing_name, codename, device_type, os_version, os_api,
                        build_id, resolution, dpi, device_id, iid, cdid, openudid,
                        tokopro_session_id, user_agent, profile_json, created_at
                    )
                    SELECT brand, model, marketing_name, codename, device_type, os_version, os_api,
                           build_id, resolution, dpi, device_id, iid, cdid, openudid,
                           tokopro_session_id, user_agent, profile_json, created_at
                    FROM devices WHERE id = ?
                    """,
                    (duplicate_device["device_pk"],),
                )
                self.conn.execute("UPDATE sessions SET device_pk = ? WHERE id = ?", (cur.lastrowid, owner["id"]))

        for device in self.conn.execute("SELECT * FROM devices").fetchall():
            try:
                profile = json.loads(device["profile_json"] or "{}")
            except (TypeError, ValueError):
                profile = {}
            for key in (
                "brand", "model", "marketing_name", "codename", "device_type", "os_version",
                "os_api", "build_id", "resolution", "dpi", "device_id", "iid", "cdid",
                "openudid", "tokopro_session_id", "user_agent", "created_at",
            ):
                if device[key] is not None:
                    profile.setdefault(key, device[key])
            owner = self.conn.execute("SELECT common_query_json FROM sessions WHERE device_pk = ?", (device["id"],)).fetchone()
            if owner:
                try:
                    legacy_query = json.loads(owner["common_query_json"] or "{}")
                except (TypeError, ValueError):
                    legacy_query = {}
                for key in DEVICE_PROFILE_ONLY_KEYS | {"locale", "last_install_time"}:
                    if key in legacy_query:
                        profile.setdefault(key, legacy_query[key])
            self.conn.execute(
                "UPDATE devices SET profile_json = ? WHERE id = ?",
                (json.dumps(profile, ensure_ascii=False), device["id"]),
            )

        for session in self.conn.execute("SELECT id, common_query_json FROM sessions").fetchall():
            try:
                query = json.loads(session["common_query_json"] or "{}")
            except (TypeError, ValueError):
                query = {}
            changed = False
            for key in DEVICE_PROFILE_ONLY_KEYS:
                changed = query.pop(key, None) is not None or changed
            if changed:
                self.conn.execute(
                    "UPDATE sessions SET common_query_json = ? WHERE id = ?",
                    (json.dumps(query, ensure_ascii=False), session["id"]),
                )

        self.conn.execute("DELETE FROM devices WHERE id NOT IN (SELECT device_pk FROM sessions WHERE device_pk IS NOT NULL)")
        self.conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS sessions_account_key_unique ON sessions(account_key) WHERE coalesce(account_key, '') != ''")
        self.conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS sessions_device_unique ON sessions(device_pk) WHERE device_pk IS NOT NULL")
        migrated_secrets = self._migrate_secrets()
        self.conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS proxies_hash_unique ON proxies(proxy_hash) WHERE proxy_hash IS NOT NULL")
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tokopedia_regions (
                parent_geoname_id TEXT NOT NULL,
                level INTEGER NOT NULL,
                geoname_id TEXT NOT NULL,
                name TEXT NOT NULL,
                latitude TEXT DEFAULT '',
                longitude TEXT DEFAULT '',
                updated_at TEXT NOT NULL,
                PRIMARY KEY (parent_geoname_id, geoname_id)
            )
            """
        )
        self.conn.commit()
        if migrated_secrets:
            self.conn.execute("VACUUM")

    def _migrate_secrets(self) -> bool:
        changed = False
        secret_columns = (
            "password", "cookie", "tokopro_accounts_auth", "o_bruc_ntid", "sample_x_argus",
            "proxy", "auth_json", "common_headers_json", "gql_headers_json",
        )
        for row in self.conn.execute(f"SELECT id, {', '.join(secret_columns)} FROM sessions").fetchall():
            updates = {
                column: _protect_secret(str(row[column]))
                for column in secret_columns
                if row[column] not in (None, "") and not str(row[column]).startswith(_SECRET_PREFIX)
            }
            if updates:
                assignments = ", ".join(f"{column} = ?" for column in updates)
                self.conn.execute(f"UPDATE sessions SET {assignments} WHERE id = ?", (*updates.values(), row["id"]))
                changed = True
        for row in self.conn.execute("SELECT key, value FROM settings WHERE key IN ('default_password', 'default_proxy')").fetchall():
            value = str(row["value"] or "")
            if value and not value.startswith(_SECRET_PREFIX):
                self.conn.execute("UPDATE settings SET value = ? WHERE key = ?", (_protect_secret(value), row["key"]))
                changed = True
        for row in self.conn.execute("SELECT id, raw_input, normalized_url, proxy_hash FROM proxies").fetchall():
            normalized = _unprotect_secret(row["normalized_url"]) if str(row["normalized_url"] or "").startswith(_SECRET_PREFIX) else str(row["normalized_url"] or "")
            raw_input = _unprotect_secret(row["raw_input"]) if str(row["raw_input"] or "").startswith(_SECRET_PREFIX) else str(row["raw_input"] or "")
            expected_hash = _proxy_hash(normalized)
            if not str(row["normalized_url"] or "").startswith(_SECRET_PREFIX) or not str(row["raw_input"] or "").startswith(_SECRET_PREFIX) or row["proxy_hash"] != expected_hash:
                self.conn.execute(
                    "UPDATE proxies SET raw_input = ?, normalized_url = ?, proxy_hash = ? WHERE id = ?",
                    (_protect_secret(raw_input), _protect_secret(normalized), expected_hash, row["id"]),
                )
                changed = True
        for row in self.conn.execute("SELECT id, url FROM request_logs WHERE instr(url, '?') > 0 OR instr(url, '#') > 0").fetchall():
            parsed_url = urllib.parse.urlsplit(row["url"])
            sanitized_url = urllib.parse.urlunsplit((parsed_url.scheme, parsed_url.netloc, parsed_url.path, "", ""))
            self.conn.execute("UPDATE request_logs SET url = ? WHERE id = ?", (sanitized_url, row["id"]))
            changed = True
        dirty_logs = self.conn.execute(
            "SELECT 1 FROM request_logs WHERE req_headers_json != '{}' LIMIT 1"
        ).fetchone()
        if dirty_logs:
            self.conn.execute("UPDATE request_logs SET req_headers_json = '{}'")
            changed = True
        return changed

