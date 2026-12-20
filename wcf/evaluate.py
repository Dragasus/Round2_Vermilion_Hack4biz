"""Evaluate: every in-scope product (eligibility, amount, total cost, disbursement time,
days of use vs tenor, collateral, documents, risk) plus non-credit options.

Amount  = min(need, product cap, funding-source value x advance rate)
Cost    = amount x (annual rate x days of use / 365 + upfront fee)
Days of use run from the date the money is needed to the date the named repayment source
arrives (receivable, order, export documents, harvest) or, for general lines, to the week
in which the forecast balance is back above the buffer.
"""
from datetime import date, timedelta

from . import eligibility as EL
from .i18n_data import HOUSEHOLD
from .forecast import cash_position, simulate_financing, week_dates, week_of
from .fmt import num
from .params import P, eval_date, documents

GROUP_LABEL = {
    "han_muc_san_co": "Existing credit line", "thau_chi": "Overdraft", "vay_von_luu_dong": "Working-capital loan",
    "bao_thanh_toan": "Factoring", "tai_tro_don_hang": "Purchase order financing", "tai_tro_chuoi": "Supply chain finance",
    "xuat_khau": "Export document discounting", "nong_nghiep": "Seasonal agricultural loan", "tmdt": "Marketplace revenue advance",
    "fintech": "Fintech quick loan",
}
SELF_LIQUIDATING = ("khoan_phai_thu", "chuoi_cung_ung", "don_hang")
RISK_NOTE = {
    "han_muc_san_co": "Using up the existing line leaves less room for unexpected payments.",
    "thau_chi": "An overdraft is short-term money; if receipts slow down, the balance stays drawn and the cost grows.",
    "vay_von_luu_dong": "Needs valued assets or inventory; disbursed against documents, so prepare the file early.",
    "bao_thanh_toan": "Depends on the buyer paying on time; if the buyer pays late, the business still has to repay.",
    "tai_tro_don_hang": "Delivery risk: if the order is cancelled or late, the repayment source disappears.",
    "tai_tro_chuoi": "Depends on the anchor buyer; limited by the buyer's programme.",
    "xuat_khau": "Risk of document discrepancies and exchange-rate risk.",
    "nong_nghiep": "Crop-season risk and produce prices at harvest.",
    "tmdt": "Very short tenor; depends on the marketplace settlement calendar.",
    "fintech": "Expensive; use only short-term when other channels are too slow.",
}
# products whose risk differs from their group's note
RISK_BY_PRODUCT = {
    "P-VPB-HKD": "Unsecured, based on the household's cash flow: if sales fall, the repayment source goes; check statements against e-invoices.",
    "P-VPB-REV": "1% fee on each drawing; assets or inventory used as security must be valued before disbursement.",
    "P-TCB-OD": "Unsecured, capped at VND 2bn; if receipts slow down, the balance stays drawn and the cost grows.",
    "P-VPB-OD-HDDT": "Higher rate than secured lending; the VND 500m cap only covers small gaps.",
    "P-VPB-GROW": "High rate, capped at VND 500m; use only short-term when other channels are too slow.",
    "P-MB-WC": "Inventory must be valued (40% advance) and may not leave the warehouse before repayment; prepare the file early.",
}


def _date(x):
    s = str(x)
    return date.fromisoformat(s[:10]) if s not in ("", "nan", "None", "NaT") else None


