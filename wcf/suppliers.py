"""Facts for a supplier negotiation: how strong is the customer's position with the supplier of the
bill that causes the shortage? Figures come from accounts_payable; the level is a simple rule."""
from .evaluate import _critical_bill
from .fmt import count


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
        pros.append(f"regular buyer, {len(mine)} invoices on record")
    if share >= 0.3:
        pros.append("one of the main suppliers, so both sides need each other")
    if len(overdue):
        cons.append(f"{count(len(overdue), 'invoice')} already overdue with this supplier")
    else:
        pros.append("no overdue invoices with this supplier")
    ratio = float(bill.con_lai_vnd) / average if average else None
    if ratio and ratio >= 2:
        cons.append("this invoice is several times the usual size, so the supplier is under cash pressure too")
    level = "low" if len(overdue) else ("medium" if cons else "fair")
    return {"bill_id": bill.bill_id, "supplier": bill.ten_nha_cung_cap, "amount": float(bill.con_lai_vnd), "due": bill.due,
            "bills": int(len(mine)), "purchases": total, "share": share, "average_bill": average, "ratio_to_average": ratio,
            "overdue_count": int(len(overdue)), "overdue_amount": float(overdue.con_lai_vnd.sum()), "pros": pros, "cons": cons, "level": level}
