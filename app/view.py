"""What the RM reads first on a case: one answer, the deal, what to ask, then evidence by step.
Wording and picking only; every figure comes from the engine result."""
import re

from wcf import fmt, insight, story
from wcf.forecast import week_dates
from wcf.labels import collateral_req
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
                                      "chua_can_vay_ngay": "Chưa cần vay ngay: thời điểm thiếu tiền còn xa.",
                                      "khong_vay_dung_dem_ncc": "Chưa cần vay: xin nhà cung cấp cho trả chậm là đủ giữ mức an toàn."}.get(rec["decision"], rec["label"] + "."), "tone": "stop"}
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


def tiles(r):
    """Decision summary: four figures that answer how much, from when, with the buffer, for how long. 'key' is the traced fact."""
    pos, rec = r["forecast"], r["recommendation"]
    if not pos["need"]:
        return []
    k = pos["first_negative_week"] or pos["first_below_buffer_week"]
    s, e = week_dates(k)
    out = [{"label": "Thiếu hụt thực tế", "key": "factual_deficit", "sub": "Chưa gồm mức an toàn" if pos["factual_deficit"] else "Không âm tiền, chỉ dưới mức an toàn", "tone": "bad" if pos["factual_deficit"] else "warn"},
           {"label": "Bắt đầu thiếu" if pos["first_negative_week"] else "Bắt đầu dưới mức an toàn", "key": "first_negative_week" if pos["first_negative_week"] else "first_below_buffer_week",
            "sub": f"{s:%d/%m} – {e:%d/%m/%Y}", "tone": "bad" if k <= 4 else "warn"},
           {"label": "Nhu cầu gồm mức an toàn", "key": "need", "sub": f"Mức an toàn {fmt.vnd(pos['buffer'])}", "tone": ""}]
    if rec["lending"]:
        out.append({"label": "Thời gian tài trợ", "key": "rec_days", "sub": "Đến " + fmt.d(rec["plan"]["repayment_date"]) if rec["plan"].get("repayment_date") else "Đến khi số dư hồi phục", "tone": ""})
    else:
        out.append({"label": "Thời gian thiếu", "key": "weeks_below_buffer", "sub": "Số dư hồi phục " + (f"tuần {pos['recovery_week']}" if pos["recovery_week"] else "chưa có trong 26 tuần"),
                    "tone": "" if pos["recovery_week"] else "bad"})
    return out


ROWS = [("kind", "Loại"), ("amount", "Số tiền khả dụng"), ("coverage", "Đáp ứng nhu cầu"), ("cost", "Tổng chi phí"), ("speed", "Có tiền sau"),
        ("tenor", "Kỳ hạn dùng / tối đa"), ("collateral", "Tài sản bảo đảm"), ("eligibility", "Điều kiện"), ("docs", "Giấy tờ còn thiếu"),
        ("risk", "Rủi ro chính"), ("score", "Điểm xếp hạng")]


def _cell(text, tone="", tip=""):
    return {"text": text, "tone": tone, "tip": tip}


def _product_col(o, rec, tag, tone=""):
    late = o.get("deadline_status") == "het_kip" or not o.get("on_time", True)
    miss = o.get("missing_docs") or []
    elig = "Đạt" + (f", thiếu {len(miss)} giấy tờ" if miss else "")
    if late:
        elig = "Đạt, nhưng không kịp ngày cần tiền"
    return {"key": o["code"], "name": o["name"], "provider": "VPBank" if o["vpbank"] else o["provider"], "tag": tag, "tone": tone, "vpbank": o["vpbank"], "cells": {
        "kind": _cell("Vay" if o.get("type") == "credit" else o.get("group_label", "Vay")),
        "amount": _cell(fmt.vnd(o["amount"])),
        "coverage": _cell(fmt.pct(o["coverage"], 0), "ok" if o["coverage"] >= 0.999 else ("warn" if o["coverage"] >= 0.45 else "bad")),
        "cost": _cell(fmt.vnd(o["cost"]), "", f"{fmt.vnd(o['amount'])} × ({fmt.pct(o['rate'], 2)} × {o['days_of_use']}/365 + phí {fmt.pct(o['fee'], 2)})"),
        "speed": _cell(f"{o['disb_days']} ngày", "bad" if late else "ok", f"Nộp hồ sơ trước {fmt.d(o.get('on_time_by') or o['submit_by'])}" if o.get("submit_by") else ""),
        "tenor": _cell(f"{o['days_of_use']} / {o['tenor_max']} ngày", "bad" if o["days_of_use"] > o["tenor_max"] else ""),
        "collateral": _cell(collateral_req(o["collateral"])),
        "eligibility": _cell(elig, "bad" if late else ("warn" if miss else "ok")),
        "docs": _cell("; ".join(miss) if miss else "Đủ"),
        "risk": _cell(("Số dư âm lại sau khi trả nợ. " if (o.get("after") or {}).get("reshort") else "") + o["risk"], "bad" if (o.get("after") or {}).get("reshort") else ""),
        "score": _cell(_pt(o.get("score")) if rec["lending"] else "Không xếp hạng"),
    }}


