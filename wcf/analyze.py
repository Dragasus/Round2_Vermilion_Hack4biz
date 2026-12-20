"""Analyze: the business's position, liquidity-risk drivers and data-consistency checks.

Indicators chosen (case 6.2 lets teams choose): 12-month cash in/out by type, gross margin
vs opex ratio and EBITDA trend, open receivables (overdue / confirmed / concentration),
open payables due in 13 weeks, recurring costs, existing debt and unused limits, and a
bank-style working-capital cross-check (need = cash costs / turnover - own funds).
"""
from datetime import date, timedelta

import pandas as pd

from .i18n_data import HOUSEHOLD
from .capacity import repayment_capacity
from .forecast import week_dates
from .fmt import num
from .params import P, eval_date
from .segment import collection_risk, is_focus, tet_flag
from .trace import TraceBook

PAIN = {
    "P01": "Buyers pay later than agreed terms",
    "P02": "Large orders need materials paid for before cash comes in",
    "P03": "Retail chains or supermarkets take a long time to pay",
    "P04": "The e-commerce marketplace holds sales proceeds for days",
    "P06": "Bank credit line almost fully used",
    "P07": "Not enough collateral for a new loan",
    "P08": "Credit application file incomplete",
    "P09": "The season forces buying materials all at once",
    "P11": "Wages are due before receivables are collected",
    "P12": "Suppliers threaten to stop deliveries if paid late",
    "P13": "Profitable contracts on offer but not enough cash to take them",
    "P15": "Old debt is overdue, so new credit is hard to get",
    "P16": "Sales continue but operating profit is negative",
}


def _coerce_tx(tx):
    return tx.assign(so_tien_vnd=pd.to_numeric(tx.so_tien_vnd))


def _d(x):
    return date.fromisoformat(str(x)[:10]) if x is not None and str(x) not in ("", "nan", "None") else None


def inventory_days(ma_nganh):
    d = P("inventory_days")
    return d.get(ma_nganh, d["default"])


