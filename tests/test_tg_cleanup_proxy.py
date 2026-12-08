from __future__ import annotations

import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tokopedia_client.tg import flows as tg_flows
from tokopedia_client.tg.api import ChatState, PROXY_ERR_MSG, is_proxy_error, mask_user_error
from tokopedia_client.tg.cleanup import CLEANUP_DONE_MSG, ChatCleanupTracker, PURGE_INTERVAL_SEC
from tokopedia_client.transport import HttpClient, ProxyError, TransportError


class _PurgeFakeApi:
    def __init__(self) -> None:
        self.deleted_batches: list[tuple[int, list[int]]] = []
        self.sent: list[tuple[int, str, object]] = []
        self.tracker = None
        self._mid = 500

    def delete_msgs(self, chat_id: int, msg_ids: list[int]) -> None:
        clean = sorted({int(m) for m in msg_ids if int(m) > 0})
        self.deleted_batches.append((chat_id, clean))
        if self.tracker is not None:
            self.tracker.untrack_many(chat_id, clean)

    def send(self, chat_id: int, text: str, buttons=None) -> int:
        self._mid += 1
        self.sent.append((chat_id, text, buttons))
        if self.tracker is not None:
            self.tracker.record(chat_id, self._mid)
        return self._mid


class TestCleanupAndProxyMessages(unittest.TestCase):
    def test_24h_purge_deletes_tracked_chats_and_sends_cleanup_done(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_dir = Path(td)
            state_path = db_dir / "_cleanup_state.json"
            tracker = ChatCleanupTracker(state_path, db_dir=db_dir, interval_sec=PURGE_INTERVAL_SEC)
            api = _PurgeFakeApi()
            api.tracker = tracker

            tracker.record(1001, 11)
            tracker.record(1001, 12)
            tracker.record(2002, 21)

            st_busy = ChatState(chat_id=2002, busy=True)
            st_busy.begin_wait("otp")
            st_idle = ChatState(chat_id=1001)
            st_idle.temp["panel_msg_id"] = 15
            states = {1001: st_idle, 2002: st_busy}

            t0 = tracker._state["last_purge_at"]
            self.assertEqual(tracker.run_tick(api, states, now=t0 + 100), 0)

            purged_now = tracker.run_tick(api, states, now=t0 + PURGE_INTERVAL_SEC + 1)
            self.assertEqual(purged_now, 2)
            self.assertEqual(api.deleted_batches[0], (1001, [11, 12, 15]))
            self.assertEqual(api.deleted_batches[1], (2002, [21]))
            self.assertFalse(st_busy.busy)
            self.assertEqual(st_busy.session_gen, 1)
            self.assertEqual(st_busy.wait_result, "__PURGE__")
            self.assertEqual(len(api.sent), 2)
            self.assertIn("CLEAN UP DONE", api.sent[0][1])
            self.assertEqual(api.sent[0][1], CLEANUP_DONE_MSG)
            self.assertEqual(api.sent[1][1], CLEANUP_DONE_MSG)

            # Restart reloads tracked IDs including CLEAN UP DONE message
            reloaded = ChatCleanupTracker(state_path, db_dir=db_dir, interval_sec=PURGE_INTERVAL_SEC)
            self.assertEqual(len(reloaded._state["chats"]["1001"]), 1)
            self.assertEqual(len(reloaded._state["chats"]["2002"]), 1)

    def test_proxy_errors_prompt_user_to_set_own_proxy(self) -> None:
        self.assertTrue(is_proxy_error(ProxyError("bad proxy")))
        self.assertTrue(is_proxy_error(RuntimeError("Tunnel connection failed: 407 Proxy Authentication Required")))
        self.assertFalse(is_proxy_error(TransportError("HTTP GET https://x failed via proxy=-: timed out")))

        self.assertEqual(mask_user_error(ProxyError("timeout")), PROXY_ERR_MSG)
        self.assertIn("pasang proxy sendiri", mask_user_error(ProxyError("407")).lower())

        hc = HttpClient(proxy_url="http://u:p@127.0.0.1:8080", max_retries=0)
        with mock.patch.object(hc.opener, "open", side_effect=OSError("proxy refused")):
            with self.assertRaises(ProxyError):
                hc.request("GET", "https://example.test/", {})

    def test_device_setup_queue_caps_parallel_workers_and_releases(self) -> None:
        active = 0
        peak = 0
        lock = threading.Lock()
        orig_sem = tg_flows._DEVICE_SEM
        orig_max = tg_flows._MAX_DEVICE_WORKERS
        tg_flows._DEVICE_SEM = threading.BoundedSemaphore(2)
        tg_flows._MAX_DEVICE_WORKERS = 2

        def _fake_setup(store, sess_name, email=""):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.08)
            with lock:
                active -= 1
            return mock.Mock()

        class _Api:
            def edit(self, cid, mid, txt, btns=None):
                return mid or 1
            def send(self, cid, txt, btns=None):
                return 1

        try:
            with mock.patch.object(tg_flows, "_setup_clean_device_for_account", side_effect=_fake_setup):
                threads = [
                    threading.Thread(
                        target=tg_flows._setup_device_queued,
                        args=(_Api(), mock.Mock(), ChatState(chat_id=i), f"s{i}", f"u{i}@x.com", "init"),
                    )
                    for i in range(5)
                ]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join(timeout=3)
            self.assertLessEqual(peak, 2)
            self.assertEqual(active, 0)
            self.assertTrue(tg_flows._DEVICE_SEM.acquire(blocking=False))
            tg_flows._DEVICE_SEM.release()
        finally:
            tg_flows._DEVICE_SEM = orig_sem
            tg_flows._MAX_DEVICE_WORKERS = orig_max

    def test_purged_worker_unblocks_and_exits_silently(self) -> None:
        from tokopedia_client.storage import SessionStore

        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "purge.db"
            store = SessionStore(db)
            st = ChatState(chat_id=909)
            done = threading.Event()
            sent_after_purge: list[str] = []

            class _Api:
                def send(self, _cid, txt, _btns=None):
                    sent_after_purge.append(txt)
                    return 1

                def edit(self, _cid, mid, txt, _btns=None):
                    sent_after_purge.append(txt)
                    return mid or 1

            def _worker(api, _wstore, worker_st) -> None:
                try:
                    tg_flows._wait_for_choice(api, worker_st, "otp", "OTP?", [[("Batal", "flow:cancel")]])
                finally:
                    done.set()

            try:
                tg_flows.start_worker(_Api(), store, st, _worker)
                for _ in range(100):
                    if st.wait_event is not None:
                        break
                    time.sleep(0.01)
                self.assertIsNotNone(st.wait_event)
                sent_after_purge.clear()
                st.force_reset_for_purge()
                self.assertTrue(done.wait(timeout=2))
                self.assertEqual(sent_after_purge, [])
                self.assertFalse(st.busy)
            finally:
                store.conn.close()


if __name__ == "__main__":
    unittest.main()