def _pt(x):
    return "–" if x is None else f"{x:.1f}".replace(".", ",")


def matrix(r):
    """Financing decision matrix: the best products, the closest VPBank option, the best non-credit action and doing nothing,
    compared on the same rows (case 6.2 Evaluate, 6.3 VPBank alternative)."""
    pos, rec = r["forecast"], r["recommendation"]
    if not pos["need"]:
        return None
    cols = []
    ranked = rec["ranked"]
    for o in ranked[:3]:
        top = rec["lending"] and rec["plan"] and o["code"] == rec["plan"]["code"]
        tag = "Đề xuất" if top else (f"Hạng {o.get('rank')}" if rec["lending"] else "Đủ điều kiện, không khuyên")
        cols.append(_product_col(o, rec, tag, "go" if top else ""))
    a = rec.get("vpbank_alt")
    if a and a.get("product") and not any(c["key"] == a["product"].get("code") for c in cols):
        full = next((o for o in r["options"]["products"] if o["code"] == a["product"].get("code")), None)
        if a["status"] == "eligible" and full:
            cols.append(_product_col(full, rec, "VPBank gần nhất"))
        elif full:
            col = _product_col(full, rec, "VPBank gần nhất, chưa đạt", "")
            reason = a.get("blocking") or "; ".join(f"Điều kiện {x['condition']}: {x['reason']}" for x in full.get("violations", []))
            col["cells"]["eligibility"] = _cell("Không đạt: " + (reason or "chưa đủ điều kiện"), "bad")
            col["cells"]["score"] = _cell("Không xếp hạng")
            cols.append(col)
    ncs = [o for o in r["options"]["non_credit"] if o.get("amount")]
    if ncs:
        o = max(ncs, key=lambda x: x["amount"])
        cols.append({"key": o["code"], "name": o["name"], "provider": "Không vay", "tag": "Phi tín dụng", "tone": "", "vpbank": False, "cells": {
            "kind": _cell(o["group_label"]), "amount": _cell(fmt.vnd(o["amount"])),
            "coverage": _cell(fmt.pct(o["coverage"], 0), "ok" if o["coverage"] >= 0.999 else "warn"),
            "cost": _cell("0 đ lãi" if not o["cost"] else fmt.vnd(o["cost"]), "ok"), "speed": _cell("Khi bên kia đồng ý"),
            "tenor": _cell("–"), "collateral": _cell("Không"), "eligibility": _cell("Có điều kiện: " + o["certainty"][:1].lower() + o["certainty"][1:], "warn"),
            "docs": _cell(o.get("docs_note") or "–"), "risk": _cell(o["risk"]), "score": _cell("Không xếp hạng")}})
    big = insight._big_bill(r)
    s, _ = week_dates(pos["first_negative_week"] or pos["first_below_buffer_week"])
    consequence = (f"Thiếu {fmt.vnd(pos['factual_deficit'])} từ {s:%d/%m}" + (f": không đủ tiền trả {big['ncc']} {fmt.vnd(big['con_lai'])} hạn {fmt.d(big['han'])}" if big else "")
                   if pos["factual_deficit"] else f"Số dư xuống dưới mức an toàn từ {s:%d/%m}, không còn dự phòng cho khoản chi bất ngờ")
    if not rec["lending"]:
        consequence = "Không phát sinh nợ mới. " + {"co_cau": "Vẫn phải cắt lỗ vận hành, nếu không số dư tiếp tục giảm",
                                                     "tra_no_chua_ro": "Vẫn phải xử lý khoản nợ hiện có và tìm nguồn trả nợ"}.get(insight.nature(r)["kind"], consequence)
    cols.append({"key": "none", "name": "Không vay, không làm gì thêm" if rec["lending"] else "Không vay, làm các việc ở mục Khuyến nghị", "provider": "",
                 "tag": "Đề xuất" if not rec["lending"] else "Mốc so sánh", "tone": "go" if not rec["lending"] else "", "vpbank": False, "cells": {
                     "kind": _cell("Không vay"), "amount": _cell("0"), "coverage": _cell("0%", "bad" if rec["lending"] else ""), "cost": _cell("0 đ lãi"),
                     "speed": _cell("–"), "tenor": _cell("–"), "collateral": _cell("Không"), "eligibility": _cell("–"), "docs": _cell("Không"),
                     "risk": _cell(consequence, "bad" if rec["lending"] else "warn"), "score": _cell("–")}})
    return {"rows": ROWS, "cols": cols, "why": ranking_why(r)}


