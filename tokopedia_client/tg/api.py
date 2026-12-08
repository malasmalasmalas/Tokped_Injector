"""Lightweight Telegram Bot API wrapper, HTML helpers, and per-chat interactive state."""

from __future__ import annotations

import html
import json
import json
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import requests

from ..transport import ProxyError


def esc(text: Any) -> str:
    return html.escape(str(text if text is not None else ""))


def kb(rows: list[list[tuple[str, str]]]) -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [{"text": label, "callback_data": data} for label, data in row]
            for row in rows
            if row
        ]
    }


class FlowPurgedError(Exception):
    """Raised silently inside a worker thread when 24h cleanup resets the chat."""


@dataclass
class ChatState:
    chat_id: int
    active_sess: str = "akun_1"
    awaiting_text: str = ""
    temp: dict[str, Any] = field(default_factory=dict)
    busy: bool = False
    wait_event: Optional[threading.Event] = None
    wait_kind: str = ""
    wait_result: Any = None
    session_gen: int = 0

    def begin_wait(self, kind: str) -> threading.Event:
        ev = threading.Event()
        self.wait_kind = kind
        self.wait_result = None
        self.wait_event = ev
        return ev

    def resolve_wait(self, value: Any) -> bool:
        if self.wait_event is None:
            return False
        self.wait_result = value
        self.wait_event.set()
        self.wait_event = None
        self.wait_kind = ""
        return True

    def force_reset_for_purge(self) -> None:
        self.session_gen += 1
        self.awaiting_text = ""
        self.busy = False
        self.temp["panel_msg_id"] = 0
        self.temp["wizard_msg_id"] = 0
        self.temp["panel_is_photo"] = False
        self.resolve_wait("__PURGE__")


class TgApi:
    def __init__(self, token: str, tracker: Any = None) -> None:
        self.base = f"https://api.telegram.org/bot{token.strip()}"
        self._tls = threading.local()
        self.tracker = tracker

    @property
    def http(self) -> requests.Session:
        sess = getattr(self._tls, "http", None)
        if sess is None:
            sess = requests.Session()
            self._tls.http = sess
        return sess

    def call(self, method: str, payload: Optional[dict[str, Any]] = None, timeout: int = 35) -> dict[str, Any]:
        resp = self.http.post(f"{self.base}/{method}", json=payload or {}, timeout=timeout)
        data = resp.json()
        if not data.get("ok"):
            raise RuntimeError(f"Telegram API {method} error: {data.get('description') or data}")
        return data

    def get_updates(self, offset: int, timeout: int = 25) -> list[dict[str, Any]]:
        data = self.call("getUpdates", {"offset": offset, "timeout": timeout, "allowed_updates": ["message", "callback_query"]}, timeout=timeout + 10)
        return list(data.get("result") or [])

    def send(self, chat_id: int, text: str, buttons: Optional[list[list[tuple[str, str]]]] = None) -> int:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": text[:4090], "parse_mode": "HTML"}
        if buttons:
            payload["reply_markup"] = kb(buttons)
        res = self.call("sendMessage", payload)
        mid = int((res.get("result") or {}).get("message_id") or 0)
        if mid > 0 and self.tracker is not None:
            self.tracker.record(chat_id, mid)
        return mid

    def edit(self, chat_id: int, msg_id: int, text: str, buttons: Optional[list[list[tuple[str, str]]]] = None) -> int:
        payload: dict[str, Any] = {"chat_id": chat_id, "message_id": msg_id, "text": text[:4090], "parse_mode": "HTML"}
        if buttons:
            payload["reply_markup"] = kb(buttons)
        try:
            self.call("editMessageText", payload)
            return msg_id
        except Exception as exc:
            if "message is not modified" in str(exc).lower():
                return msg_id
            self.delete_msg(chat_id, msg_id)
            return self.send(chat_id, text, buttons=buttons)

    def send_photo(self, chat_id: int, photo_path: Path, caption: str, buttons: Optional[list[list[tuple[str, str]]]] = None) -> int:
        data: dict[str, Any] = {"chat_id": str(chat_id), "caption": caption[:1020], "parse_mode": "HTML"}
        if buttons:
            data["reply_markup"] = json.dumps(kb(buttons))
        with photo_path.open("rb") as fh:
            resp = self.http.post(f"{self.base}/sendPhoto", data=data, files={"photo": fh}, timeout=35)
        res = resp.json()
        if not res.get("ok"):
            raise RuntimeError(f"Telegram API sendPhoto error: {res.get('description') or res}")
        mid = int((res.get("result") or {}).get("message_id") or 0)
        if mid > 0 and self.tracker is not None:
            self.tracker.record(chat_id, mid)
        return mid

    def edit_caption(self, chat_id: int, msg_id: int, photo_path: Path, caption: str, buttons: Optional[list[list[tuple[str, str]]]] = None) -> int:
        payload: dict[str, Any] = {"chat_id": chat_id, "message_id": msg_id, "caption": caption[:1020], "parse_mode": "HTML"}
        if buttons:
            payload["reply_markup"] = kb(buttons)
        try:
            self.call("editMessageCaption", payload)
            return msg_id
        except Exception as exc:
            if "message is not modified" in str(exc).lower():
                return msg_id
            self.delete_msg(chat_id, msg_id)
            return self.send_photo(chat_id, photo_path, caption, buttons=buttons)

    def answer_cb(self, cb_id: str, text: str = "") -> None:
        try:
            self.call("answerCallbackQuery", {"callback_query_id": cb_id, "text": text[:180]})
        except Exception:
            pass

    def delete_msg(self, chat_id: int, msg_id: int) -> None:
        if not msg_id:
            return
        try:
            self.call("deleteMessage", {"chat_id": chat_id, "message_id": msg_id})
        except Exception:
            pass
        if self.tracker is not None:
            self.tracker.untrack(chat_id, msg_id)

    def delete_msgs(self, chat_id: int, msg_ids: list[int]) -> None:
        clean_ids = sorted({int(m) for m in msg_ids if int(m) > 0})
        if not clean_ids:
            return
        for i in range(0, len(clean_ids), 100):
            chunk = clean_ids[i : i + 100]
            try:
                self.call("deleteMessages", {"chat_id": chat_id, "message_ids": chunk})
            except Exception:
                for mid in chunk:
                    self.delete_msg(chat_id, mid)
        if self.tracker is not None:
            self.tracker.untrack_many(chat_id, clean_ids)


