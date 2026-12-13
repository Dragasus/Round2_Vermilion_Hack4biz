"""Decision-first reading of one engine result, for the RM workspace:

- nature():   is the gap a temporary liquidity gap (timing) or structural cash burn (losses)?
- evidence(): the chain of records behind the conclusion, step by step, each with its source and formula.
- quality():  the data-quality gate run before the RM relies on the analysis.

Everything is picked or compared from the engine result (wcf.pipeline.run_case); nothing here
creates a new figure. Each step names the table and column, or the formula, it comes from.
"""
from . import fmt
from .forecast import week_dates, week_of
from .params import P, eval_date

NATURE_LABEL = {
    "tam_thoi": "Thiếu hụt tạm thời (lệch thời điểm thu và chi)",
    "co_cau": "Thua lỗ cơ cấu (chi phí vượt thu nhập)",
    "tra_no_chua_ro": "Chưa rõ khả năng trả nợ (lợi nhuận không đủ trả lãi)",
    "hop_dong_lo": "Thiếu tiền vì một hợp đồng lỗ",
    "keo_dai": "Thiếu hụt kéo dài, chưa thấy nguồn trả nợ",
    "chua_gap": "Thiếu hụt còn xa (sau 13 tuần)",
    "khong_thieu": "Không thiếu hụt trong 26 tuần",
}


def _dm(x):
    return fmt.d(str(x)[:10])[:5] if x else "–"


def _wk(k):
    s, e = week_dates(int(k))
    return f"tuần {k} ({s:%d/%m}–{e:%d/%m})"


def _big_bill(r):
    """The supplier bill that drives the gap: the plan's linked bill, else the largest bill due before the low point."""
    pos, an = r["forecast"], r["analysis"]
    plan = r["recommendation"]["plan"] or {}
    lb = plan.get("linked_bill")
    if lb:
        item = next((i for i in an["payables"]["items"] if i["id"] == lb["id"]), None)
        if item:
            return item
    end = str(pos["weeks"][pos["min_week"] - 1]["end"])[:10]
    out = sum(w["chi"] for w in pos["weeks"][:pos["min_week"]])
    cands = [i for i in an["payables"]["items"] if str(i["han"])[:10] <= end]
    big = max(cands, key=lambda i: i["con_lai"], default=None)
    return big if big and big["con_lai"] >= 0.2 * out else None


