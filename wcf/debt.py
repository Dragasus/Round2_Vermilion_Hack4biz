"""Two banking views the reference forecast does not give (case Appendix C, banking practice notes).

1. Principal of existing loans (rollover stress).
   The reference forecast (weekly_cashflow_forecast) carries interest on current debt, not principal, and the data has
   no repayment schedule: only the outstanding amount (du_no_hien_huu_vnd). In the base case a working-capital line
   revolves: each drawdown repaid at maturity is drawn again, so principal nets to zero and B(k) stays the Appendix A
   reference. The stress asks what happens if the lender does not re-disburse: the outstanding is assumed to fall due
   evenly over `existing_debt_term_months` (staggered short-term drawdowns, Circular 39/2016: short-term loans are
   at most 12 months). It never changes the factual deficit, the need or the decision; it adds a warning and the
   questions the RM must ask (schedule, renewal date of the limit).

2. Value for the bank (risk-adjusted), for a VPBank product only.
   income (interest + fee the customer pays) - cost of funds - expected loss (PD x LGD x EAD over the days of use)
   - cost of handling one file. Shown to the RM beside the advice and NEVER used in the ranking: a VPBank product
   ranked first needs the same evidence as any other (case 6.3). Parameters and their sources: config/parameters.json.
"""
import math

from .fmt import num
from .forecast import ceil_to
from .params import P

RECEIVABLE_SOURCES = {"khoan_phai_thu", "chuoi_cung_ung", "chung_tu_xuat", "san_tmdt", "don_hang"}


# ---------------------------------------------------------------- 1. principal of existing loans
def _stress_series(balances, debt, weekly):
    """Balance after paying existing principal from week 1, capped at the amount outstanding."""
    return [b - min(debt, weekly * k) for k, b in enumerate(balances, 1)]


def rollover_stress(case, pos, rec, analysis, tb):
    debt = float(case.du_no_hien_huu_vnd or 0)
    if debt <= 0:
        return None
    months = P("existing_debt_term_months")
    weekly = debt / (months * 52 / 12)
    H = len(pos["weeks"])
    base = [w["B"] for w in pos["weeks"]]
    after = [w["B"] for w in rec["after"]["weeks"]] if rec.get("lending") and rec.get("after") else None
    ref = after or base
    stressed = _stress_series(ref, debt, weekly)
    stressed_base = _stress_series(base, debt, weekly)
    low_i = min(range(H), key=lambda i: stressed[i])
    first_neg = next((i + 1 for i, b in enumerate(stressed) if b < 0), None)
    principal_26w = min(debt, weekly * H)
    min_base = min(stressed_base)
    need_stress = ceil_to(max(0.0, pos["buffer"] - min_base), P("need_rounding_vnd")) if pos["buffer"] - min_base > 0 else 0
    extra_need = max(0, need_stress - pos["need"])

    cap = analysis["capacity"]
    principal_12m = min(debt, weekly * 52)
    service = (cap.get("interest_12m") or 0) + principal_12m
    dscr = cap["ebitda_12m"] / service if cap.get("ebitda_12m") is not None and service > 0 else None

    tb.add("debt_weekly_principal", "Existing loan principal per week if not rolled over (assumed)", weekly,
           formula=f"existing debt / ({months} months × 52/12 weeks)", inputs=["debt_outstanding"])
    tb.add("debt_principal_26w", "Existing loan principal due within 26 weeks (assumed)", principal_26w,
           formula=f"min(debt; weekly principal × {H})", inputs=["debt_weekly_principal"])
    tb.add("debt_stress_min", f"Lowest balance if existing principal must be repaid (week {low_i + 1})", stressed[low_i],
           formula="min B(k) − cumulative principal to week k" + (", after the proposed loan" if after else ""), inputs=["debt_principal_26w"])
    tb.add("debt_stress_extra_need", "Extra funding need if not rolled over", extra_need,
           formula="need computed on B(k) − cumulative principal, minus the base need", inputs=["need", "debt_principal_26w"])
    if dscr is not None:
        tb.add("dscr_assumed", "EBITDA / (interest + principal due in 12 months), assumed", round(dscr, 2), unit="x",
               formula="12-month EBITDA / (12-month interest + min(debt; weekly principal × 52))", inputs=["ebitda_12m", "interest_12m"])

    out = {"debt": debt, "term_months": months, "weekly": weekly, "principal_26w": principal_26w,
           "min_after": stressed[low_i], "min_week": low_i + 1, "first_negative_week": first_neg,
           "extra_need": extra_need, "dscr": dscr, "after_loan": bool(after),
           "weeks": [{"tuan": i + 1, "B": b} for i, b in enumerate(stressed)]}
    if principal_26w < P("min_ticket_vnd"):
        return out
    where = "after the proposed loan" if after else "in the forecast"
    if not after:  # no loan advised: one line of information, the advice does not depend on it
        if extra_need > 0:
            rec["warnings"].append({"code": "R10", "level": "info", "text":
                f"The forecast has no principal for existing debt of VND {num(debt)}. If the credit line is not rolled over "
                f"(assumed repaid evenly over {months} months), the funding need rises by VND {num(extra_need)}. Ask for the repayment schedule."})
        return out
    # renewal is the base case; it is a real risk when the customer would likely fail the annual review
    weak = int(case.nhom_no_cic) >= 2 or (cap.get("cover") is not None and cap["cover"] < P("interest_cover_warn"))
    out["renewal_at_risk"] = weak
    if first_neg and min(ref) >= 0:
        rec["warnings"].append({"code": "R10", "level": "high" if weak else "medium", "text":
            f"The forecast has interest only, no principal, for existing debt of VND {num(debt)}. If the credit line is not rolled over "
            f"(assumed repaid evenly over {months} months), the balance {where} turns negative from week {first_neg}, lowest -VND {num(-stressed[low_i])}. "
            "Get the repayment schedule and the line renewal date before submitting."
            + (" The bank may not renew the line (CIC group 2 or worse, or EBITDA below 1.2x interest)." if weak else "")})
    elif extra_need > 0:
        rec["warnings"].append({"code": "R10", "level": "medium", "text":
            f"The forecast has no principal for existing debt of VND {num(debt)}. If the credit line is not rolled over "
            f"(assumed repaid evenly over {months} months), the funding need rises by VND {num(extra_need)}. Confirm the repayment schedule."})
    return out


