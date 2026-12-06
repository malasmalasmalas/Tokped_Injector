"""Profile, shipping address, and voucher query flows mixin."""

from __future__ import annotations

import json
import random
import re
import sys
import time
from typing import Any, Optional

from ..addressing import sanitize_tokopedia_name
from ..flows import (
    build_discount_list_payload, build_district_list_payload,
    build_shipping_address_save_payload, extract_vouchers,
)
from ..signatures import AID_TOKOPEDIA
from .core import FlowStepError

class ProfileFlowsMixin:
    @staticmethod
    def _district_match_key(value: str) -> str:
        normalized = re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()
        normalized = re.sub(r"^kab\s+", "kabupaten ", normalized)
        normalized = re.sub(r"^kota administrasi\s+", "kota ", normalized)
        return normalized

    def fetch_tokopedia_districts(
        self,
        geo_ids: Optional[list[str]] = None,
        level: int = 1,
        refresh: bool = False,
        live: bool = True,
    ) -> list[dict[str, Any]]:
        chain = list(geo_ids or ["1643084"])
        parent_id = str(chain[-1])
        if not refresh:
            cached = self.store.get_cached_regions(parent_id)
            if cached:
                return cached
        if not live:
            return []
        url = self.build_url(
            "https://oec16-normal-alisg.tokopediax.com/api/v1/tokopro/shipping_address/district/list",
            extra_query={"tlb_swimlane": "address_api"},
        )
        rc, txt = self.dispatch("profile", f"district_l{level}", "POST", url, body=build_district_list_payload(chain), live=True, quiet=True, max_retries=2)
        if rc or not txt:
            raise FlowStepError(f"[profile/district_l{level}] Daftar wilayah tidak tersedia.")
        try:
            districts = ((json.loads(txt).get("data") or {}).get("districts")) or []
        except (TypeError, ValueError) as exc:
            raise FlowStepError(f"[profile/district_l{level}] Respons wilayah tidak valid.") from exc
        if districts:
            self.store.save_cached_regions(parent_id, level, districts)
        return districts

    def resolve_district_rows(
        self,
        *names: str,
        live: bool = True,
        pinpoint_enabled: bool = False,
    ) -> list[dict[str, str]]:
        """Resolve exact province→village names and retain server coordinates."""
        if not live or not any(names):
            return []
        geo_ids = ["1643084"]
        resolved: list[dict[str, str]] = []
        for idx, query_name in enumerate(names[:4], start=1):
            if not query_name:
                break
            districts = self.fetch_tokopedia_districts(geo_ids, level=idx, live=True)
            target = self._district_match_key(query_name)
            matches = [district for district in districts if self._district_match_key(str(district.get("name") or "")) == target]
            if not matches:
                compact = target.replace(" ", "")
                matches = [district for district in districts if self._district_match_key(str(district.get("name") or "")).replace(" ", "") == compact]
            if len(matches) != 1:
                raise FlowStepError(f"[profile/district_l{idx}] Wilayah tidak ditemukan tepat: {query_name}")
            match = matches[0]
            gid = str(match.get("geoname_id") or "")
            if not gid:
                raise FlowStepError(f"[profile/district_l{idx}] geoname_id kosong: {query_name}")
            row = {
                "district_key": f"geo_l{idx}",
                "geoname_id": gid,
                "name": str(match.get("name") or query_name),
            }
            for key in ("latitude", "longitude"):
                if match.get(key) not in (None, ""):
                    row[key] = str(match[key])
            resolved.append(row)
            if idx == 1:
                self.cfg.setdefault("headers", {})["rpc-persist-pns-region-3"] = f"ID|1643084|{gid}"
            geo_ids = [gid]
        if pinpoint_enabled and resolved and all(resolved[-1].get(key) for key in ("latitude", "longitude")):
            resolved[-1]["latitude"] = f"{float(resolved[-1]['latitude']) + random.uniform(-0.0025, 0.0025):.6f}"
            resolved[-1]["longitude"] = f"{float(resolved[-1]['longitude']) + random.uniform(-0.0025, 0.0025):.6f}"
        return resolved

    def resolve_districts(self, *names: str, live: bool = True) -> dict[str, str]:
        rows = self.resolve_district_rows(*names, live=live)
        return {
            f"l{idx}_{suffix}": row[field]
            for idx, row in enumerate(rows, start=1)
            for suffix, field in (("id", "geoname_id"), ("name", "name"))
        }

    def flow_profile(
        self,
        full_name: str,
        gender: int,
        birthdate: str,
        recv_name: Optional[str],
        phone: Optional[str],
        address: Optional[str],
        label: str = "Rumah",
        district_names: Optional[tuple[str, ...]] = None,
        pinpoint_enabled: bool = False,
        live: bool = True,
    ) -> int:
        rc = 0
        profile_errors: list[str] = []
        clean_name = sanitize_tokopedia_name(full_name)
        try:
            rc_name, name_resp = self.gql("profile", "changename", {"name": clean_name}, live=live, max_retries=2)
            rc |= rc_name
            if live and isinstance(name_resp, list) and name_resp:
                up = ((name_resp[0].get("data") or {}).get("userProfileUpdate")) or {}
                if up.get("isSuccess") == 0:
                    rc = 1
                    profile_errors.append(f"changename: {up.get('errors') or 'isSuccess=0'}")
        except (FlowStepError, Exception) as exc:
            rc = 1
            profile_errors.append(f"changename: {exc}")

        if address and phone:
            address_headers = self.cfg.setdefault("headers", {})
            base_region = "ID|1643084"
            address_headers.update({
                "x-tt-dm-status": "login=1;ct=1;rt=1",
                "passport-sdk-version": "1",
                "X-SS-DP": str(AID_TOKOPEDIA),
                "rpc-persist-pns-region-1": base_region,
                "rpc-persist-pns-region-2": base_region,
                "rpc-persist-pns-region-3": base_region,
            })
            district_rows = self.resolve_district_rows(
                *(district_names or ()), live=live, pinpoint_enabled=pinpoint_enabled
            ) if district_names else []
            if district_rows:
                address_headers["rpc-persist-pns-region-3"] = f"{base_region}|{district_rows[0]['geoname_id']}"
            if live:
                self.save()
            url = self.build_url("https://oec16-normal-alisg.tokopediax.com/api/v1/tokopro/shipping_address/save")
            body = build_shipping_address_save_payload(
                recv_name or full_name, phone, address, label=label, district_rows=district_rows
            )
            r5, txt = self.dispatch("profile", "shipping_address_save", "POST", url, body=body, live=live, max_retries=2)
            rc |= r5
            if live and txt:
                data_obj = (json.loads(txt).get("data") or {})
                if data_obj.get("errors"):
                    raise FlowStepError(f"[profile/shipping_address_save] Gagal simpan alamat: {data_obj['errors']}")
                addr_id = data_obj.get("id")
                if not addr_id:
                    raise FlowStepError("[profile/shipping_address_save] Alamat tidak mengembalikan buyer_addr_id.")
                self.cfg["buyer_addr_id"] = str(addr_id)
                self.save()

        for op, vars_ in (("changegender", {"gender": gender}), ("addbod", {"birthdate": birthdate})):
            if live:
                time.sleep(1.5 if op == "addbod" else 2.5)
            try:
                rc |= self.gql("profile", op, vars_, live=live, max_retries=2)[0]
            except (FlowStepError, Exception) as exc:
                if op == "addbod" and "server error" in str(exc).lower():
                    if live:
                        time.sleep(1.5)
                    try:
                        rc |= self.gql("profile", op, vars_, live=live, max_retries=1)[0]
                        continue
                    except (FlowStepError, Exception) as exc2:
                        exc = exc2
                rc = 1
                profile_errors.append(f"{op}: {exc}")

        try:
            _, info_resp = self.gql("profile", "userProfileInfo", {}, live=live, max_retries=2)
            comp = ((info_resp[0].get("data") or {}).get("userProfileCompletion")) if (isinstance(info_resp, list) and info_resp and isinstance(info_resp[0], dict)) else None
            if live and clean_name and isinstance(comp, dict) and "fullName" in comp and not str(comp.get("fullName") or "").strip():
                self.gql("profile", "changename", {"name": clean_name}, live=True, max_retries=2)
        except (FlowStepError, Exception) as exc:
            rc = 1
            profile_errors.append(f"userProfileInfo: {exc}")
        for warning in profile_errors:
            print(f"[PERINGATAN] Biodata parsial gagal ({warning}). Alamat tetap dilanjutkan.", file=sys.stderr)
        return 1 if rc else 0

    def fetch_account_profile(self, live: bool = True) -> dict[str, Any]:
        if not live:
            return {}
        _, resp = self.gql("account", "userProfileInfo", {}, live=True, max_retries=2)
        if isinstance(resp, list) and resp:
            return ((resp[0].get("data") or {}).get("userProfileCompletion")) or {}
        return {}

    def fetch_vouchers(self, live: bool = True) -> list[dict[str, Any]]:
        if not live:
            return []
        url = self.build_url(
            "https://oec16-normal-alisg.tokopediax.com/api/v1/promotion/voucher/list",
            extra_query={"current_tab": 0, "offset": 0, "count": 15, "status": 1},
        )
        _, txt = self.dispatch("account", "voucher_list", "GET", url, live=True, quiet=True, max_retries=2)
        if not txt:
            return []
        try:
            return extract_vouchers(json.loads(txt))
        except (TypeError, ValueError):
            return []

    def fetch_checkout_vouchers(
        self,
        selected_vouchers: Optional[list[dict[str, Any]]] = None,
        selected_payment_method_id: str = "",
        live: bool = True,
    ) -> list[dict[str, Any]]:
        if not live:
            return []
        url = self.build_url("https://oec16-normal-alisg.tokopediax.com/api/v1/oec/sapp/promotion/discount/list")
        body = build_discount_list_payload(selected_vouchers, selected_payment_method_id)
        _, txt = self.dispatch("buy-link", "discount-list", "POST", url, body=body, live=True, quiet=True, max_retries=2)
        if not txt:
            return []
        try:
            return extract_vouchers(json.loads(txt))
        except (TypeError, ValueError):
            return []

