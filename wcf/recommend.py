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
from .fmt import count, lc, num, pct
from .forecast import simulate_financing, week_dates, week_of
from .params import P
from .prefs import blocked_by
from .segment import is_focus

DECISION_LABEL = {
    "khong_can_von": "No extra working capital needed",
    "chua_can_vay_ngay": "No need to borrow now: the shortfall only appears after week 13",
    "khong_nen_vay_thieu_hut_co_cau": "Do not borrow: the shortfall comes from operating losses",
    "can_xac_minh_kha_nang_tra_no": "No new borrowing advised yet: verify the ability to repay",
    "khong_nen_vay_ngan_han": "Do not borrow short-term: no repayment source identified",
    "khong_du_dieu_kien_tin_dung": "No suitable credit is eligible: use non-credit options",
    "khong_nen_vay_hop_dong_lo": "Do not borrow to fulfil a loss-making contract: renegotiate first",
    "tai_tro_mot_phan_va_von_chu": "Partial financing plus owner funds",
    "ket_hop": "Combination of two financing sources",
    "khong_vay_dung_dem_ncc": "No loan needed yet: the balance stays positive and supplier credit is enough to keep the safety buffer",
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
            r["rankable"], r["gate"] = False, f"Amount below the minimum of VND {num(P('min_ticket_vnd'))}"
            continue
        if r.get("loss_order"):
            r["rankable"], r["gate"] = False, f"Loss-making contract: fulfilment costs exceed the contract value by VND {num(-r['order_margin'])}, so it is not financed"
            continue
        if r["tenor_ratio"] > P("tenor_exclude_ratio"):
            r["rankable"], r["gate"] = False, "Days of use exceed 1.5x the maximum tenor"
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
            what.append(f"VPBank lends {pct(top['coverage'], 0)} of the need as the top option does: it now covers only {pct(v['coverage'], 1)} "
                        f"(VND {num(v['amount'])}), so it needs more collateral or a higher limit")
        if v["amount"] and v["days_of_use"]:
            be = (top["cost"] / v["amount"] - v["fee"]) * 365 / v["days_of_use"]
            out["break_even_rate"] = be
            if 0 < be < v["rate"]:
                what.append(f"the VPBank rate falls to {be:.2%} a year or lower (now estimated at {v['rate']:.2%})")
            elif be <= 0 < v["fee"]:
                what.append(f"VPBank waives the loan fee: the {pct(v['fee'], 1)} fee alone already exceeds the total cost of the top option")
        if full and v["disb_days"] < top["disb_days"]:  # speed only matters for an option that covers the need
            what.append(f"the customer needs the money within {v['disb_days']}-{top['disb_days'] - 1} days: VPBank disburses in {v['disb_days']} days, the top option needs {top['disb_days']} days")
        if v["coverage"] > top["coverage"]:
            what.append("the customer needs more than the top option can lend")
        if not full:  # only a small VPBank option qualifies: also say what blocks the main VPBank loans
            blocked = [r for r in products if r["vpbank"] and r["type"] == "credit" and not r["eligible"] and r["code"] != v["code"]]
            if blocked:
                b = max(blocked, key=lambda r: r["blocking_condition"])
                out["main_blocked"] = {"code": b["code"], "name": b["name"], "why": f"Condition {b['blocking_condition']} (Appendix A): {b['reason']}"}
                what.append(f"{lc(b['name'])} becomes eligible (now blocked by condition {b['blocking_condition']} of Appendix A: {b['reason']})")
        if not what:
            what.append("no realistic condition: the top option is cheaper and no slower")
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
            "blocking": f"Condition {closest['blocking_condition']} (Appendix A): {closest['reason']}"}


def conditional_advice(unlocks):
    """'Eligible for P-X if document/condition Y is provided' (case 6.2), from the re-run in unlock.py."""
    return [{"product": u["product"], "name": u["product_name"], "condition": lc(u["title"]),
             "potential": u["amount"], "verdict": u["verdict"], "note": u["note"]} for u in unlocks[:4]]


