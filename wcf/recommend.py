"""Recommend: rank, decide (borrow / combine / partial / do not borrow / not eligible / not now),
name the repayment source, the VPBank alternative, conditional advice and net benefit.

Ranking method (documented in docs/PARAMETERS.md):
  1. Hard gates: eligible (Appendix A), amount >= min ticket, days of use <= 1.5 x tenor,
     no order financing for a loss-making contract (cost > contract value), and the customer's
     own constraints (wcf/prefs.py).
  2. Score 0-100 = coverage, cost, timeliness, tenor (weights switch to 'urgent' when the
     critical payment is <= 4 days away and the owner cannot self-fund). Focus segment: +2 points
     for self-liquidating products.
  3. A product ranks behind the others when the plan is simulated and (a) the balance is negative
     again after the loan is repaid, or (b) the money arrives after the date needed.
  4. Ties: lower total cost, then faster disbursement.
Decision rules:
  - need = 0                                   -> khong_can_von
  - shortage only in weeks 14-26                 -> chua_can_vay_ngay (plan, re-check)
  - gross margin < opex ratio - 0.5pp and need > 1 month opex -> khong_nen_vay_thieu_hut_co_cau
  - the shortage comes from executing a loss-making signed contract -> khong_nen_vay_hop_dong_lo
  - 12-month EBITDA below 12-month interest       -> can_xac_minh_kha_nang_tra_no (no additional loan)
  - balance never recovers and is not improving -> khong_nen_vay_ngan_han (no repayment source)
    (recovery beyond week 26 is extrapolated only from the trend WITHOUT the largest inflow week,
    and the tenor must fit)
  - best product covers >= 70%                   -> borrow (group code); combine with existing limit if cheaper
  - best covers 45-70% (or two products reach 70%) -> tai_tro_mot_phan_va_von_chu / ket_hop
  - otherwise                                    -> khong_du_dieu_kien_tin_dung (non-credit actions)
"""
from .capacity import is_structural_loss
from .evaluate import score
from .fmt import num, pct
from .forecast import simulate_financing, week_dates, week_of
from .params import P
from .prefs import blocked_by
from .segment import is_focus

DECISION_LABEL = {
    "khong_can_von": "Không cần thêm vốn lưu động",
    "chua_can_vay_ngay": "Chưa cần vay ngay: thiếu hụt chỉ xuất hiện sau tuần 13",
    "khong_nen_vay_thieu_hut_co_cau": "Không nên vay: thiếu hụt do lỗ vận hành",
    "can_xac_minh_kha_nang_tra_no": "Chưa khuyên vay thêm: cần xác minh khả năng trả nợ",
    "khong_nen_vay_ngan_han": "Không nên vay ngắn hạn: chưa xác định được nguồn trả nợ",
    "khong_du_dieu_kien_tin_dung": "Không đủ điều kiện tín dụng phù hợp: dùng giải pháp phi tín dụng",
    "khong_nen_vay_hop_dong_lo": "Không nên vay để thực hiện hợp đồng lỗ: đàm phán lại trước",
    "tai_tro_mot_phan_va_von_chu": "Tài trợ một phần kết hợp vốn chủ",
    "ket_hop": "Kết hợp hai nguồn tài trợ",
    "khong_vay_dung_dem_ncc": "Chưa cần vay: số dư không âm, nhà cung cấp cho trả chậm là đủ giữ mức an toàn",
}


NOT_LENDING = ("khong_can_von", "chua_can_vay_ngay", "khong_nen_vay_thieu_hut_co_cau", "khong_nen_vay_hop_dong_lo",
               "khong_nen_vay_ngan_han", "khong_du_dieu_kien_tin_dung", "can_xac_minh_kha_nang_tra_no", "khong_vay_dung_dem_ncc")


def rank(products, tm, prefs=None, focus=False):
    ranked = []
    for r in products:
        if not r["eligible"] or r.get("amount") is None:
            r["rankable"], r["gate"] = False, r.get("reason")
            continue
        if r["amount"] < P("min_ticket_vnd"):
            r["rankable"], r["gate"] = False, f"Số tiền dưới mức tối thiểu {num(P('min_ticket_vnd'))} VND"
            continue
        if r.get("loss_order"):
            r["rankable"], r["gate"] = False, f"Hợp đồng lỗ: chi phí thực hiện vượt giá trị hợp đồng {num(-r['order_margin'])} VND - không tài trợ để thực hiện hợp đồng lỗ"
            continue
        if r["tenor_ratio"] > P("tenor_exclude_ratio"):
            r["rankable"], r["gate"] = False, "Thời gian dùng vốn vượt 1,5 lần kỳ hạn tối đa"
            continue
        why = blocked_by(r, prefs)
        if why:
            r["rankable"], r["gate"] = False, why
            continue
        r["rankable"], r["gate"] = True, None
        r["score"], r["score_parts"] = score(r, tm, focus)
        ranked.append(r)
    # a product that covers the need (the only kind recommended alone) ranks above one that does not, so the
    # recommended plan is always rank 1 in the table
    ranked.sort(key=lambda r: (r["coverage"] < P("coverage_full"), r["after"]["reshort"], not r["on_time"], -r["score"], r["cost"], r["disb_days"]))
    for i, r in enumerate(ranked, 1):
        r["rank"] = i
    return ranked