def nature(r):
    """Temporary liquidity gap or structural cash burn, with the four tests that decide it."""
    pos, rec, an, f = r["forecast"], r["recommendation"], r["analysis"], r["facts"]
    cap = an["capacity"]
    gm, ox = f["gross_margin"]["value"], f["opex_ratio"]["value"]
    ebitda, interest = cap["ebitda_12m"], cap["interest_12m"]
    d = rec["decision"]
    if not pos["need"]:
        kind = "khong_thieu"
    elif d == "khong_nen_vay_thieu_hut_co_cau" or rec.get("structural"):
        kind = "co_cau"
    elif d == "can_xac_minh_kha_nang_tra_no":
        kind = "tra_no_chua_ro"
    elif d == "khong_nen_vay_hop_dong_lo":
        kind = "hop_dong_lo"
    elif d == "chua_can_vay_ngay":
        kind = "chua_gap"
    elif pos["persistent"] and not pos["recovers_after_horizon"] and not rec["lending"]:
        kind = "keo_dai"
    else:
        kind = "tam_thoi"

    profitable = gm > ox and ebitda > 0
    big = _big_bill(r) if pos["need"] else None
    plan = rec["plan"] if rec["lending"] else None
    rows = [{
        "test": "Hoạt động kinh doanh",
        "value": f"Lãi gộp {fmt.pct(gm)} so với chi phí vận hành {fmt.pct(ox)}; EBITDA 12 tháng {fmt.vnd(ebitda)}",
        "side": "tam_thoi" if profitable else "co_cau",
        "src": "working_capital_cases.loi_nhuan_gop_pct, chi phí vận hành / doanh thu; monthly_financials.ebitda_vnd",
    }]
    if pos["need"]:
        if not profitable:
            cause, side = "Chi phí vận hành lớn hơn lãi gộp: tiền hụt đi mỗi tháng, không tự hồi lại", "co_cau"
        elif big:
            when = f", trước khi tiền {'người mua trả' if plan.get('repayment_kind') == 'receivable' else 'bán hàng'} về {_dm(plan['repayment_date'])}" if plan and plan.get("repayment_date") else ""
            cause, side = f"Phải trả {fmt.vnd(big['con_lai'])} cho {big['ncc']}, hạn {_dm(big['han'])}{when}", "tam_thoi"
        else:
            top = pos["main_outflow_weeks"][0] if pos["main_outflow_weeks"] else None
            cause = f"Chi dồn vào {_wk(top['tuan'])}: chi {fmt.vnd(top['chi'])}" if top else "Chi lớn hơn thu trong các tuần đầu"
            side = "tam_thoi"
        rows.append({"test": "Nguyên nhân thiếu tiền", "value": cause, "side": side,
                     "src": "accounts_payable.con_lai_vnd, han_thanh_toan; weekly_cashflow_forecast.chi_ky_vong_vnd"})
        if plan and plan.get("repayment_date"):
            sure = plan.get("repayment_kind") == "receivable"
            rows.append({"test": "Nguồn trả nợ", "value": plan["repayment_plain"][:1].upper() + plan["repayment_plain"][1:] + ("" if sure else " (suy luận từ dự báo, cần xác minh)"),
                         "side": "tam_thoi", "src": "accounts_receivable / weekly_cashflow_forecast.thu_ky_vong_vnd"})
        elif pos["recovery_week"]:
            rows.append({"test": "Nguồn trả nợ", "value": f"Số dư trở lại trên mức an toàn từ {_wk(pos['recovery_week'])}", "side": "tam_thoi",
                         "src": "B(k) theo weekly_cashflow_forecast"})
        else:
            rows.append({"test": "Nguồn trả nợ", "value": f"Không thấy trong 26 tuần: số dư cuối tuần 26 là {fmt.vnd(pos['closing_balance'])}", "side": "co_cau",
                         "src": "B(26) theo weekly_cashflow_forecast"})
    if interest:
        cover = cap["cover"]
        ok = cover is not None and cover >= P("interest_cover_warn") and ebitda > 0
        rows.append({"test": "Lợi nhuận so với lãi vay đang trả", "value": f"EBITDA 12 tháng {fmt.vnd(ebitda)}, lãi vay 12 tháng {fmt.vnd(interest)}"
                     + (f" ({cover:.2f} lần)".replace(".", ",") if cover is not None and ebitda > 0 else ""),
                     "side": "tam_thoi" if ok else "co_cau", "src": "monthly_financials.ebitda_vnd; recurring_expenses lai_vay, bank_transactions"})

    advice = {"tam_thoi": "Tài trợ ngắn hạn nếu phù hợp, kỳ hạn khớp nguồn trả nợ",
              "co_cau": "Không vay để bù lỗ; tái cấu trúc chi phí và giá bán trước",
              "tra_no_chua_ro": "Chưa vay thêm; xác minh nguồn trả nợ và khoản nợ hiện có",
              "hop_dong_lo": "Không tài trợ hợp đồng lỗ; đàm phán lại hoặc từ chối hợp đồng",
              "keo_dai": "Chưa vay ngắn hạn; tìm nguồn trả nợ trước",
              "chua_gap": "Theo dõi, chưa cần vay ngay",
              "khong_thieu": "Không cần tài trợ"}[kind]
    role = "Tối ưu tài trợ" if kind == "tam_thoi" else ("Không làm phiền khách" if kind in ("khong_thieu", "chua_gap") else "Ngăn khoản vay không phù hợp")
    return {"kind": kind, "label": NATURE_LABEL[kind], "rows": rows, "advice": advice, "role": role,
            "temporary": kind == "tam_thoi", "insight": _insight(r, kind, big, plan, profitable)}


