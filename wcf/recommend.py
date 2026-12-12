"""Recommend: rank, decide (borrow / combine / partial / do not borrow / not eligible / not now),
name the repayment source, the VPBank alternative, conditional advice and net benefit.

Ranking method (documented in docs/PARAMETERS.md):
  1. Hard gates: eligible (Appendix A), amount >= min ticket, days of use <= 1.5 x tenor,
     and no order financing for a loss-making contract (cost > contract value).
  2. Score 0-100 = coverage, cost, timeliness, tenor (weights switch to 'urgent' when the
     critical payment is <= 4 days away and the owner cannot self-fund).
  3. Ties: lower total cost, then faster disbursement.
Decision rules:
  - need = 0                                   -> khong_can_von
  - shortage only in weeks 14-26                 -> chua_can_vay_ngay (plan, re-check)
  - gross margin < opex ratio - 0.5pp and need > 1 month opex -> khong_nen_vay_thieu_hut_co_cau
  - the shortage comes from executing a loss-making signed contract -> khong_nen_vay_hop_dong_lo
  - balance never recovers and is not improving -> khong_nen_vay_ngan_han (no repayment source)
    (if it improves after the low point, recovery is extrapolated beyond week 26 and tenor must fit)
  - best product covers >= 70%                   -> borrow (group code); combine with existing limit if cheaper
  - best covers 45-70% (or two products reach 70%) -> tai_tro_mot_phan_va_von_chu / ket_hop
  - otherwise                                    -> khong_du_dieu_kien_tin_dung (non-credit actions)
"""
from .evaluate import score
from .forecast import week_dates
from .fmt import num, pct
from .params import P

DECISION_LABEL = {
    "khong_can_von": "Không cần thêm vốn lưu động",
    "chua_can_vay_ngay": "Chưa cần vay ngay - thiếu hụt chỉ xuất hiện sau tuần 13",
    "khong_nen_vay_thieu_hut_co_cau": "Không nên vay - thiếu hụt do lỗ vận hành",
    "khong_nen_vay_ngan_han": "Không nên vay ngắn hạn - không có nguồn trả nợ trong 26 tuần",
    "khong_du_dieu_kien_tin_dung": "Không đủ điều kiện tín dụng phù hợp - dùng giải pháp phi tín dụng",
    "khong_nen_vay_hop_dong_lo": "Không nên vay để thực hiện hợp đồng lỗ - đàm phán lại trước",
    "tai_tro_mot_phan_va_von_chu": "Tài trợ một phần kết hợp vốn chủ",
    "ket_hop": "Kết hợp hai nguồn tài trợ",
}


def rank(products, tm):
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
        r["rankable"], r["gate"] = True, None
        r["score"], r["score_parts"] = score(r, tm)
        ranked.append(r)
    ranked.sort(key=lambda r: (-r["score"], r["cost"], r["disb_days"]))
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
    if case.pham_vi_tu_van != "thi_truong" or top is None or top["vpbank"]:
        return None
    vp = [r for r in ranked if r["vpbank"]]
    if vp:
        v = vp[0]
        out = {"status": "eligible", "product": v, "cost_diff": v["cost"] - top["cost"],
               "speed_diff_days": v["disb_days"] - top["disb_days"], "coverage_diff": v["coverage"] - top["coverage"]}
        what = []
        if v["amount"] and v["days_of_use"]:
            be = (top["cost"] / v["amount"] - v["fee"]) * 365 / v["days_of_use"]
            out["break_even_rate"] = be
            if be > 0 and be < v["rate"]:
                what.append(f"lãi suất VPBank giảm xuống {be:.2%}/năm hoặc thấp hơn (hiện ước tính {v['rate']:.2%})".replace(".", ","))
        if v["disb_days"] < top["disb_days"]:
            what.append(f"khách cần tiền trong vòng {v['disb_days']}-{top['disb_days'] - 1} ngày tới: VPBank giải ngân trong {v['disb_days']} ngày, phương án đứng đầu cần {top['disb_days']} ngày")
        if v["coverage"] > top["coverage"]:
            what.append("khách cần phủ nhiều hơn số tiền mà phương án đứng đầu cho phép")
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