def _scaled(r, amount):
    """Same product, different amount: cost is linear in amount."""
    k = amount / r["amount"] if r["amount"] else 0
    return {**r, "amount": amount, "cost": r["cost"] * k, "coverage": None}


def try_combo(ranked, need):
    """Existing limit first (cheap, 1 day), then the best other product for the rest."""
    lim = next((r for r in ranked if r["source_type"] == "han_muc_hien_huu"), None)
    others = [r for r in ranked if r["source_type"] != "han_muc_hien_huu"]
    if not lim or not others:
        return None
    rest = need - lim["amount"]
    if rest <= 0:
        return None
    for o in others:
        cap = o["capacity"] if o["capacity"] is not None else rest
        if cap >= rest:
            part = _scaled(o, rest)
            total = lim["cost"] + part["cost"]
            return {"parts": [lim, part], "amount": need, "cost": total, "coverage": 1.0}
    return None


def try_two(ranked, need):
    if len(ranked) < 2:
        return None
    a = ranked[0]
    rest = need - a["amount"]
    for b in ranked[1:]:
        if b["code"] == a["code"]:
            continue
        cap = b["capacity"] if b["capacity"] is not None else rest
        amt_b = min(rest, cap)
        if amt_b <= 0:
            continue
        part = _scaled(b, amt_b)
        cov = (a["amount"] + amt_b) / need
        return {"parts": [a, part], "amount": a["amount"] + amt_b, "cost": a["cost"] + part["cost"], "coverage": cov}
    return None


def vpbank_alternative(case, ranked, products, top):
    """Case 6.3: in a market case whose top product is not VPBank's, the closest eligible VPBank option, how it
    compares, and what would make it the better choice. 'Closest' = covers the most of the need (a small existing
    limit is not an alternative to a full loan), then the best rank."""
    if case.pham_vi_tu_van != "thi_truong" or top is None or top["vpbank"]:
        return None
    vp = [r for r in ranked if r["vpbank"]]
    if vp:
        v = max(vp, key=lambda r: (min(r["coverage"] or 0, 1.0), -r["rank"]))
        full = (v["coverage"] or 0) >= P("coverage_full")
        out = {"status": "eligible", "product": v, "cost_diff": v["cost"] - top["cost"],
               "speed_diff_days": v["disb_days"] - top["disb_days"], "coverage_diff": v["coverage"] - top["coverage"]}
        what = []
        if v["coverage"] < top["coverage"]:
            what.append(f"VPBank cho vay đủ {pct(top['coverage'], 0)} nhu cầu như phương án đứng đầu: hiện chỉ phủ {pct(v['coverage'], 1)} "
                        f"({num(v['amount'])} VND), cần thêm tài sản bảo đảm hoặc hạn mức cao hơn")
        if v["amount"] and v["days_of_use"]:
            be = (top["cost"] / v["amount"] - v["fee"]) * 365 / v["days_of_use"]
            out["break_even_rate"] = be
            if 0 < be < v["rate"]:
                what.append(f"lãi suất VPBank giảm xuống {be:.2%}/năm hoặc thấp hơn (hiện ước tính {v['rate']:.2%})".replace(".", ","))
            elif be <= 0 < v["fee"]:
                what.append(f"VPBank miễn phí khoản vay: riêng phí {pct(v['fee'], 1)} đã cao hơn tổng chi phí của phương án đứng đầu")
        if full and v["disb_days"] < top["disb_days"]:  # speed only matters for an option that covers the need
            what.append(f"khách cần tiền trong vòng {v['disb_days']}-{top['disb_days'] - 1} ngày tới: VPBank giải ngân trong {v['disb_days']} ngày, phương án đứng đầu cần {top['disb_days']} ngày")
        if v["coverage"] > top["coverage"]:
            what.append("khách cần phủ nhiều hơn số tiền mà phương án đứng đầu cho phép")
        if not full:  # only a small VPBank option qualifies: also say what blocks the main VPBank loans
            blocked = [r for r in products if r["vpbank"] and r["type"] == "credit" and not r["eligible"] and r["code"] != v["code"]]
            if blocked:
                b = max(blocked, key=lambda r: r["blocking_condition"])
                out["main_blocked"] = {"code": b["code"], "name": b["name"], "why": f"Điều kiện {b['blocking_condition']} (Phụ lục A): {b['reason']}"}
                what.append(f"{b['name'][0].lower() + b['name'][1:]} đủ điều kiện (hiện bị chặn bởi điều kiện {b['blocking_condition']} Phụ lục A: {b['reason']})")
        if not what:
            what.append("không có điều kiện thực tế nào: phương án đứng đầu rẻ hơn và không chậm hơn")
        out["what_would_make_it_better"] = what
        return out
    # no eligible VPBank product: name the condition blocking the closest one
    vps = [r for r in products if r["vpbank"] and r["type"] == "credit"]
    if not vps:
        return {"status": "none_in_scope"}
    closest = max(vps, key=lambda r: (r["blocking_condition"] if not r["eligible"] else 99))
    if closest["eligible"]:
        return {"status": "eligible_not_rankable", "product": closest, "blocking": closest.get("gate")}
    return {"status": "blocked", "product": closest,
            "blocking": f"Điều kiện {closest['blocking_condition']} (Phụ lục A): {closest['reason']}"}


