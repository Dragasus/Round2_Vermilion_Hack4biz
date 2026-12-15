"""What the SME owner sees: the same result as the RM page, in plain words and without codes.

It answers, in order: will I run short, why, what should I do, what does it cost, what happens when.
Built only from the traced CONTEXT, so it carries no figure the engine did not compute. The RM sees
exactly this content as a preview; approving it freezes a copy, and the owner sees that copy."""
import re

from . import fmt, story
from .agent.context import build_context
from .agent.narrator import NOT_LENDING_PLAIN, _low, _missing, _plan_name, _s, _val
from .agent.prompts import DISCLAIMER
from .audit import PAGE_VERSION


def _cap(s):
    return s[:1].upper() + s[1:]


def _dm(x):
    """'24/12/2026' or '2026-12-24' -> '24/12'."""
    return (fmt.d(x) if "-" in x else x)[:5]


def _plain(s):
    """Bank wording -> the owner's wording."""
    s = s.replace("Đàm phán giãn thanh toán nhà cung cấp thêm", "Xin nhà cung cấp cho trả chậm thêm").replace(" để hòa vốn vận hành", " để hết lỗ")
    return re.sub(r"(\d\d/\d\d)-(\d\d/\d\d/\d{4})", r"\1 đến \2", s.replace(" / ", " hoặc "))


# the product's main risk in the owner's words; the RM page keeps the bank wording
OWNER_RISK = {
    "P-MB-WC": "Ngân hàng nhận hàng tồn kho làm bảo đảm và cho vay tối đa 40% giá trị. Hàng vẫn được bán nếu Quý khách nhập hàng khác thay vào, hoặc chuyển tiền bán hàng về tài khoản trả nợ",
    "P-VCB-OD": "Thấu chi tính lãi theo ngày. Tiền bán hàng về chậm ngày nào thì trả thêm lãi ngày đó",
    "P-VPB-OD-TSBD": "Thấu chi tính lãi theo ngày. Tiền bán hàng về chậm ngày nào thì trả thêm lãi ngày đó",
    "P-BIDV-FACT": "Nếu người mua trả chậm, Quý khách vẫn phải trả nợ ngân hàng đúng hạn",
    "P-VPB-FACT": "Nếu người mua trả chậm, Quý khách vẫn phải trả nợ ngân hàng đúng hạn",
    "P-EXIST": "Dùng hết hạn mức đang có thì không còn khoản nào để xoay khi có chi phí bất ngờ",
    "P-VPB-LIMIT": "Dùng hết hạn mức đang có thì không còn khoản nào để xoay khi có chi phí bất ngờ",
    "P-BIDV-PO": "Nếu đơn hàng bị hủy hoặc giao trễ, Quý khách không còn tiền từ đơn này để trả nợ",
    "P-VPB-PO": "Nếu đơn hàng bị hủy hoặc giao trễ, Quý khách không còn tiền từ đơn này để trả nợ",
    "P-TPB-ECOM": "Khoản vay rất ngắn ngày và phụ thuộc vào ngày sàn trả tiền",
    "P-VPB-ECOM": "Khoản vay rất ngắn ngày và phụ thuộc vào ngày sàn trả tiền",
    "P-NV-FAST": "Cách này đắt, chỉ nên dùng khi các cách khác không kịp",
    "P-VPB-GROW": "Cách này đắt, chỉ nên dùng khi các cách khác không kịp",
    "P-STB-EXP": "Chứng từ xuất khẩu sai sót hoặc tỷ giá đổi có thể làm tiền về ít hơn",
    "P-VPB-EXP": "Chứng từ xuất khẩu sai sót hoặc tỷ giá đổi có thể làm tiền về ít hơn",
    "P-AGR-SEA": "Nếu mất mùa hoặc giá nông sản giảm, tiền thu về có thể không đủ trả nợ",
    "P-VPB-AGR": "Nếu mất mùa hoặc giá nông sản giảm, tiền thu về có thể không đủ trả nợ",
    "P-VPB-SCF": "Khoản vay phụ thuộc vào chương trình của doanh nghiệp mua hàng",
    "P-CTG-SCF": "Khoản vay phụ thuộc vào chương trình của doanh nghiệp mua hàng",
}