def conditional_advice(case, products, analysis):
    """'Eligible for P-X if document/condition Y is provided' (case 6.2)."""
    adv = []
    unconf = analysis["receivables"]["unconfirmed_anchor"]
    for r in products:
        if r["eligible"] or r["type"] != "credit":
            continue
        if r["blocking_condition"] == 9 and r["source_type"] in ("khoan_phai_thu",) and unconf > 0:
            adv.append({"product": r["code"], "name": r["name"],
                        "condition": f"người mua lớn xác nhận công nợ (hiện có {num(unconf)} VND phải thu chưa xác nhận)",
                        "potential": unconf * r.get("advance_rate", 0.8) if r.get("advance_rate") else unconf * 0.8})
        if r["blocking_condition"] == 7:
            adv.append({"product": r["code"], "name": r["name"], "condition": "người mua mở chương trình tài trợ chuỗi với ngân hàng", "potential": None})
        if r["blocking_condition"] == 6 and r["code"] == "P-VPB-OD-HDDT":
            adv.append({"product": r["code"], "name": r["name"], "condition": "doanh nghiệp đăng ký dùng hóa đơn điện tử", "potential": None})
    # dedupe by product family
    seen, out = set(), []
    for a in adv:
        if a["product"] not in seen:
            seen.add(a["product"])
            out.append(a)
    return out[:4]