def conditional_advice(unlocks):
    """'Eligible for P-X if document/condition Y is provided' (case 6.2), from the re-run in unlock.py."""
    return [{"product": u["product"], "name": u["product_name"], "condition": u["title"][0].lower() + u["title"][1:],
             "potential": u["amount"], "verdict": u["verdict"], "note": u["note"]} for u in unlocks[:4]]


def _points(r):
    return str(r["score"]).replace(".", ",")


def _times(x):
    return f"{x:.2f}".replace(".", ",")


def _risk_flags(analysis, plan=None, cost=0.0, gross_profit=0.0):
    """Warnings shown next to the recommendation, most serious first."""
    out = []

    def add(code, level, text):
        out.append({"code": code, "level": level, "text": text})
    cap, rcv, tet = analysis["capacity"], analysis["receivables"], analysis.get("tet")
    if plan:
        buyer = plan.get("repayment_buyer")
        late = [i for i in rcv["items"] if buyer and i["khach"] == buyer and i["trang_thai"] == "qua_han"]
        if late:
            add("R02", "cao", f"Nguồn trả nợ đến từ {buyer}, nhưng người mua này đang quá hạn {num(sum(i['con_lai'] for i in late))} VND "
                              f"({', '.join(i['id'] for i in late[:3])}). Cần hỏi rõ lý do trễ trước khi trình.")
        if plan["after"]["reshort"]:
            deep = plan["after"]["reshort_amount"] > 0.05 * (plan["amount"] or 0)
            add("R05", "cao" if deep else "trung bình",
                f"Sau khi trả khoản vay, số dư âm lại từ tuần {plan['after']['reshort_week']}, sâu nhất {num(plan['after']['reshort_amount'])} VND: "
                "dòng tiền 26 tuần chưa đủ trả cả gốc và lãi. " + ("Cần kỳ hạn dài hơn hoặc nguồn thứ hai." if deep else "Khách cần để dành phần lãi này từ vốn chủ."))
        if not plan["on_time"]:
            add("R08", "cao", f"Giải ngân {plan['disb_days']} ngày, không kịp ngày cần tiền.")
        elif plan.get("deadline_status") == "gap":
            add("R11", "cao", f"Khách còn thiếu giấy tờ, cần khoảng {plan['prep_days']} ngày chuẩn bị, nhưng chỉ còn {max(0, plan['days_left'])} ngày đến hạn nộp: "
                              "khó kịp. Thu giấy tờ ngay hôm nay, hoặc dùng phương án không vay (nhà cung cấp cho trả chậm) trong lúc chờ.")
    if cap["level"] == "canh_bao":
        add("R04", "cao", f"EBITDA 12 tháng chỉ bằng {_times(cap['cover'])} lần lãi vay đã trả: khả năng trả nợ mỏng.")
    if gross_profit and cost / gross_profit > P("cost_to_gross_profit_warn"):
        add("R03", "trung bình", f"Chi phí vốn bằng {pct(cost / gross_profit, 0)} lợi nhuận gộp của lượng hàng được tài trợ, vượt ngưỡng {pct(P('cost_to_gross_profit_warn'), 0)}.")
    if plan and plan.get("repayment_kind") in ("forecast", "extrapolated"):
        add("R09", "trung bình", "Nguồn trả nợ là dự báo, chưa có hợp đồng hoặc hóa đơn bán đi kèm.")
    if rcv["top_share"] > P("concentration_warn"):
        add("R01", "trung bình", f"{rcv['top_customer']} chiếm {pct(rcv['top_share'], 0)} phải thu đang mở, vượt ngưỡng {pct(P('concentration_warn'), 0)}: "
                                 "khách này trả chậm là thiếu tiền ngay.")
    if tet:
        add("R06", "thông tin", f"Ngày cần tiền cách Tết {tet['days_before']} ngày ({tet['tet']:%d/%m/%Y}): hàng nhập trước, bán và thu tiền sau." + (" Nên nộp hồ sơ sớm hơn hạn chót." if plan else ""))
    return out


