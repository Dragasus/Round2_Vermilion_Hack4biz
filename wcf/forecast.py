"""Forecast: reference cash position (Case Appendix A) + safety buffer + shortage window.

B(0) = tien_kha_dung_vnd; B(k) = B(k-1) + thu_ky_vong_vnd(k) - chi_ky_vong_vnd(k).
The factual deficit (max(0, -min B)) is reported separately from the buffer-based need
(max(0, buffer - min B)), as required by case 6.2.

What-if scenarios (nice-to-have) move a cash item from one week to another, e.g. a
supplier extension or a customer paying late. They never add new money.
"""
import math
from datetime import date, timedelta

from .params import P, week1_start


def week_of(d):
    """Week number (1..26) that contains date d; 0 if before week 1."""
    if d is None:
        return None
    if isinstance(d, str):
        d = date.fromisoformat(d[:10])
    delta = (d - week1_start()).days
    return delta // 7 + 1 if delta >= 0 else 0


def week_dates(k):
    s = week1_start() + timedelta(days=7 * (k - 1))
    return s, s + timedelta(days=6)


def ceil_to(x, step):
    return int(math.ceil(x / step) * step)


def safety_buffer(case):
    override = case.get("buffer_override") if hasattr(case, "get") else None
    if override is not None and override == override:
        return int(override)
    raw = P("buffer_opex_days") / 30 * float(case.chi_phi_van_hanh_thang_vnd)
    return int(round(max(raw, P("buffer_floor_vnd")), -3))


STRESS_LIMITS = {"delay_days": (0, 30), "revenue_drop": (0, 0.4), "buffer": (0, 500_000_000)}


def clean_stress(raw):
    """Sensitivity inputs the RM moves with sliders. Unknown keys and out-of-range values are dropped or clipped."""
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for k, (lo, hi) in STRESS_LIMITS.items():
        v = raw.get(k)
        if isinstance(v, bool) or v is None or v == "":
            continue
        try:
            v = float(v)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(v):
            continue
        v = min(hi, max(lo, v))
        if k == "delay_days":
            v = int(round(v))
        elif k == "buffer":
            v = int(round(v, -6))
        if v or k == "buffer":
            out[k] = v
    return out


def stress_forecast(fc_rows, stress):
    """Re-run the weekly table under the RM's assumptions, from the same rows (nothing invented):
    - delay_days: every expected receipt arrives d days later; the share of a week that slips past
      week 26 leaves the horizon (it is not counted as collected).
    - revenue_drop: every expected receipt is cut by x%; costs are kept, the cautious reading
      (cost of goods would partly fall with sales, which the data does not split out).
    Outflows, opening balance and open bills are unchanged."""
    stress = stress or {}
    d, x = stress.get("delay_days", 0), stress.get("revenue_drop", 0)
    if not d and not x:
        return fc_rows
    fc = fc_rows.sort_values("tuan").copy()
    thu = [float(v) * (1 - x) for v in fc.thu_ky_vong_vnd]
    if d:
        whole, part = divmod(d, 7)
        frac = part / 7
        moved = [0.0] * len(thu)
        for i, v in enumerate(thu):
            for j, share in ((i + whole, 1 - frac), (i + whole + 1, frac)):
                if share and j < len(thu):
                    moved[j] += v * share
        thu = moved
    fc["thu_ky_vong_vnd"] = thu
    return fc


def apply_scenario(weeks, scenario):
    """scenario = {"moves": [{"direction": "outflow"|"inflow", "amount": x, "from_week": a, "to_week": b, "label": "..."}]}"""
    weeks = [dict(w) for w in weeks]
    applied = []
    for m in (scenario or {}).get("moves", []):
        a, b, amt = int(m["from_week"]), int(m["to_week"]), float(m["amount"])
        if not (1 <= a <= len(weeks)) or amt <= 0:
            raise ValueError(f"invalid move {m}")
        key = "chi" if m["direction"] == "outflow" else "thu"
        amt = min(amt, weeks[a - 1][key])
        weeks[a - 1][key] -= amt
        if 1 <= b <= len(weeks):
            weeks[b - 1][key] += amt
        if not math.isfinite(amt):
            raise ValueError("invalid amount")
        applied.append({**m, "amount": amt, "lands_outside_horizon": not (1 <= b <= len(weeks))})
    return weeks, applied


def cash_position(case, fc_rows, scenario=None):
    fc = fc_rows.sort_values("tuan")
    weeks = [{"tuan": int(r.tuan), "start": r.ngay_bat_dau, "end": r.ngay_ket_thuc,
              "window": r.cua_so, "thu": float(r.thu_ky_vong_vnd), "chi": float(r.chi_ky_vong_vnd)}
             for r in fc.itertuples()]
    weeks, applied = apply_scenario(weeks, scenario)
    b0 = float(case.tien_kha_dung_vnd)
    b = b0
    for w in weeks:
        w["B_open"] = b
        b = b + w["thu"] - w["chi"]
        w["B"] = b
    buffer = safety_buffer(case)
    return summarize(weeks, b0, buffer, applied)