def ranking_why(r):
    """Why the first product beats the second: the four sub-scores with their weights, and what would change the order."""
    rec = r["recommendation"]
    if not rec["lending"] or len(rec["ranked"]) < 2:
        return None
    a, b = rec["plan"], next(o for o in rec["ranked"] if o["code"] != rec["plan"]["code"])
    w = P("weights_urgent") if a["score_parts"]["weights"] == "khẩn cấp" else P("weights_normal")
    names = {"coverage": "Đáp ứng nhu cầu", "cost": "Chi phí", "timeliness": "Kịp ngày cần tiền", "tenor": "Kỳ hạn khớp nguồn trả nợ"}
    rows = [{"name": names[k], "weight": fmt.pct(w[k], 0), "a": _pt(a["score_parts"][k] * 100), "b": _pt(b["score_parts"][k] * 100),
             "lead": "a" if a["score_parts"][k] > b["score_parts"][k] + 1e-9 else ("b" if b["score_parts"][k] > a["score_parts"][k] + 1e-9 else "")} for k in names]
    diff = []
    if b["cost"] > a["cost"]:
        diff.append(f"đắt hơn {fmt.vnd(b['cost'] - a['cost'])}")
    elif b["cost"] < a["cost"]:
        diff.append(f"rẻ hơn {fmt.vnd(a['cost'] - b['cost'])}")
    if b["disb_days"] != a["disb_days"]:
        diff.append(f"{'nhanh' if b['disb_days'] < a['disb_days'] else 'chậm'} hơn {abs(b['disb_days'] - a['disb_days'])} ngày")
    if abs(b["coverage"] - a["coverage"]) > 0.005:
        diff.append(f"đáp ứng {fmt.pct(b['coverage'], 0)} thay vì {fmt.pct(a['coverage'], 0)}")
    better = []
    alt = rec.get("vpbank_alt") or {}
    if b["vpbank"] and alt.get("what_would_make_it_better"):
        better = alt["what_would_make_it_better"]
    else:
        if b["cost"] > a["cost"] and b["amount"]:
            better.append(f"chi phí của {b['name'][:1].lower()}{b['name'][1:]} giảm thêm {fmt.vnd(b['cost'] - a['cost'])}")
        if b["disb_days"] < a["disb_days"]:
            better.append(f"hồ sơ chỉ nộp được sau {fmt.d(a.get('on_time_by') or a['submit_by'])}, lúc phương án đứng đầu không còn kịp có tiền đúng ngày chi")
        if a.get("uses_collateral") and not b.get("uses_collateral"):
            better.append("khách không muốn thế chấp tài sản")
    return {"a": a["name"], "b": b["name"], "sa": _pt(a["score"]), "sb": _pt(b["score"]), "rows": rows, "diff": ", ".join(diff), "better": better,
            "weights": a["score_parts"]["weights"]}


