"""24-hour Telegram chat cleanup tracker and auto-purge scheduler."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Optional

from .api import ChatState, TgApi

PURGE_INTERVAL_SEC = 86400
CLEANUP_DONE_MSG = "🧹 <b>CLEAN UP DONE</b>\n<i>Semua riwayat chat dibersihkan otomatis setiap 24 jam.</i>"


class ChatCleanupTracker:
    """Persistently track observed chat/message IDs and purge idle chats every 24 hours."""

    def __init__(self, state_path: Path, db_dir: Optional[Path] = None, interval_sec: int = PURGE_INTERVAL_SEC) -> None:
        self.state_path = state_path
        self.db_dir = db_dir or state_path.parent
        self.interval_sec = int(interval_sec)
        self._lock = threading.Lock()
        self._state = self._load()

    def _load(self) -> dict[str, Any]:
        if self.state_path.exists():
            try:
                data = json.loads(self.state_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    data.setdefault("last_purge_at", time.time())
                    data.setdefault("chats", {})
                    data.setdefault("pending", [])
                    return data
            except (OSError, ValueError):
                pass
        state = {"last_purge_at": time.time(), "chats": {}, "pending": []}
        self._write(state)
        return state

    def _write(self, state: Optional[dict[str, Any]] = None) -> None:
        data = state if state is not None else self._state
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
        tmp.replace(self.state_path)

    def record(self, chat_id: int, msg_id: int) -> None:
        if chat_id == 0 or msg_id <= 0:
            return
        with self._lock:
            key = str(chat_id)
            msgs: list[int] = list(self._state["chats"].get(key) or [])
            if msg_id not in msgs:
                msgs.append(msg_id)
                self._state["chats"][key] = msgs[-1000:]
                self._write()

    def untrack(self, chat_id: int, msg_id: int) -> None:
        self.untrack_many(chat_id, [msg_id])

    def untrack_many(self, chat_id: int, msg_ids: list[int]) -> None:
        drop = set(int(m) for m in msg_ids)
        if not drop:
            return
        with self._lock:
            key = str(chat_id)
            msgs = self._state["chats"].get(key)
            if not msgs:
                return
            self._state["chats"][key] = [m for m in msgs if m not in drop]
            self._write()

    def _known_chat_ids(self) -> list[int]:
        ids = {int(k) for k in self._state["chats"].keys() if str(k).lstrip("-").isdigit()}
        if self.db_dir.exists():
            for p in self.db_dir.glob("*.db"):
                if p.stem.lstrip("-").isdigit():
                    ids.add(int(p.stem))
        return sorted(ids)

    def run_tick(self, api: TgApi, states: dict[int, ChatState], now: Optional[float] = None) -> int:
        cur = float(now if now is not None else time.time())
        with self._lock:
            if cur - float(self._state.get("last_purge_at") or 0) >= self.interval_sec:
                pending = set(int(x) for x in (self._state.get("pending") or []))
                pending.update(self._known_chat_ids())
                self._state["pending"] = sorted(pending)
                self._state["last_purge_at"] = cur
                self._write()
            pending_list = [int(x) for x in (self._state.get("pending") or [])]

        purged = 0
        for cid in pending_list:
            st = states.get(cid)
            if st is not None and (st.busy or st.wait_event is not None or bool(st.awaiting_text)):
                continue
            with self._lock:
                msg_ids = list(self._state["chats"].get(str(cid)) or [])
            if st is not None:
                for extra_key in ("panel_msg_id", "wizard_msg_id"):
                    extra = int(st.temp.get(extra_key) or 0)
                    if extra > 0 and extra not in msg_ids:
                        msg_ids.append(extra)
                st.temp["panel_msg_id"] = 0
                st.temp["wizard_msg_id"] = 0
                st.temp["panel_is_photo"] = False
            if msg_ids:
                api.delete_msgs(cid, msg_ids)
            with self._lock:
                self._state["chats"][str(cid)] = []
                self._state["pending"] = [x for x in (self._state.get("pending") or []) if int(x) != cid]
                self._write()
            try:
                done_id = api.send(cid, CLEANUP_DONE_MSG, [[("🏠 Menu Utama", "menu:home")]])
                if st is not None and done_id > 0:
                    st.temp["panel_msg_id"] = done_id
            except Exception as exc:
                print(f"[TG-CLEANUP-WARN] chat={cid}: {exc}", flush=True)
            purged += 1
        return purged
