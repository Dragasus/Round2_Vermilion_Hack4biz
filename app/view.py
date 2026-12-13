"""What the RM reads first on a case: one answer, the deal, what to ask, then evidence by step.
Wording and picking only; every figure comes from the engine result."""
import re

from wcf import fmt, story
from wcf.params import P

MONEY = re.compile(r"(-?\d{1,3}(?:\.\d{3})+) VND")
ITEM = re.compile(r" ?\((?:A[PR]|DH|SO)-[A-Z0-9-]+\)| (?:A[PR]|DH|SO)-[A-Z0-9]+-\d+")


def soft(text):
    """Long amounts to short ones and no invoice codes: '2.881.755.000 VND' -> '2,88 tỷ'."""
    text = re.sub(r"(\d\d/\d\d)-(\d\d/\d\d/\d{4})", r"\1 đến \2", text)
    return ITEM.sub("", MONEY.sub(lambda m: fmt.vnd(float(m.group(1).replace(".", ""))), text))


def _dm(x):
    return fmt.d(str(x)[:10])[:5]


def answer(r):
    """Headline (the situation) and the line under it (the advice)."""
    pos, rec = r["forecast"], r["recommendation"]
    if not pos["need"]:
        return {"head": "Khách đủ tiền trong 26 tuần tới", "sub": f"Lúc thấp nhất vẫn còn {fmt.vnd(pos['min_balance'])}. Chưa cần chào vay.", "tone": "ok"}
    start = _dm(pos["weeks"][(pos["first_negative_week"] or pos["first_below_buffer_week"]) - 1]["start"])
    head = (f"Khách thiếu {fmt.vnd(pos['factual_deficit'])}, bắt đầu từ {start}" if pos["factual_deficit"]
            else f"Số dư của khách xuống dưới mức an toàn từ {start}")
    if not rec["lending"]:
        return {"head": head, "sub": {"khong_nen_vay_thieu_hut_co_cau": "Không nên cho vay thêm: khách đang lỗ từ vận hành, vay chỉ bù lỗ.",
                                      "can_xac_minh_kha_nang_tra_no": "Chưa nên cho vay thêm: lợi nhuận hiện không đủ trả lãi nợ cũ.",
                                      "khong_nen_vay_hop_dong_lo": "Không nên cho vay: hợp đồng khách sắp làm đang lỗ.",
                                      "khong_nen_vay_ngan_han": "Không nên cho vay ngắn hạn: chưa thấy nguồn tiền nào để trả.",
                                      "khong_du_dieu_kien_tin_dung": "Chưa có sản phẩm nào khách đủ điều kiện.",
                                      "chua_can_vay_ngay": "Chưa cần vay ngay: thời điểm thiếu tiền còn xa."}.get(rec["decision"], rec["label"] + "."), "tone": "stop"}
    p = rec["plan"]
    amount = fmt.vnd(rec["combo"]["amount"] if rec["combo"] else p["amount"])
    if p["deadline_status"] == "het_kip":
        return {"head": head, "sub": f"Nên vay {amount}, nhưng không còn kịp: cần tiền ngày {_dm(r['timing']['needed_by'])}, giải ngân mất {p['disb_days']} ngày.", "tone": "warn"}
    return {"head": head, "sub": f"Nên vay {amount}, nộp hồ sơ trước {_dm(p['on_time_by'] or p['submit_by'])}.", "tone": "lend"}


ASK = {
    "R09": "Nguồn trả nợ mới chỉ là dự báo. Hỏi khách đã có đơn đặt hàng hay hợp đồng bán cho lô hàng này chưa.",
    "D16": "Khách chưa ký giấy ủy quyền tra cứu CIC. Cần bản ký tay trước khi nộp hồ sơ.",
    "D09": "Khách có hợp đồng mà chi phí làm cao hơn giá bán. Hỏi vì sao vẫn nhận.",
}


def asks(r):
    """Things to settle before approving, most serious first."""
    rank = {"cao": 0, "trung bình": 1}
    items = [(w["code"], w["level"], w["text"]) for w in r["recommendation"]["warnings"]] + [(c["code"], c["severity"], c["text"]) for c in r["analysis"]["data_checks"]]
    rows = [{"code": c, "level": lv, "full": t, "text": ASK.get(c) or soft(t).replace(" Hệ thống dùng số trong hồ sơ để tính số tiền ứng", " Hỏi khách số nào đúng").rstrip(".") + "."}
            for c, lv, t in items if lv in rank]
    plan = r["recommendation"]["plan"]
    if r["recommendation"]["lending"] and plan["missing_docs"]:
        docs = [d.replace(" / ", " hoặc ") for d in plan["missing_docs"]]
        rows.append({"code": "", "level": "trung bình", "full": "", "text": f"Còn thiếu {len(docs)} giấy tờ: " + "; ".join(x[:1].lower() + x[1:] for x in docs) + "."})
    return sorted(rows, key=lambda x: rank[x["level"]])


