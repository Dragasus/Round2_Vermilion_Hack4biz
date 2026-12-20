"""Offline template narrator: deterministic texts built only from the CONTEXT block.
Used when no model key is configured, in tests, and as the fallback when a model answer
fails the guardrails twice."""
import re

from ..fmt import lc


def _s(ctx, key, default="–"):
    v = ctx["so_lieu"].get(key)
    return v["hien_thi"] if v else default


def _val(ctx, key):
    v = ctx["so_lieu"].get(key)
    return v["value"] if v else None


def _low(s):
    return lc(s) if s else s


def _missing(ctx):
    return [g["ten"] for g in ctx["giay_to"] if g["trang_thai"] in ("thieu", "can_bo_sung") and not g["ngan_hang_tu_lay"]]


def _named(o, low=True):
    """Product name with its provider, unless the name already says it."""
    n = _low(o["ten"]) if low else o["ten"]
    return n if o["nha_cung_cap"] in o["ten"] else f"{n} ({o['nha_cung_cap']})"


def _a_loan(group):
    """A product group inside a sentence: 'a working-capital loan', 'an overdraft', 'factoring'."""
    g = lc(group)
    if g == "existing credit line":
        return "a drawdown of your existing credit line"
    if g in ("factoring", "purchase order financing", "supply chain finance", "export document discounting"):
        return g
    return ("an " if g[:1] in "aeiou" else "a ") + g


def _plan_name(ctx, p):
    """One product, or both parts of a combination with their amounts."""
    k = ctx.get("ket_hop")
    return " combined with ".join(k["ten"]) if k else _named(p, low=False)


def _no_codes(ctx, text):
    """Product names in place of product codes; invoice codes dropped (they stay in the memo and the tables)."""
    for o in ctx["phuong_an_xep_hang"] + ctx["san_pham_bi_loai"]:
        text = text.replace(o["ma"], _named(o))
    text = re.sub(r"\binvoice (?:A[PR]|DH|SO)-[A-Z0-9]+-\d+", "the invoice", text)
    return re.sub(r" ?\(?(?:A[PR]|DH|SO)-[A-Z0-9]+-\d+\)?", "", text)


def _first_action(ctx):
    return next((a for a in ctx["viec_nen_lam"] if a["loai"] == "lam_ngay"), None)


# ------------------------------------------------------------------ RM
def rm_brief(ctx):
    """Five short points in the order an RM needs them: what happens, why, what to do, what else, what to check."""
    L = []
    d, p, t = ctx["quyet_dinh"], ctx.get("phuong_an_de_xuat"), ctx["moc_thoi_gian"]
    if d == "khong_can_von":
        L.append(f"1. Situation: the customer has enough cash for the next 26 weeks. The lowest balance is still {_s(ctx, 'min_balance')}, above the safety buffer of {_s(ctx, 'buffer')}.")
    elif t["bat_dau_am_tien"]:
        L.append(f"1. Situation: the customer runs short from {t['bat_dau_am_tien']}, by up to {_s(ctx, 'factual_deficit')}. With a safety buffer of {_s(ctx, 'buffer')}, the need is {_s(ctx, 'need')}.")
    else:
        L.append(f"1. Situation: the customer does not run out of cash, but from {t['duoi_muc_an_toan_tu']} the balance falls below the safety buffer of {_s(ctx, 'buffer')}. {_s(ctx, 'need')} is needed to keep it.")
    if ctx["tuan_chi_lon"]:
        w = ctx["tuan_chi_lon"][0]
        signs = "; ".join(_low(x["mo_ta"]) for x in ctx["drivers"][:2])
        L.append(f"2. {'Heaviest week' if d == 'khong_can_von' else 'Why'}: the week of {w['khoang']} has payments of {w['chi']}, the most in the period." + (f" Also: {signs}." if signs else ""))
    if p:
        L.append(f"3. Proposal: {_low(_plan_name(ctx, p))}, amount {_s(ctx, 'rec_amount')}, costing about {_s(ctx, 'rec_cost')} for {p['so_ngay_dung_von']}. "
                 f"Submit by {_filing(p)}. Repaid from {_low(p['nguon_tra_no_de_hieu'])}.")
        k = ctx.get("ke_hoach_lap_lo_hong")
        if k:
            first = k["cac_buoc"][0]
            L.append(f"   Cheaper route{', if the supplier agrees' if first['can_xac_nhan'] else ''}: {_low(_no_codes(ctx, first['viec']))}. Total cost {k['tong_chi_phi']}, saving {k['tiet_kiem']}.")
    else:
        L.append(f"3. Proposal: {_low(ctx['quyet_dinh_mo_ta'])}. " + _no_codes(ctx, " ".join(ctx["ly_do_quyet_dinh"])))
        todo = [a for a in ctx["viec_nen_lam"] if a["loai"] == "lam_ngay"]
        if todo:
            L.append("   To do: " + "; ".join(_low(_no_codes(ctx, a["viec"])) + (f" ({a['so_tien']})" if a["so_tien"] else "") for a in todo[:3]) + ".")
    others = [o for o in ctx["phuong_an_xep_hang"] if not p or o["ma"] != p["ma"]][:2]
    if others and p:
        L.append("4. Other options: " + "; ".join(f"{_named(o)} gives {o['so_tien']}, covers {o['ty_le_dap_ung']}, costs {o['chi_phi']}" for o in others) + ".")
    elif others:
        L.append("4. The customer still qualifies for " + ", ".join(_named(o) for o in others) + ", but should not borrow, for the reason in point 3.")
    v = _vpbank(ctx)
    if v:
        L.append("   " + v)
    risks = [w["mo_ta"] for w in ctx["canh_bao"] if w["muc_do"] in ("high", "medium")][:3]
    if p and p.get("rui_ro") and len(risks) < 3:
        risks.append(p["rui_ro"])
    risks += [c["mo_ta"] + "." for c in ctx["data_checks"] if c["muc_do"] == "high"][:2]
    L.append("5. To check: " + (_no_codes(ctx, " ".join(risks)) if risks else "go over the forecast with the customer before submitting."))
    n = 0
    for i, line in enumerate(L):  # a missing point leaves no gap in the numbering
        if line[0].isdigit():
            n += 1
            L[i] = f"{n}{line[1:]}"
    return "\n".join(L)