def _actions(case, pos, rec, ranked, ncs, analysis, tb):
    """What to do instead of borrowing: each action has an amount with a source, or says none exists."""
    out = []

    def add(kind, title, amount, detail, per=""):
        out.append({"kind": kind, "title": title, "amount": amount, "detail": detail, "per": per})
    d = rec["decision"]
    sup = next((o for o in ncs if o["code"] == "NC-SUPPLIER"), None)
    col = next((o for o in ncs if o["code"] == "NC-COLLECT"), None)
    if d == "khong_nen_vay_thieu_hut_co_cau":
        gap = float(case.chi_phi_van_hanh_tren_doanh_thu) - float(case.loi_nhuan_gop_pct)
        monthly = gap * float(case.doanh_thu_12_thang_vnd) / 12
        share = monthly / float(case.chi_phi_van_hanh_thang_vnd) if case.chi_phi_van_hanh_thang_vnd else 0.0
        start = P("turnaround_start_week")
        extra = monthly * 12 / 52 * (P("horizon_weeks") - start + 1)
        tb.add("gap_close_month", "Mức cải thiện cần có mỗi tháng để hòa vốn vận hành", monthly,
               formula="(chi phí vận hành/doanh thu - biên gộp) × doanh thu 12 tháng / 12", inputs=["opex_ratio", "gross_margin", "revenue_12m"])
        tb.add("gap_close_share", "Mức cải thiện so với chi phí vận hành tháng", share, unit="%", formula="mức cải thiện / chi phí vận hành tháng", inputs=["gap_close_month", "opex_month"])
        tb.add("gap_close_w26", "Số dư tuần 26 tăng thêm nếu cải thiện kịp", extra, formula=f"mức cải thiện × 12/52 × số tuần từ tuần {start} đến tuần 26", inputs=["gap_close_month"])
        add("lam_ngay", "Tăng giá bán hoặc cắt chi phí để hòa vốn vận hành", monthly,
            f"Biên gộp {pct(case.loi_nhuan_gop_pct)} thấp hơn chi phí vận hành {pct(case.chi_phi_van_hanh_tren_doanh_thu)}. Mức cần cải thiện bằng {pct(share, 0)} chi phí vận hành. "
            f"Làm được từ tuần {start} thì số dư tuần 26 tốt hơn {num(extra)} VND", "mỗi tháng")
    if d == "can_xac_minh_kha_nang_tra_no":
        cap = analysis["capacity"]
        target = max(0.0, P("interest_cover_warn") * cap["interest_12m"] - cap["ebitda_12m"]) / 12
        tb.add("interest_month", "Lãi vay bình quân mỗi tháng", cap["interest_12m"] / 12, formula="lãi vay 12 tháng / 12", inputs=["interest_12m"])
        tb.add("ebitda_month", "EBITDA bình quân mỗi tháng", cap["ebitda_12m"] / 12, formula="EBITDA 12 tháng / 12", inputs=["ebitda_12m"])
        tb.add("cover_target_month", "EBITDA cần tăng thêm mỗi tháng để đạt 1,2 lần lãi vay", target, formula="(1,2 × lãi vay 12 tháng - EBITDA 12 tháng) / 12", inputs=["interest_12m", "ebitda_12m"])
        add("lam_ngay", "Rà soát khoản nợ hiện có với ngân hàng cho vay", cap["interest_12m"] / 12,
            f"Đây là lãi vay bình quân, trong khi EBITDA bình quân là {num(cap['ebitda_12m'] / 12)} VND mỗi tháng: bàn lại kỳ hạn hoặc giảm dư nợ trước khi vay thêm", "mỗi tháng")
    if sup:
        add("lam_ngay", sup["name"], sup["amount"], sup["detail"] + ". Cần nhà cung cấp đồng ý")
    if col:
        add("lam_ngay", "Thu hồi tiền khách nợ quá hạn", col["pull_forward"], "Kéo tiền về sớm hơn; không phải tiền mới so với dự báo")
    if d in ("khong_nen_vay_thieu_hut_co_cau", "can_xac_minh_kha_nang_tra_no", "khong_nen_vay_ngan_han"):
        full = [r["cost"] for r in ranked if r["coverage"] >= P("coverage_full")]
        if full:
            rng = f"{num(min(full))} VND" if len(full) == 1 else f"từ {num(min(full))} đến {num(max(full))} VND tùy sản phẩm"
            add("tranh_duoc", "Chi phí vay tránh được", min(full), f"Ước tính {rng}")
        if float(case.gia_tri_tsbd_vnd) > 0:
            add("tranh_duoc", "Tài sản không phải đem bảo đảm", float(case.gia_tri_tsbd_vnd), "Giữ lại cho nhu cầu vốn có nguồn trả nợ rõ ràng")
    if d == "khong_nen_vay_thieu_hut_co_cau":
        add("dieu_kien", "Xét lại việc vay", None, "Khi biên gộp cao hơn tỷ lệ chi phí vận hành ít nhất 3 tháng liên tiếp, hoặc chủ doanh nghiệp góp thêm vốn")
    if d == "can_xac_minh_kha_nang_tra_no":
        add("dieu_kien", "Xét lại việc vay khi EBITDA tăng thêm", target, "Để EBITDA đạt 1,2 lần lãi vay, hoặc khi khách chứng minh được nguồn thu chưa có trong dữ liệu", "mỗi tháng")
    if d == "khong_nen_vay_ngan_han":
        add("dieu_kien", "Xét lại việc vay", None, "Khi khách có hợp đồng bán hoặc nguồn thu cụ thể đủ trả khoản vay")
    if d == "khong_vay_dung_dem_ncc":
        full = [r for r in ranked if r["coverage"] >= P("coverage_full")]
        if full:
            add("tranh_duoc", "Chi phí vay tránh được", full[0]["cost"], f"Chi phí của {full[0]['name']} nếu vay chỉ để giữ mức an toàn")
            add("dieu_kien", "Vay dự phòng nếu nhà cung cấp từ chối", full[0]["amount"], f"{full[0]['name']}: nộp hồ sơ trước {full[0]['submit_by']:%d/%m/%Y}" if full[0].get("submit_by") else full[0]["name"])
    if pos["factual_deficit"] > 0 and pos["first_negative_week"]:
        # not borrowing does not make the cash hole go away: size what the owner must find, and by when
        s, _ = week_dates(pos["first_negative_week"])
        out.insert(min(1, len(out)), {"kind": "lam_ngay", "title": f"Chuẩn bị nguồn bù phần âm tiền trước {s:%d/%m/%Y}", "amount": pos["factual_deficit"], "per": "",
                       "detail": f"Vốn chủ góp thêm, bán bớt tài sản hoặc thu hẹp quy mô. Các việc dưới đây chưa kịp hoặc chưa đủ bù khoản âm tiền "
                                 f"từ tuần {pos['first_negative_week']}; không có nguồn này, doanh nghiệp không trả được các khoản đến hạn"})
    return out


