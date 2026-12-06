"""Device, proxy, and global settings persistence mixin."""

from __future__ import annotations

import json
from typing import Any, Optional

from .crypto import _SENSITIVE_SETTINGS, _protect_secret, _proxy_hash, _unprotect_secret
from .devices import _now_iso, random_device_profile

class StorageSettingsMixin:
    def save_device(self, dev: dict[str, Any], device_pk: Optional[int] = None) -> int:
        outer_transaction = self.conn.in_transaction
        profile_json = json.dumps(dev, ensure_ascii=False)
        values = (
            dev["brand"], dev["model"], dev.get("marketing_name", ""), dev.get("codename", ""),
            dev["device_type"], dev["os_version"], dev["os_api"], dev["build_id"],
            dev["resolution"], dev["dpi"], dev["device_id"], dev["iid"],
            dev["cdid"], dev["openudid"], dev["tokopro_session_id"],
            dev["user_agent"], profile_json, dev.get("created_at") or _now_iso(),
        )
        if device_pk is None:
            cur = self.conn.execute(
                """
                INSERT INTO devices (
                    brand, model, marketing_name, codename, device_type, os_version, os_api,
                    build_id, resolution, dpi, device_id, iid, cdid, openudid,
                    tokopro_session_id, user_agent, profile_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                values,
            )
            device_pk = int(cur.lastrowid)
        else:
            cur = self.conn.execute(
                """
                UPDATE devices SET
                    brand = ?, model = ?, marketing_name = ?, codename = ?, device_type = ?,
                    os_version = ?, os_api = ?, build_id = ?, resolution = ?, dpi = ?,
                    device_id = ?, iid = ?, cdid = ?, openudid = ?, tokopro_session_id = ?,
                    user_agent = ?, profile_json = ?, created_at = ?
                WHERE id = ?
                """,
                (*values, device_pk),
            )
            if cur.rowcount != 1:
                raise ValueError(f"Device row not found: {device_pk}")
        if not outer_transaction:
            self.conn.commit()
        return device_pk

    def list_proxies(self, limit: Optional[int] = None) -> list[dict[str, Any]]:
        sql = "SELECT id, label, normalized_url, created_at FROM proxies ORDER BY id DESC"
        params: tuple[Any, ...] = ()
        if limit is not None:
            sql += " LIMIT ?"
            params = (limit,)
        return [
            {"id": row["id"], "label": row["label"], "normalized_url": _unprotect_secret(row["normalized_url"]), "created_at": row["created_at"]}
            for row in self.conn.execute(sql, params).fetchall()
        ]

    def get_proxy(self, proxy_id: int) -> Optional[str]:
        row = self.conn.execute("SELECT normalized_url FROM proxies WHERE id = ?", (proxy_id,)).fetchone()
        return _unprotect_secret(row["normalized_url"]) if row else None

    def save_proxy(self, raw_input: str, normalized_url: str, label: str = "") -> int:
        now = _now_iso()
        proxy_hash = _proxy_hash(normalized_url)
        self.conn.execute(
            """
            INSERT INTO proxies (label, raw_input, normalized_url, proxy_hash, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(proxy_hash) WHERE proxy_hash IS NOT NULL DO UPDATE SET
                label=CASE WHEN excluded.label != '' THEN excluded.label ELSE proxies.label END,
                raw_input=excluded.raw_input,
                normalized_url=excluded.normalized_url
            """,
            (label, _protect_secret(raw_input), _protect_secret(normalized_url), proxy_hash, now),
        )
        self.conn.commit()
        row = self.conn.execute("SELECT id FROM proxies WHERE proxy_hash = ?", (proxy_hash,)).fetchone()
        return int(row["id"])

    def set_session_proxy(self, sess_name: str, proxy_url: Optional[str]) -> None:
        stored = _protect_secret(proxy_url) if proxy_url else None
        self.conn.execute("UPDATE sessions SET proxy = ?, updated_at = ? WHERE name = ?", (stored, _now_iso(), sess_name))
        self.conn.commit()

    def set_session_email(self, sess_name: str, email: str) -> None:
        normalized = email.strip().lower()
        self.conn.execute(
            "UPDATE sessions SET email = ?, account_key = ?, updated_at = ? WHERE name = ?",
            (normalized, normalized, _now_iso(), sess_name),
        )
        self.conn.commit()

    def set_session_password(self, sess_name: str, password: str) -> None:
        stored = _protect_secret(password) if password else ""
        self.conn.execute("UPDATE sessions SET password = ?, updated_at = ? WHERE name = ?", (stored, _now_iso(), sess_name))
        self.conn.commit()

    def set_session_order_status(self, sess_name: str, status: str) -> None:
        now = _now_iso()
        self.conn.execute(
            "UPDATE sessions SET last_order_status = ?, last_order_at = ?, updated_at = ? WHERE name = ?",
            (status, now, now, sess_name),
        )
        self.conn.commit()

    def get_setting(self, key: str, default: str = "") -> str:
        row = self.conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if not row or row["value"] is None:
            if key == "default_proxy" and not default:
                return "http://mob-id:gp_9a388f771d7b5014eded2c2ff78c41f53220c122513fe106@gate.ghostproxies.net:8080"
            return default
        value = str(row["value"])
        return _unprotect_secret(value) if key in _SENSITIVE_SETTINGS and value else value

    def set_setting(self, key: str, value: str) -> None:
        stored = _protect_secret(value) if key in _SENSITIVE_SETTINGS and value else value
        self.conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, stored),
        )
        self.conn.commit()
    def get_address_setup(self) -> dict[str, Any]:
        try:
            value = json.loads(self.get_setting("address_setup", "{}"))
        except (TypeError, ValueError):
            return {}
        return value if isinstance(value, dict) else {}

    def set_address_setup(self, value: dict[str, Any]) -> None:
        self.set_setting("address_setup", json.dumps(value, ensure_ascii=False, separators=(",", ":")))

    def get_cached_regions(self, parent_geoname_id: str) -> list[dict[str, str]]:
        rows = self.conn.execute(
            "SELECT geoname_id, name, latitude, longitude FROM tokopedia_regions WHERE parent_geoname_id = ? ORDER BY name",
            (str(parent_geoname_id),),
        ).fetchall()
        return [dict(r) for r in rows]

    def save_cached_regions(self, parent_geoname_id: str, level: int, rows: list[dict[str, Any]]) -> None:
        now = _now_iso()
        with self.conn:
            for r in rows:
                gid = str(r.get("geoname_id") or "")
                name = str(r.get("name") or "")
                if gid and name:
                    self.conn.execute(
                        """
                        INSERT INTO tokopedia_regions(parent_geoname_id, level, geoname_id, name, latitude, longitude, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(parent_geoname_id, geoname_id) DO UPDATE SET
                            level=excluded.level, name=excluded.name,
                            latitude=excluded.latitude, longitude=excluded.longitude, updated_at=excluded.updated_at
                        """,
                        (str(parent_geoname_id), int(level), gid, name, str(r.get("latitude") or ""), str(r.get("longitude") or ""), now),
                    )

    def create_device_profile(self) -> dict[str, Any]:
        mode = self.get_setting("device_mode", "random")
        if mode == "brand":
            return random_device_profile(brand=self.get_setting("device_brand") or None)
        return random_device_profile()

    def set_device_setup(self, mode: str, brand: str = "") -> dict[str, str]:
        if mode not in {"random", "brand"}:
            raise ValueError("Mode device harus 'random' atau 'brand'.")
        resolved_brand = ""
        if mode == "brand":
            if not brand.strip():
                raise ValueError("Brand wajib diisi untuk mode brand tetap.")
            sample = random_device_profile(brand=brand.strip())
            resolved_brand = sample["brand"].lower()
        self.set_setting("device_mode", mode)
        self.set_setting("device_brand", resolved_brand)
        self.set_setting("device_model", "")
        self.set_setting("device_marketing", "")
        return {"mode": mode, "brand": resolved_brand}