def explain_change(base, new, stress):
    """What the RM's assumption changed, in sentences: the gap, the need, the product, and whether the tenor still fits."""
    pb, pn, rb, rn = base["forecast"], new["forecast"], base["recommendation"], new["recommendation"]
    said = []
    parts = []
    if stress.get("delay_days"):
        parts.append(f"người mua trả chậm {stress['delay_days']} ngày")
    if stress.get("revenue_drop"):
        parts.append(f"tiền thu giảm {fmt.pct(stress['revenue_drop'], 0)}")
    if "buffer" in stress:
        parts.append(f"mức an toàn {fmt.vnd(stress['buffer'])}")
    head = "Khi " + ", ".join(parts) + ":" if parts else "Kịch bản cơ sở:"

    def wk(p):
        return p["first_negative_week"] or p["first_below_buffer_week"]
    a, b = wk(pb), wk(pn)
    if b and a and b != a:
        said.append(f"thiếu hụt bắt đầu {'sớm' if b < a else 'muộn'} hơn {abs(a - b)} tuần (tuần {a} thành tuần {b})")
    elif b and not a:
        said.append(f"xuất hiện thiếu hụt từ tuần {b}")
    elif a and not b:
        said.append("không còn thiếu hụt")
    if pn["weeks_negative"] != pb["weeks_negative"]:
        said.append(f"số tuần âm tiền {pb['weeks_negative']} thành {pn['weeks_negative']}")
    if pn["need"] != pb["need"]:
        said.append(f"nhu cầu {'tăng' if pn['need'] > pb['need'] else 'giảm'} {fmt.vnd(abs(pn['need'] - pb['need']))}, còn {fmt.vnd(pn['need'])}")
    if rn["decision"] != rb["decision"]:
        said.append(f"khuyến nghị đổi từ “{rb['label'].lower()}” sang “{rn['label'].lower()}”")
    elif rn["lending"] and rb["lending"] and rn["plan"]["code"] != rb["plan"]["code"]:
        said.append(f"sản phẩm đứng đầu đổi sang {rn['plan']['name'][:1].lower()}{rn['plan']['name'][1:]}")
    if rn["lending"] and rb["lending"]:
        dc = rn["plan"]["cost"] - rb["plan"]["cost"]
        if abs(dc) >= 1e6:
            said.append(f"chi phí {'tăng' if dc > 0 else 'giảm'} {fmt.vnd(abs(dc))}")
    warn = []
    if rn["lending"]:
        p = rn["plan"]
        if p["days_of_use"] > p["tenor_max"]:
            warn.append(f"Kỳ hạn không còn phù hợp: cần dùng vốn {p['days_of_use']} ngày, sản phẩm tối đa {p['tenor_max']} ngày.")
        if rb["lending"] and p.get("repayment_date") and rb["plan"].get("repayment_date") and p["repayment_date"] > rb["plan"]["repayment_date"]:
            warn.append(f"Nguồn trả nợ về muộn hơn: {fmt.d(p['repayment_date'])} thay vì {fmt.d(rb['plan']['repayment_date'])}.")
        if (p.get("after") or {}).get("reshort"):
            warn.append("Sau khi trả nợ, số dư âm lại: khoản vay kết thúc trước khi tiền về đủ.")
        if p.get("deadline_status") == "het_kip":
            warn.append("Không còn kịp giải ngân trước ngày cần tiền.")
    elif rb["lending"]:
        warn.append(f"Theo giả định này, khuyến nghị đổi thành “{rn['label']}”: khoản vay ngắn hạn không còn phù hợp, RM không nên trình như kịch bản cơ sở.")
    if not parts:
        return {"text": "Chưa có giả định nào: kéo một thanh trượt để xem thiếu hụt, nhu cầu và khuyến nghị thay đổi thế nào.", "warn": []}
    text = head + " " + ("; ".join(said) + "." if said else "kết quả không đổi so với kịch bản cơ sở.")
    return {"text": text[:1].upper() + text[1:], "warn": warn}