def decide(repo, case, tb, pos, tm, products, ncs, analysis):
    need = pos["need"]
    ranked = rank(products, tm)
    gm, opr = float(case.loi_nhuan_gop_pct), float(case.chi_phi_van_hanh_tren_doanh_thu)
    structural = (gm < opr - P("structural_margin_gap")) and need > P("structural_need_months_opex") * float(case.chi_phi_van_hanh_thang_vnd)
    bank_ready = [r["code"] for r in ranked if r["coverage"] >= P("coverage_full")]
    loss_orders = [r for r in products if r.get("loss_order")]
    rec = {"ranked": ranked, "bank_would_consider": bank_ready, "structural": structural,
           "decision": None, "plan": None, "combo": None, "vpbank_alt": None,
           "conditional": conditional_advice(case, products, analysis), "benefit": None, "reasons": []}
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
            rec["reasons"].append("Một số sản phẩm vẫn đủ điều kiện hồ sơ (ngân hàng có thể xét), nhưng từ chối vì lý do kinh doanh.")
    elif loss_orders and need <= float(case.chi_phi_don_hang_vnd):
        lo = loss_orders[0]
        rec["decision"] = "khong_nen_vay_hop_dong_lo"
        cost_basis = float(case.chi_phi_don_hang_vnd)
        rec["reasons"].append(f"Thiếu hụt phát sinh từ việc thực hiện hợp đồng (nhu cầu {num(need)} VND không vượt chi phí thực hiện {num(cost_basis)} VND): "
                              "mọi khoản vay ở đây đều tài trợ cho một hợp đồng lỗ.")
        rec["reasons"].append(f"Để hòa vốn, giá hợp đồng cần tăng ít nhất {num(-lo['order_margin'])} VND cộng chi phí vốn; nếu không đàm phán được, cân nhắc điều chỉnh phạm vi giao hàng.")
        tb.add("order_loss", "Lỗ trên hợp đồng đã ký", -lo["order_margin"], source="sales_orders: gia_tri_hop_dong_vnd - chi_phi_thuc_hien_vnd",
               formula="chi phí thực hiện - giá trị hợp đồng")
    elif pos["persistent"] and not pos.get("recovers_after_horizon"):
        rec["decision"] = "khong_nen_vay_ngan_han"
        rec["reasons"].append("Số dư không trở lại mức an toàn trong 26 tuần: vốn lưu động ngắn hạn không có nguồn trả nợ rõ ràng.")
    elif full:
        rec["decision"] = top["group"]
        rec["plan"] = top
        why = (f"{top['code']} đứng đầu với {top['score']} điểm: phủ {pct(top['coverage'], 0)} nhu cầu, chi phí ước tính {num(top['cost'])} VND "
               f"({pct(top['cost_ratio'], 2)} số tiền), giải ngân {top['disb_days']} ngày "
               f"{'kịp' if top['on_time'] else 'KHÔNG kịp'} ngày cần tiền.")
        rec["reasons"].append(why)
        second = next((r for r in full[1:]), None)
        if second:
            rec["reasons"].append(f"Phương án kế tiếp {second['code']} ({second['score']} điểm) tốn hơn {num(second['cost'] - top['cost'])} VND"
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
            rec["decision"] = "khong_du_dieu_kien_tin_dung"
            rec["reasons"].append("Không có kênh tài trợ đủ điều kiện phủ từ 45% nhu cầu.")

    if loss_orders:
        lo = loss_orders[0]
        rec["reasons"].insert(0, f"Hợp đồng đã ký đang lỗ {num(-lo['order_margin'])} VND (chi phí thực hiện lớn hơn giá trị hợp đồng): "
                                 "không đề xuất tài trợ đơn hàng; khuyến nghị đàm phán lại giá hoặc điều khoản trước khi nhận thêm vốn.")
    plan = rec["plan"]
    lending = rec["decision"] not in ("khong_can_von", "chua_can_vay_ngay", "khong_nen_vay_thieu_hut_co_cau", "khong_nen_vay_hop_dong_lo",
                                      "khong_nen_vay_ngan_han", "khong_du_dieu_kien_tin_dung")
    rec["lending"] = lending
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
        # net benefit: gross profit preserved on the financed purchases minus cost of funds
        gp = amt * gm / (1 - gm) if gm < 1 else 0.0
        tb.add("gp_preserved", "Lợi nhuận gộp giữ được (ước tính)", gp,
               formula="số tiền tài trợ × biên gộp / (1 - biên gộp): chi phí được tài trợ trở thành doanh thu ở biên hiện tại",
               inputs=["rec_amount", "gross_margin"])
        tb.add("net_benefit", "Lợi ích ròng ước tính", gp - cost, formula="lợi nhuận gộp giữ được - chi phí vốn", inputs=["gp_preserved", "rec_cost"])
        rec["benefit"] = {"gp_preserved": gp, "cost": cost, "net": gp - cost}
    if rec["vpbank_alt"] and rec["vpbank_alt"].get("product") and rec["vpbank_alt"]["status"] == "eligible":
        v = rec["vpbank_alt"]["product"]
        tb.add("vpb_cost", f"Chi phí ước tính {v['code']}", v["cost"], formula="số tiền × (lãi × ngày / 365 + phí)")
        tb.add("vpb_rate", f"Lãi suất ước tính {v['code']}", v["rate"], unit="%", formula=v["rate_note"])
        tb.add("vpb_cost_diff", "Chênh lệch chi phí VPBank so với phương án đứng đầu", rec["vpbank_alt"]["cost_diff"], formula="chi phí VPBank - chi phí phương án 1")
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
        if o.get("amount"):
            tb.add(f"nc_{o['code']}", o["name"], o["amount"], formula="chênh lệch số dư thấp nhất khi dời khoản chi/thu trong dự báo")
    if structural:
        tb.add("monthly_operating_loss", "Lỗ vận hành bình quân tháng (EBITDA 3 tháng)", tb.get("ebitda_avg_3m") if "ebitda_avg_3m" in tb.facts else 0.0,
               source="monthly_financials.ebitda_vnd")
    return rec