def timing(case, pos, as_of=None, base_pos=None):
    """When is the money needed and how many days are available?

    as_of    - the day the RM opens the file (default: the dataset's evaluation date).
    base_pos - forecast without the what-if scenario. When a scenario moves the shortage, the
               date needed moves with it instead of staying on the original payment date.
    """
    ev = as_of or eval_date()
    critical = _date(case.ngay_chi_trong_yeu)
    first = pos["first_below_buffer_week"]
    first_start = week_dates(first)[0] if first else None
    needed_by = critical or first_start
    basis = "mandatory payment date in the file" if critical else (
        f"first day of week {first}, the first week below the safety buffer" if first else None)
    base_first = base_pos["first_below_buffer_week"] if base_pos else first
    if critical and pos.get("scenario_applied") and first != base_first:
        if first is None:
            needed_by, basis = None, None
        elif first > week_of(critical):
            s, e = week_dates(first)
            moved = [_date(m.get("to_date")) for m in pos["scenario_applied"] if m["direction"] == "outflow" and m.get("to_date")]
            inside = [d for d in moved if d and s <= d <= e]
            needed_by = min(inside) if inside else s
            basis = f"what-if scenario moves the shortfall to week {first}"
        elif first_start < critical:
            needed_by, basis = first_start, f"what-if scenario brings the shortfall forward to week {first}"
    if needed_by and needed_by < ev:
        needed_by = ev
    days_to = (needed_by - ev).days if needed_by else None
    capped = days_to
    if days_to is not None and first == 1:
        capped = min(days_to, P("urgent_days"))
    self_fund = int(case.so_ngay_co_the_tu_xoay or 0)
    available = None if capped is None else capped + self_fund
    urgent = days_to is not None and days_to <= P("urgent_days") and self_fund == 0
    return {"as_of": ev, "critical_date": critical, "needed_by": needed_by, "days_to_needed": days_to,
            "self_fund_days": self_fund, "days_available": available, "urgent": urgent,
            "needed_by_basis": basis}


def rate_for(case, p):
    if p.nguon_tai_san == "han_muc_hien_huu":
        return float(case.lai_suat_han_muc_hien_huu), "rate of the existing line in the file"
    lo, hi = float(p.lai_suat_nam_toi_thieu), float(p.lai_suat_nam_toi_da)
    if lo == hi:
        return lo, "fixed rate in the product list"
    pos = P("cic_rate_position")[str(int(min(case.nhom_no_cic, 5)))]
    if case.so_nam_hoat_dong < P("young_business_years"):
        pos = min(1.0, pos + P("young_business_rate_add"))
    return round(lo + pos * (hi - lo), 4), f"interpolated in the {lo:.1%}-{hi:.1%} range by CIC group (illustrative assumption)"


def _source_value(case, p):
    src = p.nguon_tai_san
    return {
        "han_muc_hien_huu": float(case.han_muc_chua_dung_vnd),
        "khoan_phai_thu": float(case.cong_no_xac_nhan_vnd), "chuoi_cung_ung": float(case.cong_no_xac_nhan_vnd),
        "don_hang": float(case.chi_phi_don_hang_vnd), "chung_tu_xuat": float(case.chung_tu_xuat_vnd),
        "san_tmdt": float(case.doanh_thu_san_cho_ve_vnd), "nong_san": float(case.gia_tri_tsbd_vnd),
        "tsbd_cung": float(case.gia_tri_tsbd_vnd), "hang_ton_hoac_tsbd": float(case.gia_tri_tsbd_vnd),
    }.get(src)


def _cap(case, p):
    cap = float(p.han_muc_toi_da_vnd)
    if p.ma_san_pham == "P-VPB-REV" and case.loai_tsbd not in EL.HARD | EL.INVENTORY:
        return P("rev_unsecured_cap_vnd"), "unsecured by CIC + revenue: VND 2bn cap"
    return (cap if cap > 0 else None), "product cap"


def _repay(end, text, kind, plain, **extra):
    """text = wording for the RM; plain = wording for the owner (no codes, no week numbers)."""
    return {"date": end, "text": text, "kind": kind, "plain": plain, "spike": None, "linked_bill": None, **extra}


def _open_ar(repo, case):
    ar = repo.rows("accounts_receivable", case.sme_id)
    ar = ar[ar.con_lai_vnd > 0].copy()
    ar["due"] = ar.ngay_thu_du_kien.map(_date)
    return ar


