"""Analyze: the business's position, liquidity-risk drivers and data-consistency checks.

Indicators chosen (case 6.2 lets teams choose): 12-month cash in/out by type, gross margin
vs opex ratio and EBITDA trend, open receivables (overdue / confirmed / concentration),
open payables due in 13 weeks, recurring costs, existing debt and unused limits, and a
bank-style working-capital cross-check (need = cash costs / turnover - own funds).
"""
from datetime import date, timedelta

import pandas as pd

from .capacity import repayment_capacity
from .forecast import week_dates
from .fmt import num
from .params import P, eval_date
from .segment import collection_risk, is_focus, tet_flag
from .trace import TraceBook

PAIN = {
    "P01": "Khách hàng trả chậm hơn điều khoản",
    "P02": "Đơn hàng lớn phải ứng nguyên liệu trước khi thu tiền",
    "P03": "Chuỗi bán lẻ hoặc siêu thị chiếm dụng vốn",
    "P04": "Sàn thương mại điện tử giữ doanh thu nhiều ngày",
    "P06": "Hạn mức ngân hàng đã dùng gần hết",
    "P07": "Không đủ tài sản bảo đảm cho khoản vay mới",
    "P08": "Hồ sơ đề nghị cấp tín dụng chưa đầy đủ",
    "P09": "Mùa vụ buộc phải gom nguyên liệu trong một lần",
    "P11": "Phải trả lương đúng hạn dù chưa thu được nợ",
    "P12": "Nhà cung cấp đe dọa ngừng giao nếu trễ hạn",
    "P13": "Có hợp đồng có lãi nhưng không đủ tiền để nhận",
    "P15": "Nợ cũ đã quá hạn, khó được duyệt thêm",
    "P16": "Doanh thu còn nhưng lợi nhuận vận hành âm",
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
    hkd = case.loai_hinh == "Hộ kinh doanh"
    out["profile"] = {"loai_hinh": case.loai_hinh, "nganh": case.nganh, "ma_nganh": case.ma_nganh,
                      "tinh_thanh": case.tinh_thanh, "so_nam": int(case.so_nam_hoat_dong),
                      "so_thang": int(case.so_thang_hoat_dong), "nhan_su": int(case.so_nhan_su),
                      "pham_vi": case.pham_vi_tu_van, "ngan_hang_chinh": case.ngan_hang_chinh,
                      "tuoi": f"{int(case.so_nam_hoat_dong)} năm" if case.so_nam_hoat_dong >= 1 else f"{int(case.so_thang_hoat_dong)} tháng",
                      "household": hkd, "e_invoice": bool(case.co_hoa_don_dien_tu)}
    S = lambda col: tb.src("working_capital_cases", col)
    tb.add("cash_available", "Tiền khả dụng (VND) ngày 03/12/2026", float(case.tien_kha_dung_vnd), source=S("tien_kha_dung_vnd"))
    tb.add("revenue_12m", "Doanh thu 12 tháng", float(case.doanh_thu_12_thang_vnd), source=S("doanh_thu_12_thang_vnd"))
    tb.add("gross_margin", "Biên lợi nhuận gộp", float(case.loi_nhuan_gop_pct), unit="%", source=S("loi_nhuan_gop_pct"))
    tb.add("opex_ratio", "Chi phí vận hành / doanh thu", float(case.chi_phi_van_hanh_tren_doanh_thu), unit="%", source=S("chi_phi_van_hanh_tren_doanh_thu"))
    tb.add("opex_month", "Chi phí vận hành tháng", float(case.chi_phi_van_hanh_thang_vnd), source=S("chi_phi_van_hanh_thang_vnd"))
    tb.add("cic_group", "Nhóm nợ CIC", int(case.nhom_no_cic), unit="nhóm", source=S("nhom_no_cic") + " - CIC mô phỏng")
    tb.add("debt_outstanding", "Dư nợ hiện hữu", float(case.du_no_hien_huu_vnd), source=S("du_no_hien_huu_vnd"))
    tb.add("limit_total", "Tổng hạn mức", float(case.han_muc_tong_vnd), source=S("han_muc_tong_vnd"))
    tb.add("limit_unused", "Hạn mức chưa dùng", float(case.han_muc_chua_dung_vnd), source=S("han_muc_chua_dung_vnd"))
    tb.add("limit_rate", "Lãi suất hạn mức hiện hữu", float(case.lai_suat_han_muc_hien_huu), unit="%", source=S("lai_suat_han_muc_hien_huu"))
    tb.add("collateral_value", "Giá trị tài sản bảo đảm", float(case.gia_tri_tsbd_vnd), source=S("gia_tri_tsbd_vnd") + f" - loại {case.loai_tsbd}")
    util = float(case.du_no_hien_huu_vnd) / float(case.han_muc_tong_vnd) if case.han_muc_tong_vnd else None
    if util is not None:
        tb.add("limit_utilization", "Tỷ lệ sử dụng hạn mức", util, unit="%", formula="dư nợ / tổng hạn mức", inputs=["debt_outstanding", "limit_total"])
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
    tb.add("tx_inflow_12m", "Tổng tiền vào 12 tháng (sao kê VND)", infl, source="bank_transactions ghi_co")
    tb.add("tx_outflow_12m", "Tổng tiền ra kinh doanh 12 tháng (trừ rút vốn chủ)", outfl, source="bank_transactions ghi_no, loai != rut_von_chu")
    tb.add("tx_customer_receipts_12m", "Tiền khách hàng trả 12 tháng", receipts, source="bank_transactions loai = thu_khach_hang")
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
        tb.add("ebitda_avg_3m", "EBITDA bình quân 3 tháng gần nhất", ebitda3, source="monthly_financials.ebitda_vnd (3 tháng cuối)")
        tb.add("ebitda_12m", "EBITDA 12 tháng", float(mf.ebitda_vnd.sum()), source="monthly_financials.ebitda_vnd (12 tháng)")
        tb.add("revenue_mf_12m", "Doanh thu 12 tháng theo báo cáo tháng", float(mf.doanh_thu_vnd.sum()), source="monthly_financials.doanh_thu_vnd")
        loss_months = int((mf.ebitda_vnd < 0).sum())
        tb.add("loss_months", "Số tháng EBITDA âm (12 tháng)", loss_months, unit="tháng", source="monthly_financials.ebitda_vnd < 0")
        out["pnl"] = {"months": [{"thang": r.thang, "doanh_thu": float(r.doanh_thu_vnd), "gia_von": float(r.gia_von_vnd),
                                  "chi_phi_vh": float(r.chi_phi_van_hanh_vnd), "ebitda": float(r.ebitda_vnd)} for r in mf.itertuples()],
                      "ebitda_avg_3m": ebitda3, "loss_months": loss_months,
                      "cogs_12m": float(mf.gia_von_vnd.sum()), "opex_12m": float(mf.chi_phi_van_hanh_vnd.sum())}
    margin_gap = float(case.loi_nhuan_gop_pct) - float(case.chi_phi_van_hanh_tren_doanh_thu)
    tb.add("margin_gap", "Biên gộp trừ tỷ lệ chi phí vận hành", margin_gap, unit="%",
           formula="biên lợi nhuận gộp - chi phí vận hành/doanh thu", inputs=["gross_margin", "opex_ratio"])

    # ---- receivables (simulated e-invoice / AR ledger) -------------------------------------------
    ar = repo.rows("accounts_receivable", sme)
    cust = repo.rows("customers", sme)
    ar_open = ar[ar.con_lai_vnd > 0].copy()
    ar_open["due"] = ar_open.ngay_thu_du_kien.map(_d)
    overdue = ar_open[ar_open.trang_thai == "qua_han"]
    confirmed = ar_open[ar_open.xac_nhan_cong_no == 1]
    due13 = ar_open[ar_open.due <= end13]
    anchors = set(cust[cust.la_anchor == 1].customer_id)
    tb.add("ar_open", "Phải thu đang mở", float(ar_open.con_lai_vnd.sum()), source="accounts_receivable.con_lai_vnd > 0")
    tb.add("ar_overdue", "Phải thu quá hạn", float(overdue.con_lai_vnd.sum()), source="accounts_receivable trang_thai = qua_han")
    tb.add("ar_confirmed_invoices", "Phải thu đã xác nhận (theo hóa đơn)", float(confirmed.con_lai_vnd.sum()), source="accounts_receivable xac_nhan_cong_no = 1")
    tb.add("ar_confirmed", "Công nợ đã xác nhận (hồ sơ)", float(case.cong_no_xac_nhan_vnd), source=S("cong_no_xac_nhan_vnd"))
    tb.add("ar_due_13w", "Phải thu đến hạn trong 13 tuần", float(due13.con_lai_vnd.sum()), source="accounts_receivable ngay_thu_du_kien ≤ cuối tuần 13")
    top = ar_open.groupby("ten_khach_hang").con_lai_vnd.sum().sort_values(ascending=False)
    top_share = float(top.iloc[0] / top.sum()) if len(top) and top.sum() else 0.0
    if len(top):
        tb.add("ar_top_customer_share", f"Tỷ trọng khách lớn nhất ({top.index[0]})", top_share, unit="%",
               formula="phải thu mở của khách lớn nhất / tổng phải thu mở", inputs=["ar_open"])
    supermarket = float(ar_open[ar_open.phan_loai_khach == "sieu_thi"].con_lai_vnd.sum())
    mkt = float(ar_open[ar_open.phan_loai_khach == "san_tmdt"].con_lai_vnd.sum())
    unconfirmed_anchor = ar_open[(ar_open.xac_nhan_cong_no == 0) & (ar_open.customer_id.isin(anchors))]
    tb.add("ar_unconfirmed_anchor", "Phải thu từ khách lớn chưa được xác nhận", float(unconfirmed_anchor.con_lai_vnd.sum()),
           source="accounts_receivable xac_nhan_cong_no = 0 và customers.la_anchor = 1")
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
    tb.add("ap_open", "Phải trả đang mở", float(ap_open.con_lai_vnd.sum()), source="accounts_payable.con_lai_vnd > 0")
    tb.add("ap_due_13w", "Phải trả đến hạn trong 13 tuần", float(ap13.con_lai_vnd.sum()), source="accounts_payable han_thanh_toan ≤ cuối tuần 13")
    tb.add("ap_overdue", "Phải trả quá hạn", float(ap_over.con_lai_vnd.sum()), source="accounts_payable trang_thai = qua_han")
    big = ap_open.sort_values("con_lai_vnd", ascending=False).head(1)
    if len(big):
        b = big.iloc[0]
        tb.add("ap_largest", f"Hóa đơn NCC lớn nhất ({b.ten_nha_cung_cap}, hạn {b.due.strftime('%d/%m/%Y')})",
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
    tb.add("recurring_month", "Chi phí định kỳ mỗi tháng", float(rec.so_tien_moi_ky_vnd.sum()), source="recurring_expenses.so_tien_moi_ky_vnd")
    interest_rec = float(rec[rec.loai == "lai_vay"].so_tien_moi_ky_vnd.sum())

    # ---- orders -----------------------------------------------------------------------------------
    so = repo.rows("sales_orders", sme)
    out["orders"] = [{"id": r.order_id, "khach": r.ten_khach_hang, "gia_tri": float(r.gia_tri_hop_dong_vnd),
                      "chi_phi": float(r.chi_phi_thuc_hien_vnd), "giao": r.ngay_giao_du_kien, "thu": r.ngay_thu_tien_du_kien,
                      "nguon_tai_tro": int(r.la_nguon_tai_tro_don_hang)} for r in so.itertuples()]

    # ---- repayment capacity -----------------------------------------------------------------------
    interest = out["cash_12m"]["interest_paid"]
    int_src = "bank_transactions loai = chi_lai_vay (12 tháng)"
    if not interest:
        interest, int_src = 12 * interest_rec, "recurring_expenses loai = lai_vay × 12"
    cap = repayment_capacity(float(mf.ebitda_vnd.sum()) if len(mf) else None, interest, float(case.du_no_hien_huu_vnd), float(case.doanh_thu_12_thang_vnd))
    out["capacity"] = cap
    if interest:
        tb.add("interest_12m", "Lãi vay đã trả 12 tháng", interest, source=int_src)
    if cap["cover"] is not None:
        tb.add("interest_cover", "EBITDA / lãi vay (12 tháng)", round(cap["cover"], 2), unit="lần",
               formula="EBITDA 12 tháng / lãi vay 12 tháng; chưa gồm nợ gốc nên không phải DSCR", inputs=["ebitda_12m", "interest_12m"])
    if cap["debt_to_revenue"]:
        tb.add("debt_to_revenue", "Dư nợ / doanh thu 12 tháng", round(cap["debt_to_revenue"], 2), unit="lần", formula="dư nợ hiện hữu / doanh thu 12 tháng", inputs=["debt_outstanding", "revenue_12m"])

    # ---- focus segment layer (never changes the figures above) ------------------------------------
    out["focus_segment"], out["tet"] = is_focus(case), tet_flag(case, needed_by)
    out["collection_risk"] = risk = collection_risk(repo, case)
    tb.add("collection_risk", "Rủi ro thu nợ (ước tính)", risk, source="customers.xac_suat_thu",
           formula="Σ phải thu đang mở × (1 - xác suất thu); dòng riêng, không cộng vào thiếu hụt thực tế")
    if position["need"]:
        tb.add("need_with_risk", "Nhu cầu nếu tính thêm rủi ro thu nợ", position["need"] + risk, formula="nhu cầu vốn + rủi ro thu nợ", inputs=["need", "collection_risk"])

    # ---- bank-method cross-check (Appendix C banking note) ----------------------------------------
    if len(mf):
        cash_cost = float(mf.gia_von_vnd.sum() + mf.chi_phi_van_hanh_vnd.sum())
        dso, dio = out["receivables"]["avg_terms_days"] or 0.0, inventory_days(case.ma_nganh)
        ccc = round(max(dso + dio - (dpo or 0.0), 0.0))
        wc_need = cash_cost * ccc / 365
        own = float(case.tien_kha_dung_vnd) + float(case.du_no_hien_huu_vnd) + float(case.han_muc_chua_dung_vnd)
        bank_need = max(0.0, wc_need - own)
        tb.add("ccc_days", "Chu kỳ chuyển đổi tiền (ước tính)", ccc, unit="ngày",
               formula=f"số ngày khách nợ {dso:.0f} + số ngày tồn kho {dio} (giả định) - số ngày nợ nhà cung cấp {dpo or 0:.0f}")
        tb.add("wc_average", "Vốn lưu động bình quân cần có", wc_need, formula="(giá vốn + chi phí vận hành 12 tháng) × chu kỳ tiền / 365", inputs=["ccc_days"])
        tb.add("wc_sources", "Nguồn đang có", own, formula="tiền khả dụng + dư nợ hiện hữu + hạn mức chưa dùng", inputs=["cash_available", "debt_outstanding", "limit_unused"])
        tb.add("bank_method_need", "Phần còn thiếu theo phương pháp hạn mức", bank_need, formula="vốn lưu động bình quân - nguồn đang có", inputs=["wc_average", "wc_sources"])
        if not position["need"]:
            note = "Dự báo tuần không thiếu tiền."
        elif cap["level"] == "khong_du":
            note = "Cách tính này không dùng được cho hồ sơ này: dư nợ hiện có lớn so với doanh thu nên nguồn vốn nhìn có vẻ đủ, trong khi lợi nhuận không đủ trả lãi."
        elif bank_need < 0.2 * position["need"]:
            note = ("Tính bình quân cả năm, nguồn đang có gần đủ. Thiếu hụt trong dự báo tuần là do lệch thời điểm thu và chi, "
                    "nên phù hợp với khoản vốn ngắn hạn có ngày trả rõ, không phải tăng hạn mức thường xuyên.")
        else:
            note = "Cả hai cách tính đều cho thấy thiếu vốn: ngoài khoản ngắn hạn, RM nên xem lại hạn mức thường xuyên của khách."
        out["cross_check"] = {"cash_cost_12m": cash_cost, "dso": dso, "dio": dio, "dpo": dpo, "ccc": ccc, "wc_need": wc_need, "sources": own,
                              "bank_method_need": bank_need, "note": note,
                              "assumption": f"Dữ liệu không có số ngày tồn kho, nên tạm tính {dio} ngày theo ngành; RM cần hỏi khách."}

    # ---- liquidity-risk drivers (shared catalogue P01-P16) ------------------------------------------
    dr = out["drivers"]
    def add(code, evidence, facts):
        dr.append({"code": code, "title": PAIN[code], "evidence": evidence, "facts": facts})
    if len(overdue):
        add("P01", f"{len(overdue)} hóa đơn phải thu đã quá hạn", ["ar_overdue"])
    if out["orders"] and float(case.chi_phi_don_hang_vnd) > float(case.tien_kha_dung_vnd):
        add("P02", "Chi phí thực hiện hợp đồng đã ký lớn hơn tiền khả dụng", ["cash_available"])
    if out["receivables"]["open"] and supermarket / out["receivables"]["open"] >= 0.4:
        add("P03", "Phần lớn phải thu nằm ở chuỗi siêu thị với kỳ thanh toán dài", ["ar_open"])
    if float(case.doanh_thu_san_cho_ve_vnd) > 0:
        add("P04", "Doanh thu sàn TMĐT đang chờ về", [])
    if util is not None and util >= 0.9:
        add("P06", "Hạn mức hiện hữu đã dùng từ 90% trở lên", ["limit_utilization"])
    if case.loai_tsbd == "khong":
        add("P07", "Không có tài sản bảo đảm", ["collateral_value"])
    if str(case.ngay_thu_vu_du_kien) not in ("", "nan", "None"):
        add("P09", "Có vụ thu hoạch dự kiến, nhu cầu vốn theo mùa vụ", [])
    pos = position
    if pos["first_below_buffer_week"]:
        wk = pos["first_below_buffer_week"]
        s, e = week_dates(wk)
        sal = out["recurring"].get("luong")
        if sal and any((s + timedelta(days=i)).day == sal["ngay"] for i in range(7)):
            add("P11", "Kỳ trả lương rơi vào tuần bắt đầu thiếu tiền", ["recurring_month"])
    if len(ap_over):
        add("P12", "Có hóa đơn nhà cung cấp quá hạn", ["ap_overdue"])
    if out["orders"] and pos["need"] > 0:
        add("P13", "Có hợp đồng đã ký nhưng dự báo thiếu tiền", [])
    if case.no_qua_han == 1:
        add("P15", "Đang có nợ quá hạn tại tổ chức tín dụng", ["cic_group"])
    if margin_gap < 0 or (len(mf) and out["pnl"]["ebitda_avg_3m"] < 0):
        add("P16", "Biên gộp không đủ bù chi phí vận hành", ["margin_gap", "ebitda_avg_3m"] if len(mf) else ["margin_gap"])

    # ---- data-consistency checks (conflicting records) ------------------------------------------------
    chk = out["data_checks"]
    def flag(code, severity, text, facts=()):
        chk.append({"code": code, "severity": severity, "text": text, "facts": list(facts)})
    acct_sum = float(accts[accts.loai_tien == "VND"].so_du_kha_dung_vnd.sum())
    tb.add("accounts_vnd_balance", "Số dư khả dụng các tài khoản VND", acct_sum, source="bank_accounts.so_du_kha_dung_vnd (VND)")
    if abs(acct_sum - float(case.tien_kha_dung_vnd)) > 1_000_000:
        flag("D01", "cao", "Tiền khả dụng trong hồ sơ khác tổng số dư tài khoản VND", ["cash_available", "accounts_vnd_balance"])
    usd = accts[accts.loai_tien == "USD"]
    if len(usd):
        tb.add("usd_balance", "Số dư tài khoản USD (không cộng vào dự báo)", float(usd.so_du_so_sach_vnd.sum()), unit="USD",
               source="bank_accounts loai_tien = USD")
        flag("D02", "thông tin", "Có tài khoản USD; số dư USD không được cộng vào dự báo VND (quy ước bộ dữ liệu)", ["usd_balance"])
    if len(mf):
        rv = float(mf.doanh_thu_vnd.sum())
        if abs(rv - float(case.doanh_thu_12_thang_vnd)) / max(float(case.doanh_thu_12_thang_vnd), 1) > 0.05:
            flag("D03", "trung bình", "Doanh thu 12 tháng trong hồ sơ lệch >5% so với tổng báo cáo tháng", ["revenue_12m", "revenue_mf_12m"])
    rev = float(case.doanh_thu_12_thang_vnd)
    if rev and abs(receipts - rev) / rev > 0.25:
        flag("D04", "trung bình", "Tiền khách hàng trả qua tài khoản lệch >25% so với doanh thu khai báo; cần hỏi kênh thu khác (tiền mặt, tài khoản khác)",
             ["tx_customer_receipts_12m", "revenue_12m"])
    if float(case.du_no_hien_huu_vnd) > 0 and interest_rec == 0 and out["cash_12m"]["interest_paid"] == 0:
        flag("D05", "cao", "Có dư nợ nhưng không thấy chi phí lãi vay trong chi phí định kỳ và sao kê; dự báo có thể thiếu khoản trả nợ", ["debt_outstanding"])
    if float(case.han_muc_chua_dung_vnd) > float(case.han_muc_tong_vnd) and float(case.han_muc_tong_vnd) > 0:
        flag("D06", "cao", "Hạn mức chưa dùng lớn hơn tổng hạn mức", ["limit_unused", "limit_total"])
    if abs(float(confirmed.con_lai_vnd.sum()) - float(case.cong_no_xac_nhan_vnd)) > 1_000_000:
        flag("D07", "trung bình", f"Hồ sơ ghi công nợ đã xác nhận {num(float(case.cong_no_xac_nhan_vnd))} VND, nhưng hóa đơn có xác nhận cộng lại là {num(float(confirmed.con_lai_vnd.sum()))} VND. "
             "Hệ thống dùng số trong hồ sơ để tính số tiền ứng", ["ar_confirmed", "ar_confirmed_invoices"])
    if len(so):
        oc = float(so[so.la_nguon_tai_tro_don_hang == 1].chi_phi_thuc_hien_vnd.sum())
        tb.add("orders_cost", "Chi phí thực hiện đơn hàng đã ký (theo đơn)", oc, source="sales_orders.chi_phi_thuc_hien_vnd")
        if abs(oc - float(case.chi_phi_don_hang_vnd)) > 1_000_000:
            flag("D08", "trung bình", "Chi phí đơn hàng trong hồ sơ khác tổng chi phí theo đơn", ["orders_cost"])
        neg = so[so.gia_tri_hop_dong_vnd < so.chi_phi_thuc_hien_vnd]
        if len(neg):
            flag("D09", "cao", "Có hợp đồng mà chi phí thực hiện lớn hơn giá trị hợp đồng (lỗ trên hợp đồng)", ["orders_cost"])
    if (case.loai_tsbd == "khong") != (float(case.gia_tri_tsbd_vnd) == 0):
        flag("D10", "cao", "Loại tài sản bảo đảm và giá trị tài sản không khớp nhau", ["collateral_value"])
    fc = repo.rows("weekly_cashflow_forecast", sme).sort_values("tuan")
    if len(fc) and abs(float(fc.iloc[0].so_du_dau_vnd) - float(case.tien_kha_dung_vnd)) > 1_000_000:
        flag("D11", "cao", "Số dư đầu tuần 1 của dự báo khác tiền khả dụng", ["cash_available"])
    pend = float(accts.giao_dich_cho_xu_ly_vnd.fillna(0).sum())
    if pend:
        flag("D12", "trung bình", "Có giao dịch đang chờ xử lý trên tài khoản", [])
    if str(case.ngay_chi_trong_yeu) in ("", "nan", "None"):
        flag("D13", "thông tin", "Hồ sơ không ghi ngày chi bắt buộc; dùng ngày đầu tuần thiếu hụt đầu tiên làm mốc cần tiền", [])
    docs = repo.rows("credit_file_items", sme)
    missing = docs[docs.trang_thai == "thieu"]
    if len(missing):
        add("P08", "Còn thiếu: " + ", ".join(missing.ten_ho_so), [])
        if "uy_quyen_cic" in set(missing.ma_ho_so):
            flag("D16", "cao", "Giấy ủy quyền tra cứu CIC còn thiếu trong hồ sơ: đồng ý ghi trên hệ thống chưa thay được bản khách ký", [])
    if len(tx):
        first_tx = _d(tx.ngay.min())
        span = (eval_date() - first_tx).days / 30.4
        if span > int(case.so_thang_hoat_dong) + 1.5:
            flag("D15", "cao", f"Hồ sơ ghi hoạt động {int(case.so_thang_hoat_dong)} tháng, nhưng sao kê có giao dịch từ {first_tx:%d/%m/%Y} (khoảng {span:.0f} tháng): "
                 "cần hỏi ngày bắt đầu kinh doanh và chủ tài khoản", [])
    if cap["debt_to_revenue"] and cap["debt_to_revenue"] > P("debt_to_revenue_warn"):
        flag("D17", "cao", f"Dư nợ bằng {cap['debt_to_revenue']:.2f} lần doanh thu 12 tháng".replace(".", ",") + ": cần hỏi mục đích và lịch trả của khoản nợ hiện có", ["debt_to_revenue"])
    if hkd:
        flag("D14", "thông tin", "Hộ kinh doanh không có báo cáo tài chính: đánh giá bằng dòng tiền tài khoản, hóa đơn điện tử và tờ khai thuế", ["tx_customer_receipts_12m"])
    return out