BUSY_MSG = "⏳ <b>Sedang memproses...</b>\n<i>Mohon tunggu, jangan chat/spam klik.</i>"


PROXY_ERR_MSG = "🌐 Proxy error atau gagal terhubung. Silakan pasang proxy sendiri di menu Pengaturan -> Set Proxy."


def is_proxy_error(exc: Exception) -> bool:
    if isinstance(exc, ProxyError):
        return True
    low = str(exc).lower()
    if any(k in low for k in ("407", "proxy auth", "tunnel connection failed", "socks5", "socks4")):
        return True
    return "proxy" in low and "proxy=-" not in low


def mask_user_error(exc: Exception) -> str:
    """Convert raw internal/API errors into safe, user-friendly Indonesian messages."""
    if is_proxy_error(exc):
        return PROXY_ERR_MSG
    low = str(exc).lower()
    if "dibatalkan" in low:
        return "ℹ️ Proses dibatalkan."
    if "kata sandi salah" in low or "password salah" in low or "wrong password" in low:
        return "❌ Email atau kata sandi salah."
    if "otp" in low and any(k in low for k in ("salah", "invalid", "expired", "kedaluwarsa", "tidak valid", "gagal")):
        return "❌ Kode OTP salah atau sudah kedaluwarsa."
    if "sudah terdaftar" in low:
        return "ℹ️ Email sudah terdaftar. Silakan gunakan menu Login."
    if "email" in low and "tidak valid" in low:
        return "❌ Format email atau password tidak valid."
    if "10007120" in low or "promo tidak berlaku" in low or ("voucher" in low and "tidak" in low):
        return "⚠️ Promo/voucher tidak berlaku untuk produk atau akun ini."
    if "stok" in low or "habis" in low or "out of stock" in low or "insufficient" in low:
        return "⚠️ Stok produk habis atau tidak mencukupi."
    if "harga" in low or "price" in low:
        return "⚠️ Harga atau rincian ongkir berubah. Silakan ulangi checkout."
    if "alamat" in low or "kurir" in low or "shipping" in low:
        return "⚠️ Alamat atau kurir tidak mendukung pengiriman produk ini."
    if "limit" in low or "maksimal" in low or "quota" in low or "terbatas" in low:
        return "⚠️ Batas pembelian produk atau promo sudah tercapai."
    if "pembayaran" in low or "payment" in low:
        return "⚠️ Metode pembayaran tidak tersedia untuk order ini."
    if any(k in low for k in ("timeout", "timed out", "connection", "ssl", "eof")):
        return "🌐 Koneksi ke server bermasalah. Silakan coba lagi."
    raw = str(exc)
    if "api error code=" in low and ":" in raw:
        msg = raw.split(":", 1)[1].strip()
        if msg and "{" not in msg and "http" not in msg.lower():
            return f"⚠️ Ditolak server: {msg[:160]}"
    return "⚠️ Terjadi kendala pada sistem. Silakan coba lagi nanti."