# ---------------------------------------------------------------- 2. value for the bank (VPBank products only)
def _lgd(row, case):
    """Loss given default by what secures the product (Basel F-IRB supervisory values, config/parameters.json)."""
    L = P("lgd_by_security")
    src, col = row.get("source_type"), row.get("collateral")
    if src in RECEIVABLE_SOURCES:
        return L["phai_thu"], "receivables / assigned documents"
    if col in ("cung", "dat_nong_nghiep") or src in ("tsbd_cung", "nong_san"):
        return (L["bat_dong_san"], "real estate") if case.loai_tsbd in ("bat_dong_san", "dat_nong_nghiep") else (L["tai_san_khac"], "other tangible assets")
    if col == "hang_ton" or src == "hang_ton_hoac_tsbd":
        return L["tai_san_khac"], "inventory / other tangible assets"
    return L["tin_chap"], "no collateral"


def _value_of(row, case):
    days = row["days_of_use"] or 0
    amt = row["amount"] or 0
    pd = P("pd_by_cic").get(str(int(case.nhom_no_cic)), 1.0)
    lgd, lgd_basis = _lgd(row, case)
    income = row["cost"]
    funding = amt * P("bank_cost_of_funds") * days / 365
    el = pd * lgd * amt * min(1.0, days / 365)
    opex = P("bank_hours_per_file") * P("bank_staff_cost_per_hour_vnd")
    return {"code": row["code"], "amount": amt, "days": days, "income": income, "funding": funding, "pd": pd, "lgd": lgd,
            "lgd_basis": lgd_basis, "expected_loss": el, "opex": opex, "profit": income - funding - el - opex}


def bank_value(case, rec, tb):
    """Risk-adjusted value of the VPBank option on this advice: the recommended plan when it is VPBank's,
    else the closest eligible VPBank alternative. None when there is no VPBank option."""
    if not rec.get("lending"):
        return None  # no loan advised: no value for the bank to show
    plan = rec.get("plan")
    parts = (rec["combo"]["parts"] if rec.get("combo") else [plan]) if plan else []
    rows, basis = [p for p in parts if p.get("vpbank") and p.get("amount")], "proposed plan"
    alt = rec.get("vpbank_alt") or {}
    if not rows and alt.get("status") == "eligible" and alt.get("product"):
        rows, basis = [alt["product"]], "VPBank alternative (not the customer's choice)"
    if not rows:
        return None
    vals = [_value_of(r, case) for r in rows]
    tot = {k: sum(v[k] for v in vals) for k in ("income", "funding", "expected_loss", "opex", "profit", "amount")}
    code = " + ".join(v["code"] for v in vals)
    tb.add("bank_income", f"Bank interest and fee income ({code})", tot["income"], formula="amount × (rate × days / 365 + fee): equals what the customer pays")
    tb.add("bank_funding", "Bank cost of funds", tot["funding"], formula=f"amount × {P('bank_cost_of_funds'):.1%} × days / 365",
           source="config/parameters.json bank_cost_of_funds")
    tb.add("bank_el", "Expected loss (PD × LGD × EAD)", tot["expected_loss"],
           formula=f"PD {vals[0]['pd']:.0%} (CIC group {int(case.nhom_no_cic)}) × LGD {vals[0]['lgd']:.0%} ({vals[0]['lgd_basis']}) × amount × days / 365",
           source="config/parameters.json pd_by_cic, lgd_by_security")
    tb.add("bank_opex", "Case handling cost", tot["opex"], formula=f"{P('bank_hours_per_file')} hours × VND {num(P('bank_staff_cost_per_hour_vnd'))}/hour (VPBank average salary 2025 / 1,760 hours)",
           source="config/parameters.json bank_hours_per_file, bank_staff_cost_per_hour_vnd")
    tb.add("bank_profit", "Bank risk-adjusted profit", tot["profit"],
           formula="interest and fees − cost of funds − expected loss − handling cost", inputs=["bank_income", "bank_funding", "bank_el", "bank_opex"])
    return {"basis": basis, "code": code, "parts": vals, **tot, "positive": tot["profit"] > 0,
            "note": "For the RM's reference only; not used to rank the options."}