def repayment_source(repo, case, p, pos, needed_by, amount):
    """Name the inflow that repays the money and its date (see _repay)."""
    src = p.nguon_tai_san
    ar = _open_ar(repo, case)
    adv = float(p.ty_le_ung_truoc) or 1.0
    if src in ("khoan_phai_thu", "chuoi_cung_ung"):
        # only receivables collected after the money is needed can repay it; earlier ones are already in the forecast
        conf = ar[(ar.xac_nhan_cong_no == 1) & (ar.due > needed_by)].sort_values("due")
        # the receivable recorded as confirmed in the case file is the one pledged, if it can be identified
        pledged = conf[(conf.con_lai_vnd - float(case.cong_no_xac_nhan_vnd)).abs() <= 1_000_000]
        if len(pledged):
            conf = pledged
        acc = 0.0
        for r in conf.itertuples():
            acc += r.con_lai_vnd
            if acc * adv >= amount - 1:
                return _repay(r.due, f"Confirmed receivable {r.invoice_id} from {r.ten_khach_hang}, VND {num(r.con_lai_vnd)}, expected {r.due:%d/%m/%Y}",
                              "receivable", f"payment from {r.ten_khach_hang[:1].lower() + r.ten_khach_hang[1:]}, expected on {r.due:%d/%m/%Y}", buyer=r.ten_khach_hang, invoice=r.invoice_id)
    if src == "don_hang":
        so = repo.rows("sales_orders", case.sme_id)
        so = so[so.la_nguon_tai_tro_don_hang == 1]
        if len(so):
            r = so.sort_values("ngay_thu_tien_du_kien").iloc[-1]
            d = _date(r.ngay_thu_tien_du_kien)
            return _repay(d, f"Proceeds of contract {r.order_id} with {r.ten_khach_hang}, VND {num(r.gia_tri_hop_dong_vnd)}, expected {d:%d/%m/%Y}",
                          "order", f"proceeds of the signed contract with {r.ten_khach_hang[:1].lower() + r.ten_khach_hang[1:]}, expected on {d:%d/%m/%Y}", buyer=r.ten_khach_hang)
    if src == "chung_tu_xuat":
        ex = ar[ar.bo_chung_tu_xuat == 1].sort_values("due")
        if len(ex):
            r = ex.iloc[-1]
            return _repay(r.due, f"Proceeds of export documents {r.invoice_id} ({r.ten_khach_hang}), expected {r.due:%d/%m/%Y}",
                          "export", f"export proceeds, expected on {r.due:%d/%m/%Y}", buyer=r.ten_khach_hang, invoice=r.invoice_id)
    if src == "san_tmdt":
        mk = ar[ar.phan_loai_khach == "san_tmdt"].sort_values("due")
        if len(mk):
            r = mk.iloc[-1]
            return _repay(r.due, f"Marketplace sales pending ({r.ten_khach_hang}), expected {r.due:%d/%m/%Y}", "marketplace",
                          f"marketplace sales pending, expected on {r.due:%d/%m/%Y}")
        d = needed_by + timedelta(days=P("ecom_payout_days"))
        return _repay(d, f"Marketplace sales pending, assuming payout after {P('ecom_payout_days')} days", "marketplace", f"marketplace sales pending, expected on {d:%d/%m/%Y}")
    if src == "nong_san" and _date(case.ngay_thu_vu_du_kien):
        d = _date(case.ngay_thu_vu_du_kien)
        return _repay(d, f"Harvest sales expected {d:%d/%m/%Y}", "harvest", f"harvest sales, expected on {d:%d/%m/%Y}")
    return general_repayment(repo, case, pos, needed_by, amount)


def _critical_bill(repo, case, needed_by):
    """Largest open supplier bill due in the week the money is needed."""
    if needed_by is None:
        return None
    ap = repo.rows("accounts_payable", case.sme_id)
    ap = ap[ap.con_lai_vnd > 0].copy()
    ap["due"] = ap.han_thanh_toan.map(_date)
    hit = ap[ap.due.map(lambda d: d is not None and week_of(d) == week_of(needed_by))].sort_values("con_lai_vnd", ascending=False)
    return hit.iloc[0] if len(hit) else None


