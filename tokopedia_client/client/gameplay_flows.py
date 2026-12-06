"""Seasonal gameplay (Parade Traktiran) flow mixin."""

from __future__ import annotations

import json
from typing import Any

from ..flows import (
    DEFAULT_REGIS_VOUCHER_TYPE_ID,
    build_claim_incentive_payload,
    build_seasonal_gameplay_claim_visit_payload,
    build_seasonal_gameplay_landing_payload,
    build_seasonal_gameplay_prize_payload,
    parse_seasonal_gameplay_landing,
)
from .core import FlowStepError

class GameplayFlowsMixin:
    def claim_incentive(
        self,
        voucher_type_ids: str = DEFAULT_REGIS_VOUCHER_TYPE_ID,
        live: bool = True,
    ) -> dict[str, Any]:
        url = self.build_url("https://oec16-normal-alisg.tokopediax.com/api/v1/ttec/ug_guide/claim_incentive")
        body = build_claim_incentive_payload(voucher_type_ids=voucher_type_ids)
        rc, txt = self.dispatch("gameplay", "claim_incentive", "POST", url, body=body, live=live, quiet=True, max_retries=1)
        if not live:
            return {"dry_run": True, "rc": rc, "voucher_type_ids": voucher_type_ids}
        if rc or not txt:
            raise FlowStepError("[gameplay/claim_incentive] Gagal klaim voucher.")
        try:
            obj = json.loads(txt)
        except (TypeError, ValueError) as exc:
            raise FlowStepError("[gameplay/claim_incentive] Respons JSON tidak valid.") from exc
        if obj.get("code") != 0:
            raise FlowStepError(f"[gameplay/claim_incentive] code={obj.get('code')} {obj.get('message') or ''}")
        v_info = ((obj.get("data") or {}).get("voucher_info")) or {}
        succeed = v_info.get("succeed_vouchers") or {}
        failed = v_info.get("failed_vouchers") or v_info.get("fail_vouchers") or {}
        claimed_ids = [str((v or {}).get("voucher_id") or "") for v in succeed.values() if (v or {}).get("voucher_id")]
        if not claimed_ids:
            reasons = [
                str((v or {}).get("reason") or (v or {}).get("message") or (v or {}).get("err_msg") or "klaim ditolak")
                for v in (failed.values() if isinstance(failed, dict) else ())
            ]
            detail = "; ".join(dict.fromkeys(r for r in reasons if r)) or str(obj.get("message") or "klaim voucher gagal")
            return {
                "ok": False,
                "succeed_vouchers": {},
                "failed_vouchers": {},
                "failed_reasons": reasons,
                "claimed_ids": [],
                "message": str(obj.get("message") or "failed"),
                "detail": detail[:240],
            }
        return {
            "ok": True,
            "voucher_type_ids": voucher_type_ids,
            "succeed_vouchers": succeed,
            "failed_vouchers": {},
            "claimed_ids": claimed_ids,
            "message": str(obj.get("message") or "success"),
            "detail": "",
        }
    def flow_seasonal_gameplay(
        self,
        referral_code: str = "",
        enter_from: str = "mall",
        live: bool = True,
    ) -> dict[str, Any]:
        """Run in-app seasonal_gameplay flow: landing_page -> claim_visit -> popup/prize."""
        base = "https://oec16-normal-alisg.tokopediax.com/api/v1/standalone/mkt_carnival/seasonal_gameplay"
        landing_url = self.build_url(f"{base}/bff/landing_page")
        landing_body = build_seasonal_gameplay_landing_payload(
            enter_from=enter_from,
            referral_code=referral_code,
            read_latest=False,
        )
        rc, landing_txt = self.dispatch("gameplay", "landing_page", "POST", landing_url, body=landing_body, live=live, quiet=True, max_retries=1)
        if not live:
            return {"dry_run": True, "rc": rc}
        if rc or not landing_txt:
            raise FlowStepError("[gameplay/landing_page] Gagal mengambil data game.")
        try:
            state = parse_seasonal_gameplay_landing(landing_txt)
        except (TypeError, ValueError) as exc:
            raise FlowStepError(f"[gameplay/landing_page] {exc}") from exc

        initial_points = state["points"]
        checkin_day = state["active_checkin_day"]
        checkin_reward_points = 0
        checkin_message = ""

        if checkin_day is not None:
            visit_url = self.build_url(f"{base}/popup/claim_visit")
            visit_body = build_seasonal_gameplay_claim_visit_payload(checkin_day)
            rc_v, visit_txt = self.dispatch("gameplay", "claim_visit", "POST", visit_url, body=visit_body, live=True, quiet=True)
            if rc_v or not visit_txt:
                raise FlowStepError(f"[gameplay/claim_visit] Gagal klaim check-in hari ke-{checkin_day}.")
            try:
                v_obj = json.loads(visit_txt)
            except (TypeError, ValueError) as exc:
                raise FlowStepError("[gameplay/claim_visit] Respons JSON tidak valid.") from exc
            v_data = v_obj.get("data") or {}
            if v_obj.get("code") != 0 or v_data.get("code") != 0:
                raise FlowStepError(f"[gameplay/claim_visit] {v_data.get('message') or v_obj.get('message') or 'klaim gagal'}")
            checkin_reward_points = int(v_data.get("reward_points") or 0)
            checkin_message = str(((v_data.get("toaster") or {}).get("message")) or v_data.get("message") or "")

            refresh_url = self.build_url(f"{base}/bff/landing_page")
            refresh_body = build_seasonal_gameplay_landing_payload(
                enter_from=enter_from,
                referral_code=referral_code,
                read_latest=True,
            )
            rc_r, refresh_txt = self.dispatch("gameplay", "landing_refresh", "POST", refresh_url, body=refresh_body, live=True, quiet=True)
            if not rc_r and refresh_txt:
                try:
                    state = parse_seasonal_gameplay_landing(refresh_txt)
                except (TypeError, ValueError):
                    pass

        claimed_milestones: list[int] = []
        claimable = list(state.get("claimable_milestones") or [])
        if claimable:
            prize_url = self.build_url(f"{base}/popup/prize")
            prize_body = build_seasonal_gameplay_prize_payload(claimable)
            rc_p, prize_txt = self.dispatch("gameplay", "popup_prize", "POST", prize_url, body=prize_body, live=True, quiet=True)
            if rc_p or not prize_txt:
                raise FlowStepError(f"[gameplay/popup_prize] Gagal klaim milestone {claimable}.")
            try:
                p_obj = json.loads(prize_txt)
            except (TypeError, ValueError) as exc:
                raise FlowStepError("[gameplay/popup_prize] Respons JSON tidak valid.") from exc
            p_data = p_obj.get("data") or {}
            if p_obj.get("code") != 0 or p_data.get("code") != 0:
                raise FlowStepError(f"[gameplay/popup_prize] {p_data.get('message') or p_obj.get('message') or 'klaim hadiah gagal'}")
            claimed_milestones = claimable

            refresh2_url = self.build_url(f"{base}/bff/landing_page")
            refresh2_body = build_seasonal_gameplay_landing_payload(
                enter_from=enter_from,
                referral_code=referral_code,
                read_latest=True,
            )
            rc_r2, refresh2_txt = self.dispatch("gameplay", "landing_refresh_prize", "POST", refresh2_url, body=refresh2_body, live=True, quiet=True)
            if not rc_r2 and refresh2_txt:
                try:
                    state = parse_seasonal_gameplay_landing(refresh2_txt)
                except (TypeError, ValueError):
                    pass

        return {
            "title": state["title"],
            "initial_points": initial_points,
            "final_points": state["points"],
            "checkin_day": checkin_day,
            "checkin_reward_points": checkin_reward_points,
            "checkin_message": checkin_message,
            "claimed_milestones": claimed_milestones,
            "milestones": state["milestones"],
        }