def _insight(r, kind, big, plan, profitable):
    """The assistant's reading in two or three sentences. Built from engine figures only (offline template);
    labelled a proposal, never a credit decision."""
    pos, rec, an = r["forecast"], r["recommendation"], r["analysis"]
    cap = an["capacity"]
    if kind == "khong_thieu":
        return f"Số dư thấp nhất trong 26 tuần vẫn còn {fmt.vnd(pos['min_balance'])}, trên mức an toàn {fmt.vnd(pos['buffer'])}. Chưa có lý do để chào vay."
    if kind == "chua_gap":
        return f"Số dư chỉ xuống dưới mức an toàn từ {_wk(pos['first_below_buffer_week'])}. Theo dõi và xem lại khi còn dưới 13 tuần."
    if kind == "co_cau":
        return ("Thiếu hụt do thua lỗ vận hành, không do lệch thời điểm: lãi gộp " + fmt.pct(r["facts"]["gross_margin"]["value"])
                + " không đủ bù chi phí vận hành " + fmt.pct(r["facts"]["opex_ratio"]["value"])
                + f" và số dư giảm còn {fmt.vnd(pos['closing_balance'])} ở tuần 26. Vay lúc này chỉ tài trợ cho khoản lỗ tiếp diễn. Đề xuất không vay, ưu tiên cắt lỗ và thu nợ quá hạn.")
    if kind == "tra_no_chua_ro":
        return (f"Khách thiếu {fmt.vnd(pos['need'])} (gồm mức an toàn), nhưng EBITDA 12 tháng {fmt.vnd(cap['ebitda_12m'])} không đủ trả lãi vay {fmt.vnd(cap['interest_12m'])}. "
                "Vay thêm sẽ cộng vào khoản nợ mà lợi nhuận chưa trả nổi. Đề xuất chưa vay thêm cho đến khi RM xác minh được nguồn trả nợ.")
    if kind == "hop_dong_lo":
        return "Khoảng thiếu đến từ một hợp đồng có chi phí thực hiện cao hơn giá trị hợp đồng. Tài trợ hợp đồng này làm khách lỗ thêm. Đề xuất không vay cho hợp đồng này."
    if kind == "keo_dai":
        return f"Số dư không trở lại trên mức an toàn trong 26 tuần và không có xu hướng cải thiện rõ. Chưa thấy nguồn trả cho khoản vay ngắn hạn: {rec['label'].lower()}."
    # temporary gap
    s = "Thiếu hụt tạm thời do lệch thời điểm: "
    s += (f"phải trả {fmt.vnd(big['con_lai'])} cho {big['ncc']} ngày {_dm(big['han'])}, trước khi thu tiền" if big else "các khoản chi đến trước khi tiền thu về")
    if plan and plan.get("repayment_date"):
        s += f" (khoảng {_dm(plan['repayment_date'])})"
    s += f". Doanh nghiệp vẫn có lãi (EBITDA 12 tháng {fmt.vnd(cap['ebitda_12m'])})." if profitable else "."
    if rec["lending"]:
        p = rec["plan"]
        s += f" Xem xét tài trợ ngắn hạn {p['days_of_use']} ngày, khớp với nguồn trả nợ"
        gp = r.get("gap_plan")
        s += ", kết hợp xin giãn thanh toán nhà cung cấp hoặc đẩy nhanh thu công nợ để giảm chi phí." if gp and gp.get("worth_it") else ", và đẩy nhanh thu hồi công nợ."
    return s


# ---------------------------------------------------------------- evidence chain
def _week_rows(pos, ks):
    rows = []
    for k in sorted({k for k in ks if k and 1 <= k <= len(pos["weeks"])}):
        w = pos["weeks"][k - 1]
        rows.append({"label": _wk(k), "value": f"thu {fmt.vnd(w['thu'])}, chi {fmt.vnd(w['chi'])}, B = {fmt.vnd(w['B'])}",
                     "src": f"weekly_cashflow_forecast tuần {k}"})
    return rows


