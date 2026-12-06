"""Email + password + OTP login flow mixin."""

from __future__ import annotations

import hashlib
import os
import sys
from typing import Optional

from .core import FlowStepError

class AuthLoginMixin:
    def flow_auth(self, email: str, password: str, otp_code: Optional[str] = None, live: bool = True, otp_prompt: Optional[Any] = None) -> int:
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
        grant_pwd = f"cGFzc3dvcmQ={os.urandom(2).hex()}"

        rc, reg_chk = self.gql("auth", "registercheck", {"id": email}, live=live)
        uid_from_check = str(((((reg_chk[0].get("data") or {}).get("registerCheck")) if (isinstance(reg_chk, list) and reg_chk) else None) or {}).get("user_id_str") or "")
        rc2, key_resp = self.gql("auth", "generatekey", {"module": "pwd"}, live=live)
        rc |= rc2

        enc_pwd, h_val = password, "0000"
        if live:
            gk = ((key_resp[0].get("data") or {}).get("generate_key")) if (isinstance(key_resp, list) and key_resp) else {}
            if not gk or not gk.get("key"):
                raise FlowStepError("[auth/generatekey] Gagal mengambil public key RSA dari server.")
            enc_pwd = sys.modules[__package__].rsa_encrypt_password(password, gk["key"])
            h_val = str(gk.get("h") or "")

        rc3, login_resp = self.gql(
            "auth",
            "loginemailv2",
            {"grant_type": "password", "username": email, "password": enc_pwd, "h": h_val},
            accounts_auth=client_auth,
            live=live,
        )
        rc |= rc3
        tmp_token = ""
        if live:
            lt2 = (((login_resp[0].get("data") or {}).get("login_token_v2")) if (isinstance(login_resp, list) and login_resp) else None) or {}
            if lt2.get("errors"):
                raise FlowStepError(f"[auth/loginemailv2] Login ditolak: {lt2['errors']}")
            tmp_token = lt2.get("access_token") or ""
            if not tmp_token:
                raise FlowStepError("[auth/loginemailv2] access_token sementara tidak ditemukan.")
            if lt2.get("sq_check") is False:
                if uid_from_check and not lt2.get("user_id_str"):
                    lt2["user_id_str"] = uid_from_check
                self._persist_auth_token(lt2)
                return 1 if rc else 0

        tmp_bearer = f"Bearer {tmp_token}" if tmp_token else ""
        otp_time = str(int(sys.modules[__package__].time.time() * 1000))
        otp_signature = hashlib.sha256(otp_time.encode("ascii")).hexdigest()
        rc4, mode_resp = self.gql(
            "auth",
            "otpmodelist",
            {"otpType": "134", "userId": "", "msisdn": "", "email": email, "Timeunix": otp_time, "AuthenticitySignature": otp_signature},
            accounts_auth=tmp_bearer,
            live=live,
        )
        if live:
            mode_data = (((mode_resp[0].get("data") or {}).get("OTPModeList")) if (isinstance(mode_resp, list) and mode_resp) else None) or {}
            if not mode_data.get("success"):
                raise FlowStepError(f"[auth/otpmodelist] Mode OTP ditolak: {mode_data.get('errorMessage') or mode_data.get('message') or 'respons tidak valid'}")
        rc5, otp_req_resp = self.gql(
            "auth",
            "otprequest",
            {"otpType": "134", "mode": "email", "msisdn": "", "email": email, "otpDigit": 6},
            accounts_auth=tmp_bearer,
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
            code = input(f"Masukkan kode OTP email ({email}) (0/cancel = batal): ").strip()
        if live and otp_code is None and code.lower() in ("0", "back", "cancel", "batal", ""):
            raise FlowStepError("[auth/otp] Input OTP dibatalkan.")
        rc6, val_resp = self.gql(
            "auth",
            "otpvalidate",
            {"code": code, "otpType": "134", "msisdn": "", "fpData": "", "getSL": "", "email": email, "mode": "email", "signature": "", "timeUnix": "", "userId": ""},
            accounts_auth=tmp_bearer,
            live=live,
        )
        rc |= rc6

        val_token = "dry-run-validate-token"
        if live:
            ov2 = (((val_resp[0].get("data") or {}).get("OTPValidateV2")) if (isinstance(val_resp, list) and val_resp) else None) or {}
            if not ov2.get("success") or not ov2.get("validateToken"):
                raise FlowStepError(f"[auth/otpvalidate] OTP ditolak: {ov2.get('errorMessage') or ov2.get('message') or 'validateToken kosong'}")
            val_token = ov2["validateToken"]

        rc7, final_resp = self.gql(
            "auth",
            "loginaftersq",
            {"grant_type": grant_pwd, "password_type": "otp", "access_token": tmp_token, "validate_token": val_token, "supported": "true"},
            accounts_auth=f"N2VhOTE5MTgyZmY={os.urandom(2).hex()}",
            live=live,
        )
        rc |= rc7

        if live:
            lt = (((final_resp[0].get("data") or {}).get("login_token")) if (isinstance(final_resp, list) and final_resp) else None) or {}
            if lt.get("errors"):
                raise FlowStepError(f"[auth/loginaftersq] Gagal finalisasi sesi: {lt['errors']}")
            if not lt.get("access_token"):
                raise FlowStepError("[auth/loginaftersq] access_token final tidak ditemukan.")
            if uid_from_check and not lt.get("user_id_str"):
                lt["user_id_str"] = uid_from_check
            self._persist_auth_token(lt)
        return 1 if rc else 0