def credit_memo(ctx):
    """Draft of the RM's credit proposal (bank voice). Not a decision."""
    p = ctx.get("phuong_an_de_xuat")
    fin = (f"12-month revenue {_s(ctx, 'revenue_12m')}; gross margin {_s(ctx, 'gross_margin')}, operating costs {_s(ctx, 'opex_ratio')} of revenue; "
           f"12-month EBITDA {_s(ctx, 'ebitda_12m')}")
    if (_val(ctx, "ebitda_12m") or 0) < 0:
        fin += f", which is an operating loss; interest paid {_s(ctx, 'interest_12m')}"
    elif _val(ctx, "interest_cover") is not None:
        fin += f", {_s(ctx, 'interest_cover')} the interest paid ({_s(ctx, 'interest_12m')})"
    fin += f". Debt {_s(ctx, 'debt_outstanding')}, unused credit lines {_s(ctx, 'limit_unused')}. CIC group {_s(ctx, 'cic_group')}."
    need = f"Actual shortfall {_s(ctx, 'factual_deficit')}, need incl. buffer {_s(ctx, 'need')}, money needed by {_s(ctx, 'needed_by')}."
    risks = [f"- {w['mo_ta']}" for w in ctx["canh_bao"][:4]] or ["- No automatic warnings; the RM adds any from the field."]
    risks += [f"- Data to clarify: {c['mo_ta']}." for c in ctx["data_checks"] if c["muc_do"] in ("high", "medium")][:3]
    if not p:
        L = ["ADVISORY NOTE (no loan submission)", f"Customer: {ctx['ho_so']}, {ctx['loai_hinh']}, {ctx['nganh']}, operating for {ctx['thoi_gian_hoat_dong']}.",
             "1. Need: " + (need if ctx["quyet_dinh"] != "khong_can_von" else f"no funding gap, lowest balance {_s(ctx, 'min_balance')}."),
             "2. Conclusion: " + ctx["quyet_dinh_mo_ta"] + ". " + " ".join(ctx["ly_do_quyet_dinh"]), "3. Financials: " + fin]
        if ctx["viec_nen_lam"]:
            L += ["4. Actions proposed to the customer:"] + [f"- {a['viec']}" + (f" ({a['so_tien']})" if a["so_tien"] else "") + f": {_low(a['chi_tiet'])}." for a in ctx["viec_nen_lam"] if a["loai"] != "tranh_duoc"]
        return "\n".join(L + ["5. Risks and points to verify:"] + risks)
    miss = _missing(ctx)
    L = ["DRAFT CREDIT MEMO (RM to complete before submission)", f"Customer: {ctx['ho_so']}, {ctx['loai_hinh']}, {ctx['nganh']}, operating for {ctx['thoi_gian_hoat_dong']}.",
         f"1. Request: {_plan_name(ctx, p)}, total {_s(ctx, 'rec_amount')}, estimated rate {p['lai_suat_nam']} a year, for {p['so_ngay_dung_von']}, estimated cost {_s(ctx, 'rec_cost')}.",
         f"2. Purpose: cover a short-term working capital gap. {need}", f"3. Repayment source: {p['nguon_tra_no']}."]
    if p["khi_tien_ve_tre"]:
        L.append("   If money arrives late: " + "; ".join(p["khi_tien_ve_tre"]) + ".")
    L += [f"4. Financials: {fin}", f"5. Estimated cash cycle {_s(ctx, 'ccc_days')} (days of inventory are an assumption; RM to confirm with the customer).",
          f"6. Collateral on file: {_s(ctx, 'collateral_value') if _val(ctx, 'collateral_value') else 'none'}. Confirmed receivables: {_s(ctx, 'ar_confirmed') if _val(ctx, 'ar_confirmed') else 'none'}.",
          "7. Risks and mitigants:"] + risks
    L.append("8. Documents: " + (f"the customer still lacks {'; '.join(miss)}" if miss else "the customer has every listed document") + f". Submit by {_filing(p)}.")
    return "\n".join(L)