def health(r):
    """Four ratios against their limit. 'at' and 'limit' are positions on the bar, 0-100."""
    an, f, out = r["analysis"], r["facts"], []

    def add(label, text, at, limit, ok, words, note):
        out.append({"label": label, "text": text, "at": max(0, min(100, at * 100)), "limit": min(100, limit * 100), "ok": ok, "word": words[0 if ok else 1], "note": note})
    cap, warn = an["capacity"], P("interest_cover_warn")
    if cap["cover"] is not None:
        neg = cap["ebitda_12m"] < 0
        add("Lợi nhuận so với lãi vay", "Đang lỗ" if neg else f"{cap['cover']:.1f} lần".replace(".", ","), 0 if neg else cap["cover"] / 5, warn / 5, cap["cover"] >= warn,
            ("Đủ trả lãi", "Không đủ trả lãi" if cap["cover"] < P("interest_cover_min") else "Vừa sát mức trả lãi"), "EBITDA 12 tháng chia lãi vay, cần từ " + f"{warn:g} lần".replace(".", ","))
    gm, ox = f["gross_margin"]["value"], f["opex_ratio"]["value"]
    top = max(gm, ox, 0.01) * 1.25
    add("Lãi gộp so với chi phí vận hành", f"{fmt.pct(gm)} và {fmt.pct(ox)}", gm / top, ox / top, gm > ox, ("Bán hàng có lãi", "Bán hàng đang lỗ"), "Vạch đen là chi phí vận hành trên doanh thu")
    fin = an["financing"]
    if fin["han_muc_tong"]:
        add("Hạn mức ngân hàng đã dùng", fmt.pct(fin["utilization"], 0), fin["utilization"], 0.9, fin["utilization"] < 0.9, ("Còn dư hạn mức", "Gần hết hạn mức"), "Cần chú ý từ 90%")
    if an["receivables"]["open"]:
        s, lim = an["receivables"]["top_share"], P("concentration_warn")
        add("Khách nợ nhiều nhất chiếm", fmt.pct(s, 0), s, lim, s <= lim, ("Công nợ phân tán", "Phụ thuộc một khách"), f"Cần chú ý khi trên {fmt.pct(lim, 0)} tổng phải thu")
    return out


def why_plan(r):
    """Why this product is first, against the next one."""
    rec = r["recommendation"]
    if not rec["lending"]:
        return ""
    p, n = rec["plan"], len(rec["ranked"])
    s = (f"Đứng đầu {n} phương án khách đủ điều kiện: " if n > 1 else "Phương án duy nhất khách đủ điều kiện: ") + (
        f"đáp ứng {fmt.pct(p['coverage'], 0)} nhu cầu, tốn {fmt.vnd(p['cost'])}, có tiền sau {p['disb_days']} ngày" + (", kịp ngày cần tiền." if p["on_time"] else ", trễ hơn ngày cần tiền."))
    nxt = next((o for o in rec["ranked"] if o["code"] != p["code"]), None)
    if nxt:
        s += f" Kế tiếp là {nxt['name'][:1].lower()}{nxt['name'][1:]}{'' if nxt['provider'] in nxt['name'] else ' của ' + nxt['provider']}: đáp ứng {fmt.pct(nxt['coverage'], 0)}, tốn {fmt.vnd(nxt['cost'])}, có tiền sau {nxt['disb_days']} ngày."
    return s


def plan_steps(r):
    """The cheapest plan as a short to-do list; repayments on the same day are one line."""
    gp, rows = r["gap_plan"], []
    if not gp or not gp["worth_it"]:
        return rows
    for s in gp["steps"]:
        text = soft(s["action"])
        if s["needs_confirm"]:
            rows.append({"when": "Trước " + _dm(gp["fallback"]["decide_by"]), "text": re.sub(r"^Đề nghị Nhà", "Xin nhà", text), "amount": s["amount"]})
        elif text.startswith("Trả gốc"):
            src = text.split(" từ ", 1)[-1]
            if rows and rows[-1].get("pay") == s["date"]:
                rows[-1]["amount"] += s["amount"]
            else:
                rows.append({"when": _dm(s["date"]), "text": "Trả hết nợ bằng " + src, "amount": s["amount"], "pay": s["date"]})
        else:
            rows.append({"when": _dm(s["date"]), "text": re.sub(r"^Rút vốn: (Giải ngân |Vay )?(.)", lambda m: {"Giải ngân ": "Dùng ", "Vay ": "Vay "}.get(m.group(1), "Dùng ") + (m.group(2) if m.group(1) else m.group(2).lower()), text), "amount": s["amount"]})
    return rows