def sens_chart(base, new):
    """Scenario line against the saved base line, for the scenario panel."""
    d = story.balance(new)
    same = [w["B"] for w in base["forecast"]["weeks"]] == d["now"]
    return {**d, "after": None, "plan": None if same else [w["B"] for w in base["forecast"]["weeks"]], "events": [],
            "names": {"now": "Theo giả định" if not same else "Kịch bản cơ sở", "plan": "Kịch bản cơ sở"}}


def sens_rows(base, new):
    """Base against scenario, the figures the RM needs to judge the sensitivity."""
    def pick(r):
        p, rec = r["forecast"], r["recommendation"]
        k = p["first_negative_week"] or p["first_below_buffer_week"]
        plan = rec["plan"] if rec["lending"] else None
        return [("Tuần bắt đầu thiếu", f"Tuần {k}" if k else "Không thiếu"), ("Số tuần âm tiền", f"{p['weeks_negative']}/26"),
                ("Thiếu hụt thực tế", fmt.vnd(p["factual_deficit"])), ("Mức an toàn", fmt.vnd(p["buffer"])), ("Nhu cầu gồm mức an toàn", fmt.vnd(p["need"])),
                ("Khuyến nghị", rec["label"]), ("Phương án, chi phí", f"{plan['name']}, {fmt.vnd(plan['cost'])}" if plan else "Không vay"),
                ("Nguồn trả nợ về", fmt.d(plan["repayment_date"]) if plan and plan.get("repayment_date") else "–"),
                ("Hồi phục trên mức an toàn", f"Tuần {p['recovery_week']}" if p["recovery_week"] else "Chưa trong 26 tuần")]
    a, b = pick(base), pick(new)
    return [{"label": x[0], "base": x[1], "new": y[1], "diff": x[1] != y[1]} for x, y in zip(a, b)]


FIT = {"full": "Đáp ứng toàn bộ", "part": "Đáp ứng một phần", "blocked": "Chưa đủ điều kiện", "nc": "Không phải vay", "none": "Mốc so sánh"}


def when(o):
    """Filing dates of one product, the date that gets the money in on the payment day first.
    submit_by counts the days the customer can bridge alone, so on its own it reads later than the payment date."""
    if not o or not o.get("submit_by"):
        return None
    if o.get("deadline_status") == "het_kip":
        return {"head": "Không kịp", "sub": f"Cần {o['disb_days']} ngày giải ngân", "tone": "bad"}
    if o.get("on_time_by"):
        late = o["submit_by"] != o["on_time_by"] and o.get("bridge_days")
        return {"head": f"Nộp trước {_dm(o['on_time_by'])}", "tone": "ok",
                "sub": f"Muộn nhất {_dm(o['submit_by'])} nếu khách tự xoay {o['bridge_days']} ngày" if late else f"Có tiền sau {o['disb_days']} ngày"}
    return {"head": f"Nộp trước {_dm(o['submit_by'])}", "tone": "warn",
            "sub": f"Nộp hôm nay cũng chậm ngày chi, khách tự xoay {o.get('bridge_days') or 0} ngày"}


def financing_rows(r):
    """The Financing tab's one table: a row per alternative, best first. Every rankable product, the closest VPBank option,
    the best non-credit action and doing nothing (case 6.2, 6.3). Each row keeps the full option for its expanded detail."""
    m = matrix(r)
    if not m:
        return []
    rec = r["recommendation"]
    ranked = {o["code"]: o for o in rec["ranked"]}
    prods = {o["code"]: o for o in r["options"]["products"]}
    cols = list(m["cols"])
    n = sum(c["key"] in ranked for c in cols)
    more = [_product_col(o, rec, f"Hạng {o.get('rank')}" if rec["lending"] else "Đủ điều kiện, không khuyên") for o in rec["ranked"][3:]]
    cols[n:n] = more
    out = []
    for c in cols:
        o = ranked.get(c["key"]) or prods.get(c["key"])
        if c["key"] == "none":
            fit = "none"
        elif not o:
            fit = "nc"
        elif c["key"] not in ranked or (c["cells"]["eligibility"]["tone"] == "bad" and not o.get("rankable", True)):
            fit = "blocked" if not o.get("rankable") else ("full" if o["coverage"] >= 0.999 else "part")
        else:
            fit = "full" if o["coverage"] >= 0.999 else "part"
        out.append({**c, "opt": o, "fit": fit, "fit_label": FIT[fit], "when": when(o) if o and rec["lending"] else None})
    return out