def _points(r):
    return str(r["score"])


def _times(x):
    return f"{x:.2f}"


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
            add("R02", "high", f"Repayment comes from {buyer}, but this buyer is VND {num(sum(i['con_lai'] for i in late))} overdue "
                              f"({', '.join(i['id'] for i in late[:3])}). Ask why before submitting.")
        if plan["after"]["reshort"]:
            deep = plan["after"]["reshort_amount"] > 0.05 * (plan["amount"] or 0)
            add("R05", "high" if deep else "medium",
                f"After repaying the loan, the balance turns negative again from week {plan['after']['reshort_week']}, down to VND {num(plan['after']['reshort_amount'])}: "
                "26 weeks of cash flow do not cover principal and interest. " + ("A longer tenor or a second source is needed." if deep else "The customer should set this interest aside from owner funds."))
        if not plan["on_time"]:
            add("R08", "high", f"Disbursement takes {plan['disb_days']} days, too late for the date the money is needed.")
        elif plan.get("deadline_status") == "gap":
            add("R11", "high", f"Documents are still missing and need about {plan['prep_days']} days to prepare, but the submission deadline is only {count(max(0, plan['days_left']), 'day')} away. "
                              "Collect the documents today, or use a no-loan option (supplier credit) meanwhile.")
    if cap["level"] == "canh_bao":
        add("R04", "high", f"12-month EBITDA is only {_times(cap['cover'])}x the interest paid: thin capacity to repay.")
    if gross_profit and cost / gross_profit > P("cost_to_gross_profit_warn"):
        add("R03", "medium", f"Financing cost equals {pct(cost / gross_profit, 0)} of the gross profit on the financed goods, above the {pct(P('cost_to_gross_profit_warn'), 0)} threshold.")
    if plan and plan.get("repayment_kind") in ("forecast", "extrapolated"):
        add("R09", "medium", "The repayment source is a forecast, with no sales contract or invoice behind it yet.")
    if rcv["top_share"] > P("concentration_warn"):
        add("R01", "medium", f"{rcv['top_customer']} holds {pct(rcv['top_share'], 0)} of open receivables, above the {pct(P('concentration_warn'), 0)} threshold: "
                                 "if this buyer pays late, cash runs short at once.")
    if tet:
        add("R06", "info", f"The money is needed {tet['days_before']} days before Tet ({tet['tet']:%d/%m/%Y}): goods are bought first, sold and paid for later." + (" Submit well ahead of the deadline." if plan else ""))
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
        tb.add("gap_close_month", "Monthly improvement needed for operations to break even", monthly,
               formula="(operating costs/revenue - gross margin) × 12-month revenue / 12", inputs=["opex_ratio", "gross_margin", "revenue_12m"])
        tb.add("gap_close_share", "Improvement as a share of monthly operating costs", share, unit="%", formula="improvement / monthly operating costs", inputs=["gap_close_month", "opex_month"])
        tb.add("gap_close_w26", "Extra week-26 balance if the improvement starts in time", extra, formula=f"improvement × 12/52 × weeks from week {start} to week 26", inputs=["gap_close_month"])
        add("lam_ngay", "Raise prices or cut costs until operations break even", monthly,
            f"Gross margin {pct(case.loi_nhuan_gop_pct)} is below operating costs of {pct(case.chi_phi_van_hanh_tren_doanh_thu)}. The improvement needed equals {pct(share, 0)} of operating costs. "
            f"Starting from week {start}, the week-26 balance is better by VND {num(extra)}", "per month")
    if d == "can_xac_minh_kha_nang_tra_no":
        cap = analysis["capacity"]
        target = max(0.0, P("interest_cover_warn") * cap["interest_12m"] - cap["ebitda_12m"]) / 12
        tb.add("interest_month", "Average interest per month", cap["interest_12m"] / 12, formula="12-month interest / 12", inputs=["interest_12m"])
        tb.add("ebitda_month", "Average EBITDA per month", cap["ebitda_12m"] / 12, formula="12-month EBITDA / 12", inputs=["ebitda_12m"])
        tb.add("cover_target_month", "Extra EBITDA per month to reach 1.2x interest", target, formula="(1.2 × 12-month interest - 12-month EBITDA) / 12", inputs=["interest_12m", "ebitda_12m"])
        add("lam_ngay", "Review existing debt with the lending bank", cap["interest_12m"] / 12,
            f"This is average interest, while average EBITDA is VND {num(cap['ebitda_12m'] / 12)} a month. Renegotiate the tenor or cut debt before borrowing more", "per month")
    if sup:
        add("lam_ngay", sup["name"], sup["amount"], sup["detail"] + ". Needs the supplier's agreement")
    if col:
        add("lam_ngay", "Collect overdue receivables", col["pull_forward"], "Brings cash in earlier; not new money against the forecast")
    if d in ("khong_nen_vay_thieu_hut_co_cau", "can_xac_minh_kha_nang_tra_no", "khong_nen_vay_ngan_han"):
        full = [r["cost"] for r in ranked if r["coverage"] >= P("coverage_full")]
        if full:
            rng = f"VND {num(min(full))}" if len(full) == 1 else f"VND {num(min(full))} to VND {num(max(full))}, depending on the product"
            add("tranh_duoc", "Borrowing cost avoided", min(full), f"Estimated {rng}")
        if float(case.gia_tri_tsbd_vnd) > 0:
            add("tranh_duoc", "Assets kept free of security", float(case.gia_tri_tsbd_vnd), "Kept for a funding need with a clear repayment source")
    if d == "khong_nen_vay_thieu_hut_co_cau":
        add("dieu_kien", "Reconsider borrowing", None, "When gross margin exceeds the operating cost ratio for at least 3 months in a row, or the owner puts in more capital")
    if d == "can_xac_minh_kha_nang_tra_no":
        add("dieu_kien", "Reconsider borrowing once EBITDA is higher", target, "This much more EBITDA would bring it to 1.2x interest. Also reconsider if the customer can prove income that is not in the data", "per month")
    if d == "khong_nen_vay_ngan_han":
        add("dieu_kien", "Reconsider borrowing", None, "When the customer has a sales contract or a specific income source that covers the loan")
    if d == "khong_vay_dung_dem_ncc":
        full = [r for r in ranked if r["coverage"] >= P("coverage_full")]
        if full:
            add("tranh_duoc", "Borrowing cost avoided", full[0]["cost"], f"Cost of {lc(full[0]['name'])} if borrowed only to keep the safety buffer")
            add("dieu_kien", "Fallback loan if the supplier says no", full[0]["amount"], f"{full[0]['name']}: submit before {full[0]['submit_by']:%d/%m/%Y}" if full[0].get("submit_by") else full[0]["name"])
    if pos["factual_deficit"] > 0 and pos["first_negative_week"]:
        # not borrowing does not make the cash hole go away: size what the owner must find, and by when
        s, _ = week_dates(pos["first_negative_week"])
        out.insert(min(1, len(out)), {"kind": "lam_ngay", "title": f"Line up funds to cover the negative balance before {s:%d/%m/%Y}", "amount": pos["factual_deficit"], "per": "",
                       "detail": f"Owner capital, selling some assets or scaling down. The actions below come too late or are too small to cover the negative balance "
                                 f"from week {pos['first_negative_week']}; without this, the business cannot pay what falls due"})
    return out


