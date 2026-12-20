"""Morning Radar: which VPBank customers should the RM call today?

Deterministic scan of the whole VPBank portfolio with the same forecast, safety buffer and
repayment-capacity rules as the case page. It uses only data VPBank already holds on its own
customers (account flows and the weekly forecast). It does not look at CIC and does not pick a
product: both need the customer's consent, so they stay behind the consent step of each case.
No language model is involved here. The portfolio assistant (wcf/agent/portfolio.py) may list several
customers in one prompt, but only by code with these same figures: no names, no CIC, no product.
"""
from functools import lru_cache

from .capacity import is_structural_loss, repayment_capacity
from .data import repo as default_repo
from .fmt import vnd
from .forecast import cash_position, week_dates
from .params import P
from .privacy import alias
from .segment import is_focus

GROUPS = {
    "goi_ngay": ("Call today", "Balance falls below the safety buffer within 2 weeks"),
    "hen_lich": ("Book a meeting", "Short of cash in weeks 3-8; there is time to find a cheaper option"),
    "xac_minh": ("Verify first", "Profit does not cover interest, or the gap comes from operating losses: do not offer a loan"),
    "theo_doi": ("Monitor", "Short of cash after week 8"),
    "khong_can": ("No funding need", "Forecast stays above the safety buffer"),
}


def _reason(case, pos, cap, structural):
    if structural:
        return "Selling at a loss: discuss prices and costs first, do not offer a loan yet"
    if cap["level"] == "khong_du":
        if cap["ebitda_12m"] < 0:
            return "Loss-making over 12 months while paying interest: ask how the customer will repay"
        return f"EBITDA covers interest only {cap['cover']:.2f}x: ask how the customer will repay"
    if pos["need"] == 0:
        return "Balance always above the safety buffer"
    day = f"{week_dates(pos['min_week'])[0]:%d/%m}"
    low = f"Short by up to {vnd(-pos['min_balance'])} in the week from {day}" if pos["min_balance"] < 0 else f"Only {vnd(pos['min_balance'])} left in the week from {day}"
    return low + (f", back to enough cash by {week_dates(pos['recovery_week'])[0]:%d/%m/%Y}" if pos["recovery_week"] else ", not back to enough cash within 26 weeks")


def _row(repo, case, interest, ebitda):
    pos = cash_position(case, repo.rows("weekly_cashflow_forecast", case.sme_id))
    cap = repayment_capacity(ebitda, interest, float(case.du_no_hien_huu_vnd), float(case.doanh_thu_12_thang_vnd))
    need, first = pos["need"], pos["first_below_buffer_week"]
    structural = is_structural_loss(case, need)
    if need == 0:
        group = "khong_can"
    elif structural or cap["level"] == "khong_du":
        group = "xac_minh"
    elif first <= P("radar_urgent_weeks"):
        group = "goi_ngay"
    else:
        group = "hen_lich" if first <= P("radar_plan_weeks") else "theo_doi"
    return {"sme_id": case.sme_id, "alias": alias(case.sme_id), "nganh": case.nganh, "ma_nganh": case.ma_nganh, "loai_hinh": case.loai_hinh,
            "focus": is_focus(case), "group": group, "need": need, "first_week": first, "first_date": week_dates(first)[0] if first else None,
            "min_balance": pos["min_balance"], "reason": _reason(case, pos, cap, structural)}


@lru_cache(maxsize=1)
def _scan():
    R = default_repo()
    df = R.cases[R.cases.pham_vi_tu_van == "chi_vpbank"]
    rows = []
    for sme in df.index:
        case = R.case(sme)
        mf = R.rows("monthly_financials", sme)
        tx = R.transactions(sme)
        paid = tx[(tx.huong == "ghi_no") & (tx.loai == "chi_lai_vay")].so_tien_vnd.astype(float).sum() if len(tx) else 0.0
        if not paid:
            rx = R.rows("recurring_expenses", sme)
            paid = 12 * float(rx[rx.loai == "lai_vay"].so_tien_moi_ky_vnd.sum())
        rows.append(_row(R, case, float(paid), float(mf.ebitda_vnd.sum()) if len(mf) else None))
    order = list(GROUPS)
    rows.sort(key=lambda r: (order.index(r["group"]), r["first_week"] or 99, -r["need"]))
    return rows


def scan(segment=None, group=None, industry=None, limit=None):
    """segment='focus' keeps the team's chosen industries. Returns rows plus totals per group."""
    rows = [r for r in _scan() if (segment != "focus" or r["focus"]) and (not industry or r["ma_nganh"] == industry)]
    summary = [{"group": g, "title": t, "hint": h, "count": sum(r["group"] == g for r in rows),
                "need": sum(r["need"] for r in rows if r["group"] == g)} for g, (t, h) in GROUPS.items()]
    shown = [r for r in rows if not group or r["group"] == group]
    by_week = []
    for k in range(1, P("horizon_weeks") + 1):
        hit = [r for r in shown if r["first_week"] == k]
        by_week.append({"week": k, "start": week_dates(k)[0].isoformat(), "count": len(hit), "need": sum(r["need"] for r in hit),
                        "groups": {g: n for g in GROUPS if (n := sum(r["group"] == g for r in hit))}})
    return {"by_week": by_week, "total": len(rows), "with_need": sum(r["need"] > 0 for r in rows), "need": sum(r["need"] for r in rows),
            "summary": summary, "matched": len(shown), "rows": shown[:limit] if limit else shown}


def industries():
    return sorted({(r["ma_nganh"], r["nganh"]) for r in _scan()}, key=lambda x: x[1])