def simulate_financing(pos, draws, repayments):
    """Put a financing plan back into B(k): cash in when drawn, principal + cost out when repaid.

    draws / repayments = [(week, amount)]; weeks outside 1..26 do not touch the horizon.
    Returns the 26 balances after the plan and the two gaps a reviewer should see:
      min_after  - lowest balance from the first drawdown on
      reshort    - the balance is negative again after the first repayment (the loan ended too early)
    """
    n = len(pos["weeks"])
    first_draw = min((w for w, _ in draws), default=1)
    reps = [w for w, _ in repayments if w <= n]
    first_rep = min(reps) if reps else None
    out, add = [], 0.0
    for w in pos["weeks"]:
        k = w["tuan"]
        add += sum(a for x, a in draws if max(1, x) == k) - sum(a for x, a in repayments if max(1, x) == k)
        out.append({"tuan": k, "B": w["B"] + add})
    live = [x for x in out if x["tuan"] >= max(1, first_draw)]
    low = min(live, key=lambda x: x["B"])
    later = [x for x in live if first_rep and x["tuan"] >= first_rep]
    neg_later = [x for x in later if x["B"] < 0]
    status = "an_toan" if low["B"] >= pos["buffer"] else ("duoi_dem" if low["B"] >= 0 else "am")
    return {"weeks": out, "min_after": low["B"], "min_after_week": low["tuan"], "status": status,
            "reshort": bool(neg_later), "reshort_week": neg_later[0]["tuan"] if neg_later else None,
            "reshort_amount": -min(x["B"] for x in neg_later) if neg_later else 0.0}


def _window_stats(weeks, buffer, upto):
    ws = [w for w in weeks if w["tuan"] <= upto]
    low = min(ws, key=lambda w: w["B"])
    first_neg = next((w["tuan"] for w in ws if w["B"] < 0), None)
    first_below = next((w["tuan"] for w in ws if w["B"] < buffer), None)
    return low, first_neg, first_below


def summarize(weeks, b0, buffer, applied=None):
    H, W13 = P("horizon_weeks"), P("operating_window_weeks")
    low, first_neg, first_below = _window_stats(weeks, buffer, H)
    low13, first_neg13, _ = _window_stats(weeks, buffer, W13)
    min_b = low["B"]
    factual = max(0.0, -min_b)
    need = ceil_to(max(0.0, buffer - min_b), P("need_rounding_vnd")) if buffer - min_b > 0 else 0
    need13 = ceil_to(max(0.0, buffer - low13["B"]), P("need_rounding_vnd")) if buffer - low13["B"] > 0 else 0
    # recovery: first week after the low point where the balance is back above the buffer
    recovery = next((w["tuan"] for w in weeks if w["tuan"] > low["tuan"] and w["B"] >= buffer), None)
    recovery_zero = next((w["tuan"] for w in weeks if w["tuan"] > low["tuan"] and w["B"] >= 0), None)
    below_weeks = [w["tuan"] for w in weeks if w["B"] < buffer]
    neg_weeks = [w["tuan"] for w in weeks if w["B"] < 0]
    trend = weeks[-1]["B"] - b0
    # beyond the horizon: extrapolate the weekly trend after the low point WITHOUT the single
    # largest inflow week - a one-off receipt is not a recovery that repeats
    est_recovery_days = slope = None
    tail = [w["thu"] - w["chi"] for w in weeks if w["tuan"] > low["tuan"]]
    if recovery is None and need > 0 and len(tail) > P("trend_min_weeks"):
        slope = (sum(tail) - max(tail)) / (len(tail) - 1)
        if slope > 0:
            est_recovery_days = int(math.ceil(max(0.0, buffer - weeks[-1]["B"]) / slope * 7))
    # where does the money go? weeks with the largest net outflow before the low point
    drivers = sorted([w for w in weeks if w["tuan"] <= low["tuan"]], key=lambda w: w["thu"] - w["chi"])[:3]
    return {
        "weeks": weeks, "opening_balance": b0, "buffer": buffer,
        "min_balance": min_b, "min_week": low["tuan"],
        "first_negative_week": first_neg, "first_below_buffer_week": first_below,
        "factual_deficit": factual, "factual_deficit_rounded": ceil_to(factual, P("need_rounding_vnd")) if factual else 0,
        "need": need, "need_13w": need13,
        "min_balance_13w": low13["B"], "first_negative_week_13w": first_neg13,
        "recovery_week": recovery, "recovery_week_zero": recovery_zero,
        "weeks_below_buffer": len(below_weeks), "weeks_negative": len(neg_weeks),
        "shortage_only_after_13w": bool(first_below and first_below > W13),
        "persistent": recovery is None and need > 0,
        "recovers_after_horizon": est_recovery_days is not None,
        "est_days_after_horizon": est_recovery_days, "underlying_weekly_trend": slope,
        "trend_26w": trend, "closing_balance": weeks[-1]["B"],
        "main_outflow_weeks": [{"tuan": w["tuan"], "net": w["thu"] - w["chi"], "chi": w["chi"]} for w in drivers],
        "scenario_applied": applied or [],
    }
