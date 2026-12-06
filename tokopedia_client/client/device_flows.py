"""Device registration and native session initialization flows."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import time
import urllib.request
import uuid
from typing import Any, Optional

from ..signatures import tt_encrypt
from ..transport import HttpClient, merge_cookies
from .core import FlowStepError


class DeviceFlowsMixin:
    def flow_device_register(self, live: bool = True) -> dict[str, str]:
        """Register device_id + install_id on log-va.tiktokv.com using ttEncrypt."""
        cq = self.cfg.setdefault("common_query", {})
        dp = self.cfg.get("device_profile") or {}
        if self.cfg.get("did_registered") and cq.get("device_id") and cq.get("iid"):
            return {"device_id": str(cq["device_id"]), "iid": str(cq["iid"])}
        cq["device_id"] = ""
        cq["iid"] = ""
        payload: dict[str, Any] = {
            "magic_tag": "ss_app_log",
            "header": {
                "display_name": "Tokopedia",
                "aid": 573733,
                "channel": "googleplay",
                "package": "com.tokopedia.tkpd",
                "app_version": "45.0.3",
                "version_code": 320450003,
                "manifest_version_code": 320450003,
                "update_version_code": 320450003,
                "sdk_version": 507150390,
                "sdk_version_code": 517149989,
                "sdk_version_name": "5.7.15-bugfix.3",
                "release_build": "980062f_20260827",
                "sig_hash": "ff10eb5063f596c84b810b289161702f",
                "os": "Android",
                "platform": "Android",
                "os_version": str(cq.get("os_version") or dp.get("os_version") or ""),
                "os_api": int(cq.get("os_api") or dp.get("os_api") or 33),
                "device_model": str(cq.get("device_type") or dp.get("model") or ""),
                "device_brand": str(cq.get("device_brand") or dp.get("brand") or ""),
                "device_manufacturer": str(dp.get("manufacturer") or cq.get("device_brand") or dp.get("brand") or ""),
                "cpu_abi": str(cq.get("host_abi") or dp.get("host_abi") or "armeabi-v7a"),
                "density_dpi": int(cq.get("dpi") or dp.get("dpi") or 0),
                "resolution": str(cq.get("resolution") or dp.get("resolution") or "").replace("*", "x"),
                "access": str(cq.get("ac") or "wifi").lower(),
                "language": "en",
                "app_language": "id",
                "region": "ID",
                "sys_region": "ID",
                "carrier_region": "ID",
                "timezone": 7,
                "tz_name": "Asia/Jakarta",
                "tz_offset": 25200,
                "clientudid": str(uuid.uuid4()),
                "openudid": str(cq.get("openudid") or ""),
                "cdid": str(cq.get("cdid") or ""),
                "not_request_sender": 1,
                "gaid_limited": 0,
                "custom": {"priority_region": "ID", "is_standalone_toko": 1},
            },
            "_gen_time": int(time.time() * 1000),
        }
        if live and hasattr(self, "_post_unidbg"):
            try:
                bd_req = self._unidbg_device_meta() if hasattr(self, "_unidbg_device_meta") else {"openudid": str(cq.get("openudid") or "")}
                bd = self._post_unidbg("/bd_in_infos", {"flags": 255, **bd_req}, timeout=15)
                if bd.get("ok") and isinstance(bd.get("fields"), dict):
                    payload["header"].update(bd["fields"])
            except Exception:
                pass
        gz = gzip.compress(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
        enc_body = tt_encrypt(gz)
        url = self.build_url("https://log-va.tiktokv.com/service/2/device_register/", extra_query={"tt_data": "a"})
        hdrs = self.build_headers(url, "POST", None, "application/octet-stream;tt-data=a")
        hdrs["X-SS-STUB"] = hashlib.md5(enc_body).hexdigest().upper()
        if not live:
            return {"device_id": "0", "iid": "0"}
        resp = HttpClient(proxy_url=self.cfg.get("proxy"), max_retries=2).request("POST", url, hdrs, enc_body)
        if resp.headers.get("_set_cookies"):
            cur = (self.cfg.get("headers") or {}).get("Cookie", "")
            self.cfg.setdefault("headers", {})["Cookie"] = merge_cookies(cur, resp.headers["_set_cookies"].split("\n"))
        raw_json = resp.body_text
        if resp.raw_bytes:
            try:
                raw_json = gzip.decompress(resp.raw_bytes).decode("utf-8", "replace")
            except Exception:
                pass
        obj = json.loads(raw_json or "{}")
        did = str(obj.get("device_id_str") or obj.get("device_id") or "")
        iid = str(obj.get("install_id_str") or obj.get("install_id") or "")
        if not did or did == "0" or not iid or iid == "0":
            raise FlowStepError(f"[device/register] Gagal mendaftarkan device: {raw_json[:200]}")
        cq["device_id"] = did
        cq["iid"] = iid
        self.cfg["did_registered"] = True
        self.cfg.setdefault("gql_headers", {})["bd-device-id"] = did
        self.save()
        return {"device_id": did, "iid": iid}

    def flow_sdi_token(self, live: bool = True, signer_url: Optional[str] = None) -> dict[str, Any]:
        """Request a per-device sdi/get_token device_token from the Unidbg signer service."""
        cq = self.cfg.get("common_query") or {}
        dp = self.cfg.get("device_profile") or {}
        did = str(cq.get("device_id") or "")
        iid = str(cq.get("iid") or "")
        if not did or not iid:
            raise FlowStepError("[device/sdi_token] device_id dan iid harus sudah terdaftar.")
        if not live:
            return {"ok": True, "device_id": did, "iid": iid, "device_token": ""}
        base_url = (
            signer_url
            or os.environ.get("TOKOPEDIA_UNIDBG_URL")
            or self.store.get_setting("unidbg_url")
            or "http://127.0.0.1:18081"
        ).rstrip("/")
        sdi_meta = self._unidbg_device_meta(did=did, iid=iid) if hasattr(self, "_unidbg_device_meta") else {
            "device_id": did, "iid": iid, "openudid": str(dp.get("openudid") or cq.get("openudid") or ""),
        }
        payload = json.dumps(sdi_meta).encode("utf-8")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        res: dict[str, Any] = {}
        for attempt in range(2):
            req = urllib.request.Request(
                f"{base_url}/sdi_token",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with opener.open(req, timeout=60) as resp:
                res = json.loads(resp.read().decode("utf-8"))
            if res.get("ok") and res.get("device_token"):
                break
        tok = str(res.get("device_token") or "")
        if not res.get("ok") or not tok:
            raise FlowStepError(f"[device/sdi_token] Gagal mendapatkan device_token: {res}")
        self.cfg.setdefault("argus_meta", {})["device_token"] = tok
        self.cfg["sdi_registered"] = True
        self.save()
        if "dispatch" not in self.__dict__:
            self.send_app_log("launch_app", live=True)
        return res

    def send_app_log(self, event_name: str, params: Optional[dict[str, Any]] = None, live: bool = True) -> bool:
        """Send a dynamic per-session ss_app_log batch to log.tiktokv.com/service/2/app_log/."""
        if not live or "dispatch" in self.__dict__:
            return False
        cq = self.cfg.get("common_query") or {}
        if not (cq.get("device_id") and cq.get("iid")):
            return False
        now_ms = int(time.time() * 1000)
        sess_id = str((self.cfg.get("headers") or {}).get("Tokopro-SessionId") or uuid.uuid4())
        seq = int(self.cfg.get("_applog_seq") or 0) + 1
        self.cfg["_applog_seq"] = seq
        event_obj = {
            "event": event_name,
            "params": json.dumps(params or {}, separators=(",", ":"), ensure_ascii=False),
            "local_time_ms": now_ms,
            "tea_event_index": seq,
            "session_id": sess_id,
            "datetime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now_ms // 1000)),
            "nt": {"4g": 5, "lte": 5, "5g": 5, "wifi": 4, "3g": 3, "2g": 2, "mobile": 1}.get(str(cq.get("ac") or "wifi").lower(), 4),
            "is_bav": 0,
        }
        payload = {
            "magic_tag": "ss_app_log",
            "header": {
                "display_name": "Tokopedia",
                "aid": 573733,
                "channel": "googleplay",
                "package": "com.tokopedia.tkpd",
                "app_version": "45.0.3",
                "version_code": 320450003,
                "os": "Android",
                "os_version": str(cq.get("os_version") or (self.cfg.get("device_profile") or {}).get("os_version") or ""),
                "os_api": int(cq.get("os_api") or (self.cfg.get("device_profile") or {}).get("os_api") or 33),
                "device_model": str(cq.get("device_type") or (self.cfg.get("device_profile") or {}).get("model") or ""),
                "device_brand": str(cq.get("device_brand") or (self.cfg.get("device_profile") or {}).get("brand") or ""),
                "device_id": str(cq.get("device_id") or ""),
                "install_id": str(cq.get("iid") or ""),
                "openudid": str(cq.get("openudid") or ""),
                "cdid": str(cq.get("cdid") or ""),
                "resolution": str(cq.get("resolution") or (self.cfg.get("device_profile") or {}).get("resolution") or "").replace("*", "x"),
                "dpi": int(cq.get("dpi") or (self.cfg.get("device_profile") or {}).get("dpi") or 0),
                "region": "ID",
                "app_language": "id",
                "timezone": 7,
                "tz_name": "Asia/Jakarta",
                "tz_offset": 25200,
            },
            "event_v3": [event_obj],
            "time_sync": {"server_time": int(now_ms // 1000), "local_time": int(now_ms // 1000)},
            "_gen_time": now_ms,
        }
        try:
            gz = gzip.compress(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
            url = self.build_url("https://log.tiktokv.com/service/2/app_log/")
            hdrs = self.build_headers(url, "POST", None, "application/octet-stream;tt-data=b")
            hdrs["Content-Encoding"] = "gzip"
            hdrs["log-encode-type"] = "gzip"
            hdrs["X-SS-STUB"] = hashlib.md5(gz).hexdigest().upper()
            resp = HttpClient(proxy_url=self.cfg.get("proxy"), max_retries=1).request("POST", url, hdrs, gz)
            return resp.status_code == 200
        except Exception:
            return False
