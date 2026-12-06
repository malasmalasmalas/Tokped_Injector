"""GraphQL query templates, RSA password encryption, and product link parsers."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Optional

from ..proxy import build_opener

GQL_TEMPLATES: dict[str, tuple[str, str]] = {
    "registercheck": (
        "c3b3dca4dd3f2799d6fa781c8320fe11",
        "mutation register_check ($id: String!){\n    registerCheck(id: $id) {\n        isExist\n        isPending\n        status\n        registerType\n        user_id_str\n        view\n        errors\n        uh\n        registerOvoEnable\n    }\n}",
    ),
    "generatekey": (
        "f2514bc1624b757c34e08ea6f462e441",
        "query generate_key($module: String!) {\n    generate_key(module: $module) {\n        key\n        server_timestamp\n        h\n    }\n}",
    ),
    "loginemailv2": (
        "2e549b97bdd4049d243111721337e7d8",
        "mutation login_email_v2($grant_type: String!, $username: String!, $password: String!, $h: String!){\n    login_token_v2(\n        input: {\n            grant_type: $grant_type\n            username: $username\n            password: $password\n            h: $h\n        }\n    ) {\n        acc_sid\n        access_token\n        expires_in\n        refresh_token\n        sid\n        token_type\n        sq_check\n        action\n        errors {\n            name\n            message\n        }\n        event_code\n        popup_error {\n            header\n            body\n            action\n        }\n    }\n}",
    ),
    "otpmodelist": (
        "7c3fde4338c21aed089bf08859ceb017",
        "query otp_mode_list($otpType: String!, $userId: String, $msisdn: String, $email: String, $Timeunix: String, $AuthenticitySignature: String){\n    OTPModeList(otpType: $otpType, userID: $userId, msisdn: $msisdn, email:  $email, Timeunix: $Timeunix, AuthenticitySignature: $AuthenticitySignature) {\n        success\n        message\n        errorMessage\n        otpDigit\n        linkType\n        enableTicker\n        tickerTrouble\n        defaultMode\n        defaultBehaviorMode\n        switchAlternativeMethodTime\n        pinVerifyID\n        pinVerifyInfo\n        modeLists {\n            modeCode\n            modeText\n            otpListText\n            afterOtpListText\n            afterOtpListTextHtml\n            otpListImgUrl\n            usingPopUp\n            popUpHeader\n            popUpBody\n            countdown\n            directRequest\n            otpDigit\n        }\n    }\n}",
    ),
    "otprequest": (
        "8d53624cd45bc2fecdda2c3fb99a320b",
        "query otp_request($otpType: String!, $mode: String, $msisdn: String, $email: String, $otpDigit: Int){\n    OTPRequestV2(otpType: $otpType, mode: $mode, msisdn: $msisdn, email: $email, otpDigit: $otpDigit) {\n        success\n        message\n        errorMessage\n        prefixMisscall\n        message_title\n        message_sub_title\n        message_img_link\n        error_code\n    }\n}",
    ),
    "otpvalidate": (
        "3753e6e145c46eaba2675bb3c1a79d47",
        "query otp_validate(\n    $code: String,\n    $otpType: String,\n    $msisdn: String,\n    $fpData: String,\n    $getSL: String,\n    $email: String,\n    $mode: String,\n    $signature: String,\n    $timeUnix: String,\n    $userId: String,\n    $PIN: String,\n    $UsePINHash: Boolean,\n    $PINHash: String\n){\n    OTPValidateV2(\n        code: $code, \n        otpType: $otpType, \n        msisdn: $msisdn, \n        fpData: $fpData, \n        getSL: $getSL, \n        email: $email, \n        mode: $mode, \n        signature: $signature, \n        time_unix: $timeUnix, \n        UserID: $userId,\n        PIN: $PIN, \n        UsePINHash: $UsePINHash, \n        PINHash: $PINHash\n    ) {\n        success\n        message\n        errorMessage\n        validateToken\n        cookieList {\n            key\n            value\n            expire\n        }\n    }\n}",
    ),
    "loginaftersq": (
        "26f049591435dbc679508cc282be8fe4",
        "mutation login_after_sq($grant_type: String!, $password_type: String!, $access_token: String!, $validate_token: String!, $supported:String!) {\n  login_token(input: {grant_type: $grant_type, password_type: $password_type, access_token: $access_token, validate_token: $validate_token, supported: $supported}) {\n    acc_sid\n    access_token\n    expires_in\n    refresh_token\n    sid\n    token_type\n    sq_check\n    action\n    errors {\n      name\n      message\n    }\n    event_code\n    popup_error {\n      header\n      body\n      action\n    }\n  }\n}\n",
    ),
    "changename": (
        "da874fc7a18830e46c00759afe4a219f",
        "mutation change_name($name: String!) {\n  userProfileUpdate(fullname: $name) {\n    isSuccess\n    completionScore\n    errors\n  }\n}",
    ),
    "changegender": (
        "9ff3552e2005bcabf1c8850edf50f459",
        "mutation change_gender($gender: Int!) {\n  userProfileCompletionUpdate(gender: $gender) {\n    isSuccess\n    genderMessage\n    completionScore\n  }\n}",
    ),
    "addbod": (
        "b3afd77538f592cfbcf4e60cd1c6d60f",
        "mutation add_bod($birthdate: String!) {\n  userProfileCompletionUpdate(birthdate: $birthdate) {\n    isSuccess\n    birthDateMessage\n    completionScore\n  }\n}",
    ),
    "userProfileInfo": (
        "44fb5efad2d1487a958c77c622d0767b",
        "     \tquery userProfileInfo(){\n   userProfileCompletion {\nisActive,\nfullName,\nbirthDate,\nbirthDay,\nbirthMonth,\nbirthYear,\ngender,\nemail,\nmsisdn,\nisMsisdnVerified,\nisCreatedPassword,\nisBiodataDone,\nisEmailDone,\nisPasswordDone,\nisMsisdnDone,\ncompletionDone,\ncompletionScore\n   }\n      }",
    ),
    "validateuserdata": (
        "8ba7aeb206886e3cfeed3ecb9bf4d54c",
        "query validate_user_data($email: String!, $fullname: String!, $password: String!, $h: String!){\n  validate_user_data(email: $email, fullname: $fullname, password: $password, h: $h){\n    error\n    error_email\n    error_password\n    error_fullname\n    error_phone\n    is_valid\n    is_exist\n  }\n}\n",
    ),
    "register": (
        "3bc3787db7484c5ff074b4c14b01b922",
        "mutation register($reg_type: String!, $fullname: String!, $email: String!, $phone: String!, $password: String!, $validate_token: String!, $h: String!, $goto_auth_code: String, $goto_sso_acc_id: String) {\n    register_v2(input: {\n        reg_type        : $reg_type\n        fullname        : $fullname\n        email           : $email\n        phone           : $phone\n        password        : $password\n        validate_token  : $validate_token\n        h               : $h\n        goto_sso_acc_id : $goto_sso_acc_id\n        goto_auth_code  : $goto_auth_code\n    }) {\n        user_id_str\n        is_active\n        access_token\n        refresh_token\n        token_type\n        sid\n        enable_2fa\n        enable_skip_2fa\n        errors {\n          name\n          message\n        }\n        popup_error {\n          header\n          body\n          action\n        }\n        name\n    }\n}\n",
    ),
    "refreshtoken": (
        "0c19b0b87590c7100a1dac246bfef4ec",
        "mutation refresh_token($grant_type: String!, $refresh_token: String!, $access_token: String!){\n    login_token(\n        input: {\n            grant_type: $grant_type\n            refresh_token: $refresh_token\n            access_token: $access_token\n        }\n    ) {\n        acc_sid\n        access_token\n        expires_in\n        refresh_token\n        sid\n        token_type\n        sq_check\n        action\n        errors {\n            name\n            message\n        }\n        event_code\n    }\n}",
    ),
}


def build_gql_body(op_key: str, variables: dict[str, Any]) -> str:
    md5_hex, query = GQL_TEMPLATES[op_key]
    return json.dumps(
        [{"additionalHeaders": None, "md5": md5_hex, "operationName": None, "query": query, "variables": variables}],
        separators=(",", ":"),
        ensure_ascii=False,
    )


def _der_read_len(buf: bytes, idx: int) -> tuple[int, int]:
    b = buf[idx]
    idx += 1
    if b < 0x80:
        return b, idx
    n = b & 0x7F
    return int.from_bytes(buf[idx:idx + n], "big"), idx + n


def _parse_rsa_pub_pem(pem_or_b64: str) -> tuple[int, int]:
    txt = pem_or_b64.strip()
    if "BEGIN PUBLIC KEY" not in txt:
        txt = base64.b64decode(txt).decode("utf-8", errors="replace")
    b64 = "".join(ln.strip() for ln in txt.splitlines() if "-----" not in ln)
    der = base64.b64decode(b64)
    _, i = _der_read_len(der, 1)
    alg_len, i = _der_read_len(der, i + 1)
    i += alg_len
    _, i = _der_read_len(der, i + 1)
    i += 1
    _, i = _der_read_len(der, i + 1)
    n_len, i = _der_read_len(der, i + 1)
    n = int.from_bytes(der[i:i + n_len], "big")
    i += n_len
    e_len, i = _der_read_len(der, i + 1)
    e = int.from_bytes(der[i:i + e_len], "big")
    return n, e


def _mgf1(seed: bytes, mask_len: int, hash_fn: Any) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < mask_len:
        out.extend(hash_fn(seed + counter.to_bytes(4, "big")).digest())
        counter += 1
    return bytes(out[:mask_len])


def rsa_encrypt_password(password: str, pem_or_b64: str, use_sha256: bool = True) -> str:
    """Encrypt password matching M6Y.LIZIZ + C54594LbD.LIZIZ: SHA-256 hex + RSA/ECB/OAEPWithSHA-256AndMGF1Padding."""
    n, e = _parse_rsa_pub_pem(pem_or_b64)
    k = (n.bit_length() + 7) // 8
    plain = hashlib.sha256(password.encode("utf-8")).hexdigest() if use_sha256 else password
    msg = plain.encode("utf-8")

    # Android Conscrypt RSA/ECB/OAEPWITHSHA-256ANDMGF1PADDING: OAEP hash=SHA-256, MGF1 hash=SHA-256
    l_hash = hashlib.sha256(b"").digest()
    h_len = len(l_hash)
    ps_len = k - len(msg) - 2 * h_len - 2
    if ps_len < 0:
        raise ValueError("Message too long for RSA-OAEP key")

    db = l_hash + (b"\x00" * ps_len) + b"\x01" + msg
    seed = os.urandom(h_len)
    db_mask = _mgf1(seed, k - h_len - 1, hashlib.sha256)
    masked_db = bytes(a ^ b for a, b in zip(db, db_mask))
    seed_mask = _mgf1(masked_db, h_len, hashlib.sha256)
    masked_seed = bytes(a ^ b for a, b in zip(seed, seed_mask))
    em = b"\x00" + masked_seed + masked_db

    c_int = pow(int.from_bytes(em, "big"), e, n)
    return base64.b64encode(c_int.to_bytes(k, "big")).decode("ascii")


_LINK_JSON_CONTEXT_FIELDS = frozenset({
    "product_enter_context", "page_source_info", "entrance_info", "experiment",
    "post_order_schema_context",
})
_LINK_TEXT_CONTEXT_FIELDS = frozenset({
    "bcm_chain", "kol_id", "source_page_type", "enter_from_info", "previous_page",
})


def _resolve_tokopedia_slug_pid(path: str, proxy_url: Optional[str]) -> str:
    patterns = (r'"ttsPID"\s*:\s*"(\d{15,22})"', r'"productID"\s*:\s*"(\d{8,22})"', r'"product_id"\s*:\s*"?(\d{8,22})"?')
    try:
        from curl_cffi import requests as cffi_requests
    except Exception:
        return ""
    proxy_opts = [{"http": proxy_url, "https": proxy_url}, None] if proxy_url else [None]
    for proxies in proxy_opts:
        for host in ("m.tokopedia.com", "www.tokopedia.com"):
            try:
                resp = cffi_requests.get(
                    f"https://{host}{path}",
                    impersonate="chrome124",
                    proxies=proxies,
                    headers={"Accept": "text/html", "Accept-Language": "id-ID,id;q=0.9"},
                    timeout=15,
                )
                html = resp.text or ""
            except Exception:
                continue
            for pat in patterns:
                m = re.search(pat, html)
                if m:
                    return m.group(1)
    return ""


def parse_product_link_details(
    link_or_id: str,
    resolve_redirect: bool = False,
    proxy_url: Optional[str] = None,
) -> tuple[str, str, str, dict[str, Any]]:
    s = link_or_id.strip()
    target = s
    short_hosts = ("vt.tokopedia.com", "vt.tiktok.com", "tk.tokopedia.com", "tokopedia.link")
    if not s.isdigit() and resolve_redirect and any(h in s for h in short_hosts):
        opener = sys.modules[__package__].build_opener(proxy_url)
        req = urllib.request.Request(s, headers={"User-Agent": "Mozilla/5.0"}, method="HEAD")
        for attempt in range(3):
            try:
                with opener.open(req, timeout=15) as resp:
                    target = resp.geturl()
                break
            except (urllib.error.URLError, TimeoutError, OSError):
                if attempt == 2:
                    break
                time.sleep(0.8 * (attempt + 1))

    parts = urllib.parse.urlsplit(target)
    qs = urllib.parse.parse_qs(parts.query)
    if s.isdigit():
        pid, sku = s, ""
    else:
        pid = next((qs[key][0] for key in ("product_id", "item_id", "id") if key in qs and qs[key][0].isdigit()), "")
        sku = next((qs[key][0] for key in ("sku_id", "selected_sku_id") if key in qs and qs[key][0].isdigit()), "")
        if not pid:
            path_nums = re.findall(r"(?<!\d)(\d{15,22})(?!\d)", parts.path)
            if path_nums:
                pid = path_nums[-1]
        if not pid and resolve_redirect and "tokopedia.com" in parts.netloc.lower() and parts.path.strip("/"):
            pid = _resolve_tokopedia_slug_pid(parts.path, proxy_url)
        if not pid:
            nums = re.findall(r"\b(\d{15,22})\b", target)
            if nums:
                pid = nums[0]
                if len(nums) > 1 and not sku:
                    sku = nums[1]
    if not pid:
        raise ValueError(f"Could not extract product_id from: {link_or_id}")

    context: dict[str, Any] = {}
    for key in _LINK_JSON_CONTEXT_FIELDS:
        if key not in qs or not qs[key][0]:
            continue
        raw_value = qs[key][0]
        try:
            decoded = json.loads(raw_value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Parameter konteks {key} bukan JSON valid.") from exc
        context[key] = decoded if key in {"product_enter_context", "experiment", "post_order_schema_context"} else raw_value
    for key in _LINK_TEXT_CONTEXT_FIELDS:
        if key in qs and qs[key][0]:
            context[key] = qs[key][0]
    context.update({
        "product_id": pid,
        "source_url": target,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    })
    return pid, sku, target, context


def parse_product_link(link_or_id: str, resolve_redirect: bool = False, proxy_url: Optional[str] = None) -> tuple[str, str]:
    pid, sku, _, _ = parse_product_link_details(link_or_id, resolve_redirect=resolve_redirect, proxy_url=proxy_url)
    return pid, sku