def _benefit(tb, plan, amt, cost, gm):
    """Net benefit as a range: what the forecast itself supports (low) to the full theoretical margin (high)."""
    high = amt * gm / (1 - gm) if gm < 1 else 0.0
    bill = plan.get("linked_bill")
    low = min(high, max(0.0, plan["repayment_spike"] - bill["amount"])) if bill else 0.0
    basis = (f"phần thu đột biến trong dự báo trừ giá trị lô hàng {bill['id']}" if bill else
             "dự báo không cho thấy lãi thêm gắn với khoản vay; lợi ích chính là trả đúng hạn và giữ nguồn hàng")
    tb.add("gp_low", "Lợi nhuận gộp thêm, mức thấp", low, formula=basis)
    tb.add("gp_preserved", "Lợi nhuận gộp giữ được, mức cao", high,
           formula="số tiền tài trợ × biên gộp / (1 - biên gộp): giả định toàn bộ tiền vay thành hàng bán được ở biên hiện tại", inputs=["rec_amount", "gross_margin"])
    tb.add("net_low", "Lợi ích ròng, mức thấp", low - cost, formula="lợi nhuận gộp thêm mức thấp - chi phí vốn", inputs=["gp_low", "rec_cost"])
    tb.add("net_benefit", "Lợi ích ròng, mức cao", high - cost, formula="lợi nhuận gộp mức cao - chi phí vốn", inputs=["gp_preserved", "rec_cost"])
    return {"gp_preserved": high, "gp_low": low, "cost": cost, "net": high - cost, "net_low": low - cost, "low_basis": basis}