def buyers(r, top=5):
    """Open receivables per buyer, overdue part separated."""
    by = {}
    for i in r["analysis"]["receivables"]["items"]:
        b = by.setdefault(i["khach"], {"name": i["khach"], "total": 0, "late": 0})
        b["total"] += i["con_lai"]
        b["late"] += i["con_lai"] if i["trang_thai"] == "qua_han" else 0
    rows = sorted(by.values(), key=lambda x: -x["total"])
    if len(rows) > top:
        rest = rows[top - 1:]
        rows = rows[:top - 1] + [{"name": f"{len(rest)} khách khác", "total": sum(x["total"] for x in rest), "late": sum(x["late"] for x in rest)}]
    m = max((x["total"] for x in rows), default=1) or 1
    return [{**x, "w_late": x["late"] / m * 100, "w_rest": (x["total"] - x["late"]) / m * 100} for x in rows]


def build(r):
    return {"answer": answer(r), "asks": asks(r), "health": health(r), "buyers": buyers(r), "gap": story.money_gap(r["forecast"], r["analysis"]["payables"]["items"]),
            "costs": story.costs(r), "why_plan": why_plan(r), "plan_steps": plan_steps(r), "costs_late": story.costs(r, late=3), "milestones": story.milestones(r), "balance": story.balance(r)}


# ---------------------------------------------------------------- the analyst's customer profile
BUYER = {"dai_ly_sme": "Đại lý SME", "sieu_thi": "Chuỗi siêu thị", "nha_nhap_khau": "Nhà nhập khẩu", "doanh_nghiep_fdi": "Doanh nghiệp FDI",
         "nha_may": "Nhà máy", "san_tmdt": "Sàn thương mại điện tử"}
ACCOUNT = {"thanh_toan": "Thanh toán", "thanh_toan_ngoai_te": "Thanh toán ngoại tệ"}


def _fold(rows, top, name):
    """Largest rows first; past `top`, the rest become one line so the table stays short."""
    rows = sorted(rows, key=lambda x: -x["open"])
    if len(rows) <= top:
        return rows
    rest = rows[top - 1:]
    keep = {k: sum(x[k] for x in rest) for k in ("open", "late", "confirmed", "n", "share") if k in rest[0]}
    return rows[:top - 1] + [{**keep, "name": name.format(len(rest)), "kind": "", "next": min(x["next"] for x in rest), "rest": True}]


def counterparties(r, top=6):
    an = r["analysis"]
    by, total = {}, an["receivables"]["open"] or 0
    for i in an["receivables"]["items"]:
        b = by.setdefault(i["khach"], {"name": i["khach"], "kind": BUYER.get(i["loai"], i["loai"]), "open": 0, "late": 0, "confirmed": 0, "n": 0, "next": i["du_kien"]})
        b["open"] += i["con_lai"]
        b["late"] += i["con_lai"] if i["trang_thai"] == "qua_han" else 0
        b["confirmed"] += i["con_lai"] if i["xac_nhan"] else 0
        b["n"] += 1
        b["next"] = min(b["next"], i["du_kien"])
    for b in by.values():
        b["share"] = b["open"] / total if total else 0
    sup = {}
    for i in an["payables"]["items"]:
        s = sup.setdefault(i["ncc"], {"name": i["ncc"], "open": 0, "late": 0, "n": 0, "next": i["han"]})
        s["open"] += i["con_lai"]
        s["late"] += i["con_lai"] if i["trang_thai"] == "qua_han" else 0
        s["n"] += 1
        s["next"] = min(s["next"], i["han"])
    return {"buyers": _fold(list(by.values()), top, "{} khách khác"), "buyer_count": len(by),
            "suppliers": _fold(list(sup.values()), top, "{} nhà cung cấp khác"), "supplier_count": len(sup)}


