"""New-account registration (register_v2) and token refresh mixin."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
from typing import Any, Optional

from ..flows import build_check_and_refresh_token_payload
from .core import FlowStepError

class AuthRegisterMixin:
    def check_register_email(
        self,
        email: str,
        password: str,
        fullname: str = "",
        live: bool = True,
    ) -> dict[str, Any]:
        normalized_email = email.strip().lower()
        client_auth = f"N2VhOTE5MTgyZmY={os.urandom(2).hex()}"
        _, key_resp = self.gql("auth", "generatekey", {"module": "pwd"}, live=live)
        enc_pwd, h_val = password, "0000"
        if live:
            gk = ((key_resp[0].get("data") or {}).get("generate_key")) if (isinstance(key_resp, list) and key_resp) else {}
            if not gk or not gk.get("key"):
                raise FlowStepError("[auth/generatekey] Gagal mengambil public key RSA dari server.")
            enc_pwd = sys.modules[__package__].rsa_encrypt_password(password, gk["key"])
            h_val = str(gk.get("h") or "")
        _, val_resp = self.gql(
            "auth",
            "validateuserdata",
            {"email": normalized_email, "fullname": fullname, "h": h_val, "password": enc_pwd},
            accounts_auth=client_auth,
            live=live,
        )
        vud = (((val_resp[0].get("data") or {}).get("validate_user_data")) if (isinstance(val_resp, list) and val_resp) else None) or {}
        err = vud.get("error") or vud.get("error_email") or vud.get("error_password") or vud.get("error_fullname") or ""
        return {
            "is_valid": bool(vud.get("is_valid")) if live else True,
            "is_exist": bool(vud.get("is_exist")) if live else False,
            "error": str(err),
            "enc_pwd": enc_pwd,
            "h_val": h_val,
        }

    def flow_register(
        self,
        email: str,
        password: str,
        fullname: str = "",
        otp_code: Optional[str] = None,
        live: bool = True,
        skip_register_check: bool = False,
        validated_key: Optional[tuple[str, str]] = None,
        otp_prompt: Optional[Any] = None,
    ) -> int:
        normalized_email = email.strip().lower()
        bound_account = str(self.cfg.get("account_key") or self.cfg.get("email") or "").strip().lower()
        if bound_account and bound_account != normalized_email:
            raise ValueError(f"Sesi '{self.session_name}' sudah terikat ke email lain.")
        canonical_session = self.store.session_name_for_email(normalized_email)
        if canonical_session and canonical_session != self.session_name:
            raise ValueError(f"Email sudah terikat ke sesi '{canonical_session}'.")
        self.cfg["account_key"] = normalized_email
        self.cfg["email"] = normalized_email
        self.cfg["password"] = password
        self.cfg["auth"] = {}
        headers = self.cfg.setdefault("headers", {})
        for key in ("Cookie", "Tokopro-Accounts-Authorization", "O-BRUC-NTID"):
            headers.pop(key, None)
        if not self.cfg.get("sdi_registered"):
            self.cfg.pop("argus_meta", None)
        (self.cfg.get("auth") or {}).pop("_security_state_binding", None)
        headers["x-tt-dm-status"] = "login=0;ct=0;rt=1"
        gql_headers = self.cfg.setdefault("gql_headers", {})
        for key in ("Accounts-Authorization", "Authorization", "X-User-ID", "Tkpd-UserId", "x-gec-uid", "x-tkpd-clc", "x-tkpd-gql-query"):
            gql_headers.pop(key, None)
        self.save()
        email = normalized_email

        client_auth = f"N2VhOTE5MTgyZmY={os.urandom(2).hex()}"

        rc = 0
        if not skip_register_check:
            rc, rc_resp = self.gql("auth", "registercheck", {"id": email}, live=live)
            if live:
                rc_data = (((rc_resp[0].get("data") or {}).get("registerCheck")) if (isinstance(rc_resp, list) and rc_resp) else None) or {}
                if rc_data.get("isExist"):
                    raise FlowStepError("[auth/registercheck] Email sudah terdaftar; gunakan flow_auth.")

        if validated_key is not None:
            enc_pwd, h_val = validated_key
        else:
            rc2, key_resp = self.gql("auth", "generatekey", {"module": "pwd"}, live=live)
            rc |= rc2
            enc_pwd, h_val = password, "0000"
            if live:
                gk = ((key_resp[0].get("data") or {}).get("generate_key")) if (isinstance(key_resp, list) and key_resp) else {}
                if not gk or not gk.get("key"):
                    raise FlowStepError("[auth/generatekey] Gagal mengambil public key RSA dari server.")
                enc_pwd = sys.modules[__package__].rsa_encrypt_password(password, gk["key"])
                h_val = str(gk.get("h") or "")

            rc3, val_user_resp = self.gql(
                "auth",
                "validateuserdata",
                {"email": email, "fullname": fullname, "h": h_val, "password": enc_pwd},
                accounts_auth=client_auth,
                live=live,
            )
            rc |= rc3
            if live:
                vud = (((val_user_resp[0].get("data") or {}).get("validate_user_data")) if (isinstance(val_user_resp, list) and val_user_resp) else None) or {}
                if not vud.get("is_valid"):
                    msg = vud.get("error") or vud.get("error_email") or vud.get("error_password") or vud.get("error_fullname") or "data registrasi ditolak"
                    raise FlowStepError(f"[auth/validateuserdata] {msg}")
                if vud.get("is_exist"):
                    raise FlowStepError("[auth/validateuserdata] Email sudah terdaftar.")

        otp_time = str(int(sys.modules[__package__].time.time() * 1000))
        otp_signature = hashlib.sha256(otp_time.encode("ascii")).hexdigest()
        rc4, mode_resp = self.gql(
            "auth",
            "otpmodelist",
            {"otpType": "126", "userId": "", "msisdn": "", "email": email, "Timeunix": otp_time, "AuthenticitySignature": otp_signature},
            accounts_auth=client_auth,
            live=live,
        )
        if live:
            mode_data = (((mode_resp[0].get("data") or {}).get("OTPModeList")) if (isinstance(mode_resp, list) and mode_resp) else None) or {}
            if not mode_data.get("success"):
                raise FlowStepError(f"[auth/otpmodelist] Mode OTP ditolak: {mode_data.get('errorMessage') or mode_data.get('message') or 'respons tidak valid'}")

        rc5, otp_req_resp = self.gql(
            "auth",
            "otprequest",
            {"otpType": "126", "mode": "email", "msisdn": "", "email": email, "otpDigit": 6},
            accounts_auth=client_auth,
            live=live,
        )
        rc |= rc4 | rc5
        if live:
            req_data = (((otp_req_resp[0].get("data") or {}).get("OTPRequestV2")) if (isinstance(otp_req_resp, list) and otp_req_resp) else None) or {}
            if not req_data.get("success"):
                raise FlowStepError(f"[auth/otprequest] Gagal kirim OTP: {req_data.get('errorMessage') or req_data.get('message') or 'respons tidak valid'}")

        if otp_code:
            code = otp_code
        elif not live:
            code = "000000"
        elif otp_prompt is not None:
            code = str(otp_prompt(email) or "").strip()
        else:
            code = input(f"Masukkan kode OTP registrasi ({email}) (0/cancel = batal): ").strip()
        if live and otp_code is None and code.lower() in ("0", "back", "cancel", "batal", ""):
            raise FlowStepError("[auth/otp] Input OTP dibatalkan.")
        rc6, val_resp = self.gql(
            "auth",
            "otpvalidate",
            {"code": code, "otpType": "126", "msisdn": "", "fpData": "", "getSL": "", "email": email, "mode": "email", "signature": "", "timeUnix": "", "userId": ""},
            accounts_auth=client_auth,
            live=live,
        )
        rc |= rc6

        val_token = "dry-run-validate-token"
        if live:
            ov2 = (((val_resp[0].get("data") or {}).get("OTPValidateV2")) if (isinstance(val_resp, list) and val_resp) else None) or {}
            if not ov2.get("success") or not ov2.get("validateToken"):
                raise FlowStepError(f"[auth/otpvalidate] OTP ditolak: {ov2.get('errorMessage') or ov2.get('message') or 'validateToken kosong'}")
            val_token = ov2["validateToken"]

        rc7, reg_resp = self.gql(
            "auth",
            "register",
            {
                "email": email,
                "fullname": fullname,
                "goto_auth_code": "",
                "goto_sso_acc_id": "",
                "h": h_val,
                "password": enc_pwd,
                "phone": "",
                "reg_type": "email",
                "validate_token": val_token,
            },
            accounts_auth=client_auth,
            live=live,
        )
        rc |= rc7

        if live:
            rv2 = (((reg_resp[0].get("data") or {}).get("register_v2")) if (isinstance(reg_resp, list) and reg_resp) else None) or {}
            if rv2.get("errors"):
                raise FlowStepError(f"[auth/register] Registrasi ditolak: {rv2['errors']}")
            popup_err = rv2.get("popup_error") or {}
            if popup_err.get("header") or popup_err.get("body"):
                raise FlowStepError(f"[auth/register] {popup_err.get('header')}: {popup_err.get('body')}")
            if not rv2.get("access_token"):
                raise FlowStepError("[auth/register] access_token registrasi tidak ditemukan.")
            self._persist_auth_token(rv2)
            if rv2.get("refresh_token"):
                try:
                    self.refresh_with_gql(live=True)
                except Exception:
                    pass
        return 1 if rc else 0

    def refresh_with_gql(self, live: bool = True) -> dict[str, Any]:
        auth = self.cfg.get("auth") or {}
        rt = str(auth.get("refresh_token") or "")
        if not rt:
            raise FlowStepError("[auth/refreshtoken] refresh_token tidak tersedia; silakan login ulang.")
        client_auth = f"N2VhOTE5MTgyZmY={os.urandom(2).hex()}"
        grant_type = f"cmVmcmVzaF90b2tlbg=={os.urandom(2).hex()}"
        enc_rt = base64.b64encode(rt.encode("utf-8")).decode("ascii") + os.urandom(2).hex()
        hdrs = self.cfg.setdefault("headers", {})
        prev_tokopro = hdrs.pop("Tokopro-Accounts-Authorization", None)
        try:
            rc, resp = self.gql(
                "auth",
                "refreshtoken",
                {"grant_type": grant_type, "refresh_token": enc_rt, "access_token": client_auth},
                accounts_auth=client_auth,
                live=live,
                max_retries=2,
            )
        finally:
            if prev_tokopro is not None and "Tokopro-Accounts-Authorization" not in hdrs:
                hdrs["Tokopro-Accounts-Authorization"] = prev_tokopro
        if not live:
            return {"dry_run": True, "rc": rc}
        lt = (((resp[0].get("data") or {}).get("login_token")) if (isinstance(resp, list) and resp) else None) or {}
        if lt.get("errors"):
            raise FlowStepError(f"[auth/refreshtoken] {lt['errors']}")
        if not lt.get("access_token"):
            raise FlowStepError("[auth/refreshtoken] access_token baru tidak ditemukan.")
        self._persist_auth_token(lt)
        return {"code": 0, "message": "refreshed via gql", "refreshed": True}

    def refresh_account_token(self, live: bool = True) -> dict[str, Any]:
        auth = self.cfg.get("auth") or {}
        access_token = str(auth.get("access_token") or "")
        refresh_token = str(auth.get("refresh_token") or "")
        if not access_token or auth.get("expired"):
            if refresh_token:
                return self.refresh_with_gql(live=live)
            return {"skipped": True, "reason": "no_access_token"}
        url = self.build_url("https://oec16-normal-alisg.tokopediax.com/api/v1/ttec_account/check_and_refresh_token")
        body = build_check_and_refresh_token_payload(access_token, refresh_token)
        try:
            rc, txt = self.dispatch("account", "check_and_refresh_token", "POST", url, body=body, live=live, quiet=True, max_retries=1)
        except FlowStepError:
            if refresh_token:
                return self.refresh_with_gql(live=live)
            raise
        if not live:
            return {"dry_run": True, "rc": rc}
        if rc or not txt:
            if refresh_token:
                return self.refresh_with_gql(live=live)
            raise FlowStepError("[account/check_and_refresh_token] Gagal cek/refresh token.")
        try:
            obj = json.loads(txt)
        except (TypeError, ValueError) as exc:
            raise FlowStepError("[account/check_and_refresh_token] Respons JSON tidak valid.") from exc
        if obj.get("code") not in (0, 1):
            expires_at = int(auth.get("expires_at") or 0)
            now = int(sys.modules[__package__].time.time())
            if refresh_token and (not expires_at or expires_at - now < 3600):
                return self.refresh_with_gql(live=live)
            return {"code": obj.get("code"), "message": obj.get("message") or "", "refreshed": False}
        data = obj.get("data") if isinstance(obj.get("data"), dict) else obj
        new_access = str(data.get("access_token") or "")
        refreshed = False
        if new_access and new_access != access_token:
            merged = dict(auth)
            merged.update({k: v for k, v in data.items() if v is not None})
            self._persist_auth_token(merged)
            refreshed = True
        return {
            "code": obj.get("code"),
            "message": obj.get("message") or "",
            "next_request_interval": obj.get("next_request_interval"),
            "refreshed": refreshed,
        }
