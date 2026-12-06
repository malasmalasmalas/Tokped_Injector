"""Atomic security bundle validation and X-Argus identity binding."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import urllib.request
from typing import Any

from ..akamai import AkamaiSensor
from ..akamai_codec import ensure_persistent_boot_sec
from ..signatures import AID_TOKOPEDIA, LC_ID_TOKOPEDIA, extract_argus_state, x_argus, x_ladon
from ..storage import apply_device_to_cfg
from .core import DEVICE_QUERY_KEYS, FlowStepError, classify_host_profile


class SecurityBindingMixin:
    """Validates and applies captured device/Argus/cookie/NTID security bundles."""

    @staticmethod
    def _security_state_digest(cfg: dict[str, Any]) -> str:
        headers = cfg.get("headers") or {}
        query = cfg.get("common_query") or {}
        material = {
            "device_profile": cfg.get("device_profile") or {},
            "query": {key: str(query.get(key) or "") for key in sorted(DEVICE_QUERY_KEYS)},
            "sample_x_argus": str(cfg.get("sample_x_argus") or ""),
            "headers": {key: str(headers.get(key) or "") for key in (
                "Cookie", "Tokopro-Accounts-Authorization", "O-BRUC-NTID",
                "Tokopro-SessionId", "User-Agent",
            )},
        }
        encoded = json.dumps(material, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    @staticmethod
    def _has_bound_security_state(cfg: dict[str, Any]) -> bool:
        headers = cfg.get("headers") or {}
        if any(headers.get(key) for key in ("Tokopro-Accounts-Authorization", "O-BRUC-NTID")):
            return True
        return bool(headers.get("Cookie")) and not cfg.get("did_registered")

    @staticmethod
    def _has_complete_security_state(cfg: dict[str, Any]) -> bool:
        headers = cfg.get("headers") or {}
        return bool(cfg.get("sample_x_argus")) and all(headers.get(key) for key in (
            "Cookie", "Tokopro-Accounts-Authorization", "O-BRUC-NTID",
            "Tokopro-SessionId", "User-Agent",
        ))

    def _refresh_security_binding(self) -> None:
        auth = self.cfg.setdefault("auth", {})
        if self._has_complete_security_state(self.cfg):
            auth["_security_state_binding"] = self._security_state_digest(self.cfg)
        else:
            auth.pop("_security_state_binding", None)

    def _validate_security_binding(self, url: str = "") -> None:
        sample = str(self.cfg.get("sample_x_argus") or "").strip()
        if sample:
            self._validated_argus_state(self.cfg)
        expected = str((self.cfg.get("auth") or {}).get("_security_state_binding") or "")
        if expected:
            if not self._has_complete_security_state(self.cfg):
                raise FlowStepError("[security-state] Bundle device, Argus, cookie, authorization, dan NTID belum lengkap.")
            actual = self._security_state_digest(self.cfg)
            if not hmac.compare_digest(expected, actual):
                raise FlowStepError("[security-state] Device, Argus, cookie, authorization, atau NTID tidak berasal dari satu bundle atomik.")
            return
        if url and classify_host_profile(url) == "tokopediax_oec" and (self._has_bound_security_state(self.cfg) or sample):
            if self.cfg.get("did_registered") and self.cfg.get("sdi_registered") and not sample:
                return
            if not self._has_complete_security_state(self.cfg):
                raise FlowStepError("[security-state] Bundle device, Argus, cookie, authorization, dan NTID belum lengkap.")

    def apply_security_bundle(self, bundle: dict[str, Any]) -> None:
        """Validate and atomically install one complete captured security state."""
        device = bundle.get("device_profile")
        headers = bundle.get("headers")
        sample = str(bundle.get("sample_x_argus") or "").strip()
        if not isinstance(device, dict) or not isinstance(headers, dict) or not sample:
            raise ValueError("Security bundle requires device_profile, headers, and sample_x_argus")
        required_headers = ("Cookie", "Tokopro-Accounts-Authorization", "O-BRUC-NTID", "Tokopro-SessionId", "User-Agent")
        if any(not str(headers.get(key) or "") for key in required_headers):
            raise ValueError("Security bundle is missing a required session header")
        if headers["Tokopro-SessionId"] != device.get("tokopro_session_id") or headers["User-Agent"] != device.get("user_agent"):
            raise ValueError("Security bundle device headers do not match its device profile")

        next_cfg = apply_device_to_cfg(self.cfg, device, keep_ids=True)
        next_cfg["headers"].update({key: str(headers[key]) for key in required_headers})
        next_cfg["sample_x_argus"] = sample
        next_cfg.pop("argus_meta", None)
        state = self._validated_argus_state(next_cfg)
        if not state["identity"]["device_id"]:
            raise ValueError("Security bundle Argus identity is missing")
        next_cfg.setdefault("auth", {})["_security_state_binding"] = self._security_state_digest(next_cfg)
        self.store.save_security_bundle(self.session_name, int(self.cfg["device_pk"]), next_cfg)
        self.cfg = next_cfg
        self._akamai = AkamaiSensor(self.cfg)

    @staticmethod
    def _validated_argus_state(cfg: dict[str, Any]) -> dict[str, dict[str, Any]]:
        sample = str(cfg.get("sample_x_argus") or "").strip()
        if not sample:
            return {"identity": {}, "session": {}}
        try:
            state = extract_argus_state(sample)
        except (IndexError, TypeError, ValueError) as exc:
            raise FlowStepError("[security-state] sample X-Argus tidak valid.") from exc
        query = cfg.get("common_query") or {}
        identity = state["identity"]
        expected = {
            "device_id": str(query.get("device_id") or ""),
            "model": str(query.get("device_type") or "Android"),
            "channel": str(query.get("channel") or "googleplay"),
            "app_version": str(query.get("version_name") or "45.0.3"),
        }
        if any(identity.get(key) != value for key, value in expected.items()):
            raise FlowStepError("[security-state] Identitas X-Argus tidak cocok dengan device aktif.")
        return state

    def _unidbg_base_url(self) -> str:
        return (
            os.environ.get("TOKOPEDIA_UNIDBG_URL")
            or (self.store.get_setting("unidbg_url") if hasattr(self, "store") else None)
            or "http://127.0.0.1:18081"
        ).rstrip("/")

    def _post_unidbg(self, path: str, body: dict[str, Any], timeout: int = 25) -> dict[str, Any]:
        req = urllib.request.Request(
            f"{self._unidbg_base_url()}{path}",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _unidbg_device_meta(self, did: str = "", iid: str = "", ua_fallback: str = "") -> dict[str, Any]:
        cq = self.cfg.get("common_query") or {}
        dp = self.cfg.get("device_profile") or {}
        res_str = str(dp.get("resolution") or cq.get("resolution") or "1080*2280")
        w_str, _, h_str = res_str.partition("*")
        openudid = str(dp.get("openudid") or cq.get("openudid") or "")
        boot_sec = ensure_persistent_boot_sec(dp, openudid or did or "default")
        raw_api = int(dp.get("os_api") or cq.get("os_api") or 33)
        safe_api = 31 if raw_api == 30 else raw_api
        meta: dict[str, Any] = {
            "device_id": did or str(cq.get("device_id") or ""),
            "iid": iid or str(cq.get("iid") or ""),
            "openudid": openudid,
            "user_agent": str(dp.get("user_agent") or ua_fallback or (self.cfg.get("headers") or {}).get("User-Agent") or ""),
            "proxy": str(self.cfg.get("proxy") or ""),
            "brand": str(dp.get("brand") or dp.get("device_brand") or cq.get("device_brand") or ""),
            "manufacturer": str(dp.get("manufacturer") or dp.get("brand") or cq.get("device_brand") or ""),
            "model": str(dp.get("model") or dp.get("device_type") or cq.get("device_type") or ""),
            "os_version": str(dp.get("os_version") or cq.get("os_version") or ""),
            "os_api": safe_api,
            "width": int(w_str) if w_str.isdigit() else 1080,
            "height": int(h_str) if h_str.isdigit() else 2280,
            "dpi": int(dp.get("dpi") or cq.get("dpi") or 440),
            "boot_time": int(boot_sec),
            "last_install_time": str(dp.get("last_install_time") or cq.get("last_install_time") or ""),
        }
        for key in (
            "build_id", "build_incremental", "build_bootloader", "build_hardware",
            "build_board", "build_device", "build_product", "build_host",
            "build_fingerprint", "cpu_model",
        ):
            if dp.get(key):
                meta[key] = str(dp[key])
        return meta

    def _maybe_attach_native_signs(self, url: str, hdrs: dict[str, str]) -> None:
        """Sign byte_sign / tokopediax_oec requests via Unidbg /ms_sign and /oec_ntid."""
        if not (self.cfg.get("did_registered") and self.cfg.get("sdi_registered")):
            return
        cq = self.cfg.get("common_query") or {}
        did = str(cq.get("device_id") or "")
        iid = str(cq.get("iid") or "")
        if not did or not iid:
            return
        dev_meta = self._unidbg_device_meta(did=did, iid=iid, ua_fallback=str(hdrs.get("User-Agent") or ""))
        old_kh = str(hdrs.get("X-Khronos") or "")
        ms_res = self._post_unidbg("/ms_sign", {**dev_meta, "url": url, "headers": hdrs}, timeout=30)
        ms_hdrs = {str(k): str(v) for k, v in (ms_res.get("headers") or {}).items() if v} if ms_res.get("ok") and isinstance(ms_res.get("headers"), dict) else {}
        if ms_hdrs:
            hdrs.update(ms_hdrs)
        if ms_res.get("device_token"):
            self.cfg.setdefault("argus_meta", {})["device_token"] = str(ms_res["device_token"])
        new_kh = str(hdrs.get("X-Khronos") or "")
        if new_kh.isdigit() and new_kh != old_kh:
            kh_int = int(new_kh)
            if classify_host_profile(url) == "tokopediax_oec":
                hdrs["X-SS-REQ-TICKET"] = str(kh_int * 1000)
            if not any(k.lower() == "x-ladon" for k in ms_hdrs):
                hdrs["X-Ladon"] = x_ladon(kh_int, LC_ID_TOKOPEDIA, AID_TOKOPEDIA)
            if not any(k.lower() == "x-argus" for k in ms_hdrs):
                hdrs["X-Argus"] = x_argus(url, hdrs.get("X-SS-STUB"), kh_int, **self._argus_kwargs())
        if classify_host_profile(url) == "tokopediax_oec":
            hdr_crlf = "\r\n".join(
                f"{k.lower()}\r\n{v}"
                for k, v in hdrs.items()
                if k.lower() not in ("host", "connection", "o-bruc-ntid") and v is not None and str(v) != ""
            )
            oec_res = self._post_unidbg("/oec_ntid", {**dev_meta, "url": url, "headers": hdr_crlf}, timeout=20)
            tok = str(oec_res.get("o_bruc_ntid") or "")
            if oec_res.get("ok") and tok:
                hdrs["O-BRUC-NTID"] = tok
                self.cfg.setdefault("headers", {})["O-BRUC-NTID"] = tok