def cost_split(o):
    """Interest and fee of one product: cost = amount × (rate × days / 365 + fee)."""
    if not o or not o.get("amount") or o.get("rate") is None:
        return None
    interest = o["amount"] * o["rate"] * o["days_of_use"] / 365
    return {"interest": interest, "fee": o["amount"] * (o.get("fee") or 0), "total": o["cost"]}


def build(r):
    rec = r["recommendation"]
    plan = rec["plan"] if rec["lending"] else None
    return {"rows": financing_rows(r), "split": None if rec.get("combo") else cost_split(plan),
            "repay_ok": bool(plan) and plan.get("repayment_kind") == "receivable", "when": when(plan) if plan else None,
            "answer": answer(r), "tiles": tiles(r), "matrix": matrix(r), "insight": insight.overview(r), "asks": asks(r), "health": health(r), "buyers": buyers(r), "gap": story.money_gap(r["forecast"], r["analysis"]["payables"]["items"]),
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
    """Where the case stands in the five-step advisory workflow, and what the RM does next.
    1 consent -> 2 AI analysis -> 3 draft recommendation -> 4 RM review -> 5 approved advisory."""
    c, rv, dr = state.get("consent") or {}, state.get("review"), state.get("draft")
    ok = bool(rv and rv["status"] == "approved")
    steps = [{"name": "Ghi nhận đồng ý tra CIC và dùng dữ liệu", "done": bool(c), "note": f"{c.get('by')}, {fmt.d(c['ts'])}" if c else "Chưa có"},
             {"name": "AI phân tích, dự báo, đánh giá", "done": True, "note": "Engine tính lại mỗi lần mở hồ sơ"},
             {"name": "Bản nháp khuyến nghị", "done": True,
              "note": (f"RM đã sửa {len(dr.get('edits') or {})} đoạn lúc {dr['ts'][11:16]} {fmt.d(dr['ts'])}" + (", số liệu đã đổi sau đó" if dr.get("changed") else ""))
              if dr and dr.get("edits") else "Hệ thống soạn, kèm nguồn số liệu, lý do và rủi ro"},
             {"name": "RM kiểm tra và quyết định", "done": bool(rv), "bad": bool(rv and rv["status"] == "flagged"),
              "note": (f"{rv['by']}, {fmt.d(rv['ts'])}" if ok else (options["reason"].get(rv["reason"], rv["reason"]) if rv else "Đang chờ: sửa, yêu cầu tính lại, duyệt hoặc gắn cờ"))},
             {"name": "Tư vấn đã duyệt, khách xem được", "done": ok, "note": "Khách xem bằng đường link" if ok else "Khóa cho đến khi RM duyệt"}]
    current = next((i for i, x in enumerate(steps) if not x["done"]), len(steps) - 1)
    if rv and rv["status"] == "flagged":
        current = 3
    for i, x in enumerate(steps):
        x["current"] = i == current and not ok
    if ok:
        return {"code": "approved", "label": "Đã duyệt", "steps": steps, "at": 5, "next": "Gửi đường link trang khách hàng cho khách."}
    if rv:
        return {"code": "flagged", "label": "Gắn cờ", "steps": steps, "at": 4,
                "next": options["step"].get(rv["next_step"], rv["next_step"]) + "." + (" Số liệu đã đổi sau khi gắn cờ, cần xem lại." if rv.get("changed") else "")}
    return {"code": "draft" if dr and dr.get("edits") else "open", "label": "RM đang sửa bản nháp" if dr and dr.get("edits") else "Chờ RM kiểm tra", "steps": steps, "at": 4,
            "next": "Xác minh các điểm cần làm rõ, sửa nội dung nếu cần, rồi duyệt hoặc gắn cờ."}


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