def _todo(a):
    if a["viec"].startswith("Rà soát khoản nợ"):
        return f"Bàn lại khoản nợ hiện có với ngân hàng cho vay, vì tiền lãi đang khoảng {a['so_tien']}"
    return _plain(a["viec"]) + (f": khoảng {a['so_tien']}" if a["so_tien"] else "")


def _opening(ctx, page):
    """Headline and one sentence: when, how deep, until when."""
    t, deficit = ctx["moc_thoi_gian"], _val(ctx, "factual_deficit")
    start, low = t["bat_dau_am_tien"] or t["duoi_muc_an_toan_tu"], t["thap_nhat_vao_tuan_bat_dau"]
    when = "Ngay tuần này" if page["chart"]["first"] == 1 else f"Từ {_dm(start)}"
    back = f" Khoảng {t['hoi_phuc_tu']} thì có đủ tiền trở lại." if t["hoi_phuc_tu"] else " Trong 26 tuần tới, tài khoản chưa có lại đủ tiền."
    if deficit:
        page["headline"] = f"{when}, tài khoản có thể thiếu tiền"
        page["situation"] = f"Thiếu nhiều nhất khoảng {_s(ctx, 'factual_deficit')}, trong tuần từ {_dm(low)}." + back
    else:
        page["headline"] = f"{when}, tài khoản sẽ còn ít tiền"
        page["situation"] = f"Lúc thấp nhất chỉ còn khoảng {_s(ctx, 'min_balance')}, trong tuần từ {_dm(low)}." + back


def _why(ctx):
    t, big = ctx["moc_thoi_gian"], ctx["khoan_chi_lon_nhat"]
    s = (f"Từ nay đến {_dm(t['thap_nhat_den_het'])}, Quý khách phải trả khoảng {_s(ctx, 'outflow_to_min')}. "
         f"Tiền đang có cộng với tiền thu về được khoảng {_s(ctx, 'funds_to_min')}.")
    return s + (f" Khoản lớn nhất là {big['so_tien']} trả {_low(big['tra_cho'])}, hạn {_dm(big['han'])}." if big else "")


def _compare(ctx, d):
    """Two bars that show why borrowing more would not help."""
    if d == "khong_nen_vay_thieu_hut_co_cau" and _val(ctx, "opex_ratio"):
        return {"title": "So với doanh thu", "rows": [
            {"label": "Lãi gộp từ bán hàng", "value": _val(ctx, "gross_margin"), "text": _s(ctx, "gross_margin"), "kind": "now"},
            {"label": "Chi phí vận hành", "value": _val(ctx, "opex_ratio"), "text": _s(ctx, "opex_ratio"), "kind": "gap"}]}
    if d == "can_xac_minh_kha_nang_tra_no" and _val(ctx, "interest_month"):
        e = _val(ctx, "ebitda_month")
        return {"title": "Trung bình mỗi tháng", "rows": [
            {"label": "Lợi nhuận trước lãi vay" if e >= 0 else "Đang lỗ, chưa tính lãi vay", "value": max(0, e), "text": _s(ctx, "ebitda_month"), "kind": "now"},
            {"label": "Tiền lãi phải trả", "value": _val(ctx, "interest_month"), "text": _s(ctx, "interest_month"), "kind": "gap"}]}
    return None