def analyze(repo, case, tb: TraceBook, position, needed_by=None):
    sme = case.sme_id
    end13 = week_dates(P("operating_window_weeks"))[1]
    out = {"profile": {}, "cash_12m": {}, "pnl": {}, "receivables": {}, "payables": {},
           "recurring": {}, "financing": {}, "drivers": [], "data_checks": [], "cross_check": {}}

    # ---- profile & credit (simulated CIC) -------------------------------------------------
    hkd = case.loai_hinh == HOUSEHOLD
    out["profile"] = {"loai_hinh": case.loai_hinh, "nganh": case.nganh, "ma_nganh": case.ma_nganh,
                      "tinh_thanh": case.tinh_thanh, "so_nam": int(case.so_nam_hoat_dong),
                      "so_thang": int(case.so_thang_hoat_dong), "nhan_su": int(case.so_nhan_su),
                      "pham_vi": case.pham_vi_tu_van, "ngan_hang_chinh": case.ngan_hang_chinh,
                      "tuoi": f"{int(case.so_nam_hoat_dong)} years" if case.so_nam_hoat_dong >= 1 else f"{int(case.so_thang_hoat_dong)} months",
                      "household": hkd, "e_invoice": bool(case.co_hoa_don_dien_tu)}
    S = lambda col: tb.src("working_capital_cases", col)
    tb.add("cash_available", "Available cash on 03/12/2026", float(case.tien_kha_dung_vnd), source=S("tien_kha_dung_vnd"))
    tb.add("revenue_12m", "Revenue, last 12 months", float(case.doanh_thu_12_thang_vnd), source=S("doanh_thu_12_thang_vnd"))
    tb.add("gross_margin", "Gross margin", float(case.loi_nhuan_gop_pct), unit="%", source=S("loi_nhuan_gop_pct"))
    tb.add("opex_ratio", "Operating costs / revenue", float(case.chi_phi_van_hanh_tren_doanh_thu), unit="%", source=S("chi_phi_van_hanh_tren_doanh_thu"))
    tb.add("opex_month", "Monthly operating costs", float(case.chi_phi_van_hanh_thang_vnd), source=S("chi_phi_van_hanh_thang_vnd"))
    tb.add("cic_group", "CIC debt group", int(case.nhom_no_cic), unit="group", source=S("nhom_no_cic") + " - simulated CIC")
    tb.add("debt_outstanding", "Existing debt outstanding", float(case.du_no_hien_huu_vnd), source=S("du_no_hien_huu_vnd"))
    tb.add("limit_total", "Total credit limit", float(case.han_muc_tong_vnd), source=S("han_muc_tong_vnd"))
    tb.add("limit_unused", "Unused credit limit", float(case.han_muc_chua_dung_vnd), source=S("han_muc_chua_dung_vnd"))
    tb.add("limit_rate", "Rate on the existing line", float(case.lai_suat_han_muc_hien_huu), unit="%", source=S("lai_suat_han_muc_hien_huu"))
    tb.add("collateral_value", "Collateral value", float(case.gia_tri_tsbd_vnd), source=S("gia_tri_tsbd_vnd") + f" - type {case.loai_tsbd}")
    util = float(case.du_no_hien_huu_vnd) / float(case.han_muc_tong_vnd) if case.han_muc_tong_vnd else None
    if util is not None:
        tb.add("limit_utilization", "Credit line utilisation", util, unit="%", formula="debt outstanding / total limit", inputs=["debt_outstanding", "limit_total"])
    out["financing"] = {"du_no": float(case.du_no_hien_huu_vnd), "han_muc_tong": float(case.han_muc_tong_vnd),
                        "chua_dung": float(case.han_muc_chua_dung_vnd), "lai_suat": float(case.lai_suat_han_muc_hien_huu),
                        "utilization": util, "cic": int(case.nhom_no_cic), "qua_han": bool(case.no_qua_han),
                        "tsbd_loai": case.loai_tsbd, "tsbd_gia_tri": float(case.gia_tri_tsbd_vnd),
                        "cong_no_xac_nhan": float(case.cong_no_xac_nhan_vnd), "doanh_thu_san_cho_ve": float(case.doanh_thu_san_cho_ve_vnd),
                        "chi_phi_don_hang": float(case.chi_phi_don_hang_vnd), "chung_tu_xuat": float(case.chung_tu_xuat_vnd),
                        "chuong_trinh_chuoi": bool(case.co_chuong_trinh_chuoi)}

    # ---- 12-month bank flows (simulated core banking) ----------------------------------------
    tx = repo.transactions(sme)
    accts = repo.rows("bank_accounts", sme)
    vnd_accts = set(accts[accts.loai_tien == "VND"].account_id)
    tx = tx[tx.account_id.isin(vnd_accts)]
    tx = _coerce_tx(tx)
    by_type = tx.groupby(["huong", "loai"]).so_tien_vnd.sum()
    infl = float(tx[tx.huong == "ghi_co"].so_tien_vnd.sum())
    outfl = float(tx[(tx.huong == "ghi_no") & (tx.loai != "rut_von_chu")].so_tien_vnd.sum())
    receipts = float(tx[(tx.huong == "ghi_co") & (tx.loai == "thu_khach_hang")].so_tien_vnd.sum())
    tb.add("tx_inflow_12m", "Total inflows, 12 months (VND statements)", infl, source="bank_transactions ghi_co")
    tb.add("tx_outflow_12m", "Business outflows, 12 months (excluding owner withdrawals)", outfl, source="bank_transactions ghi_no, loai != rut_von_chu")
    tb.add("tx_customer_receipts_12m", "Buyer receipts, 12 months", receipts, source="bank_transactions loai = thu_khach_hang")
    tx_m = tx.assign(thang=tx.ngay.str[:7]).groupby(["thang", "huong"]).so_tien_vnd.sum().unstack(fill_value=0)
    out["cash_12m"] = {"inflow": infl, "outflow": outfl, "receipts": receipts,
                       "by_type": {f"{h}:{l}": float(v) for (h, l), v in by_type.items()},
                       "monthly": [{"thang": m, "vao": float(r.get("ghi_co", 0)), "ra": float(r.get("ghi_no", 0))}
                                   for m, r in tx_m.iterrows()],
                       "owner_withdrawals": float(by_type.get(("ghi_no", "rut_von_chu"), 0.0)),
                       "interest_paid": float(by_type.get(("ghi_no", "chi_lai_vay"), 0.0))}

    # ---- P&L (monthly_financials) -------------------------------------------------------------
    mf = repo.rows("monthly_financials", sme).sort_values("thang")
    if len(mf):
        last3 = mf.tail(3)
        ebitda3 = float(last3.ebitda_vnd.mean())
        tb.add("ebitda_avg_3m", "Average EBITDA, last 3 months", ebitda3, source="monthly_financials.ebitda_vnd (last 3 months)")
        tb.add("ebitda_12m", "EBITDA, 12 months", float(mf.ebitda_vnd.sum()), source="monthly_financials.ebitda_vnd (12 months)")
        tb.add("revenue_mf_12m", "Revenue, 12 months, from monthly reports", float(mf.doanh_thu_vnd.sum()), source="monthly_financials.doanh_thu_vnd")
        loss_months = int((mf.ebitda_vnd < 0).sum())
        tb.add("loss_months", "Months with negative EBITDA (of 12)", loss_months, unit="months", source="monthly_financials.ebitda_vnd < 0")
        out["pnl"] = {"months": [{"thang": r.thang, "doanh_thu": float(r.doanh_thu_vnd), "gia_von": float(r.gia_von_vnd),
                                  "chi_phi_vh": float(r.chi_phi_van_hanh_vnd), "ebitda": float(r.ebitda_vnd)} for r in mf.itertuples()],
                      "ebitda_avg_3m": ebitda3, "loss_months": loss_months,
                      "cogs_12m": float(mf.gia_von_vnd.sum()), "opex_12m": float(mf.chi_phi_van_hanh_vnd.sum())}
    margin_gap = float(case.loi_nhuan_gop_pct) - float(case.chi_phi_van_hanh_tren_doanh_thu)
    tb.add("margin_gap", "Gross margin minus operating cost ratio", margin_gap, unit="%",
           formula="gross margin - operating costs/revenue", inputs=["gross_margin", "opex_ratio"])

    # ---- receivables (simulated e-invoice / AR ledger) -------------------------------------------
    ar = repo.rows("accounts_receivable", sme)
    cust = repo.rows("customers", sme)
    ar_open = ar[ar.con_lai_vnd > 0].copy()
    ar_open["due"] = ar_open.ngay_thu_du_kien.map(_d)
    overdue = ar_open[ar_open.trang_thai == "qua_han"]
    confirmed = ar_open[ar_open.xac_nhan_cong_no == 1]
    due13 = ar_open[ar_open.due <= end13]
    anchors = set(cust[cust.la_anchor == 1].customer_id)
    tb.add("ar_open", "Open receivables", float(ar_open.con_lai_vnd.sum()), source="accounts_receivable.con_lai_vnd > 0")
    tb.add("ar_overdue", "Overdue receivables", float(overdue.con_lai_vnd.sum()), source="accounts_receivable trang_thai = qua_han")
    tb.add("ar_confirmed_invoices", "Confirmed receivables (by invoice)", float(confirmed.con_lai_vnd.sum()), source="accounts_receivable xac_nhan_cong_no = 1")
    tb.add("ar_confirmed", "Confirmed receivables (case file)", float(case.cong_no_xac_nhan_vnd), source=S("cong_no_xac_nhan_vnd"))
    tb.add("ar_due_13w", "Receivables due within 13 weeks", float(due13.con_lai_vnd.sum()), source="accounts_receivable ngay_thu_du_kien ≤ end of week 13")
    top = ar_open.groupby("ten_khach_hang").con_lai_vnd.sum().sort_values(ascending=False)
    top_share = float(top.iloc[0] / top.sum()) if len(top) and top.sum() else 0.0
    if len(top):
        tb.add("ar_top_customer_share", f"Share of the largest buyer ({top.index[0]})", top_share, unit="%",
               formula="open receivables of the largest buyer / total open receivables", inputs=["ar_open"])
    supermarket = float(ar_open[ar_open.phan_loai_khach == "sieu_thi"].con_lai_vnd.sum())
    mkt = float(ar_open[ar_open.phan_loai_khach == "san_tmdt"].con_lai_vnd.sum())
    unconfirmed_anchor = ar_open[(ar_open.xac_nhan_cong_no == 0) & (ar_open.customer_id.isin(anchors))]
    tb.add("ar_unconfirmed_anchor", "Unconfirmed receivables from anchor buyers", float(unconfirmed_anchor.con_lai_vnd.sum()),
           source="accounts_receivable xac_nhan_cong_no = 0 and customers.la_anchor = 1")
    terms = cust.dieu_khoan_ngay.mean() if len(cust) else None
    out["receivables"] = {
        "open": float(ar_open.con_lai_vnd.sum()), "overdue": float(overdue.con_lai_vnd.sum()), "overdue_count": int(len(overdue)),
        "confirmed_invoices": float(confirmed.con_lai_vnd.sum()), "due_13w": float(due13.con_lai_vnd.sum()),
        "top_customer": top.index[0] if len(top) else None, "top_share": top_share,
        "supermarket_open": supermarket, "marketplace_open": mkt, "avg_terms_days": float(terms) if terms == terms else None,
        "unconfirmed_anchor": float(unconfirmed_anchor.con_lai_vnd.sum()),
        "items": [{"id": r.invoice_id, "khach": r.ten_khach_hang, "loai": r.phan_loai_khach, "du_kien": str(r.due),
                   "con_lai": float(r.con_lai_vnd), "trang_thai": r.trang_thai, "xac_nhan": int(r.xac_nhan_cong_no)}
                  for r in ar_open.sort_values("due").itertuples()],
    }

    # ---- payables -------------------------------------------------------------------------------
    ap = repo.rows("accounts_payable", sme)
    ap_open = ap[ap.con_lai_vnd > 0].copy()
    ap_open["due"] = ap_open.han_thanh_toan.map(_d)
    ap13 = ap_open[ap_open.due <= end13]
    ap_over = ap_open[ap_open.trang_thai == "qua_han"]
    tb.add("ap_open", "Open payables", float(ap_open.con_lai_vnd.sum()), source="accounts_payable.con_lai_vnd > 0")
    tb.add("ap_due_13w", "Payables due within 13 weeks", float(ap13.con_lai_vnd.sum()), source="accounts_payable han_thanh_toan ≤ end of week 13")
    tb.add("ap_overdue", "Overdue payables", float(ap_over.con_lai_vnd.sum()), source="accounts_payable trang_thai = qua_han")
    big = ap_open.sort_values("con_lai_vnd", ascending=False).head(1)
    if len(big):
        b = big.iloc[0]
        tb.add("ap_largest", f"Largest supplier invoice ({b.ten_nha_cung_cap}, due {b.due.strftime('%d/%m/%Y')})",
               float(b.con_lai_vnd), source=f"accounts_payable.bill_id = {b.bill_id}")
    dpo = None
    if len(ap):
        dd = (pd.to_datetime(ap.han_thanh_toan) - pd.to_datetime(ap.ngay_hoa_don)).dt.days
        dpo = float(dd.mean())
    out["payables"] = {"open": float(ap_open.con_lai_vnd.sum()), "due_13w": float(ap13.con_lai_vnd.sum()),
                       "overdue": float(ap_over.con_lai_vnd.sum()), "avg_terms_days": dpo,
                       "items": [{"id": r.bill_id, "ncc": r.ten_nha_cung_cap, "han": str(r.due), "con_lai": float(r.con_lai_vnd),
                                  "trang_thai": r.trang_thai} for r in ap_open.sort_values("due").itertuples()]}

    # ---- recurring costs ------------------------------------------------------------------------
    rec = repo.rows("recurring_expenses", sme)
    out["recurring"] = {r.loai: {"ten": r.ten, "so_tien": float(r.so_tien_moi_ky_vnd), "ngay": int(r.ngay_trong_thang),
                                 "lan_toi": r.ngay_thanh_toan_toi} for r in rec.itertuples()}
    tb.add("recurring_month", "Recurring costs per month", float(rec.so_tien_moi_ky_vnd.sum()), source="recurring_expenses.so_tien_moi_ky_vnd")
    interest_rec = float(rec[rec.loai == "lai_vay"].so_tien_moi_ky_vnd.sum())

    # ---- orders -----------------------------------------------------------------------------------
    so = repo.rows("sales_orders", sme)
    out["orders"] = [{"id": r.order_id, "khach": r.ten_khach_hang, "gia_tri": float(r.gia_tri_hop_dong_vnd),
                      "chi_phi": float(r.chi_phi_thuc_hien_vnd), "giao": r.ngay_giao_du_kien, "thu": r.ngay_thu_tien_du_kien,
                      "nguon_tai_tro": int(r.la_nguon_tai_tro_don_hang)} for r in so.itertuples()]

    # ---- repayment capacity -----------------------------------------------------------------------
    interest = out["cash_12m"]["interest_paid"]
    int_src = "bank_transactions loai = chi_lai_vay (12 months)"
    if not interest:
        interest, int_src = 12 * interest_rec, "recurring_expenses loai = lai_vay × 12"
    cap = repayment_capacity(float(mf.ebitda_vnd.sum()) if len(mf) else None, interest, float(case.du_no_hien_huu_vnd), float(case.doanh_thu_12_thang_vnd))
    out["capacity"] = cap
    if interest:
        tb.add("interest_12m", "Interest paid, 12 months", interest, source=int_src)
    if cap["cover"] is not None:
        tb.add("interest_cover", "EBITDA / interest (12 months)", round(cap["cover"], 2), unit="x",
               formula="12-month EBITDA / 12-month interest; excludes principal, so not a DSCR", inputs=["ebitda_12m", "interest_12m"])
    if cap["debt_to_revenue"]:
        tb.add("debt_to_revenue", "Debt / revenue, 12 months", round(cap["debt_to_revenue"], 2), unit="x", formula="existing debt / revenue, 12 months", inputs=["debt_outstanding", "revenue_12m"])

    # ---- focus segment layer (never changes the figures above) ------------------------------------
    out["focus_segment"], out["tet"] = is_focus(case), tet_flag(case, needed_by)
    out["collection_risk"] = risk = collection_risk(repo, case)
    tb.add("collection_risk", "Collection risk (estimate)", risk, source="customers.xac_suat_thu",
           formula="Σ open receivables × (1 - collection probability); shown separately, not added to the actual shortfall")
    if position["need"]:
        tb.add("need_with_risk", "Need including collection risk", position["need"] + risk, formula="funding need + collection risk", inputs=["need", "collection_risk"])

    # ---- bank-method cross-check (Appendix C banking note) ----------------------------------------
    if len(mf):
        cash_cost = float(mf.gia_von_vnd.sum() + mf.chi_phi_van_hanh_vnd.sum())
        dso, dio = out["receivables"]["avg_terms_days"] or 0.0, inventory_days(case.ma_nganh)
        ccc = round(max(dso + dio - (dpo or 0.0), 0.0))
        wc_need = cash_cost * ccc / 365
        own = float(case.tien_kha_dung_vnd) + float(case.du_no_hien_huu_vnd) + float(case.han_muc_chua_dung_vnd)
        bank_need = max(0.0, wc_need - own)
        tb.add("ccc_days", "Cash conversion cycle (estimate)", ccc, unit="days",
               formula=f"receivable days {dso:.0f} + inventory days {dio} (assumed) - payable days {dpo or 0:.0f}")
        tb.add("wc_average", "Average working capital needed", wc_need, formula="(cost of sales + operating costs, 12 months) × cash cycle / 365", inputs=["ccc_days"])
        tb.add("wc_sources", "Sources in place", own, formula="available cash + existing debt + unused limit", inputs=["cash_available", "debt_outstanding", "limit_unused"])
        tb.add("bank_method_need", "Gap by the credit-line method", bank_need, formula="average working capital - sources in place", inputs=["wc_average", "wc_sources"])
        if not position["need"]:
            note = "The weekly forecast shows no shortfall."
        elif cap["level"] == "khong_du":
            note = "This method does not fit this file: existing debt is large next to revenue, so sources look sufficient while profit cannot cover the interest."
        elif bank_need < 0.2 * position["need"]:
            note = ("On a full-year average the sources in place are nearly enough. The weekly shortfall comes from the timing of receipts and payments, "
                    "so it suits short-term funding with a clear repayment date, not a permanent increase of the line.")
        else:
            note = "Both methods show a funding gap: besides short-term funding, the RM should review the customer's permanent credit line."
        out["cross_check"] = {"cash_cost_12m": cash_cost, "dso": dso, "dio": dio, "dpo": dpo, "ccc": ccc, "wc_need": wc_need, "sources": own,
                              "bank_method_need": bank_need, "note": note,
                              "assumption": f"The data has no inventory days, so {dio} days for the industry is assumed; the RM should ask the customer."}

    # ---- liquidity-risk drivers (shared catalogue P01-P16) ------------------------------------------
    dr = out["drivers"]
    def add(code, evidence, facts):
        dr.append({"code": code, "title": PAIN[code], "evidence": evidence, "facts": facts})
    if len(overdue):
        add("P01", f"{len(overdue)} receivable invoices overdue", ["ar_overdue"])
    if out["orders"] and float(case.chi_phi_don_hang_vnd) > float(case.tien_kha_dung_vnd):
        add("P02", "Cost of signed contracts exceeds available cash", ["cash_available"])
    if out["receivables"]["open"] and supermarket / out["receivables"]["open"] >= 0.4:
        add("P03", "Most receivables sit with supermarket chains on long payment terms", ["ar_open"])
    if float(case.doanh_thu_san_cho_ve_vnd) > 0:
        add("P04", "Marketplace sales proceeds pending", [])
    if util is not None and util >= 0.9:
        add("P06", "Existing line at least 90% used", ["limit_utilization"])
    if case.loai_tsbd == "khong":
        add("P07", "No collateral", ["collateral_value"])
    if str(case.ngay_thu_vu_du_kien) not in ("", "nan", "None"):
        add("P09", "Harvest expected: seasonal funding need", [])
    pos = position
    if pos["first_below_buffer_week"]:
        wk = pos["first_below_buffer_week"]
        s, e = week_dates(wk)
        sal = out["recurring"].get("luong")
        if sal and any((s + timedelta(days=i)).day == sal["ngay"] for i in range(7)):
            add("P11", "Payday falls in the week the shortfall starts", ["recurring_month"])
    if len(ap_over):
        add("P12", "Overdue supplier invoices", ["ap_overdue"])
    if out["orders"] and pos["need"] > 0:
        add("P13", "Signed contracts but the forecast runs short", [])
    if case.no_qua_han == 1:
        add("P15", "Overdue debt at a credit institution", ["cic_group"])
    if margin_gap < 0 or (len(mf) and out["pnl"]["ebitda_avg_3m"] < 0):
        add("P16", "Gross margin does not cover operating costs", ["margin_gap", "ebitda_avg_3m"] if len(mf) else ["margin_gap"])

    # ---- data-consistency checks (conflicting records) ------------------------------------------------
    chk = out["data_checks"]
    def flag(code, severity, text, facts=()):
        chk.append({"code": code, "severity": severity, "text": text, "facts": list(facts)})
    acct_sum = float(accts[accts.loai_tien == "VND"].so_du_kha_dung_vnd.sum())
    tb.add("accounts_vnd_balance", "Available balance of VND accounts", acct_sum, source="bank_accounts.so_du_kha_dung_vnd (VND)")
    if abs(acct_sum - float(case.tien_kha_dung_vnd)) > 1_000_000:
        flag("D01", "high", "Available cash in the file differs from the total of VND account balances", ["cash_available", "accounts_vnd_balance"])
    usd = accts[accts.loai_tien == "USD"]
    if len(usd):
        tb.add("usd_balance", "USD account balance (not added to the forecast)", float(usd.so_du_so_sach_vnd.sum()), unit="USD",
               source="bank_accounts loai_tien = USD")
        flag("D02", "info", "USD account present; its balance is not added to the VND forecast (dataset convention)", ["usd_balance"])
    if len(mf):
        rv = float(mf.doanh_thu_vnd.sum())
        if abs(rv - float(case.doanh_thu_12_thang_vnd)) / max(float(case.doanh_thu_12_thang_vnd), 1) > 0.05:
            flag("D03", "medium", "12-month revenue in the file differs by more than 5% from the monthly reports", ["revenue_12m", "revenue_mf_12m"])
    rev = float(case.doanh_thu_12_thang_vnd)
    if rev and abs(receipts - rev) / rev > 0.25:
        flag("D04", "medium", "Buyer receipts through the account differ by more than 25% from declared revenue; ask about other collection channels (cash, other accounts)",
             ["tx_customer_receipts_12m", "revenue_12m"])
    if float(case.du_no_hien_huu_vnd) > 0 and interest_rec == 0 and out["cash_12m"]["interest_paid"] == 0:
        flag("D05", "high", "Debt outstanding but no interest in recurring costs or statements; the forecast may miss debt service", ["debt_outstanding"])
    if float(case.han_muc_chua_dung_vnd) > float(case.han_muc_tong_vnd) and float(case.han_muc_tong_vnd) > 0:
        flag("D06", "high", "Unused limit is larger than the total limit", ["limit_unused", "limit_total"])
    if abs(float(confirmed.con_lai_vnd.sum()) - float(case.cong_no_xac_nhan_vnd)) > 1_000_000:
        flag("D07", "medium", f"The application lists VND {num(float(case.cong_no_xac_nhan_vnd))} of confirmed receivables, but confirmed invoices add up to VND {num(float(confirmed.con_lai_vnd.sum()))}. "
             "The system uses the figure in the application to size the advance", ["ar_confirmed", "ar_confirmed_invoices"])
    if len(so):
        oc = float(so[so.la_nguon_tai_tro_don_hang == 1].chi_phi_thuc_hien_vnd.sum())
        tb.add("orders_cost", "Cost of signed orders (by order)", oc, source="sales_orders.chi_phi_thuc_hien_vnd")
        if abs(oc - float(case.chi_phi_don_hang_vnd)) > 1_000_000:
            flag("D08", "medium", "Order cost in the file differs from the total by order", ["orders_cost"])
        neg = so[so.gia_tri_hop_dong_vnd < so.chi_phi_thuc_hien_vnd]
        if len(neg):
            flag("D09", "high", "A contract costs more to fulfil than it is worth (loss-making contract)", ["orders_cost"])
    if (case.loai_tsbd == "khong") != (float(case.gia_tri_tsbd_vnd) == 0):
        flag("D10", "high", "Collateral type and collateral value do not match", ["collateral_value"])
    fc = repo.rows("weekly_cashflow_forecast", sme).sort_values("tuan")
    if len(fc) and abs(float(fc.iloc[0].so_du_dau_vnd) - float(case.tien_kha_dung_vnd)) > 1_000_000:
        flag("D11", "high", "Opening balance of forecast week 1 differs from available cash", ["cash_available"])
    pend = float(accts.giao_dich_cho_xu_ly_vnd.fillna(0).sum())
    if pend:
        flag("D12", "medium", "Pending transactions on the account", [])
    if str(case.ngay_chi_trong_yeu) in ("", "nan", "None"):
        flag("D13", "info", "No mandatory payment date in the file; the first day of the first shortfall week is used as the date money is needed", [])
    docs = repo.rows("credit_file_items", sme)
    missing = docs[docs.trang_thai == "thieu"]
    if len(missing):
        add("P08", "Missing: " + ", ".join(missing.ten_ho_so), [])
        if "uy_quyen_cic" in set(missing.ma_ho_so):
            flag("D16", "high", "CIC authorisation missing from the file: consent recorded in the system does not replace the signed form", [])
    if len(tx):
        first_tx = _d(tx.ngay.min())
        span = (eval_date() - first_tx).days / 30.4
        if span > int(case.so_thang_hoat_dong) + 1.5:
            flag("D15", "high", f"The application says the business has operated for {int(case.so_thang_hoat_dong)} months, but statements show transactions from {first_tx:%d/%m/%Y} (about {span:.0f} months): "
                 "ask when the business started and who holds the account", [])
    if cap["debt_to_revenue"] and cap["debt_to_revenue"] > P("debt_to_revenue_warn"):
        flag("D17", "high", f"Debt equals {cap['debt_to_revenue']:.2f}x 12-month revenue: ask about the purpose and repayment schedule of existing debt", ["debt_to_revenue"])
    if hkd:
        flag("D14", "info", "Household businesses have no financial statements: assessed on account cash flows, e-invoices and tax returns", ["tx_customer_receipts_12m"])
    return out
