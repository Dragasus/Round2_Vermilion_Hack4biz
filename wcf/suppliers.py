"""Facts for a supplier negotiation: how strong is the customer's position with the supplier of the
bill that causes the shortage? Figures come from accounts_payable; the level is a simple rule."""
from .evaluate import _critical_bill


def negotiation(repo, case, needed_by):
    """None when no open supplier bill falls in the week the money is needed."""
    bill = _critical_bill(repo, case, needed_by)
    if bill is None:
        return None
    ap = repo.rows("accounts_payable", case.sme_id)
    mine = ap[ap.supplier_id == bill.supplier_id]
    total, share = float(mine.gia_tri_vnd.sum()), 0.0
    if float(ap.gia_tri_vnd.sum()):
        share = total / float(ap.gia_tri_vnd.sum())
    others = mine[mine.bill_id != bill.bill_id]
    average = float(others.gia_tri_vnd.mean()) if len(others) else 0.0
    overdue = mine[mine.trang_thai == "qua_han"]
    pros, cons = [], []
    if len(mine) >= 10:
        pros.append(f"mua đều đặn, {len(mine)} hóa đơn trong sổ")
    if share >= 0.3:
        pros.append("là một trong các nhà cung cấp chính nên hai bên đều cần nhau")
    if len(overdue):
        cons.append(f"đang quá hạn {len(overdue)} hóa đơn với chính nhà cung cấp này")
    else:
        pros.append("không có hóa đơn quá hạn với nhà cung cấp này")
    ratio = float(bill.con_lai_vnd) / average if average else None
    if ratio and ratio >= 2:
        cons.append("hóa đơn này lớn hơn nhiều lần mức bình thường, nhà cung cấp cũng chịu áp lực vốn")
    level = "thấp" if len(overdue) else ("trung bình" if cons else "khá")
    return {"bill_id": bill.bill_id, "supplier": bill.ten_nha_cung_cap, "amount": float(bill.con_lai_vnd), "due": bill.due,
            "bills": int(len(mine)), "purchases": total, "share": share, "average_bill": average, "ratio_to_average": ratio,
            "overdue_count": int(len(overdue)), "overdue_amount": float(overdue.con_lai_vnd.sum()), "pros": pros, "cons": cons, "level": level}