# data conflict code -> (what may explain it, what the engine did with it)
WHY = {
    "D01": ("an account not listed, or balances taken at different times", "the forecast uses the figure in the application"),
    "D03": ("adjustment invoices, or reporting periods a month apart", "the revenue condition uses the figure in the application"),
    "D04": ("cash payments, payments into another account, or declared revenue above actual receipts", "the weekly forecast is unchanged, but the repayment source needs documents"),
    "D05": ("a grace period, or interest paid from another account", "the forecast may be missing debt payments"),
    "D06": ("a recently raised limit, or a data entry error", "only the unused amount in the application is used"),
    "D07": ("the application lists only the items to be financed, or some invoices are financed elsewhere", "the advance uses the lower figure in the application, which is more cautious"),
    "D08": ("orders not yet in the application", "the financing amount uses the figure in the application"),
    "D09": ("costs rose after signing, or a loss-leader contract to keep the buyer", "loss-making contracts are not financed"),
    "D10": ("assets not yet valued", "only assets with both a type and a value are used"),
    "D11": ("the forecast was made on a different date from the application", "the forecast starts from the available cash in the application"),
    "D12": ("a transfer not yet received", "not added to the balance"),
    "D13": ("the customer has not mentioned a mandatory payment", "this date may be earlier than when the customer really has to pay"),
    "D15": ("trading before registration, or using a personal account", "the operating-age condition uses the figure in the application"),
    "D16": ("the customer has not signed the paper copy", "do not submit without the signed copy"),
    "D17": ("long-term investment debt, or personal debt carried into the household business", "the ability to pay interest is checked separately"),
}


def data_review(ctx):
    Q = []
    for c in ctx["data_checks"]:
        if c["ma"] in WHY:
            why, used = WHY[c["ma"]]
            Q.append(f"- {c['mo_ta']}. Possible cause: {why}. How the system handles it: {used}. Ask the customer to explain and provide documents.")
    p = ctx.get("phuong_an_de_xuat")
    if p and p["loai_nguon_tra_no"] in ("forecast", "extrapolated"):
        Q.insert(0, "- Which sales contract or order will repay this loan? The repayment source is only a forecast for now.")
    for w in ctx["canh_bao"]:
        if w["ma"] in ("R02", "R01"):
            Q.append(f"- {w['mo_ta']} What is the customer's plan if this buyer keeps paying late?")
    for dr in ctx["drivers"]:
        if dr["ma"] in ("P12", "P16"):
            Q.append(f"- {dr['mo_ta']}: {dr['bang_chung']}. What is the customer's plan to deal with it?")
    if not Q:
        Q.append("- Confirm the large payments in the forecast and their mandatory dates with the customer.")
    return "\n".join(Q[:6])