def _insights(ctx, page, need):
    """The few numbers to read off the chart, put above it, plus what the proposal changes."""
    c, t = page["chart"], ctx["moc_thoi_gian"]
    neg = sum(v < 0 for v in c["now"])
    if not need:
        return [{"label": "Lúc thấp nhất còn", "value": _s(ctx, "min_balance"), "sub": f"Tuần từ {_dm(t['thap_nhat_vao_tuan_bat_dau'])}", "kind": "ok"},
                {"label": "Số tuần thiếu tiền", "value": "0 trên 26 tuần", "sub": "", "kind": "ok"}], ""
    start, deficit = t["bat_dau_am_tien"] or t["duoi_muc_an_toan_tu"], _val(ctx, "factual_deficit")
    rows = [{"label": "Bắt đầu thiếu tiền" if deficit else "Bắt đầu còn ít tiền", "value": "Tuần này" if c["first"] == 1 else f"Tuần từ {_dm(start)}", "sub": "", "kind": "gap"},
            {"label": "Thiếu nhiều nhất" if deficit else "Lúc thấp nhất còn", "value": _s(ctx, "factual_deficit" if deficit else "min_balance"),
             "sub": f"Tuần từ {_dm(t['thap_nhat_vao_tuan_bat_dau'])}", "kind": "gap"},
            {"label": "Số tuần thiếu tiền", "value": f"{neg} trên 26 tuần", "sub": "", "kind": "gap" if neg else ""},
            {"label": "Có đủ tiền trở lại", "value": t["hoi_phuc_tu"] or "Chưa trong 26 tuần", "sub": "", "kind": "ok" if t["hoi_phuc_tu"] else "gap"}]
    after, note = c.get("after"), ""
    if after:
        left = sum(v < 0 for v in after)
        note = ("Nếu vay theo đề xuất, không tuần nào thiếu tiền; lúc thấp nhất tài khoản còn khoảng " + fmt.vnd(min(after)) + "." if not left
                else f"Nếu vay theo đề xuất, số tuần thiếu tiền giảm từ {neg} xuống {left}.")
    return rows, note


def customer_page(result, ctx=None):
    ctx = ctx or build_context(result)
    d, p, need = ctx["quyet_dinh"], ctx.get("phuong_an_de_xuat"), result["forecast"]["need"]
    chart = story.balance(result)
    page = {"v": PAGE_VERSION, "tone": "du" if not need else ("vay" if p else "khong_vay"),
            "chart": {k: chart[k] for k in ("starts", "now", "after", "low", "first", "back", "short")},
            "gap": story.money_gap(result["forecast"], result["analysis"]["payables"]["items"]), "why": "", "advice_sub": "", "reason": "",
            "facts": [], "costs": [], "compare": None, "cheaper": None, "milestones": [], "notes": [], "todo": [], "todo_by": None,
            "bank_does": False, "insights": [], "insight_note": "", "disclaimer": DISCLAIMER}
    if not need:
        page.update(headline="26 tuần tới tài khoản vẫn đủ tiền", situation=f"Lúc thấp nhất vẫn còn khoảng {_s(ctx, 'min_balance')}.",
                    advice="Chưa cần vay", reason="Nếu sắp có khoản chi lớn chưa nằm trong dự báo, Quý khách báo chuyên viên để tính lại.")
        page["gap"] = None
        page["insights"], page["insight_note"] = _insights(ctx, page, need)
        return page
    _opening(ctx, page)
    page["why"] = _why(ctx)
    page["insights"], page["insight_note"] = _insights(ctx, page, need)
    if not p:
        page.update(advice="Chưa cần vay ngay" if d in ("chua_can_vay_ngay", "khong_vay_dung_dem_ncc") else "Chưa nên vay thêm", reason=NOT_LENDING_PLAIN.get(d, "Hiện chưa nên vay thêm."),
                    compare=_compare(ctx, d))
        page["todo"] = [_todo(a) for a in ctx["viec_nen_lam"] if a["loai"] == "lam_ngay"][:3]
        return page
    page["advice"] = f"Vay ngắn hạn khoảng {_s(ctx, 'rec_amount')}"
    if _val(ctx, "uncovered"):
        page["advice_sub"] = f"Còn thiếu khoảng {_s(ctx, 'uncovered')}, Quý khách bù bằng vốn của mình hoặc xin nhà cung cấp cho trả chậm."
    elif _val(ctx, "factual_deficit") and _val(ctx, "buffer_part") and _val(ctx, "rec_amount") == need:
        page["advice_sub"] = f"Trong đó {_s(ctx, 'factual_deficit')} bù phần thiếu, {_s(ctx, 'buffer_part')} để dự phòng."
    cost = _s(ctx, "rec_cost") if _val(ctx, "rec_cost") else p["chi_phi"]
    page["facts"] = [{"label": "Loại vay", "value": _plan_name(ctx, p)},
                     {"label": "Số tiền vay", "value": _s(ctx, "rec_amount")},
                     {"label": "Lãi suất tham khảo", "value": f"{p['lai_suat_nam']} một năm"},
                     {"label": "Thời gian dùng tiền", "value": p["so_ngay_dung_von"]},
                     {"label": "Tổng chi phí ước tính", "value": f"Khoảng {cost} cho cả thời gian vay, gồm tiền lãi và phí"},
                     {"label": "Thời gian giải ngân", "value": f"Khoảng {p['giai_ngan']} sau khi nộp đủ hồ sơ"},
                     {"label": "Trả nợ bằng", "value": _cap(_plain(p["nguon_tra_no_de_hieu"]))}]
    page["costs"] = [{**c, "text": fmt.vnd(c["value"]) if c["value"] >= 1 else "Không tốn lãi, phí"} for c in story.costs(result)]
    page["milestones"] = story.milestones(result)
    page["notes"].append(OWNER_RISK.get(p["ma"], _cap(_plain(p["rui_ro"]).rstrip("."))) + ".")
    if result["recommendation"]["after"]["reshort"]:
        page["notes"].append("Trả xong khoản vay, tài khoản có thể thiếu tiền trở lại. Chuyên viên sẽ bàn thêm cách xử lý với Quý khách.")
    k = ctx.get("ke_hoach_lap_lo_hong")
    if k and k["cac_buoc"][0]["can_xac_nhan"]:
        free = result["gap_plan"]["total_cost"] < 1
        page["cheaper"] = (("Nếu nhà cung cấp cho trả chậm, Quý khách có thể không cần vay" if free else "Nếu nhà cung cấp cho trả chậm, Quý khách vay ít hơn")
                           + f" và tiết kiệm khoảng {k['tiet_kiem']}." + (f" Nên hỏi xong trước {_dm(k['hoi_xong_truoc'])}." if k["hoi_xong_truoc"] else ""))
        page["todo"].append("Hỏi nhà cung cấp có cho trả chậm không")
    page["todo"] += [f"Chuẩn bị {_low(_plain(m))}" for m in _missing(ctx)] or ["Gọi chuyên viên để hoàn tất hồ sơ"]
    page["todo_by"] = p["nen_nop_truoc"]
    page["bank_does"] = any(g["ngan_hang_tu_lay"] for g in ctx["giay_to"])
    return page


