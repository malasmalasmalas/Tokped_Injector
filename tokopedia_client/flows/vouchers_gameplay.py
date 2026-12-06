"""Voucher formatting, seasonal gameplay, and token-refresh payload builders."""

from __future__ import annotations

import json
import textwrap
import time
from datetime import datetime, timezone
from typing import Any, Optional

def _fmt_expiry(v: dict[str, Any]) -> str:
    vt = (v.get("valid_time_text") or "").strip()
    if vt:
        return vt
    end_ts = v.get("usable_end_time") or 0
    try:
        end_i = int(end_ts)
    except Exception:
        end_i = 0
    if end_i > 0:
        return datetime.fromtimestamp(end_i).strftime("%d %b %Y %H:%M")
    return "Tanpa batas / lihat S&K"


def extract_vouchers(resp_obj: dict[str, Any]) -> list[dict[str, Any]]:
    data = resp_obj.get("data") or {}
    raw_list: list[dict[str, Any]] = []
    if isinstance(data.get("vouchers"), list):
        raw_list.extend(data["vouchers"])
    for sec in data.get("sections") or []:
        for it in sec.get("items") or []:
            if isinstance(it, dict) and isinstance(it.get("voucher"), dict):
                raw_list.append(it["voucher"])

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for v in raw_list:
        vid = str(v.get("voucher_id") or "")
        if not vid or vid in seen:
            continue
        seen.add(vid)
        nama = (v.get("benefit_text") or v.get("discount_text") or v.get("cost_type_text") or "Voucher").replace("\n", " ").strip()
        detail = " | ".join(p for p in [
            (v.get("threshold_text") or "").strip(),
            (v.get("scope_text") or "").strip(),
            (v.get("use_limit_text") or "").strip(),
        ] if p) or "-"
        out.append({
            "voucher_id": vid,
            "voucher_type_id": str(v.get("voucher_type_id") or ""),
            "claim_user_type": v.get("claim_user_type"),
            "cost_type": v.get("cost_type"),
            "nama": nama,
            "detail": detail,
            "exp": _fmt_expiry(v),
            "jenis": (v.get("cost_type_raw_text") or v.get("cost_type_text") or "-").replace("\n", " ").strip(),
            "status": (v.get("status_text") or v.get("button_text") or ("Dapat dipilih" if v.get("selectable", True) else "Tidak dapat dipilih")).strip(),
            "selectable": bool(v.get("selectable", True)),
        })
    return out


def format_voucher_grid_2x2(vouchers: list[dict[str, Any]], col_width: int = 70) -> str:
    if not vouchers:
        return "  (Tidak ada voucher tersedia)"
    width = max(54, col_width)
    inner = width - 2
    lines: list[str] = []
    for i, voucher in enumerate(vouchers, 1):
        lines.append(f"+ VOUCHER {i} ".ljust(width - 1, "-") + "+")
        rows = (
            ("Nama", voucher.get("nama") or "-"),
            ("Kode", voucher.get("voucher_id") or "-"),
            ("Type ID", voucher.get("voucher_type_id") or "-"),
            ("Jenis", voucher.get("jenis") or "-"),
            ("Syarat", voucher.get("detail") or "-"),
            ("Berlaku", voucher.get("exp") or "-"),
            ("Status", voucher.get("status") or "-"),
        )
        for label, value in rows:
            prefix = f"{label:<9} "
            available = inner - len(prefix) - 2
            wrapped = textwrap.wrap(str(value), width=available, break_long_words=True, break_on_hyphens=False) or [""]
            for line_index, part in enumerate(wrapped):
                shown_prefix = prefix if line_index == 0 else " " * len(prefix)
                content = shown_prefix + part
                lines.append(f"| {content:<{inner - 2}} |")
        lines.append("+" + "-" * inner + "+")
    return "\n".join(lines)


DEFAULT_REGIS_VOUCHER_TYPE_ID = "7707535787918673671"
DEFAULT_REGIS_VOUCHER_TYPE_IDS: tuple[str, ...] = (
    "7696741362955257607",
    "7707535787918673671",
    "7707537258483861255",
    "7710156085789280007",
)


