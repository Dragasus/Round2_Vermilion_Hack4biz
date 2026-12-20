"""Price of a Document: what is it worth to obtain a missing paper or condition?

For every condition the customer (or the buyer) can change, the engine is re-run as if it were met.
Value = cost of today's recommendation - cost of the new one. A cheaper product that leaves the
balance negative again after it is repaid has no value, and the reason is stated.
Not priced: CIC group, overdue debt, industry, business age, revenue - they cannot be changed in time.
"""
from .data import RepoView
from .eligibility import AGRI
from .evaluate import _date, evaluate_products
from .fmt import num, pct
from .params import P
from .recommend import rank

CHANGEABLE = {6, 7, 8, 9, 10}


def _needs(row, has_confirmed_ar):
    """Which single paper would clear every failed condition of this product? None if not one paper."""
    conds = {v["condition"] for v in row["violations"]}
    if not conds <= CHANGEABLE:
        return None
    need = set()
    for c in conds:
        if c == 6:
            need.add("hddt" if row["code"] == "P-VPB-OD-HDDT" else None)
        elif c == 7:
            need.add("scf" if has_confirmed_ar else None)
        elif c in (8, 10):
            need.add(None if row["collateral"] == "dat_nong_nghiep" else "tsbd")
        elif row["source_type"] == "khoan_phai_thu":
            need.add("ar")
        else:
            need.add("tsbd" if row["source_type"] in ("tsbd_cung", "hang_ton_hoac_tsbd") else None)
    return next(iter(need)) if len(need) == 1 else None


def _apply(repo, case, kind, need, invoices=None):
    """A copy of the case in which the document exists. The stored data is never changed."""
    c, tables = case.copy(), {}
    if kind == "ar":
        ar = repo.rows("accounts_receivable", case.sme_id)
        hit = ar.invoice_id.isin(invoices)
        ar.loc[hit, "xac_nhan_cong_no"] = 1
        c["cong_no_xac_nhan_vnd"] = float(case.cong_no_xac_nhan_vnd) + float(ar[hit].con_lai_vnd.sum())
        tables["accounts_receivable"] = ar
    elif kind == "tsbd":
        c["loai_tsbd"], c["gia_tri_tsbd_vnd"] = "bat_dong_san", need / P("unlock_advance_rate")
    elif kind == "hddt":
        c["co_hoa_don_dien_tu"] = 1
    elif kind == "scf":
        c["co_chuong_trinh_chuoi"] = 1
    return RepoView(repo, case.sme_id, c, tables), c


def _options(repo, case, products, tm, need):
    """(kind, title, invoices, who) for every paper that would open at least one product."""
    kinds = {_needs(r, float(case.cong_no_xac_nhan_vnd) > 0) for r in products if not r["eligible"]} - {None}
    out = []
    if "ar" in kinds:
        ar = repo.rows("accounts_receivable", case.sme_id)
        cust = repo.rows("customers", case.sme_id)
        anchors = set(cust[cust.la_anchor == 1].customer_id)
        ar = ar[(ar.con_lai_vnd > 0) & (ar.xac_nhan_cong_no == 0) & ar.customer_id.isin(anchors) & (ar.trang_thai != "qua_han")]
        ar = ar[[_date(x) is not None and _date(x) > tm["needed_by"] for x in ar.ngay_thu_du_kien]]
        groups = [(n, g) for n, g in ar.groupby("ten_khach_hang")] if len(ar) else []
        for name, g in groups:
            out.append(("ar", f"{name} confirms VND {num(g.con_lai_vnd.sum())} of receivables in writing", list(g.invoice_id), "Buyer"))
        if len(groups) > 1:
            out.append(("ar", f"All major buyers confirm VND {num(ar.con_lai_vnd.sum())} of receivables in writing", list(ar.invoice_id), "Buyer"))
    if "tsbd" in kinds and case.loai_tsbd not in AGRI:
        out.append(("tsbd", f"Real estate worth at least VND {num(need / P('unlock_advance_rate'))} as collateral (assuming the customer has it)", None, "Customer"))
    if "hddt" in kinds:
        out.append(("hddt", "Register for e-invoicing", None, "Customer"))
    if "scf" in kinds:
        out.append(("scf", "The buyer opens a supply chain finance programme with the bank", None, "Buyer"))
    return out


def _judge(opened, plan):
    """(product to show, verdict, saving, note)."""
    full = P("coverage_full")
    safe = [r for r in opened if r["coverage"] >= full and not r["after"]["reshort"] and r["on_time"]]
    if safe:
        r = min(safe, key=lambda x: x["cost"])
        if plan is None:
            return r, "mo_kenh", None, f"Makes a product available that covers {pct(r['coverage'], 0)} of the need; no suitable product is available now."
        saving = plan["cost"] - r["cost"]
        if saving > 0:
            return r, "dang_lam", saving, f"Cheaper than {plan['code']} for the same need."
        return r, "khong_re_hon", saving, f"Makes {r['code']} available, but it costs more than {plan['code']}."
    r = max(opened, key=lambda x: (round(x["coverage"], 2), -x["cost_ratio"]))
    if r["after"]["reshort"]:
        return r, "khong_giai_quyet", None, (f"{r['code']} covers {pct(r['coverage'], 0)} of the need for {r['days_of_use']} days. After repayment the balance goes negative again by "
                                             f"VND {num(r['after']['reshort_amount'])}: cheaper, but it does not solve the shortfall.")
    if not r["on_time"]:
        return r, "khong_giai_quyet", None, f"{r['code']} takes {r['disb_days']} days to disburse, too late for the date needed."
    return r, "phu_mot_phan", None, f"{r['code']} covers only {pct(r['coverage'], 0)} of the need; another source is needed."


ORDER = ("dang_lam", "mo_kenh", "phu_mot_phan", "khong_giai_quyet", "khong_re_hon")


def price_documents(repo, case, pos, tm, prefs, products, plan):
    """plan = today's recommended product row (or None when nothing is suitable)."""
    need, rows = pos["need"], []
    if not need or tm["needed_by"] is None:
        return rows
    before = {r["code"] for r in products if r["eligible"]}
    for kind, title, invoices, who in _options(repo, case, products, tm, need):
        view, changed = _apply(repo, case, kind, need, invoices)
        opened = [r for r in rank(evaluate_products(view, changed, pos, tm, prefs), tm, prefs) if r["code"] not in before]
        if not opened:
            continue
        r, verdict, saving, note = _judge(opened, plan)
        rows.append({"kind": kind, "title": title, "who": who, "opens": [x["code"] for x in opened], "product": r["code"], "product_name": r["name"],
                     "provider": r["provider"], "amount": r["amount"], "coverage": r["coverage"], "cost": r["cost"],
                     "value": saving if verdict == "dang_lam" else None, "cost_diff": saving, "verdict": verdict, "note": note,
                     "faster_days": plan["disb_days"] - r["disb_days"] if plan else None,
                     "pledge_warning": "Assets must be pledged: if the loan is not repaid, they can be lost." if r["uses_collateral"] else None})
    # several buyers with the same verdict say the same thing: keep the most useful one, plus "all buyers"
    single = [r for r in rows if r["kind"] == "ar" and not r["title"].startswith("All major buyers")]
    keep = min(single, key=lambda r: (ORDER.index(r["verdict"]), -(r["value"] or 0), -r["coverage"]), default=None)
    rows = [r for r in rows if r not in single or r is keep]
    rows.sort(key=lambda r: (ORDER.index(r["verdict"]), -(r["value"] or 0)))
    return rows