def general_repayment(repo, case, pos, needed_by=None, amount=0.0):
    rw = pos["recovery_week"]
    if rw is None:
        end = week_dates(P("horizon_weeks"))[1]
        if pos.get("recovers_after_horizon"):
            end = end + timedelta(days=pos["est_days_after_horizon"])
            return _repay(end, f"Business cash flow after week 26: at the average weekly trend of VND {num(pos['underlying_weekly_trend'])} (largest one-off receipt removed), "
                          f"the balance returns to the safety buffer around {end:%d/%m/%Y} (extrapolated, the RM should verify)", "extrapolated",
                          f"accumulated business profit, expected around {end:%d/%m/%Y}")
        return _repay(end, "No repayment source identified: the balance does not return to the safety buffer and the trend does not improve", "none",
                      "no repayment source identified yet")
    s, e = week_dates(rw)
    w = pos["weeks"][rw - 1]
    window = f"{s:%d/%m}-{e:%d/%m/%Y}"
    ar = _open_ar(repo, case)
    named = ar[(ar.due >= s) & (ar.due <= e)].sort_values("con_lai_vnd", ascending=False)
    if len(named) and float(named.iloc[0].con_lai_vnd) >= amount:  # one invoice that repays the whole loan
        r = named.iloc[0]
        return _repay(r.due, f"Receivable {r.invoice_id} from {r.ten_khach_hang}, VND {num(r.con_lai_vnd)}, expected "
                      f"{r.due:%d/%m/%Y} (week {rw}, when the balance is back above the safety buffer)", "receivable",
                      f"payment from {r.ten_khach_hang[:1].lower() + r.ten_khach_hang[1:]}, expected on {r.due:%d/%m/%Y}", buyer=r.ten_khach_hang, invoice=r.invoice_id)
    inflows = sorted(x["thu"] for x in pos["weeks"])
    base = inflows[len(inflows) // 2]
    spike = w["thu"] - base
    if w["thu"] >= P("spike_multiple") * base:
        bill = _critical_bill(repo, case, needed_by)
        if bill is not None and 0.8 <= spike / float(bill.con_lai_vnd) <= 1.5:
            link = {"id": bill.bill_id, "amount": float(bill.con_lai_vnd), "due": bill.due}
            return _repay(s, f"Sales of the goods bought on invoice {bill.bill_id} (VND {num(bill.con_lai_vnd)}, due {bill.due:%d/%m/%Y}), expected {window}: "
                          f"that week brings in VND {num(w['thu'])}, about VND {num(spike)} above a normal week. Inferred from the forecast, no sales invoice or contract yet: the RM should verify",
                          "forecast", f"sales of the incoming goods, expected around {window}", spike=spike, linked_bill=link)
        return _repay(s, f"Large receipt expected {window}: VND {num(w['thu'])}, about VND {num(spike)} above a normal week; "
                      "not tied to a specific invoice or contract, so the RM should verify", "forecast",
                      f"a large sales receipt, expected around {window}", spike=spike)
    return _repay(s, f"Accumulated business receipts up to {window} (VND {num(w['thu'])} that week), when the balance is back above the safety buffer; "
                  "no single large invoice, so the RM should verify", "forecast", f"weekly sales receipts, expected to be enough around {window}")


def doc_checklist(repo, case, group, code=None):
    cfg = documents()
    hkd = case.loai_hinh == HOUSEHOLD
    have = {r.ma_ho_so: r.trang_thai for r in repo.rows("credit_file_items", case.sme_id).itertuples()}
    items = []
    for d in cfg["general_household" if hkd else "general_enterprise"]:
        st = have.get(d["code"], "chua_ro")
        items.append({**d, "status": st, "scope": "chung"})
    specific = cfg.get("by_product", {}).get(code)
    for d in (specific if specific is not None else cfg["by_group"].get(group, [])):
        items.append({**d, "status": "can_bo_sung", "scope": "for this product"})
    return items


def missing_from_customer(docs):
    return [d for d in docs if d["status"] != "co_san" and not d["fetch"]]


def deadline(row, tm, docs):
    """Filing dates for a product.

    submit_by  - last day that still works, counting the days the customer can bridge alone (Appendix A, condition 9).
    on_time_by - last day for the money to arrive by the payment date itself, with no bridging.
    start_by   - when the customer must start preparing papers to make the earlier of the two.
    """
    if not tm["needed_by"]:
        return {"submit_by": None, "start_by": None, "on_time_by": None, "bridge_days": 0, "prep_days": 0, "days_left": None, "deadline_status": None}
    prep = P("doc_prep_days") if missing_from_customer(docs) else 0
    submit = tm["as_of"] + timedelta(days=tm["days_available"] - row["disb_days"])
    left = (submit - tm["as_of"]).days
    status = "het_kip" if left < 0 else ("gap" if left < prep else "con_kip")
    on_time = submit - timedelta(days=tm["self_fund_days"])
    aim = on_time if on_time >= tm["as_of"] else submit
    return {"submit_by": submit, "start_by": max(tm["as_of"], aim - timedelta(days=prep)), "on_time_by": on_time if aim == on_time else None,
            "bridge_days": tm["self_fund_days"], "prep_days": prep, "days_left": left, "deadline_status": status}


def stress(row):
    """Cost and tenor if the repayment inflow arrives late."""
    out = []
    for wk in P("stress_delay_weeks"):
        days = row["days_of_use"] + 7 * wk
        out.append({"weeks": wk, "days": days, "cost": row["amount"] * (row["rate"] * days / 365 + row["fee"]),
                    "repay_date": row["repayment_date"] + timedelta(days=7 * wk), "tenor_ok": days <= row["tenor_max"]})
    return out


def evaluate_products(repo, case, pos, tm, prefs=None):
    need = pos["need"]
    no_collateral = bool((prefs or {}).get("no_collateral"))
    out = []
    for p in repo.products.itertuples():
        if not EL.in_scope(case, p):
            continue
        viol = list(EL.violations(case, p))
        ok, cond, reason = EL.check(case, p)
        row = {"code": p.ma_san_pham, "name": p.ten_san_pham, "provider": p.nha_cung_cap, "group": p.nhom,
               "group_label": GROUP_LABEL.get(p.nhom, p.nhom), "vpbank": EL.is_vpbank(p, case),
               "eligible": ok, "blocking_condition": cond, "reason": reason, "type": "credit",
               "rate_basis": p.co_so_lai_suat, "url": p.url_tham_chieu if str(p.url_tham_chieu) != "nan" else None,
               "collateral": p.yeu_cau_tsbd, "source_type": p.nguon_tai_san, "disb_days": int(p.so_ngay_giai_ngan),
               "tenor_max": int(p.ky_han_toi_da_ngay), "fee": float(p.phi_khoan_vay_pct),
               "advance_rate": float(p.ty_le_ung_truoc), "product_cap": float(p.han_muc_toi_da_vnd) or None,
               "violations": [{"condition": c, "reason": t} for c, t in viol]}
        if not ok:
            out.append(row)
            continue
        cap, cap_note = _cap(case, p)
        src_val = _source_value(case, p)
        adv = float(p.ty_le_ung_truoc)
        limits = {"need": need}
        if cap is not None:
            limits["cap"] = cap
        if src_val is not None:
            limits["source"] = src_val * adv
        row["uses_collateral"] = p.yeu_cau_tsbd in ("cung", "hang_ton", "dat_nong_nghiep")
        if p.ma_san_pham == "P-VPB-REV" and case.loai_tsbd in EL.HARD | EL.INVENTORY:
            unsecured_ok = case.nhom_no_cic == 1 and case.doanh_thu_12_thang_vnd >= 20e9
            if no_collateral and unsecured_ok:  # condition 10 also accepts CIC 1 + revenue >= 20bn, capped
                limits["cap"], cap_note = P("rev_unsecured_cap_vnd"), "unsecured by CIC + revenue: VND 2bn cap"
            else:
                limits["source"] = float(case.gia_tri_tsbd_vnd)
                row["uses_collateral"] = True
        amount = float(min(limits.values())) if need > 0 else 0.0
        capacity = float(min(v for k, v in limits.items() if k != "need")) if len(limits) > 1 else None
        rate, rate_note = rate_for(case, p)
        start = tm["needed_by"] or eval_date()
        rp = repayment_source(repo, case, p, pos, start, amount)
        end = rp["date"]
        docs = doc_checklist(repo, case, p.nhom, p.ma_san_pham)
        days = max(P("min_days_of_use"), (end - start).days) if end else P("min_days_of_use")
        cost = amount * (rate * days / 365 + float(p.phi_khoan_vay_pct))
        ratio = days / int(p.ky_han_toi_da_ngay)
        on_time = tm["days_available"] is None or int(p.so_ngay_giai_ngan) <= tm["days_available"] + P("late_risk_tolerance_days")
        row.update({
            "amount": amount, "capacity": capacity, "binding_limit": min(limits, key=limits.get) if need > 0 else None,
            "cap_note": cap_note, "source_value": src_val,
            "coverage": (amount / need) if need else 0.0, "rate": rate, "rate_note": rate_note,
            "days_of_use": days, "cost": cost, "cost_ratio": (cost / amount) if amount else None,
            "disb_date": tm["as_of"] + timedelta(days=int(p.so_ngay_giai_ngan)), "on_time": on_time,
            "tenor_ratio": ratio, "repayment_source": rp["text"], "repayment_plain": rp["plain"], "repayment_kind": rp["kind"],
            "repayment_date": end, "repayment_buyer": rp.get("buyer"), "repayment_invoice": rp.get("invoice"),
            "repayment_spike": rp["spike"], "linked_bill": rp["linked_bill"],
            "risk": RISK_BY_PRODUCT.get(p.ma_san_pham, RISK_NOTE.get(p.nhom, "")), "documents": docs,
            "missing_docs": [d["name"] for d in missing_from_customer(docs)],
            "bank_fetch_docs": [d["name"] for d in docs if d["status"] != "co_san" and d["fetch"]],
            **deadline({"disb_days": int(p.so_ngay_giai_ngan)}, tm, docs),
        })
        row["after"] = simulate_financing(pos, [(week_of(start), amount)], [(week_of(end), amount + cost)]) if amount else None
        row["stress"] = stress(row) if amount else []
        if p.nguon_tai_san == "don_hang":
            so = repo.rows("sales_orders", case.sme_id)
            so = so[so.la_nguon_tai_tro_don_hang == 1]
            margin = float((so.gia_tri_hop_dong_vnd - so.chi_phi_thuc_hien_vnd).sum()) if len(so) else None
            row["order_margin"] = margin
            row["loss_order"] = margin is not None and margin < 0
        out.append(row)
    return out


def score(row, tm, focus=False):
    w = P("weights_urgent") if tm["urgent"] else P("weights_normal")
    cost_score = min(1.0, max(0.0, (P("cost_score_ceiling") - (row["cost_ratio"] or 0)) / P("cost_score_ceiling")))
    timely = 1.0 if row["on_time"] else P("late_timeliness_score")
    r = row["tenor_ratio"]
    tenor = 1.0 if r <= 1 else (0.5 if r <= P("tenor_penalty_ratio") else 0.0)
    cov = min(1.0, row["coverage"])
    s = 100 * (w["coverage"] * cov + w["cost"] * cost_score + w["timeliness"] * timely + w["tenor"] * tenor)
    if r > P("tenor_penalty_ratio"):
        s -= P("tenor_penalty_points")
    bonus = P("self_liquidating_bonus") if focus and row["source_type"] in SELF_LIQUIDATING else 0
    return round(min(100.0, s + bonus), 1), {"coverage": cov, "cost": cost_score, "timeliness": timely, "tenor": tenor, "segment_bonus": bonus,
                         "weights": "urgent" if tm["urgent"] else "normal"}


def non_credit_options(repo, case, pos, tm, fc_rows, analysis):
    """Non-credit actions, sized by re-running the forecast with the cash item moved (no new money)."""
    need = pos["need"]
    opts = []
    if need <= 0:
        return opts
    first = pos["first_below_buffer_week"] or 1
    low = pos["min_week"]
    ext = P("supplier_extension_days")
    # 1) supplier extension for bills due inside the shortage window
    moves, names = [], []
    for it in analysis["payables"]["items"]:
        d = _date(it["han"])
        if d is None or d < tm["as_of"]:
            continue
        wk = week_of(d)
        if first <= wk <= low:
            moves.append({"direction": "outflow", "amount": it["con_lai"], "from_week": wk,
                          "to_week": week_of(d + timedelta(days=ext)), "label": f"Extend {it['id']}", "to_date": (d + timedelta(days=ext)).isoformat()})
            names.append(f"{it['ncc']} ({it['id']}, due {d:%d/%m/%Y}, VND {num(it['con_lai'])})")
    if moves:
        new = cash_position(case, fc_rows, {"moves": moves})
        relief = max(0.0, min(need, new["min_balance"] - pos["min_balance"]))
        if relief > 0:
            opts.append({"code": "NC-SUPPLIER", "type": "non_credit", "eligible": True,
                         "name": f"Negotiate {ext} more days with the supplier",
                         "group_label": "Supplier terms", "amount": relief, "coverage": relief / need,
                         "cost": 0.0, "certainty": "Depends on the supplier agreeing; may lose an early-payment discount",
                         "docs_note": "Contract annex or the supplier's letter agreeing to the extension", "risk": "The supplier may refuse, tighten terms or drop the early-payment discount",
                         "detail": "Invoices in the shortfall window: " + "; ".join(names),
                         "remaining_need_after": max(0.0, need - relief), "moves": moves})
    # 2) collect overdue receivables / ask the largest buyer to pay early
    ar_items = analysis["receivables"]["items"]
    overdue = [i for i in ar_items if i["trang_thai"] == "qua_han"]
    if overdue:
        amt = sum(i["con_lai"] for i in overdue)
        opts.append({"code": "NC-COLLECT", "type": "non_credit", "eligible": True,
                     "name": "Collect overdue receivables", "group_label": "Collections",
                     "amount": None, "coverage": None, "pull_forward": amt, "cost": 0.0,
                     "certainty": "Low to medium: already overdue, waiting for the buyer to confirm a date",
                     "docs_note": "Receivable reconciliation and the buyer's payment schedule", "risk": "The buyer may stay late; pressing hard can hurt the sales relationship",
                     "detail": f"{len(overdue)} overdue invoices, VND {num(amt)} in total. It only brings cash in earlier: the forecast already includes open invoices, so it does not reduce the need"})
    nb = tm["needed_by"]
    later = sorted([i for i in ar_items if i["trang_thai"] != "qua_han" and _date(i["du_kien"]) and nb and _date(i["du_kien"]) > nb],
                   key=lambda i: -i["con_lai"])
    if later and nb:
        it = later[0]
        d = _date(it["du_kien"])
        mv = [{"direction": "inflow", "amount": it["con_lai"], "from_week": week_of(d), "to_week": week_of(nb),
               "label": f"Collect {it['id']} early"}]
        if 1 <= week_of(d) <= P("horizon_weeks"):
            new = cash_position(case, fc_rows, {"moves": mv})
            relief = max(0.0, min(need, new["min_balance"] - pos["min_balance"]))
            if relief > 0:
                opts.append({"code": "NC-EARLYPAY", "type": "non_credit", "eligible": True,
                             "name": f"Ask {it['khach']} to pay early", "group_label": "Early collection",
                             "amount": relief, "coverage": relief / need, "cost": 0.0,
                             "certainty": "Low: large buyers rarely pay early without a discount",
                             "docs_note": "Early-payment agreement and the discount rate", "risk": "Usually needs a discount for the buyer; the rate is not in the data",
                             "detail": f"Invoice {it['id']} VND {num(it['con_lai'])}, due {d:%d/%m/%Y}",
                             "remaining_need_after": max(0.0, need - relief), "moves": mv})
    # 3) owner funds / smaller scope - always listed, amount unknown
    opts.append({"code": "NC-OWNER", "type": "non_credit", "eligible": True, "name": "Owner funds or smaller purchases",
                 "group_label": "Owner funds / scale", "amount": None, "coverage": None, "cost": 0.0,
                 "certainty": "Depends on the owner's means; the RM should ask directly",
                 "docs_note": "No credit file needed", "risk": "Buying less may lose peak-season sales",
                 "detail": "Covers the part of the need that financing does not"})
    return opts