def page_text(page):
    """Every sentence of the page, for the guard and for the JSON API."""
    def s(x):
        return x if not x or x.endswith(".") else x + "."
    parts = [s(page["headline"]), page["situation"], page["why"], s(page["advice"]), page["advice_sub"], page["reason"]]
    parts += [f"{f['label']}: {f['value']}." for f in page["facts"]]
    if page["compare"]:
        parts += [f"{r['label']}: {r['text']}." for r in page["compare"]["rows"]]
    parts += [f"{c['label']}: {c['text'].lower()}." for c in page["costs"]] + [page["cheaper"]]
    parts += [f"{m['label']}: {fmt.d(m['date'])}." for m in page["milestones"] if m["kind"] != "today"]
    parts += [s(t) for t in page["todo"]] + page["notes"] + [page.get("rm_note") or ""]
    return "\n".join(x for x in parts if x) + "\n\n" + page["disclaimer"]


def guide_items(page):
    """What the assistant on the customer page can answer: each answer is lines of the approved page, plus where they sit on it."""
    def s(x):
        return x if not x or x.endswith(".") else x + "."
    dates = [f"{m['label']}: {fmt.d(m['date'])}." for m in page["milestones"] if m["kind"] != "today"]
    rows = [("Tài khoản của tôi có bị thiếu tiền không?", "c-top", [s(page["headline"]), page["situation"]]),
            ("Vì sao lại thiếu?", "c-gap", [page["why"]] if page["gap"] else []),
            ("Tôi nên làm gì?", "c-advice", [s(page["advice"]), page["advice_sub"], page["reason"], page.get("rm_note") or ""] + [f"{f['label']}: {f['value']}." for f in page["facts"]]),
            ("Tốn bao nhiêu?", "c-costs", [f"{c['label']}: {c['text'].lower()}." for c in page["costs"]] + ([page["cheaper"]] if page["costs"] else [])),
            ("Cần làm gì, khi nào?", "c-todo", dates + [s(t) for t in page["todo"]])]
    return [{"q": q, "at": at, "lines": [x for x in lines if x]} for q, at, lines in rows if any(lines)]
