"""
Production HTTP transport with proxy routing, gzip/deflate decompression,
Set-Cookie jar persistence, and transient-error retries.
"""

from __future__ import annotations

import gzip
import logging
import time
import urllib.error
import urllib.request
import zlib
from dataclasses import dataclass
from typing import Any, Optional

from .proxy import build_opener, mask_proxy

log = logging.getLogger("tokopedia_client.transport")
class TransportError(RuntimeError):
    """Raised when no definitive HTTP response was received."""


class ProxyError(TransportError):
    """Raised when the configured proxy fails authentication or tunnel connection."""




@dataclass
class HttpResponse:
    status_code: int
    headers: dict[str, str]
    body_text: str
    raw_bytes: bytes = b""


def _decompress_body(raw: bytes, content_encoding: str) -> str:
    enc = (content_encoding or "").lower().strip()
    if enc == "gzip":
        raw = gzip.decompress(raw)
    elif enc == "deflate":
        try:
            raw = zlib.decompress(raw)
        except zlib.error:
            raw = zlib.decompress(raw, -zlib.MAX_WBITS)
    return raw.decode("utf-8", errors="replace")


def merge_cookies(existing_cookie: str, set_cookie_headers: list[str]) -> str:
    jar: dict[str, str] = {}
    for part in (existing_cookie or "").split(";"):
        part = part.strip()
        if "=" in part:
            k, v = part.split("=", 1)
            jar[k.strip()] = v.strip()
    for sc in set_cookie_headers:
        first = sc.split(";", 1)[0].strip()
        if "=" in first:
            k, v = first.split("=", 1)
            jar[k.strip()] = v.strip()
    return "; ".join(f"{k}={v}" for k, v in jar.items() if k)


class HttpClient:
    def __init__(self, proxy_url: Optional[str] = None, timeout: float = 25.0, max_retries: int = 0) -> None:
        self.proxy_url = proxy_url
        self.timeout = timeout
        self.max_retries = max_retries
        self.opener = build_opener(proxy_url)

    def request(self, method: str, url: str, headers: dict[str, str], body: Optional[bytes | str] = None) -> HttpResponse:
        if body is None:
            data = None
        elif isinstance(body, (bytes, bytearray)):
            data = bytes(body)
        else:
            data = body.encode("utf-8")
        last_err: Optional[Exception] = None

        for attempt in range(self.max_retries + 1):
            req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
            try:
                with self.opener.open(req, timeout=self.timeout) as resp:
                    raw = resp.read()
                    resp_hdrs = {k: v for k, v in resp.headers.items()}
                    set_cookies = resp.headers.get_all("Set-Cookie") or []
                    if set_cookies:
                        resp_hdrs["_set_cookies"] = "\n".join(set_cookies)
                    text = _decompress_body(raw, resp.headers.get("Content-Encoding", ""))
                    return HttpResponse(status_code=resp.status, headers=resp_hdrs, body_text=text, raw_bytes=raw)
            except urllib.error.HTTPError as e:
                raw = e.read()
                resp_hdrs = {k: v for k, v in e.headers.items()} if e.headers else {}
                ce = e.headers.get("Content-Encoding", "") if e.headers else ""
                text = _decompress_body(raw, ce) if raw else ""
                if e.code == 407:
                    raise ProxyError(f"HTTP {method} {url} proxy auth failed (407) via proxy={mask_proxy(self.proxy_url)}") from e
                if e.code >= 500 and attempt < self.max_retries:
                    time.sleep(0.8 * (attempt + 1))
                    continue
                return HttpResponse(status_code=e.code, headers=resp_hdrs, body_text=text)
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                last_err = e
                log.warning("Transport error (%s) attempt %d/%d via proxy=%s: %s", method, attempt + 1, self.max_retries + 1, mask_proxy(self.proxy_url), e)
                if attempt < self.max_retries:
                    time.sleep(0.8 * (attempt + 1))
                    continue
                if self.proxy_url:
                    raise ProxyError(f"HTTP {method} {url} failed via proxy={mask_proxy(self.proxy_url)}: {last_err}") from last_err
                raise TransportError(f"HTTP {method} {url} failed via proxy={mask_proxy(self.proxy_url)}: {last_err}") from last_err

        raise TransportError(f"HTTP {method} {url} failed: {last_err}")
