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

    tb.add("debt_weekly_principal", "Gốc vay hiện hữu mỗi tuần nếu không được giải ngân lại (giả định)", weekly,
           formula=f"dư nợ hiện hữu / ({months} tháng × 52/12 tuần)", inputs=["debt_outstanding"])
    tb.add("debt_principal_26w", "Gốc vay hiện hữu đến hạn trong 26 tuần (giả định)", principal_26w,
           formula=f"min(dư nợ; gốc mỗi tuần × {H})", inputs=["debt_weekly_principal"])
    tb.add("debt_stress_min", f"Số dư thấp nhất nếu phải trả gốc vay hiện hữu (tuần {low_i + 1})", stressed[low_i],
           formula="min B(k) − gốc lũy kế đến tuần k" + (", sau khoản vay đề xuất" if after else ""), inputs=["debt_principal_26w"])
    tb.add("debt_stress_extra_need", "Nhu cầu vốn tăng thêm nếu không được giải ngân lại", extra_need,
           formula="nhu cầu tính trên B(k) − gốc lũy kế, trừ nhu cầu gốc", inputs=["need", "debt_principal_26w"])
    if dscr is not None:
        tb.add("dscr_assumed", "EBITDA / (lãi + gốc đến hạn 12 tháng), giả định", round(dscr, 2), unit="lần",
               formula="EBITDA 12 tháng / (lãi vay 12 tháng + min(dư nợ; gốc mỗi tuần × 52))", inputs=["ebitda_12m", "interest_12m"])

    out = {"debt": debt, "term_months": months, "weekly": weekly, "principal_26w": principal_26w,
           "min_after": stressed[low_i], "min_week": low_i + 1, "first_negative_week": first_neg,
           "extra_need": extra_need, "dscr": dscr, "after_loan": bool(after),
           "weeks": [{"tuan": i + 1, "B": b} for i, b in enumerate(stressed)]}
    if principal_26w < P("min_ticket_vnd"):
        return out
    where = "sau khoản vay đề xuất" if after else "theo dự báo"
    if not after:  # no loan advised: one line of information, the advice does not depend on it
        if extra_need > 0:
            rec["warnings"].append({"code": "R10", "level": "thông tin", "text":
                f"Dự báo chưa có gốc của dư nợ hiện hữu {num(debt)} VND. Nếu hạn mức không được giải ngân lại "
                f"(giả định trả đều trong {months} tháng), nhu cầu vốn tăng thêm {num(extra_need)} VND. Nên hỏi lịch trả gốc."})
        return out
    # renewal is the base case; it is a real risk when the customer would likely fail the annual review
    weak = int(case.nhom_no_cic) >= 2 or (cap.get("cover") is not None and cap["cover"] < P("interest_cover_warn"))
    out["renewal_at_risk"] = weak
    if first_neg and min(ref) >= 0:
        rec["warnings"].append({"code": "R10", "level": "cao" if weak else "trung bình", "text":
            f"Dự báo chỉ có lãi, chưa có gốc của dư nợ hiện hữu {num(debt)} VND. Nếu hạn mức không được giải ngân lại "
            f"(giả định trả đều trong {months} tháng), số dư {where} âm từ tuần {first_neg}, thấp nhất {num(stressed[low_i])} VND. "
            "Cần lấy lịch trả gốc và ngày gia hạn hạn mức trước khi trình."
            + (" Khách có nguy cơ không được gia hạn (CIC từ nhóm 2 hoặc EBITDA dưới 1,2 lần lãi vay)." if weak else "")})
    elif extra_need > 0:
        rec["warnings"].append({"code": "R10", "level": "trung bình", "text":
            f"Dự báo chưa có gốc của dư nợ hiện hữu {num(debt)} VND. Nếu hạn mức không được giải ngân lại "
            f"(giả định trả đều trong {months} tháng), nhu cầu vốn tăng thêm {num(extra_need)} VND. Cần xác nhận lịch trả gốc."})
    return out


# ---------------------------------------------------------------- 2. value for the bank (VPBank products only)
def _lgd(row, case):
    """Loss given default by what secures the product (Basel F-IRB supervisory values, config/parameters.json)."""
    L = P("lgd_by_security")
    src, col = row.get("source_type"), row.get("collateral")
    if src in RECEIVABLE_SOURCES:
        return L["phai_thu"], "phải thu / chứng từ được chuyển giao"
    if col in ("cung", "dat_nong_nghiep") or src in ("tsbd_cung", "nong_san"):
        return (L["bat_dong_san"], "bất động sản") if case.loai_tsbd in ("bat_dong_san", "dat_nong_nghiep") else (L["tai_san_khac"], "tài sản hữu hình khác")
    if col == "hang_ton" or src == "hang_ton_hoac_tsbd":
        return L["tai_san_khac"], "hàng tồn kho / tài sản hữu hình khác"
    return L["tin_chap"], "không có tài sản bảo đảm"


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
    rows, basis = [p for p in parts if p.get("vpbank") and p.get("amount")], "phương án đề xuất"
    alt = rec.get("vpbank_alt") or {}
    if not rows and alt.get("status") == "eligible" and alt.get("product"):
        rows, basis = [alt["product"]], "phương án VPBank thay thế (khách chưa chọn)"
    if not rows:
        return None
    vals = [_value_of(r, case) for r in rows]
    tot = {k: sum(v[k] for v in vals) for k in ("income", "funding", "expected_loss", "opex", "profit", "amount")}
    code = " + ".join(v["code"] for v in vals)
    tb.add("bank_income", f"Thu lãi và phí của ngân hàng ({code})", tot["income"], formula="số tiền × (lãi × ngày / 365 + phí): bằng chi phí khách trả")
    tb.add("bank_funding", "Chi phí vốn của ngân hàng", tot["funding"], formula=f"số tiền × {P('bank_cost_of_funds'):.1%} × ngày / 365".replace(".", ","),
           source="config/parameters.json bank_cost_of_funds")
    tb.add("bank_el", "Tổn thất dự kiến (PD × LGD × EAD)", tot["expected_loss"],
           formula=f"PD {vals[0]['pd']:.0%} (CIC nhóm {int(case.nhom_no_cic)}) × LGD {vals[0]['lgd']:.0%} ({vals[0]['lgd_basis']}) × số tiền × ngày / 365",
           source="config/parameters.json pd_by_cic, lgd_by_security")
    tb.add("bank_opex", "Chi phí xử lý hồ sơ", tot["opex"], formula=f"{P('bank_hours_per_file')} giờ × {num(P('bank_staff_cost_per_hour_vnd'))} VND/giờ (lương bình quân VPBank 2025 / 1.760 giờ)",
           source="config/parameters.json bank_hours_per_file, bank_staff_cost_per_hour_vnd")
    tb.add("bank_profit", "Lợi nhuận đã trừ rủi ro của ngân hàng", tot["profit"],
           formula="thu lãi và phí − chi phí vốn − tổn thất dự kiến − chi phí hồ sơ", inputs=["bank_income", "bank_funding", "bank_el", "bank_opex"])
    return {"basis": basis, "code": code, "parts": vals, **tot, "positive": tot["profit"] > 0,
            "note": "Chỉ để RM tham khảo; không dùng để xếp hạng phương án."}