def stage(state, options):
    """Where the case stands, step by step, and what the RM does next."""
    c, rv = state.get("consent") or {}, state.get("review")
    steps = [{"name": "Khách đồng ý tra CIC và chia sẻ dữ liệu", "done": bool(c), "note": f"{c.get('by')}, {fmt.d(c['ts'])}" if c else ""},
             {"name": "Hệ thống phân tích và dự báo", "done": True, "note": "Tính lại mỗi lần mở hồ sơ"}]
    if rv and rv["status"] == "approved":
        steps.append({"name": "RM duyệt khuyến nghị", "done": True, "note": f"{rv['by']}, {fmt.d(rv['ts'])}"})
        steps.append({"name": "Mở trang tư vấn cho khách", "done": True, "note": "Khách xem được bằng đường link"})
        return {"code": "approved", "label": "Đã duyệt", "steps": steps, "next": "Gửi đường link trang khách hàng cho khách."}
    if rv:
        steps.append({"name": "RM không duyệt, gắn cờ", "done": True, "bad": True, "note": f"{options['reason'].get(rv['reason'], rv['reason'])}"})
        return {"code": "flagged", "label": "Gắn cờ", "steps": steps,
                "next": options["step"].get(rv["next_step"], rv["next_step"]) + "." + (" Số liệu đã đổi sau khi gắn cờ, cần xem lại." if rv.get("changed") else "")}
    steps.append({"name": "RM duyệt hoặc gắn cờ", "done": False, "note": "Đang chờ"})
    return {"code": "open", "label": "Chờ RM quyết định", "steps": steps, "next": "Xác minh các điểm bên dưới, rồi duyệt hoặc gắn cờ."}


def sources(r, accounts, state):
    """Each block of data with its date, so the analyst knows how fresh it is and what is estimated."""
    an = r["analysis"]
    months = an["pnl"]["months"]
    stm = max((a["ngay_sao_ke"] for a in accounts), default=None)
    c = state.get("consent") or {}
    rows = [("Hồ sơ doanh nghiệp và hồ sơ vay", f"Ngày đánh giá {fmt.d(r['as_of'] or P('evaluation_date'))}"),
            ("Sao kê tài khoản", f"12 tháng, đến {fmt.d(stm)}" if stm else None),
            ("Kết quả kinh doanh theo tháng", f"{months[0]['thang'][5:]}/{months[0]['thang'][:4]} đến {months[-1]['thang'][5:]}/{months[-1]['thang'][:4]}" if months else None),
            ("Sổ phải thu, phải trả", f"{len(an['receivables']['items'])} hóa đơn bán, {len(an['payables']['items'])} hóa đơn mua đang mở"),
            ("CIC (mô phỏng)", f"Có đồng ý từ {fmt.d(c['ts'])}" if c else None),
            ("Dự báo dòng tiền 26 tuần", "Bảng thu chi dự kiến theo tuần")]
    missing = ["Cơ cấu sở hữu, thành viên góp vốn", "Ban lãnh đạo, người đại diện theo pháp luật"]
    if an["cross_check"].get("assumption"):
        missing.append("Hàng tồn kho: số ngày tồn kho đang là giả định")
    return {"rows": [{"name": n, "note": t} for n, t in rows], "missing": missing}


def documents(r):
    rows = [{"name": d["name"].replace(" / ", " hoặc "), "code": d["status"] if d["status"] == "co_san" else ("fetch" if d["fetch"] else d["status"]),
             "label": {"co_san": "Đã có", "can_bo_sung": "Cần bổ sung", "thieu": "Khách cần nộp"}[d["status"]] if not (d["status"] != "co_san" and d["fetch"]) else "Ngân hàng tự lấy"}
            for d in r["documents"]]
    order = {"thieu": 0, "can_bo_sung": 1, "fetch": 2, "co_san": 3}
    rows.sort(key=lambda x: order[x["code"]])
    return {"rows": rows, "need": sum(x["code"] in ("thieu", "can_bo_sung") for x in rows), "have": sum(x["code"] == "co_san" for x in rows)}


def profile(r, accounts, state, options):
    an = r["analysis"]
    months = [{**m, "margin": (m["doanh_thu"] - m["gia_von"]) / m["doanh_thu"] if m["doanh_thu"] else None} for m in an["pnl"]["months"]]
    accts = [{"bank": a["ngan_hang"], "kind": ACCOUNT.get(a["loai_tai_khoan"], a["loai_tai_khoan"]), "ccy": a["loai_tien"],
              "avail": a["so_du_kha_dung_vnd"], "book": a["so_du_so_sach_vnd"], "pending": a["giao_dich_cho_xu_ly_vnd"], "date": a["ngay_sao_ke"]} for a in accounts]
    recurring = sorted(an["recurring"].values(), key=lambda x: x["lan_toi"])
    return {"parties": counterparties(r), "stage": stage(state, options), "sources": sources(r, accounts, state), "docs": documents(r),
            "months": months, "accounts": accts, "recurring": recurring, "drivers": an["drivers"]}