def decide(repo, case, tb, pos, tm, products, ncs, analysis, prefs=None):
    need = pos["need"]
    ranked = rank(products, tm, prefs, is_focus(case))
    cap = analysis["capacity"]
    structural = is_structural_loss(case, need)
    bank_ready = [r["code"] for r in ranked if r["coverage"] >= P("coverage_full")]
    loss_orders = [r for r in products if r.get("loss_order")]
    rec = {"ranked": ranked, "bank_would_consider": bank_ready, "structural": structural,
           "decision": None, "plan": None, "combo": None, "vpbank_alt": None,
           "conditional": [], "benefit": None, "reasons": [], "warnings": [], "actions": [], "after": None, "tipping": None}
    full = [r for r in ranked if r["coverage"] >= P("coverage_full")]
    top = full[0] if full else (ranked[0] if ranked else None)

    if need == 0:
        rec["decision"] = "khong_can_von"
        rec["reasons"].append("Số dư dự báo thấp nhất trong 26 tuần vẫn trên mức an toàn.")
    elif pos["shortage_only_after_13w"]:
        rec["decision"] = "chua_can_vay_ngay"
        s, _ = week_dates(pos["first_below_buffer_week"])
        rec["reasons"].append(f"Số dư chỉ xuống dưới mức an toàn từ tuần {pos['first_below_buffer_week']} ({s:%d/%m/%Y}), ngoài cửa sổ điều hành 13 tuần: lên kế hoạch và xem lại dự báo sau 4 tuần trước khi vay.")
        rec["plan"] = top
    elif structural:
        rec["decision"] = "khong_nen_vay_thieu_hut_co_cau"
        rec["reasons"].append("Biên lợi nhuận gộp thấp hơn tỷ lệ chi phí vận hành: khoản vay chỉ bù lỗ, không tạo nguồn trả nợ.")
        if bank_ready:
            rec["reasons"].append("Một số sản phẩm vẫn đủ điều kiện hồ sơ (ngân hàng có thể xét), nhưng vẫn khuyên không vay vì lý do kinh doanh.")
    elif loss_orders and need <= float(case.chi_phi_don_hang_vnd):
        lo = loss_orders[0]
        rec["decision"] = "khong_nen_vay_hop_dong_lo"
        cost_basis = float(case.chi_phi_don_hang_vnd)
        rec["reasons"].append(f"Thiếu hụt phát sinh từ việc thực hiện hợp đồng (nhu cầu {num(need)} VND không vượt chi phí thực hiện {num(cost_basis)} VND): "
                              "mọi khoản vay ở đây đều tài trợ cho một hợp đồng lỗ.")
        rec["reasons"].append(f"Để hòa vốn, giá hợp đồng cần tăng ít nhất {num(-lo['order_margin'])} VND cộng chi phí vốn; nếu không đàm phán được, cân nhắc điều chỉnh phạm vi giao hàng.")
        tb.add("order_loss", "Lỗ trên hợp đồng đã ký", -lo["order_margin"], source="sales_orders: gia_tri_hop_dong_vnd - chi_phi_thuc_hien_vnd",
               formula="chi phí thực hiện - giá trị hợp đồng")
    elif cap["level"] == "khong_du":
        rec["decision"] = "can_xac_minh_kha_nang_tra_no"
        how = "âm, trong khi lãi vay đã trả" if cap["ebitda_12m"] < 0 else f"chỉ bằng {_times(cap['cover'])} lần lãi vay đã trả"
        rec["reasons"].append(f"EBITDA 12 tháng {num(cap['ebitda_12m'])} VND {how} {num(cap['interest_12m'])} VND: lợi nhuận chưa đủ trả lãi của khoản nợ hiện có.")
        if pos["persistent"] and not pos.get("recovers_after_horizon"):
            rec["reasons"].append("Số dư dự báo cũng không trở lại mức an toàn, nên chưa xác định được nguồn trả nợ cho khoản vay mới.")
        if bank_ready:
            rec["reasons"].append("Một số sản phẩm vẫn đủ điều kiện hồ sơ, nhưng vay thêm lúc này làm tăng gánh nặng lãi. RM cần xác minh nguồn trả nợ trước.")
    elif pos["persistent"] and not pos.get("recovers_after_horizon"):
        rec["decision"] = "khong_nen_vay_ngan_han"
        rec["reasons"].append("Số dư không trở lại mức an toàn trong 26 tuần và xu hướng sau điểm thấp nhất không cải thiện: khoản vay ngắn hạn chưa có nguồn trả nợ.")
    elif pos["factual_deficit"] <= 0 and any(o["code"] == "NC-SUPPLIER" and (o.get("coverage") or 0) >= P("coverage_full") for o in ncs):
        # the balance never goes negative: the need is only the safety buffer, and moving supplier bills already
        # keeps it. A loan here would pay interest to hold a cushion; it stays the fallback if the supplier says no.
        rec["decision"] = "khong_vay_dung_dem_ncc"
        rec["reasons"].append("Số dư dự báo không âm trong 26 tuần, chỉ xuống dưới mức an toàn; xin nhà cung cấp cho trả chậm là đủ giữ mức an toàn mà không tốn lãi.")
        if full:
            rec["reasons"].append(f"Nếu nhà cung cấp từ chối, {top['code']} là phương án dự phòng: {num(top['amount'])} VND, chi phí ước tính {num(top['cost'])} VND.")
    elif full:
        rec["decision"] = top["group"]
        rec["plan"] = top
        why = (f"{top['code']} đứng đầu với {_points(top)} điểm: phủ {pct(top['coverage'], 0)} nhu cầu, chi phí ước tính {num(top['cost'])} VND "
               f"({pct(top['cost_ratio'], 2)} số tiền), giải ngân {top['disb_days']} ngày "
               f"{'kịp' if top['on_time'] else 'KHÔNG kịp'} ngày cần tiền.")
        rec["reasons"].append(why)
        second = next((r for r in full[1:]), None)
        if second:
            rec["reasons"].append(f"Phương án kế tiếp {second['code']} ({_points(second)} điểm) tốn hơn {num(second['cost'] - top['cost'])} VND"
                                  + (f" nhưng giải ngân nhanh hơn {top['disb_days'] - second['disb_days']} ngày." if second['disb_days'] < top['disb_days'] else "."))
        nc_best = max((o for o in ncs if o.get("amount")), key=lambda o: o["amount"], default=None)
        if nc_best and nc_best["code"] == "NC-SUPPLIER":
            rec["reasons"].append(f"Nếu nhà cung cấp đồng ý giãn thanh toán, nhu cầu vay giảm khoảng {num(nc_best['amount'])} VND; RM nên thử trước khi trình.")
        combo = try_combo(ranked, need)
        if combo and combo["cost"] <= top["cost"] - P("combo_min_saving_vnd") and top["source_type"] != "han_muc_hien_huu":
            rec["combo"] = combo
            rec["reasons"].append("Dùng hạn mức sẵn có trước rồi mới vay phần còn lại giúp giảm chi phí.")
    elif ranked and ranked[0]["coverage"] >= P("coverage_partial"):
        rec["decision"] = "tai_tro_mot_phan_va_von_chu"
        rec["plan"] = ranked[0]
        two = try_two(ranked, need)
        if two and two["coverage"] >= P("coverage_full"):
            rec["decision"] = "ket_hop"
            rec["combo"] = two
    else:
        two = try_two(ranked, need) if ranked else None
        if two and two["coverage"] >= P("coverage_full"):
            rec["decision"] = "ket_hop"
            rec["combo"] = two
            rec["plan"] = ranked[0]
        else:
            too_long = [r for r in products if r["eligible"] and r.get("tenor_ratio", 0) > P("tenor_exclude_ratio")]
            if too_long and not ranked:
                rec["decision"] = "khong_nen_vay_ngan_han"
                rec["reasons"].append("Có sản phẩm đủ điều kiện hồ sơ, nhưng nguồn trả nợ về quá muộn so với kỳ hạn tối đa.")
            else:
                rec["decision"] = "khong_du_dieu_kien_tin_dung"
                rec["reasons"].append("Không có kênh tài trợ đủ điều kiện phủ từ 45% nhu cầu" + (" và đáp ứng yêu cầu của khách." if prefs else "."))

    if loss_orders:
        lo = loss_orders[0]
        rec["reasons"].insert(0, f"Hợp đồng đã ký đang lỗ {num(-lo['order_margin'])} VND (chi phí thực hiện lớn hơn giá trị hợp đồng): "
                                 "không đề xuất tài trợ đơn hàng; khuyến nghị đàm phán lại giá hoặc điều khoản trước khi nhận thêm vốn.")
    plan = rec["plan"]
    lending = rec["decision"] not in NOT_LENDING
    rec["lending"] = lending
    parts = rec["combo"]["parts"] if rec["combo"] else ([plan] if plan else [])
    rec["codes"] = " + ".join(x["code"] for x in parts) if lending else None
    rec["label"] = DECISION_LABEL.get(rec["decision"], (plan or {}).get("group_label", rec["decision"]))
    rec["vpbank_alt"] = vpbank_alternative(case, ranked, products, plan if lending else None)

    # ---- register traceable figures -----------------------------------------------------------
    if plan and lending:
        amt = rec["combo"]["amount"] if rec["combo"] else plan["amount"]
        cost = rec["combo"]["cost"] if rec["combo"] else plan["cost"]
        tb.add("rec_amount", "Số tiền đề xuất", amt, formula="min(nhu cầu, trần sản phẩm, giá trị nguồn × tỷ lệ ứng)", inputs=["need"])
        tb.add("rec_cost", "Tổng chi phí vốn ước tính", cost, formula="số tiền × (lãi năm × số ngày dùng vốn / 365 + phí)", inputs=["rec_amount", "rec_rate", "rec_days"])
        tb.add("rec_rate", f"Lãi suất ước tính {plan['code']}", plan["rate"], unit="%", source=f"financing_products {plan['code']}", formula=plan["rate_note"])
        tb.add("rec_days", "Số ngày dùng vốn", plan["days_of_use"], unit="ngày", formula="từ ngày cần tiền đến ngày nguồn trả nợ về")
        tb.add("rec_coverage", "Tỷ lệ đáp ứng", (amt / need) if need else 0, unit="%", formula="số tiền / nhu cầu", inputs=["rec_amount", "need"])
        tb.add("rec_disb_days", "Số ngày giải ngân", plan["disb_days"], unit="ngày", source=f"financing_products.so_ngay_giai_ngan {plan['code']}")
        tb.add("rec_score", "Điểm xếp hạng", plan["score"], unit="điểm", formula="100 × Σ trọng số × điểm thành phần")
        if plan["repayment_date"]:
            tb.add("rec_repay_date", "Ngày nguồn trả nợ dự kiến về", plan["repayment_date"], unit="date", source=plan["repayment_source"])
        rec["benefit"] = _benefit(tb, plan, amt, cost, float(case.loi_nhuan_gop_pct))
        rec["after"] = simulate_financing(pos, [(week_of(tm["needed_by"]), p["amount"]) for p in parts],
                                          [(week_of(p["repayment_date"]), p["amount"] + p["cost"]) for p in parts])
        tb.add("after_min", f"Số dư thấp nhất sau khi vay (tuần {rec['after']['min_after_week']})", rec["after"]["min_after"],
               formula="B(k) + tiền giải ngân - gốc và chi phí khi trả, tính từ tuần giải ngân")
        rec["warnings"] = _risk_flags(analysis, plan, cost, rec["benefit"]["gp_preserved"])
        if amt < need:
            left = need - amt
            tb.add("uncovered", "Phần nhu cầu chưa có nguồn", left, formula="nhu cầu vốn - số tiền đề xuất", inputs=["need", "rec_amount"])
            names = " và ".join(x["code"] for x in parts)
            rec["reasons"].append(f"{names} phủ {pct(amt / need, 0)} nhu cầu. Còn {num(left)} VND cần lấy từ vốn chủ, hoặc xin nhà cung cấp cho trả chậm.")
            if left > pos["need"] - pos["factual_deficit"]:  # more than the safety buffer is missing
                rec["warnings"].insert(0, {"code": "R07", "level": "cao", "text": f"Phương án chưa đủ: vẫn thiếu {num(left)} VND, nhiều hơn phần dự phòng, nên tài khoản vẫn có thể âm. "
                                                                                          "Chỉ dùng khi khách đã có nguồn cho phần còn lại."})
        later = next((r for r in full if r is not plan and r["submit_by"] and r["submit_by"] > plan["submit_by"] and r["on_time"]), None)
        if later and plan["on_time"]:
            rec["tipping"] = {"after": plan["submit_by"], "from": plan["code"], "to": later["code"], "to_name": later["name"],
                              "to_submit_by": later["submit_by"], "extra_cost": later["cost"] - plan["cost"]}
    elif need:
        rec["warnings"] = _risk_flags(analysis)
        rec["actions"] = _actions(case, pos, rec, ranked, ncs, analysis, tb)
    if rec["vpbank_alt"] and rec["vpbank_alt"].get("product") and rec["vpbank_alt"]["status"] == "eligible":
        v = rec["vpbank_alt"]["product"]
        tb.add("vpb_cost", f"Chi phí ước tính {v['code']}", v["cost"], formula="số tiền × (lãi × ngày / 365 + phí)")
        tb.add("vpb_rate", f"Lãi suất ước tính {v['code']}", v["rate"], unit="%", formula=v["rate_note"])
        tb.add("vpb_cost_diff", "Chênh lệch chi phí VPBank so với phương án đứng đầu", rec["vpbank_alt"]["cost_diff"], formula="chi phí VPBank - chi phí phương án 1")
        tb.add("vpb_cost_diff_abs", "Mức chênh chi phí VPBank so với phương án đứng đầu", abs(rec["vpbank_alt"]["cost_diff"]), formula="|chi phí VPBank - chi phí phương án 1|")
        tb.add("vpb_coverage", f"Tỷ lệ đáp ứng của {v['code']}", v["coverage"], unit="%", formula="số tiền VPBank / nhu cầu")
        if "break_even_rate" in rec["vpbank_alt"]:
            tb.add("vpb_break_even_rate", "Lãi suất VPBank hòa vốn", rec["vpbank_alt"]["break_even_rate"], unit="%",
                   formula="(chi phí phương án 1 / số tiền VPBank - phí) × 365 / số ngày dùng vốn")
    for r in ranked[:5]:
        tb.add(f"opt_{r['code']}_amount", f"{r['code']} số tiền", r["amount"], formula="min(nhu cầu, trần, nguồn × tỷ lệ ứng)")
        tb.add(f"opt_{r['code']}_cost", f"{r['code']} chi phí", r["cost"], formula="số tiền × (lãi × ngày/365 + phí)")
        tb.add(f"opt_{r['code']}_rate", f"{r['code']} lãi suất", r["rate"], unit="%", formula=r["rate_note"])
        tb.add(f"opt_{r['code']}_days", f"{r['code']} số ngày dùng vốn", r["days_of_use"], unit="ngày")
        tb.add(f"opt_{r['code']}_score", f"{r['code']} điểm", r["score"], unit="điểm")
    for o in ncs:
        if o.get("pull_forward"):
            tb.add("overdue_pull_forward", "Phải thu quá hạn có thể kéo về sớm", o["pull_forward"], source="accounts_receivable trang_thai = qua_han")
        if o.get("amount"):
            tb.add(f"nc_{o['code']}", o["name"], o["amount"], formula="chênh lệch số dư thấp nhất khi dời khoản chi/thu trong dự báo")
    if structural:
        tb.add("monthly_operating_loss", "Lỗ vận hành bình quân tháng (EBITDA 3 tháng)", tb.get("ebitda_avg_3m") if "ebitda_avg_3m" in tb.facts else 0.0,
               source="monthly_financials.ebitda_vnd")
    return rec