def evidence(r):
    """Four steps from records to conclusion. Each step: claim, records (id, value, source), formula, verify flag."""
    pos, rec, an, f = r["forecast"], r["recommendation"], r["analysis"], r["facts"]
    nat = nature(r)
    if not pos["need"]:
        return []
    steps = []
    if nat["kind"] in ("co_cau", "tra_no_chua_ro", "keo_dai"):
        cap = an["capacity"]
        steps.append({"title": "Kết quả kinh doanh", "claim": f"Lãi gộp {fmt.pct(f['gross_margin']['value'])}, chi phí vận hành {fmt.pct(f['opex_ratio']['value'])} doanh thu; EBITDA bình quân 3 tháng {fmt.vnd(f['ebitda_avg_3m']['value'])}.",
                      "records": [{"label": "Biên lợi nhuận gộp", "value": fmt.pct(f["gross_margin"]["value"]), "src": f["gross_margin"]["source"]},
                                  {"label": "Chi phí vận hành tháng", "value": fmt.vnd(f["opex_month"]["value"]), "src": f["opex_month"]["source"] or f["opex_month"]["formula"]},
                                  {"label": "EBITDA bình quân 3 tháng", "value": fmt.vnd(f["ebitda_avg_3m"]["value"]), "src": f["ebitda_avg_3m"]["source"] or f["ebitda_avg_3m"]["formula"]}],
                      "formula": "Biên gộp − chi phí vận hành / doanh thu < 0 nghĩa là bán càng nhiều càng hụt tiền", "verify": False})
        steps.append({"title": "Khả năng trả lãi", "claim": f"EBITDA 12 tháng {fmt.vnd(cap['ebitda_12m'])}, lãi vay 12 tháng {fmt.vnd(cap['interest_12m'])}.",
                      "records": [{"label": "EBITDA 12 tháng", "value": fmt.vnd(cap["ebitda_12m"]), "src": f["ebitda_12m"]["source"] or f["ebitda_12m"]["formula"]},
                                  {"label": "Lãi vay 12 tháng", "value": fmt.vnd(cap["interest_12m"]), "src": f["interest_12m"]["source"] or f["interest_12m"]["formula"]}],
                      "formula": "Hệ số trả lãi = EBITDA 12 tháng ÷ lãi vay 12 tháng; cần từ " + f"{P('interest_cover_warn'):g}".replace(".", ",") + " lần", "verify": False})
    else:
        big = _big_bill(r)
        if big:
            k = week_of(big["han"])
            steps.append({"title": "Nghĩa vụ phải trả", "claim": f"Phải trả {fmt.vnd(big['con_lai'])} cho {big['ncc']} trong {_wk(k)}.",
                          "records": [{"label": big["id"], "value": f"{fmt.vnd(big['con_lai'], False)}, hạn {fmt.d(big['han'])}", "src": "accounts_payable.con_lai_vnd, han_thanh_toan"},
                                      {"label": "Tổng chi đến tuần thấp nhất", "value": fmt.vnd(f["outflow_to_min"]["value"]), "src": f["outflow_to_min"]["formula"] + " (weekly_cashflow_forecast)"}],
                          "formula": "", "verify": big["trang_thai"] == "qua_han"})
        else:
            top = pos["main_outflow_weeks"][0]
            steps.append({"title": "Nghĩa vụ phải trả", "claim": f"Chi dồn vào {_wk(top['tuan'])}: chi {fmt.vnd(top['chi'])}, thu ít hơn chi {fmt.vnd(-top['net'])}.",
                          "records": _week_rows(pos, [w["tuan"] for w in pos["main_outflow_weeks"]]), "formula": "", "verify": False})
        plan = rec["plan"] if rec["lending"] else None
        if plan and plan.get("repayment_kind") == "receivable" and plan.get("repayment_invoice"):
            inv = next((i for i in an["receivables"]["items"] if i["id"] == plan["repayment_invoice"]), None)
            recs = [{"label": plan["repayment_invoice"], "value": (f"{fmt.vnd(inv['con_lai'], False)}, dự kiến {fmt.d(inv['du_kien'])}, " + ("đã xác nhận công nợ" if inv["xac_nhan"] else "chưa xác nhận")) if inv else plan["repayment_source"],
                     "src": "accounts_receivable.con_lai_vnd, ngay_thu_du_kien, xac_nhan_cong_no"}]
            late = [i for i in an["receivables"]["items"] if i["khach"] == plan.get("repayment_buyer") and i["trang_thai"] == "qua_han"]
            if late:
                recs.append({"label": "Cùng người mua đang quá hạn", "value": fmt.vnd(sum(i["con_lai"] for i in late)), "src": "accounts_receivable.trang_thai = qua_han"})
            steps.append({"title": "Khoản phải thu trả nợ", "claim": f"Dự kiến thu {fmt.vnd(inv['con_lai'] if inv else 0)} từ {plan['repayment_buyer']} ngày {_dm(plan['repayment_date'])}.",
                          "records": recs, "formula": "", "verify": bool(late)})
        elif plan and plan.get("repayment_date"):
            k = week_of(plan["repayment_date"])
            steps.append({"title": "Nguồn tiền về", "claim": f"{plan['repayment_plain'][:1].upper()}{plan['repayment_plain'][1:]}.",
                          "records": _week_rows(pos, [k]) + [{"label": "Phần thu cao hơn tuần bình thường", "value": fmt.vnd(plan.get("repayment_spike") or 0), "src": "weekly_cashflow_forecast.thu_ky_vong_vnd, so với trung vị các tuần"}],
                          "formula": "", "verify": plan.get("repayment_kind") != "receivable",
                          "note": "Suy luận từ dự báo, chưa có hóa đơn bán hoặc hợp đồng: RM cần xác minh." if plan.get("repayment_kind") != "receivable" else ""})
        else:
            ar = an["receivables"]
            steps.append({"title": "Khoản phải thu", "claim": f"Phải thu đang mở {fmt.vnd(ar['open'])}, trong đó quá hạn {fmt.vnd(ar['overdue'])}.",
                          "records": [{"label": "Phải thu đang mở", "value": fmt.vnd(ar["open"]), "src": f["ar_open"]["source"] or f["ar_open"]["formula"]}],
                          "formula": "", "verify": bool(ar["overdue"])})
    a = pos["first_negative_week"] or pos["first_below_buffer_week"]
    end = (pos["recovery_week_zero"] or pos["recovery_week"] or len(pos["weeks"]) + 1) - 1
    until = f"đến {_wk(end)}" if end < len(pos["weeks"]) else "đến hết 26 tuần"
    claim = (f"Số dư âm từ {_wk(a)} {until}, thấp nhất {fmt.vnd(pos['min_balance'])} ở tuần {pos['min_week']}." if pos["first_negative_week"]
             else f"Số dư dưới mức an toàn từ {_wk(a)}, thấp nhất {fmt.vnd(pos['min_balance'])} ở tuần {pos['min_week']}.")
    steps.append({"title": "Dự báo dòng tiền", "claim": claim,
                  "records": [{"label": "B(0) tiền khả dụng", "value": fmt.vnd(pos["opening_balance"]), "src": f["opening_balance"]["source"]}]
                  + _week_rows(pos, [a - 1 if a > 1 else None, a, pos["min_week"], pos["recovery_week"]]),
                  "formula": "B(k) = B(k−1) + thu_ky_vong_vnd(k) − chi_ky_vong_vnd(k), tuần 1 = 03–09/12/2026 (Phụ lục A)", "verify": False})
    concl = {"co_cau": "Thiếu tiền do lỗ vận hành, không có nguồn trả nợ: không vay để bù lỗ",
             "tra_no_chua_ro": "Lợi nhuận chưa đủ trả lãi đang có: chưa vay thêm cho đến khi xác minh được nguồn trả nợ",
             "hop_dong_lo": "Thiếu tiền do hợp đồng đang lỗ: không tài trợ hợp đồng này",
             "keo_dai": "Chưa thấy nguồn trả nợ trong 26 tuần: chưa vay ngắn hạn", "chua_gap": "Chưa cần vay ngay"}.get(nat["kind"], rec["label"])
    if rec["lending"]:
        p = rec["plan"]
        concl = (f"Thiếu tiền do lệch thời điểm thu và chi, có nguồn trả nợ: đề xuất {p['name'][:1].lower()}{p['name'][1:]} "
                 f"{fmt.vnd(p['amount'])} trong {p['days_of_use']} ngày")
    recs = [{"label": "Thiếu hụt thực tế", "value": fmt.vnd(pos["factual_deficit"]), "src": f["factual_deficit"]["formula"]},
            {"label": "Mức an toàn", "value": fmt.vnd(pos["buffer"]), "src": f["buffer"]["formula"] or f["buffer"]["source"]},
            {"label": "Nhu cầu gồm mức an toàn", "value": fmt.vnd(pos["need"]), "src": f["need"]["formula"]}]
    if rec["lending"]:
        p = rec["plan"]
        recs.append({"label": f"Chi phí {p['name'][:1].lower()}{p['name'][1:]}", "value": fmt.vnd(p["cost"]),
                     "src": f"{fmt.vnd(p['amount'])} × ({fmt.pct(p['rate'], 2)} × {p['days_of_use']}/365 + phí {fmt.pct(p['fee'], 2)})"})
    steps.append({"title": "Kết luận tài chính", "claim": f"{concl}.", "records": recs,
                  "formula": "Nhu cầu = làm tròn lên triệu của (mức an toàn − số dư thấp nhất)", "verify": False})
    for i, s in enumerate(steps, 1):
        s["n"] = f"{i:02d}"
    return steps