def negotiation(ctx):
    n = ctx.get("dam_phan_nha_cung_cap")
    if not n:
        return "No supplier invoice falls due in the week the money is needed, so no negotiation script is needed yet."
    L = [f"Chance the supplier agrees: {n['kha_nang']} (based on the purchase history; RM to confirm with the customer).",
         f"Item to move: {n['hoa_don']} from {n['nha_cung_cap']}, {n['so_tien']}, due {n['han']}.",
         "Strengths: " + ("; ".join(n["diem_manh"]) or "none found") + ".", "Weaknesses: " + ("; ".join(n["diem_yeu"]) or "none found") + ".", "How to ask:"]
    k = ctx.get("ke_hoach_lap_lo_hong")
    step = next((s for s in k["cac_buoc"] if s["can_xac_nhan"]), None) if k else None
    L.append(f"- Propose a specific date: {_low(step['viec'])}." if step else "- Propose a specific payment date.")
    L.append("- In return: pay part upfront, or commit to the next order.")
    if step:
        L.append(f"- Acceptable limit: any concession to the supplier should stay below {k['tiet_kiem']}, the saving compared with borrowing a single product.")
    L.append("- Get written confirmation before changing the borrowing plan.")
    return "\n".join(L)


# ------------------------------------------------------------------ customer
def _owner(text):
    """Actions and documents in the owner's words, the same as on the customer page."""
    from ..customer import _plain
    return _low(_plain(text))


def _owner_action(a):
    if a["viec"].startswith("Review existing debt"):
        return f"talk to your lending bank about your existing loan (the interest is about {a['so_tien']})"
    return _owner(a["viec"]) + (f" (about {a['so_tien']})" if a["so_tien"] else "")


def _shortage(ctx):
    t = ctx["moc_thoi_gian"]
    if t["bat_dau_am_tien"] and t["thap_nhat_vao_tuan_bat_dau"] != t["bat_dau_am_tien"]:
        return f"from around {t['bat_dau_am_tien']}, your account will start to run short, by up to about {_s(ctx, 'factual_deficit')}"
    if t["bat_dau_am_tien"]:
        return f"from around {t['bat_dau_am_tien']}, your account may be short by about {_s(ctx, 'factual_deficit')}"
    return f"from around {t['duoi_muc_an_toan_tu']}, your account balance will run low, below the recommended reserve of {_s(ctx, 'buffer')}"


NOT_LENDING_PLAIN = {
    "khong_nen_vay_thieu_hut_co_cau": "Your profit from sales does not yet cover your running costs, so borrowing more now would only cover losses and increase your debt.",
    "can_xac_minh_kha_nang_tra_no": "Your profit does not yet cover the interest on your existing debt, so borrowing more now would make repayments heavier.",
    "khong_nen_vay_ngan_han": "We do not yet see any incoming payment large enough to repay a short-term loan, so we do not advise borrowing more.",
    "khong_nen_vay_hop_dong_lo": "The contract you are about to fulfil costs more than it pays, so borrowing for it would lose money. Renegotiating the price first is better.",
    "khong_du_dieu_kien_tin_dung": "No loan currently fits your application's conditions, so the gap needs to be covered in other ways.",
    "chua_can_vay_ngay": "The shortfall is still some way off, so there is no need to borrow yet. We suggest reviewing the forecast again in 4 weeks.",
    "khong_vay_dung_dem_ncc": "Your forecast balance does not go negative; it only dips below the recommended reserve for a while. If your supplier gives you more time to pay, you need no loan and pay no interest.",
}


def customer_message(ctx):
    d, p = ctx["quyet_dinh"], ctx.get("phuong_an_de_xuat")
    L = ["Dear customer,", ""]
    if d == "khong_can_von":
        L.append(f"Our forecast for the next 26 weeks shows that your account will always hold at least {_s(ctx, 'min_balance')}. There is no need to borrow more for now.")
    else:
        L.append(f"Our cash flow forecast for the next 26 weeks shows that {_shortage(ctx)}.")
    if p:
        L.append(f"The most suitable option now is {_a_loan(p['nhom'])} of about {_s(ctx, 'rec_amount')}{', including a safety margin' if not _val(ctx, 'uncovered') else ''}. The estimated cost is {_s(ctx, 'rec_cost')} over {p['so_ngay_dung_von']}. "
                 f"The loan would be repaid from {p['nguon_tra_no_de_hieu']}.")
        if _val(ctx, "uncovered"):
            L.append(f"This does not cover everything: about {_s(ctx, 'uncovered')} still needs to come from your own funds or more time from your supplier.")
        k = ctx.get("ke_hoach_lap_lo_hong")
        if k and k["cac_buoc"][0]["can_xac_nhan"]:
            L.append(f"If your supplier agrees to later payment, the total cost could fall to {k['tong_chi_phi']}. It is worth asking your supplier first.")
    elif d in NOT_LENDING_PLAIN:
        L.append(NOT_LENDING_PLAIN[d])
        acts = [a for a in ctx["viec_nen_lam"] if a["loai"] == "lam_ngay"][:3]
        if acts:
            L.append("Do these first: " + "; ".join(_owner_action(a) for a in acts) + ".")
    miss = _missing(ctx)
    if p and miss:
        L.append("Documents to prepare: " + "; ".join(_owner(m) for m in miss[:5]) + (f". Please submit the application by {p['nen_nop_truoc']}" if p["han_nop_ho_so"] else "") + ".")
        if any(g["ngan_hang_tu_lay"] for g in ctx["giay_to"]):
            L.append("With your consent, the bank will get the remaining documents itself.")
    L += ["", "Your relationship manager will contact you to discuss the details."]
    return "\n".join(L)