def build_claim_incentive_payload(
    voucher_type_ids: str = DEFAULT_REGIS_VOUCHER_TYPE_ID,
    benefit_type: int = 18,
    source_type: int = 25,
    component_type: int = 3,
    claim_type: int = 3,
    version: int = 1,
) -> str:
    return json.dumps(
        {
            "benefit_type": int(benefit_type),
            "source_type": int(source_type),
            "component_type": int(component_type),
            "voucher_type_ids": str(voucher_type_ids),
            "claim_type": int(claim_type),
            "version": int(version),
        },
        separators=(",", ":"),
    )


def build_seasonal_gameplay_landing_payload(
    enter_from: str = "mall",
    referral_code: str = "",
    voucher_type_ids: str = "",
    read_latest: bool = False,
    local_ts: Optional[int] = None,
) -> str:
    payload: dict[str, Any] = {
        "request_type": "init_data",
        "page_source": "landingpage",
        "local_ts": int(local_ts if local_ts is not None else time.time()),
        "enter_from": enter_from,
        "referral_code": referral_code,
        "voucher_type_ids": voucher_type_ids,
    }
    if read_latest:
        payload["read_latest"] = True
    return json.dumps(payload, separators=(",", ":"))


def build_seasonal_gameplay_claim_visit_payload(day: int) -> str:
    return json.dumps({"day": int(day)}, separators=(",", ":"))


def build_seasonal_gameplay_prize_payload(milestone_indexes: list[int]) -> str:
    return json.dumps({"milestone_indexes": [int(i) for i in milestone_indexes]}, separators=(",", ":"))


def build_seasonal_gameplay_referral_refresh_payload(points_before: int) -> str:
    return json.dumps({"points_before": int(points_before)}, separators=(",", ":"))


def build_check_and_refresh_token_payload(
    access_token: str,
    refresh_token: str,
    heart_beat: int = 1,
    version: int = 1,
) -> str:
    return json.dumps(
        {
            "access_token": access_token,
            "heart_beat": int(heart_beat),
            "refresh_token": refresh_token,
            "version": int(version),
        },
        separators=(",", ":"),
    )


def parse_seasonal_gameplay_landing(resp_text: str) -> dict[str, Any]:
    """Extract event title, points, active check-in day, and claimable milestones."""
    obj = json.loads(resp_text)
    if obj.get("code") != 0:
        raise ValueError(f"landing_page code={obj.get('code')} message={obj.get('message') or ''}")
    sections = ((obj.get("data") or {}).get("data")) or []
    by_id: dict[str, dict[str, Any]] = {}
    for item in sections:
        fid = (item.get("features") or {}).get("id")
        if fid:
            by_id[str(fid)] = item.get("render_data") or {}

    header_rd = by_id.get("uuid_million_free_order_header_info") or {}
    milestone_rd = by_id.get("uuid_million_free_order_milestone") or {}
    checkin_rd = by_id.get("uuid_million_free_order_checkin") or {}

    try:
        points = int(milestone_rd.get("current_point") or 0)
    except (TypeError, ValueError):
        points = 0

    active_checkin_day: Optional[int] = None
    for item in checkin_rd.get("items") or []:
        if item.get("state") != "active":
            continue
        tracker_raw = item.get("tracker_data")
        if isinstance(tracker_raw, str) and tracker_raw.strip():
            try:
                tracker = json.loads(tracker_raw)
                if tracker.get("task_index") is not None:
                    active_checkin_day = int(tracker["task_index"])
                    break
            except (TypeError, ValueError):
                pass

    milestones_out: list[dict[str, Any]] = []
    claimable_milestones: list[int] = []
    for m in milestone_rd.get("milestones") or []:
        idx = m.get("index")
        state = str(m.get("state") or "")
        title = str(m.get("title") or "").replace("<br/>", " ").strip()
        if idx is not None:
            idx_int = int(idx)
            milestones_out.append({"index": idx_int, "state": state, "title": title})
            if state == "claimable":
                claimable_milestones.append(idx_int)

    return {
        "title": str(header_rd.get("title") or "Seasonal Gameplay"),
        "subtitle": str(header_rd.get("subtitle") or ""),
        "points": points,
        "active_checkin_day": active_checkin_day,
        "claimable_milestones": claimable_milestones,
        "milestones": milestones_out,
    }