# ---------------------------------------------------------------- data-quality gate
def quality(r):
    """Checks run before the analysis is relied on. status: ok | warn | bad. 'fix' names the alternative the RM can run."""
    an, f, pos = r["analysis"], r["facts"], r["forecast"]
    codes = {c["code"]: c for c in an["data_checks"]}
    out = []

    def add(title, status, text, src, fix=None, codes_=()):
        out.append({"title": title, "status": status, "text": text, "src": src, "fix": fix, "codes": [c for c in codes_ if c in codes]})

    # 1. cash balance across sources
    bad = [c for c in ("D01", "D11") if c in codes]
    acct = f.get("accounts_vnd_balance", {}).get("value")
    add("Số dư tiền mặt khớp giữa các nguồn", "bad" if bad else "ok",
        " ".join(codes[c]["text"] + "." for c in bad) if bad else
        f"Tiền khả dụng trong hồ sơ {fmt.vnd(f['cash_available']['value'])} khớp tổng số dư tài khoản VND {fmt.vnd(acct)} và số dư đầu tuần 1 của dự báo.",
        "working_capital_cases.tien_kha_dung_vnd; bank_accounts.so_du_kha_dung_vnd; weekly_cashflow_forecast.so_du_dau_vnd", codes_=bad)

    # 2. receivables counted twice, or overdue but still expected on time
    items = an["receivables"]["items"]
    seen, dup = {}, []
    for i in items:
        key = (i["khach"], round(i["con_lai"]), i["du_kien"])
        if key in seen:
            dup.append((seen[key], i["id"]))
        seen.setdefault(key, i["id"])
    d07 = "D07" in codes
    add("Phải thu không bị tính trùng hoặc lệch số", "warn" if dup or d07 else "ok",
        ("Có hóa đơn trùng người mua, số tiền và ngày thu: " + ", ".join(f"{a} và {b}" for a, b in dup[:3]) + ". " if dup else "")
        + (codes["D07"]["text"] + "." if d07 else "") if dup or d07 else f"{len(items)} hóa đơn phải thu đang mở, không có cặp nào trùng người mua, số tiền và ngày thu.",
        "accounts_receivable (người mua, con_lai_vnd, ngay_thu_du_kien); working_capital_cases.cong_no_xac_nhan_vnd", codes_=["D07"])
    horizon_end = str(pos["weeks"][-1]["end"])[:10]
    late = sorted([i for i in items if i["trang_thai"] == "qua_han" and str(i["du_kien"])[:10] <= horizon_end], key=lambda i: -i["con_lai"])
    if late:
        top = late[0]
        add("Khoản quá hạn không được coi là sẽ thu đúng hạn", "warn",
            f"{len(late)} hóa đơn đã quá hạn ({fmt.vnd(sum(i['con_lai'] for i in late))}) vẫn có ngày thu dự kiến trong 26 tuần, lớn nhất {top['id']} của {top['khach']}, "
            f"{fmt.vnd(top['con_lai'])}, dự kiến {fmt.d(top['du_kien'])}. Nếu khách không trả, số dư từ tuần đó thấp hơn tương ứng.",
            "accounts_receivable.trang_thai = qua_han, ngay_thu_du_kien",
            fix={"kind": "customer", "item": top["id"], "days": 120, "label": f"Chạy giả định {top['id']} không thu được trong 26 tuần"})
    else:
        add("Khoản quá hạn không được coi là sẽ thu đúng hạn", "ok", "Không có hóa đơn quá hạn nào được tính là sẽ thu trong 26 tuần.", "accounts_receivable.trang_thai")

    # 3. existing debt service in the cash view
    debt = an["financing"]["du_no"]
    interest_in = "lai_vay" in an["recurring"]
    if "D05" in codes:
        add("Dòng tiền đã gồm nghĩa vụ trả nợ hiện có", "bad", codes["D05"]["text"] + ".", "recurring_expenses; bank_transactions", codes_=["D05"])
    elif debt:
        add("Dòng tiền đã gồm nghĩa vụ trả nợ hiện có", "warn",
            f"Lãi vay của dư nợ {fmt.vnd(debt)} đã có trong chi phí định kỳ{' và sao kê' if interest_in else ''}. Dữ liệu chưa có lịch trả gốc: RM hỏi khách lịch trả gốc để kiểm tra nhu cầu và khả năng trả nợ.",
            "recurring_expenses lai_vay; working_capital_cases.du_no_hien_huu_vnd")
    else:
        add("Dòng tiền đã gồm nghĩa vụ trả nợ hiện có", "ok", "Khách không có dư nợ hiện hữu.", "working_capital_cases.du_no_hien_huu_vnd")

    # 4. profile against bank data
    pc = [c for c in ("D03", "D04", "D06", "D08", "D10", "D15", "D16", "D17") if c in codes]
    add("Hồ sơ doanh nghiệp khớp dữ liệu ngân hàng", "bad" if any(codes[c]["severity"] == "cao" for c in pc) else ("warn" if pc else "ok"),
        " ".join(codes[c]["text"] + "." for c in pc) if pc else "Doanh thu, hạn mức, tài sản bảo đảm và thời gian hoạt động trong hồ sơ khớp báo cáo tháng, sao kê và dữ liệu tín dụng.",
        "working_capital_cases; monthly_financials; bank_transactions; credit_file_items", codes_=pc)

    n_bad = sum(x["status"] == "bad" for x in out)
    n_warn = sum(x["status"] == "warn" for x in out)
    summary = ("Dữ liệu nhất quán, có thể dựa vào phân tích." if not (n_bad or n_warn) else
               f"{n_bad + n_warn} điểm cần RM xác minh trước khi duyệt" + (f", {n_bad} điểm mâu thuẫn" if n_bad else "") + ".")
    return {"checks": out, "bad": n_bad, "warn": n_warn, "ok": not (n_bad or n_warn), "summary": summary, "ran_at": eval_date().isoformat()}


def overview(r):
    """Everything the decision summary needs in one call."""
    return {"nature": nature(r), "evidence": evidence(r), "quality": quality(r)}