def owner_explain(ctx):
    """At most five short sentences and exactly one action, no jargon."""
    d, p = ctx["quyet_dinh"], ctx.get("phuong_an_de_xuat")
    if d == "khong_can_von":
        return f"Your account has enough money for the next 26 weeks. At its lowest it still holds {_s(ctx, 'min_balance')}. What to do: there is no need to borrow; just tell us about any large new payment."
    S = [_shortage(ctx)[:1].upper() + _shortage(ctx)[1:] + "."]
    if p:
        S.append(f"This is because payments go out before sales money comes in. You could borrow about {_s(ctx, 'rec_amount')} for {p['so_ngay_dung_von']}, costing about {_s(ctx, 'rec_cost')}.")
        S.append(f"The loan would be repaid from {p['nguon_tra_no_de_hieu']}.")
        miss = _missing(ctx)
        todo = f"prepare your {_owner(miss[0])}" if miss else "call your relationship manager to complete the application"
        S.append(f"What to do: {todo}" + (f" by {p['nen_nop_truoc']}." if p["han_nop_ho_so"] else "."))
    else:
        S.append(NOT_LENDING_PLAIN.get(d, "Borrowing more is not advised for now."))
        a = _first_action(ctx)
        S.append("What to do: " + (_owner_action(a) if a else "meet your relationship manager to review the plan together") + ".")
    return " ".join(S)


# ------------------------------------------------------------------ questions
def _vpbank(ctx):
    v = ctx.get("phuong_an_vpbank")
    if not v:
        return None
    if v.get("trang_thai") == "eligible":
        better = "; or ".join(v["dieu_kien_de_tot_hon"] or []) or "no clear condition found"
        diff = _val(ctx, "vpb_cost_diff") or 0
        cmp = (f"{_s(ctx, 'vpb_cost_diff_abs')} {'more expensive' if diff > 0 else 'cheaper'} than the proposed plan" if diff else "the same cost as the proposed plan")
        cov = _val(ctx, "vpb_coverage")
        if cov is not None and cov < (_val(ctx, "rec_coverage") or 1) - 0.005:  # costs of unlike amounts: say so first
            cmp = f"covers only {_s(ctx, 'vpb_coverage')} of the need, {cmp} but lends less"
        return _no_codes(ctx, f"With VPBank: {v['san_pham']}, {cmp}. VPBank would be better if {better}.")
    if v.get("trang_thai") in ("blocked", "eligible_not_rankable"):
        return _no_codes(ctx, f"No suitable VPBank product yet. The closest is {v['san_pham']}, not eligible because: {v['chan_boi']}.")
    return "No VPBank product is in scope for this case to compare."


def _filing(p):
    return (p["han_nop_ho_so"] or "–") + " at the latest" + (f" ({p['ghi_chu_han_nop']})" if p.get("ghi_chu_han_nop") else "")


