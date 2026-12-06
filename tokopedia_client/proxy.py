"""Universal proxy parser and HTTP/HTTPS/SOCKS5 transport opener."""

from __future__ import annotations

import http.client
import re
import secrets
import socket
import ssl
import struct
import urllib.parse
import urllib.request
from typing import Optional


def _is_host_port(val: str) -> bool:
    if val.startswith("[") and "]:" in val:
        return val.rsplit(":", 1)[1].isdigit()
    p = val.split(":")
    return len(p) == 2 and p[1].isdigit() and ("." in p[0] or p[0] == "localhost")


_USERINFO_SAFE = ";-_.~"


def assign_sticky_sid(proxy_url: str, refresh: bool = False) -> str:
    """Attach or rotate a GhostProxies sticky -sid- per account when applicable."""
    if not proxy_url or "gate.ghostproxies.net" not in proxy_url:
        return proxy_url
    parsed = urllib.parse.urlsplit(proxy_url)
    if not parsed.username or "ghostproxies.net" not in (parsed.hostname or ""):
        return proxy_url
    user = parsed.username
    if "-sid-" in user:
        if not refresh:
            return proxy_url
        user = re.sub(r"-sid-[0-9A-Za-z_]+$", "", user)
    sid = secrets.randbelow(90000000) + 10000000
    pwd = f":{parsed.password}" if parsed.password is not None else ""
    netloc = f"{user}-sid-{sid}{pwd}@{parsed.hostname}" + (f":{parsed.port}" if parsed.port else "")
    return urllib.parse.urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment))


def normalize_proxy(raw: Optional[str]) -> Optional[str]:
    if raw is None:
        return None
    s = raw.strip()
    if not s or s.lower() in ("none", "off", "direct", "null", "-"):
        return None

    scheme = "http"
    rest = s
    if "://" in s:
        scheme_part, rest = s.split("://", 1)
        scheme = scheme_part.strip().lower()
        if scheme not in ("http", "https", "socks4", "socks5", "socks5h"):
            raise ValueError(f"Unsupported proxy scheme: {scheme}")

    rest = rest.strip().rstrip("/")

    cparts = rest.split(":", 3)
    if len(cparts) == 4 and cparts[1].isdigit() and "@" not in cparts[0] and not rest.startswith("["):
        host, port, user, pwd = cparts
        return f"{scheme}://{urllib.parse.quote(user, safe=_USERINFO_SAFE)}:{urllib.parse.quote(pwd, safe=_USERINFO_SAFE)}@{host}:{port}"

    if "@" in rest:
        left, right = rest.rsplit("@", 1)
        if _is_host_port(left) and not _is_host_port(right):
            host_port, auth = left, right
        else:
            auth, host_port = left, right
        if ":" in auth:
            user, pwd = auth.split(":", 1)
            return f"{scheme}://{urllib.parse.quote(user, safe=_USERINFO_SAFE)}:{urllib.parse.quote(pwd, safe=_USERINFO_SAFE)}@{host_port}"
        return f"{scheme}://{urllib.parse.quote(auth, safe=_USERINFO_SAFE)}@{host_port}"

    if rest.startswith("["):
        return f"{scheme}://{rest}"

    parts = rest.split(":")
    if len(parts) == 2 and parts[1].isdigit():
        return f"{scheme}://{parts[0]}:{parts[1]}"
    if len(parts) == 4 and parts[3].isdigit():
        user, pwd, host, port = parts
        return f"{scheme}://{urllib.parse.quote(user, safe=_USERINFO_SAFE)}:{urllib.parse.quote(pwd, safe=_USERINFO_SAFE)}@{host}:{port}"

    raise ValueError(f"Unrecognized proxy format: {raw}")