def _benefit(tb, plan, amt, cost, gm):
    """Net benefit as a range: what the forecast itself supports (low) to the full theoretical margin (high)."""
    high = amt * gm / (1 - gm) if gm < 1 else 0.0
    bill = plan.get("linked_bill")
    low = min(high, max(0.0, plan["repayment_spike"] - bill["amount"])) if bill else 0.0
    basis = (f"the receipt spike in the forecast minus the value of shipment {bill['id']}" if bill else
             "the forecast shows no extra profit tied to the loan; the main benefit is paying on time and keeping supply")
    tb.add("gp_low", "Extra gross profit, low case", low, formula=basis)
    tb.add("gp_preserved", "Gross profit preserved, high case", high,
           formula="amount financed × gross margin / (1 - gross margin): assumes all borrowed money becomes goods sold at the current margin", inputs=["rec_amount", "gross_margin"])
    tb.add("net_low", "Net benefit, low case", low - cost, formula="extra gross profit, low case - financing cost", inputs=["gp_low", "rec_cost"])
    tb.add("net_benefit", "Net benefit, high case", high - cost, formula="gross profit, high case - financing cost", inputs=["gp_preserved", "rec_cost"])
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
        rec["reasons"].append("The lowest forecast balance in 26 weeks stays above the safety buffer.")
    elif pos["shortage_only_after_13w"]:
        rec["decision"] = "chua_can_vay_ngay"
        s, _ = week_dates(pos["first_below_buffer_week"])
        rec["reasons"].append(f"The balance only drops below the safety buffer from week {pos['first_below_buffer_week']} ({s:%d/%m/%Y}), outside the 13-week operating window: plan ahead and review the forecast in 4 weeks before borrowing.")
        rec["plan"] = top
    elif structural:
        rec["decision"] = "khong_nen_vay_thieu_hut_co_cau"
        rec["reasons"].append("Gross margin is below the operating cost ratio: a loan would only cover losses and creates no repayment source.")
        if bank_ready:
            rec["reasons"].append("Some products are eligible on paper (the bank could consider them), but borrowing is still not advised for business reasons.")
    elif loss_orders and need <= float(case.chi_phi_don_hang_vnd):
        lo = loss_orders[0]
        rec["decision"] = "khong_nen_vay_hop_dong_lo"
        cost_basis = float(case.chi_phi_don_hang_vnd)
        rec["reasons"].append(f"The shortfall comes from fulfilling a contract (the need of VND {num(need)} is within the fulfilment cost of VND {num(cost_basis)}): "
                              "any loan here would finance a loss-making contract.")
        rec["reasons"].append(f"To break even, the contract price must rise by at least VND {num(-lo['order_margin'])} plus financing cost; if that cannot be negotiated, consider changing the delivery scope.")
        tb.add("order_loss", "Loss on the signed contract", -lo["order_margin"], source="sales_orders: gia_tri_hop_dong_vnd - chi_phi_thuc_hien_vnd",
               formula="fulfilment cost - contract value")
    elif cap["level"] == "khong_du":
        rec["decision"] = "can_xac_minh_kha_nang_tra_no"
        how = "is negative, against interest paid of" if cap["ebitda_12m"] < 0 else f"is only {_times(cap['cover'])}x the interest paid of"
        rec["reasons"].append(f"12-month EBITDA of VND {num(cap['ebitda_12m'])} {how} VND {num(cap['interest_12m'])}: profit does not yet cover interest on existing debt.")
        if pos["persistent"] and not pos.get("recovers_after_horizon"):
            rec["reasons"].append("The forecast balance also does not return to the safety buffer, so there is no repayment source for a new loan yet.")
        if bank_ready:
            rec["reasons"].append("Some products are eligible on paper, but borrowing more now adds to the interest burden. The RM should verify a repayment source first.")
    elif pos["persistent"] and not pos.get("recovers_after_horizon"):
        rec["decision"] = "khong_nen_vay_ngan_han"
        rec["reasons"].append("The balance does not return to the safety buffer within 26 weeks and does not improve after the low point: a short-term loan has no repayment source yet.")
    elif pos["factual_deficit"] <= 0 and any(o["code"] == "NC-SUPPLIER" and (o.get("coverage") or 0) >= P("coverage_full") for o in ncs):
        # the balance never goes negative: the need is only the safety buffer, and moving supplier bills already
        # keeps it. A loan here would pay interest to hold a cushion; it stays the fallback if the supplier says no.
        rec["decision"] = "khong_vay_dung_dem_ncc"
        rec["reasons"].append("The forecast balance never turns negative in 26 weeks but does dip below the safety buffer; supplier credit is enough to keep the buffer at no interest cost.")
        if full:
            rec["reasons"].append(f"If the supplier says no, {top['code']} is the fallback: VND {num(top['amount'])}, estimated cost VND {num(top['cost'])}.")
    elif full:
        rec["decision"] = top["group"]
        rec["plan"] = top
        why = (f"{top['code']} ranks first with {_points(top)} points: covers {pct(top['coverage'], 0)} of the need, estimated cost VND {num(top['cost'])} "
               f"({pct(top['cost_ratio'], 2)} of the amount), disbursed in {top['disb_days']} days, "
               f"{'in time' if top['on_time'] else 'NOT in time'} for the date the money is needed.")
        rec["reasons"].append(why)
        second = next((r for r in full[1:]), None)
        if second:
            rec["reasons"].append(f"The next option {second['code']} ({_points(second)} points) costs VND {num(second['cost'] - top['cost'])} more"
                                  + (f" but disburses {top['disb_days'] - second['disb_days']} days faster." if second['disb_days'] < top['disb_days'] else "."))
        nc_best = max((o for o in ncs if o.get("amount")), key=lambda o: o["amount"], default=None)
        if nc_best and nc_best["code"] == "NC-SUPPLIER":
            rec["reasons"].append(f"If the supplier agrees to extend payment, the need falls by about VND {num(nc_best['amount'])}; the RM should try this before submitting.")
        combo = try_combo(ranked, need)
        if combo and combo["cost"] <= top["cost"] - P("combo_min_saving_vnd") and top["source_type"] != "han_muc_hien_huu":
            rec["combo"] = combo
            rec["reasons"].append("Using the existing line first and borrowing only the rest lowers the cost.")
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
                rec["reasons"].append("Some products are eligible on paper, but the repayment source arrives too late for their maximum tenor.")
            else:
                rec["decision"] = "khong_du_dieu_kien_tin_dung"
                rec["reasons"].append("No eligible financing channel covers at least 45% of the need" + (" and meets the customer's requirements." if prefs else "."))

    if loss_orders:
        lo = loss_orders[0]
        rec["reasons"].insert(0, f"The signed contract loses VND {num(-lo['order_margin'])} (fulfilment cost exceeds contract value): "
                                 "order financing is not proposed; renegotiate price or terms before taking on more funding.")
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
        tb.add("rec_amount", "Proposed amount", amt, formula="min(need, product cap, source value × advance rate)", inputs=["need"])
        tb.add("rec_cost", "Estimated total financing cost", cost, formula="amount × (annual rate × days of use / 365 + fee)", inputs=["rec_amount", "rec_rate", "rec_days"])
        tb.add("rec_rate", f"Estimated rate {plan['code']}", plan["rate"], unit="%", source=f"financing_products {plan['code']}", formula=plan["rate_note"])
        tb.add("rec_days", "Days of use", plan["days_of_use"], unit="days", formula="from the date money is needed to the date the repayment source arrives")
        tb.add("rec_coverage", "Coverage", (amt / need) if need else 0, unit="%", formula="amount / need", inputs=["rec_amount", "need"])
        tb.add("rec_disb_days", "Days to disburse", plan["disb_days"], unit="days", source=f"financing_products.so_ngay_giai_ngan {plan['code']}")
        tb.add("rec_score", "Ranking score", plan["score"], unit="points", formula="100 × Σ weight × component score")
        if plan["repayment_date"]:
            tb.add("rec_repay_date", "Expected date of the repayment source", plan["repayment_date"], unit="date", source=plan["repayment_source"])
        rec["benefit"] = _benefit(tb, plan, amt, cost, float(case.loi_nhuan_gop_pct))
        rec["after"] = simulate_financing(pos, [(week_of(tm["needed_by"]), p["amount"]) for p in parts],
                                          [(week_of(p["repayment_date"]), p["amount"] + p["cost"]) for p in parts])
        tb.add("after_min", f"Lowest balance after the loan (week {rec['after']['min_after_week']})", rec["after"]["min_after"],
               formula="B(k) + disbursement - principal and cost at repayment, from the disbursement week")
        rec["warnings"] = _risk_flags(analysis, plan, cost, rec["benefit"]["gp_preserved"])
        if amt < need:
            left = need - amt
            tb.add("uncovered", "Need not yet covered", left, formula="funding need - proposed amount", inputs=["need", "rec_amount"])
            names = " and ".join(x["code"] for x in parts)
            rec["reasons"].append(f"{names} cover {pct(amt / need, 0)} of the need. VND {num(left)} must come from owner funds or supplier credit.")
            if left > pos["need"] - pos["factual_deficit"]:  # more than the safety buffer is missing
                rec["warnings"].insert(0, {"code": "R07", "level": "high", "text": f"The plan falls short: VND {num(left)} is still missing, more than the buffer, so the account can still go negative. "
                                                                                          "Use only when the customer already has a source for the rest."})
        later = next((r for r in full if r is not plan and r["submit_by"] and r["submit_by"] > plan["submit_by"] and r["on_time"]), None)
        if later and plan["on_time"]:
            rec["tipping"] = {"after": plan["submit_by"], "from": plan["code"], "to": later["code"], "to_name": later["name"],
                              "to_submit_by": later["submit_by"], "extra_cost": later["cost"] - plan["cost"]}
    elif need:
        rec["warnings"] = _risk_flags(analysis)
        rec["actions"] = _actions(case, pos, rec, ranked, ncs, analysis, tb)
    if rec["vpbank_alt"] and rec["vpbank_alt"].get("product") and rec["vpbank_alt"]["status"] == "eligible":
        v = rec["vpbank_alt"]["product"]
        tb.add("vpb_cost", f"Estimated cost {v['code']}", v["cost"], formula="amount × (rate × days / 365 + fee)")
        tb.add("vpb_rate", f"Estimated rate {v['code']}", v["rate"], unit="%", formula=v["rate_note"])
        tb.add("vpb_cost_diff", "VPBank cost difference against the top option", rec["vpbank_alt"]["cost_diff"], formula="VPBank cost - option 1 cost")
        tb.add("vpb_cost_diff_abs", "Size of the VPBank cost difference against the top option", abs(rec["vpbank_alt"]["cost_diff"]), formula="|VPBank cost - option 1 cost|")
        tb.add("vpb_coverage", f"Coverage of {v['code']}", v["coverage"], unit="%", formula="VPBank amount / need")
        if "break_even_rate" in rec["vpbank_alt"]:
            tb.add("vpb_break_even_rate", "VPBank break-even rate", rec["vpbank_alt"]["break_even_rate"], unit="%",
                   formula="(option 1 cost / VPBank amount - fee) × 365 / days of use")
    for r in ranked[:5]:
        tb.add(f"opt_{r['code']}_amount", f"{r['code']} amount", r["amount"], formula="min(need, cap, source × advance rate)")
        tb.add(f"opt_{r['code']}_cost", f"{r['code']} cost", r["cost"], formula="amount × (rate × days/365 + fee)")
        tb.add(f"opt_{r['code']}_rate", f"{r['code']} rate", r["rate"], unit="%", formula=r["rate_note"])
        tb.add(f"opt_{r['code']}_days", f"{r['code']} days of use", r["days_of_use"], unit="days")
        tb.add(f"opt_{r['code']}_score", f"{r['code']} score", r["score"], unit="points")
    for o in ncs:
        if o.get("pull_forward"):
            tb.add("overdue_pull_forward", "Overdue receivables that can be pulled forward", o["pull_forward"], source="accounts_receivable trang_thai = qua_han")
        if o.get("amount"):
            tb.add(f"nc_{o['code']}", o["name"], o["amount"], formula="change in the lowest balance when the payment/receipt is moved in the forecast")
    if structural:
        tb.add("monthly_operating_loss", "Average monthly operating loss (3-month EBITDA)", tb.get("ebitda_avg_3m") if "ebitda_avg_3m" in tb.facts else 0.0,
               source="monthly_financials.ebitda_vnd")
    return rec