def _find_product(ctx, q):
    """A product named in the question by code or by provider."""
    for o in ctx["phuong_an_xep_hang"] + ctx["san_pham_bi_loai"]:
        names = [o["ma"].lower(), o["ma"].lower().removeprefix("p-")] + [w.lower() for w in [o["nha_cung_cap"]] if w != "VPBank"]
        if any(re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", q) for n in names):
            return o
    return None


def qa(ctx, question):
    q, p = (question or "").lower(), ctx.get("phuong_an_de_xuat")
    has = lambda *w: any(x in q for x in w)
    if has("được duyệt", "đã duyệt", "approve", "chắc chắn", "đảm bảo", "cam kết", "guarantee", "for sure", "certain"):
        return "I cannot say the loan will be approved: credit depends on the bank's assessment. What I can say is whether the case meets the conditions to be submitted."
    o = _find_product(ctx, q)
    if o and "ly_do" in o:
        return f"{o['ma']} is not ranked because: {o['ly_do']}" + (f" (condition {o['dieu_kien']}, Appendix A)." if o.get("dieu_kien") else ".")
    if o:
        head = f"{o['ma']} ranks {o['hang']} with {o['diem']} points: {o['so_tien']}, covers {o['ty_le_dap_ung']}, costs {o['chi_phi']}, disbursed in {o['giai_ngan']}."
        return head + (f" The proposed plan is {p['ma']} because {_low(ctx['ly_do_quyet_dinh'][0]) if ctx['ly_do_quyet_dinh'] else 'it tops the scoring'}" if p and p["ma"] != o["ma"] else "")
    if re.search(r"(?<![\w-])(p-[a-z]+-[a-z]+|mb|bidv|vcb|vietcombank|techcombank|tcb|tpbank|vietinbank)(?![\w-])", q):
        return (f"This product is not in the list considered. Case scope: {ctx['pham_vi']}."
                + (f" The proposed plan is {p['ma']}." if p else " This case does not recommend borrowing yet."))
    if "vpbank" in q:
        return _vpbank(ctx) or ("The proposed plan is already a VPBank product." if p and p["la_vpbank"] else "This case does not recommend borrowing yet, so there is no VPBank comparison.")
    if has("hạn chót", "muộn nhất", "khi nào nộp", "bao giờ nộp", "kịp", "deadline", "when to file", "when to submit", "submit by", "latest", "file by", "in time"):
        if not p:
            return "No loan is recommended, so there is no submission deadline."
        t = ctx.get("moc_doi_san_pham")
        return (f"The {p['ma']} application must be submitted by {_filing(p)}. Start preparing documents from {p['han_chuan_bi_giay_to']}."
                + (f" After {t['sau_ngay']} switch to {t['chuyen_sang']}, which costs {t['dat_them']} more." if t else ""))
    if has("trễ", "chậm", "không trả", "late", "delay") and p:
        return "If money arrives " + "; ".join(p["khi_tien_ve_tre"]) + "." if p["khi_tien_ve_tre"] else f"Repayment source: {p['nguon_tra_no']}."
    if has("nhà cung cấp", "giãn", "đàm phán", "supplier", "negotiat"):
        return negotiation(ctx)
    if has("trả nợ", "lấy gì trả", "nguồn trả", "repay"):
        return f"Repayment source: {p['nguon_tra_no']}." if p else "No loan is recommended, so there is no repayment source."
    if has("giấy tờ", "hồ sơ cần", "chuẩn bị gì", "thiếu gì", "document", "paperwork", "prepare"):
        miss = _missing(ctx)
        return "The customer still needs to prepare: " + "; ".join(miss) + "." if miss else "The customer has every listed document, or the case does not recommend borrowing."
    if has("rủi ro", "cảnh báo", "risk", "warning"):
        return " ".join(w["mo_ta"] for w in ctx["canh_bao"]) or "There are no automatic warnings for this case."
    if has("chi phí", "tốn", "lãi suất", "cost", "rate", "interest", "fee") and p:
        return f"{p['ma']}: estimated cost {p['chi_phi']} over {p['so_ngay_dung_von']}, rate {p['lai_suat_nam']} a year."
    if has("nên vay", "vì sao", "tại sao", "lý do", "why", "reason", "should"):
        why = _no_codes(ctx, " ".join(ctx["ly_do_quyet_dinh"]))
        m = ctx["quyet_dinh_mo_ta"]
        head = "Recommended: " + _low(m) if p else m
        return f"{head}. {why[:1].upper()}{why[1:]}"
    if has("bao nhiêu", "thiếu", "nhu cầu", "how much", "short", "need", "gap"):
        return f"Actual shortfall {_s(ctx, 'factual_deficit')}, need incl. safety buffer {_s(ctx, 'need')}."
    return ("In template mode I can answer questions about the shortfall, why a product was chosen or excluded, VPBank, the submission deadline, documents, the repayment source, "
            "late payment, suppliers and risks. For other questions, the AI model has to be switched on.")


TEMPLATES = {"rm_brief": rm_brief, "customer_message": customer_message, "data_review": data_review, "credit_memo": credit_memo,
             "owner_explain": owner_explain, "negotiation": negotiation}