def _socks5_connect(
    proxy_host: str,
    proxy_port: int,
    target_host: str,
    target_port: int,
    user: Optional[str],
    pwd: Optional[str],
    timeout: float,
) -> socket.socket:
    sock = socket.create_connection((proxy_host, proxy_port), timeout=timeout)
    methods = b"\x00\x02" if (user is not None and pwd is not None) else b"\x00"
    sock.sendall(struct.pack("!BB", 5, len(methods)) + methods)
    resp = sock.recv(2)
    if len(resp) < 2 or resp[0] != 5:
        sock.close()
        raise OSError("Invalid SOCKS5 greeting response")
    if resp[1] == 2:
        ub = (user or "").encode("utf-8")
        pb = (pwd or "").encode("utf-8")
        sock.sendall(struct.pack("!BB", 1, len(ub)) + ub + struct.pack("!B", len(pb)) + pb)
        auth_resp = sock.recv(2)
        if len(auth_resp) < 2 or auth_resp[1] != 0:
            sock.close()
            raise OSError("SOCKS5 authentication failed")
    elif resp[1] != 0:
        sock.close()
        raise OSError(f"SOCKS5 unsupported auth method: {resp[1]}")

    hb = target_host.encode("idna")
    sock.sendall(struct.pack("!BBBB", 5, 1, 0, 3) + struct.pack("!B", len(hb)) + hb + struct.pack("!H", target_port))
    hdr = sock.recv(4)
    if len(hdr) < 4 or hdr[1] != 0:
        sock.close()
        raise OSError(f"SOCKS5 connect failed (rep={hdr[1] if len(hdr) >= 2 else '?'})")
    atyp = hdr[3]
    if atyp == 1:
        sock.recv(6)
    elif atyp == 3:
        ln = sock.recv(1)[0]
        sock.recv(ln + 2)
    elif atyp == 4:
        sock.recv(18)
    return sock


def _make_socks_handlers(proxy_url: str) -> tuple[type, type]:
    pu = urllib.parse.urlsplit(proxy_url)
    p_host = pu.hostname or ""
    p_port = pu.port or 1080
    p_user = urllib.parse.unquote(pu.username) if pu.username is not None else None
    p_pwd = urllib.parse.unquote(pu.password) if pu.password is not None else None

    class SocksHTTPConnection(http.client.HTTPConnection):
        def connect(self) -> None:
            self.sock = _socks5_connect(p_host, p_port, self.host, self.port, p_user, p_pwd, self.timeout or 20)

    class SocksHTTPSConnection(http.client.HTTPSConnection):
        def connect(self) -> None:
            raw_sock = _socks5_connect(p_host, p_port, self.host, self.port, p_user, p_pwd, self.timeout or 20)
            ctx = self._context if hasattr(self, "_context") else ssl.create_default_context()
            self.sock = ctx.wrap_socket(raw_sock, server_hostname=self.host)

    class SocksHTTPHandler(urllib.request.HTTPHandler):
        def http_open(self, req: urllib.request.Request):
            return self.do_open(SocksHTTPConnection, req)

    class SocksHTTPSHandler(urllib.request.HTTPSHandler):
        def https_open(self, req: urllib.request.Request):
            return self.do_open(SocksHTTPSConnection, req, context=self._context)

    return SocksHTTPHandler, SocksHTTPSHandler


def build_opener(proxy_url: Optional[str]) -> urllib.request.OpenerDirector:
    norm = normalize_proxy(proxy_url)
    if not norm:
        return urllib.request.build_opener()
    scheme = urllib.parse.urlsplit(norm).scheme
    if scheme in ("socks5", "socks5h", "socks4"):
        h_http, h_https = _make_socks_handlers(norm)
        return urllib.request.build_opener(h_http(), h_https())
    return urllib.request.build_opener(urllib.request.ProxyHandler({"http": norm, "https": norm}))


def mask_proxy(proxy_url: Optional[str]) -> str:
    if not proxy_url:
        return "-"
    pu = urllib.parse.urlsplit(proxy_url)
    if pu.username or pu.password:
        return f"{pu.scheme}://{pu.username or ''}:***@{pu.hostname}:{pu.port}"
    return proxy_url
