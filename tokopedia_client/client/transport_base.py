"""Base transport, header signing, GQL dispatch, and session persistence for TokopediaClient."""

from __future__ import annotations

import json
import sys
import time
import urllib.parse
from typing import Any, Optional

from ..akamai import AkamaiSensor, akamai_marker
from ..flows import GQL_TEMPLATES, build_gql_body
from ..proxy import mask_proxy, normalize_proxy
from ..signatures import AID_TOKOPEDIA, LC_ID_TOKOPEDIA, khronos as make_khronos, make_tt_trace_id, oec_cs_sdk_version, oec_cs_si_a, oec_cs_si_b, ss_stub, tkpdroid_auth, x_argus, x_gorgon, x_ladon
from ..storage import SessionStore, apply_device_to_cfg, random_device_profile
from ..transport import HttpClient, TransportError, merge_cookies
from .core import DEFAULT_COMMON_QUERY, DEVICE_QUERY_KEYS, FlowStepError, _check_response_guard, _redact_output, _safe_body_for_output, classify_host_profile
from .security_binding import SecurityBindingMixin


class TokopediaClientBase(SecurityBindingMixin):
    def __init__(self, store: SessionStore, session_name: str = "default") -> None:
        self.store = store
        self.session_name = session_name
        cfg = store.load_session(session_name)
        if cfg is None:
            dev = store.create_device_profile()
            dev_pk = store.save_device(dev)
            base_cfg = {"common_query": dict(DEFAULT_COMMON_QUERY), "headers": {}, "gql_headers": {}, "buyer_addr_id": "", "proxy": None}
            cfg = apply_device_to_cfg(base_cfg, dev, keep_ids=False)
            cfg["device_pk"] = dev_pk
            store.save_session(session_name, dev_pk, cfg)
        self.cfg: dict[str, Any] = cfg
        self._akamai = AkamaiSensor(self.cfg)

    def save(self) -> None:
        self.store.save_session(self.session_name, self.cfg.get("device_pk"), self.cfg)

    def mark_auth_expired(self) -> None:
        prev_rt = str((self.cfg.get("auth") or {}).get("refresh_token") or "")
        self.cfg["auth"] = {"expired": True}
        if prev_rt:
            self.cfg["auth"]["refresh_token"] = prev_rt
        headers = self.cfg.setdefault("headers", {})
        for key in ("Cookie", "Tokopro-Accounts-Authorization", "O-BRUC-NTID"):
            headers.pop(key, None)
        self.cfg.pop("argus_meta", None)
        (self.cfg.get("auth") or {}).pop("_security_state_binding", None)
        headers["x-tt-dm-status"] = "login=0;ct=0;rt=1"
        gql_headers = self.cfg.setdefault("gql_headers", {})
        for key in ("Accounts-Authorization", "Authorization", "X-User-ID", "Tkpd-UserId", "x-gec-uid"):
            gql_headers.pop(key, None)
        self.save()

    def set_proxy(self, raw_proxy: Optional[str], label: str = "") -> Optional[str]:
        norm = normalize_proxy(raw_proxy)
        self.cfg["proxy"] = norm
        if norm and raw_proxy:
            self.store.save_proxy(raw_proxy, norm, label=label)
        self.store.set_session_proxy(self.session_name, norm)
        return norm

    def randomize_device(self, brand: Optional[str] = None, model: Optional[str] = None, keep_ids: bool = False) -> dict[str, Any]:
        cq = self.cfg.get("common_query") or {}
        dev = random_device_profile(
            brand=brand,
            model=model,
            keep_device_id=cq.get("device_id") if keep_ids else None,
            keep_iid=cq.get("iid") if keep_ids else None,
        )
        dev_pk = self.store.save_device(dev, self.cfg.get("device_pk"))
        self.cfg = apply_device_to_cfg(self.cfg, dev, keep_ids=keep_ids)
        self.cfg["device_pk"] = dev_pk
        self._akamai = AkamaiSensor(self.cfg)
        self.save()
        return {"device_pk": dev_pk, **dev}

    def build_url(self, base_url: str, extra_query: Optional[dict[str, Any]] = None, ts_sec: Optional[int] = None) -> str:
        t = ts_sec or int(sys.modules[__package__].time.time())
        q = dict(DEFAULT_COMMON_QUERY)
        stored_query = self.cfg.get("common_query") or {}
        q.update({key: stored_query[key] for key in DEVICE_QUERY_KEYS if key in stored_query})
        q["_rticket"] = str(t * 1000)
        q["ts"] = str(t)
        if extra_query:
            for k, v in extra_query.items():
                q[k] = "" if v is None else str(v)
        return f"{base_url}?{urllib.parse.urlencode(q)}"

    def build_headers(self, url: str, method: str, body: Optional[str], content_type: str, kh_val: Optional[int] = None) -> dict[str, str]:
        profile = classify_host_profile(url)
        parts = urllib.parse.urlsplit(url)
        host = parts.netloc
        m_up = method.upper()

        if profile == "gql":
            hdrs = dict(self.cfg.get("gql_headers") or {})
            tokopro_auth = (self.cfg.get("headers") or {}).get("Tokopro-Accounts-Authorization")
            if tokopro_auth:
                hdrs["Tokopro-Accounts-Authorization"] = tokopro_auth
            else:
                hdrs.pop("Tokopro-Accounts-Authorization", None)
            hdrs["Host"] = host
            hdrs["Content-Type"] = "application/json; charset=UTF-8"
            hdrs["X-Method"] = m_up
            hdrs["Request-Method"] = m_up
            hdrs.setdefault("User-Agent", "TokopediaPro/45.0.3 (Android; zh_CN) Cronet")
            hdrs.setdefault("X-Device", "android-45.0.3")
            hdrs.setdefault("X-Tkpd-App-Version", "android-45.0.3")
            hdrs.setdefault("X-Tkpd-App-Name", "com.tokopedia.tkpd")
            hdrs.setdefault("X-APP-VERSION", "320450003")
            hdrs.setdefault("x-release-track", "production")
            hdrs.setdefault("x-android", "1")
            hdrs.setdefault("x-price-center", "true")
            hdrs.setdefault("x-theme", "default")
            hdrs.setdefault("Accounts-Authorization", "Bearer")
            marker = akamai_marker(parts.path)
            if marker:
                hdrs["X-TKPD-AKAMAI"] = marker
                hdrs["X-acf-sensor-data"] = self._akamai.build()
            else:
                hdrs.pop("X-TKPD-AKAMAI", None)
                hdrs.pop("X-acf-sensor-data", None)
            hdrs["oec-cs-si-a"] = oec_cs_si_a()
            hdrs["oec-cs-sdk-version"] = oec_cs_sdk_version()
            auth_val, date_val, md5_hex = tkpdroid_auth(m_up, parts.path, body or "", content_type="application/json")
            hdrs["Content-MD5"] = md5_hex
            hdrs["Date"] = date_val
            hdrs["Authorization"] = auth_val
            return hdrs

        if profile == "ws":
            return {"Host": host, "User-Agent": (self.cfg.get("headers") or {}).get("User-Agent", "")}
        if profile == "pipo_probe":
            src = self.cfg.get("headers") or {}
            hdrs = {"Host": host, "Connection": "keep-alive", "Content-Type": content_type, "Accept-Encoding": "gzip, deflate", "oec-cs-si-a": oec_cs_si_a(), "oec-cs-sdk-version": oec_cs_sdk_version()}
            hdrs.update({k: src[k] for k in ("Cookie", "Tokopro-Accounts-Authorization", "Tokopro-SessionId", "oec-vc-sdk-version", "User-Agent") if src.get(k)})
            return hdrs

        self._validate_security_binding(url)
        kh = make_khronos(kh_val)
        src = self.cfg.get("headers") or {}
        hdrs = {"Host": host, "Connection": "keep-alive"}
        for k in (
            "Cookie", "x-tt-pba-enable", "Tokopro-Accounts-Authorization", "O-BRUC-NTID", "x-tt-dm-status",
            "Tokopro-SessionId", "sdk-version", "passport-sdk-version", "X-SS-DP",
            "rpc-persist-pns-region-1", "rpc-persist-pns-region-2", "rpc-persist-pns-region-3",
            "x-vc-bdturing-sdk-version", "oec-vc-sdk-version", "x-tt-request-tag",
            "User-Agent", "Accept-Encoding",
        ):
            if k in src and src[k]:
                hdrs[k] = src[k]

        hdrs.setdefault("Accept-Encoding", "gzip, deflate")
        hdrs["Content-Type"] = content_type
        hdrs["x-tt-trace-id"] = make_tt_trace_id()

        hdrs["oec-cs-si-a"] = oec_cs_si_a()
        hdrs["oec-cs-sdk-version"] = oec_cs_sdk_version()
        if profile == "tokopediax_oec":
            hdrs["x-tt-oec-opaque-enable"] = "1"
            hdrs["oec-cs-si-b"] = oec_cs_si_b()
            hdrs["X-SS-REQ-TICKET"] = str(kh * 1000)
            hdrs.setdefault("X-SS-DP", AID_TOKOPEDIA)

        stub_val: Optional[str] = None
        if m_up == "POST" and body is not None:
            stub_val = ss_stub(body)
            hdrs["X-SS-STUB"] = stub_val

        hdrs["X-Khronos"] = str(kh)
        hdrs["X-Gorgon"] = x_gorgon(url, stub_val, kh)
        hdrs["X-Ladon"] = x_ladon(kh, LC_ID_TOKOPEDIA, AID_TOKOPEDIA)
        hdrs["X-Argus"] = x_argus(url, stub_val, kh, **self._argus_kwargs())
        return hdrs

    def _argus_kwargs(self) -> dict[str, Any]:
        cq = self.cfg.get("common_query") or {}
        kwargs: dict[str, Any] = {
            "device_id": str(cq.get("device_id") or ""),
            "model": str(cq.get("device_type") or "Android"),
            "channel": str(cq.get("channel") or "googleplay"),
        }
        meta = self._validated_argus_state(self.cfg)["session"] or (self.cfg.get("argus_meta") or {})
        for key in ("device_token", "dyn_seed", "f15_session_const", "f26_tail", "session_blob", "f34", "f35", "f36"):
            if key in meta and meta[key]:
                kwargs[key] = meta[key]
        return kwargs

    def dispatch(
        self, flow: str, step: str, method: str, url: str,
        body: Optional[str] = None, content_type: str = "application/json; charset=UTF-8",
        live: bool = True, quiet: bool = False, max_retries: int = 0,
        ambiguous_on_server_error: bool = False, extra_headers: Optional[dict[str, str]] = None,
        _retried_auth: bool = False,
    ) -> tuple[int, Optional[str]]:
        hdrs = self.build_headers(url, method, body, content_type)
        if extra_headers:
            hdrs.update(extra_headers)
        proxy = self.cfg.get("proxy")

        if not live:
            self.store.log_request(self.session_name, flow, step, method, url, hdrs, body, None, None)
            if not quiet:
                body_preview = _safe_body_for_output(body) if body else None
                print(json.dumps(_redact_output({
                    "mode": "dry-run", "proxy": mask_proxy(proxy), "flow": flow, "step": step,
                    "method": method, "url": url, "headers": hdrs, "body_preview": body_preview,
                }), indent=2, ensure_ascii=False))
            return 0, None

        if classify_host_profile(url) in ("byte_sign", "tokopediax_oec"):
            self._maybe_attach_native_signs(url, hdrs)

        http_client = sys.modules[__package__].HttpClient(proxy_url=proxy, max_retries=max_retries)
        resp = http_client.request(method, url, hdrs, body)
        set_cookies_raw = resp.headers.get("_set_cookies")
        if set_cookies_raw:
            cur_cookie = (self.cfg.get("headers") or {}).get("Cookie", "")
            self.cfg.setdefault("headers", {})["Cookie"] = merge_cookies(cur_cookie, set_cookies_raw.splitlines())
            self._refresh_security_binding()
            self.save()

        log_id = self.store.log_request(self.session_name, flow, step, method, url, hdrs, body, resp.status_code, resp.body_text)
        body_low = (resp.body_text or "").casefold()
        is_auth_err = resp.status_code == 401 or "session has expired" in body_low or '"code":98001002' in body_low.replace(" ", "")
        if is_auth_err and not _retried_auth and flow != "auth" and (self.cfg.get("auth") or {}).get("refresh_token") and hasattr(self, "refresh_with_gql"):
            try:
                self.refresh_with_gql(live=True)
                return self.dispatch(flow, step, method, url, body=body, content_type=content_type, live=live, quiet=quiet, max_retries=max_retries, ambiguous_on_server_error=ambiguous_on_server_error, extra_headers=extra_headers, _retried_auth=True)
            except Exception:
                pass
        if resp.status_code == 401 or "session has expired" in body_low:
            self.mark_auth_expired()
        if ambiguous_on_server_error and resp.status_code >= 500:
            raise TransportError(f"HTTP {method} {url} returned ambiguous status {resp.status_code}")
        if not quiet and resp.status_code >= 400:
            print(f"[{flow}/{step}] HTTP {resp.status_code} (log#{log_id}, proxy={mask_proxy(proxy)})", file=sys.stderr)
        _check_response_guard(flow, step, resp.status_code, resp.body_text, resp.headers)
        return (0 if resp.status_code < 400 else 1), resp.body_text

    def gql(
        self,
        flow: str,
        op_key: str,
        variables: dict[str, Any],
        accounts_auth: Optional[str] = None,
        live: bool = True,
        max_retries: int = 0,
    ) -> tuple[int, Any]:
        url = self.build_url(f"https://gql.tokopedia.com/ttgraphql/{op_key}")
        body = build_gql_body(op_key, variables)
        clc_md5 = GQL_TEMPLATES[op_key][0]
        gql_hdrs = self.cfg.setdefault("gql_headers", {})
        gql_hdrs["x-tkpd-clc"] = f"{op_key}-{clc_md5},"
        gql_hdrs["x-tkpd-gql-query"] = f"{op_key}-{clc_md5},"
        prev_auth = gql_hdrs.get("Accounts-Authorization")
        if accounts_auth is not None:
            gql_hdrs["Accounts-Authorization"] = accounts_auth
        try:
            rc, txt = self.dispatch(flow, op_key, "POST", url, body=body, content_type="application/json; charset=UTF-8", live=live, max_retries=max_retries)
        finally:
            if accounts_auth is not None:
                if prev_auth is None:
                    gql_hdrs.pop("Accounts-Authorization", None)
                else:
                    gql_hdrs["Accounts-Authorization"] = prev_auth
        if txt:
            try:
                return rc, json.loads(txt)
            except Exception:
                pass
        return rc, None

    def _persist_auth_token(self, token: dict[str, Any]) -> None:
        access_token = str(token.get("access_token") or "")
        if not access_token:
            raise FlowStepError("[auth] access_token final tidak ditemukan.")
        bearer = f"Bearer {access_token}"
        headers = self.cfg.setdefault("headers", {})
        headers["Tokopro-Accounts-Authorization"], headers["x-tt-dm-status"] = bearer, "login=1;ct=1;rt=1"
        gql_hdrs = self.cfg.setdefault("gql_headers", {})
        gql_hdrs["Accounts-Authorization"] = bearer
        prev_auth, expires_in = self.cfg.get("auth") or {}, int(token.get("expires_in") or 5184000)
        uid = str(token.get("user_id_str") or token.get("user_id") or prev_auth.get("user_id") or "")
        if uid:
            gql_hdrs["X-User-ID"] = gql_hdrs["Tkpd-UserId"] = gql_hdrs["x-gec-uid"] = uid
        self.cfg["auth"] = {
            "access_token": access_token, "refresh_token": token.get("refresh_token") or prev_auth.get("refresh_token") or "",
            "token_type": token.get("token_type") or "Bearer", "expires_in": expires_in,
            "expires_at": int(sys.modules[__package__].time.time()) + expires_in,
            "acc_sid": token.get("acc_sid") or prev_auth.get("acc_sid") or "",
            "sid": token.get("sid") or prev_auth.get("sid") or "", "event_code": token.get("event_code") or "",
            **({"user_id": uid} if uid else {}),
        }
        self._refresh_security_binding()
        self.save()

