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
    "tam_thoi": "Temporary shortfall (timing of receipts and payments)",
    "co_cau": "Structural loss (costs exceed income)",
    "tra_no_chua_ro": "Debt service unclear (profit does not cover interest)",
    "hop_dong_lo": "Shortfall caused by a loss-making contract",
    "keo_dai": "Persistent shortfall, no repayment source in sight",
    "chua_gap": "Shortfall is far off (after 13 weeks)",
    "khong_thieu": "No shortfall in 26 weeks",
}


def _dm(x):
    return fmt.d(str(x)[:10])[:5] if x else "–"


def _wk(k):
    s, e = week_dates(int(k))
    return f"week {k} ({s:%d/%m}–{e:%d/%m})"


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
        "test": "Business performance",
        "value": f"Gross margin {fmt.pct(gm)} against operating costs {fmt.pct(ox)}; EBITDA 12 months {fmt.vnd(ebitda)}",
        "side": "tam_thoi" if profitable else "co_cau",
        "src": "working_capital_cases.loi_nhuan_gop_pct, operating costs / revenue; monthly_financials.ebitda_vnd",
    }]
    if pos["need"]:
        if not profitable:
            cause, side = "Operating costs exceed gross profit: cash drains every month and does not recover", "co_cau"
        elif big:
            when = f", before {'the buyer pays' if plan.get('repayment_kind') == 'receivable' else 'sales cash arrives'} on {_dm(plan['repayment_date'])}" if plan and plan.get("repayment_date") else ""
            cause, side = f"{fmt.vnd(big['con_lai'])} due to {big['ncc']} on {_dm(big['han'])}{when}", "tam_thoi"
        else:
            top = pos["main_outflow_weeks"][0] if pos["main_outflow_weeks"] else None
            cause = f"Payments bunch in {_wk(top['tuan'])}: {fmt.vnd(top['chi'])} out" if top else "Payments exceed receipts in the first weeks"
            side = "tam_thoi"
        rows.append({"test": "Cause of the shortfall", "value": cause, "side": side,
                     "src": "accounts_payable.con_lai_vnd, han_thanh_toan; weekly_cashflow_forecast.chi_ky_vong_vnd"})
        if plan and plan.get("repayment_date"):
            sure = plan.get("repayment_kind") == "receivable"
            rows.append({"test": "Repayment source", "value": plan["repayment_plain"][:1].upper() + plan["repayment_plain"][1:] + ("" if sure else " (inferred from the forecast, to be verified)"),
                         "side": "tam_thoi", "src": "accounts_receivable / weekly_cashflow_forecast.thu_ky_vong_vnd"})
        elif pos["recovery_week"]:
            rows.append({"test": "Repayment source", "value": f"Balance back above the safety buffer from {_wk(pos['recovery_week'])}", "side": "tam_thoi",
                         "src": "B(k) from weekly_cashflow_forecast"})
        else:
            rows.append({"test": "Repayment source", "value": f"Nothing within 26 weeks: closing balance in week 26 is {fmt.vnd(pos['closing_balance'])}", "side": "co_cau",
                         "src": "B(26) from weekly_cashflow_forecast"})
    if interest:
        cover = cap["cover"]
        ok = cover is not None and cover >= P("interest_cover_warn") and ebitda > 0
        rows.append({"test": "Profit against interest paid", "value": f"EBITDA 12 months {fmt.vnd(ebitda)}, interest 12 months {fmt.vnd(interest)}"
                     + (f" ({cover:.2f}x)" if cover is not None and ebitda > 0 else ""),
                     "side": "tam_thoi" if ok else "co_cau", "src": "monthly_financials.ebitda_vnd; recurring_expenses lai_vay, bank_transactions"})

    advice = {"tam_thoi": "Short-term financing if suitable, tenor matched to the repayment source",
              "co_cau": "Do not borrow to cover losses; fix costs and prices first",
              "tra_no_chua_ro": "No new borrowing yet; verify the repayment source and existing debt",
              "hop_dong_lo": "Do not finance a loss-making contract; renegotiate or decline it",
              "keo_dai": "No short-term loan yet; find a repayment source first",
              "chua_gap": "Monitor; no need to borrow now",
              "khong_thieu": "No financing needed"}[kind]
    role = "Optimise financing" if kind == "tam_thoi" else ("Do not bother the customer" if kind in ("khong_thieu", "chua_gap") else "Prevent an unsuitable loan")
    return {"kind": kind, "label": NATURE_LABEL[kind], "rows": rows, "advice": advice, "role": role,
            "temporary": kind == "tam_thoi", "insight": _insight(r, kind, big, plan, profitable)}


def _insight(r, kind, big, plan, profitable):
    """The assistant's reading in two or three sentences. Built from engine figures only (offline template);
    labelled a proposal, never a credit decision."""
    pos, rec, an = r["forecast"], r["recommendation"], r["analysis"]
    cap = an["capacity"]
    if kind == "khong_thieu":
        return f"The lowest balance in 26 weeks is still {fmt.vnd(pos['min_balance'])}, above the safety buffer of {fmt.vnd(pos['buffer'])}. No reason to offer a loan."
    if kind == "chua_gap":
        return f"The balance only drops below the safety buffer from {_wk(pos['first_below_buffer_week'])}. Monitor and review when it is less than 13 weeks away."
    if kind == "co_cau":
        return ("The shortfall comes from operating losses, not timing: gross margin " + fmt.pct(r["facts"]["gross_margin"]["value"])
                + " does not cover operating costs of " + fmt.pct(r["facts"]["opex_ratio"]["value"])
                + f" and the balance falls to {fmt.vnd(pos['closing_balance'])} by week 26. A loan now would only fund continuing losses. Recommendation: do not borrow; cut losses and collect overdue receivables first.")
    if kind == "tra_no_chua_ro":
        return (f"The customer needs {fmt.vnd(pos['need'])} (incl. safety buffer), but 12-month EBITDA of {fmt.vnd(cap['ebitda_12m'])} does not cover interest of {fmt.vnd(cap['interest_12m'])}. "
                "More borrowing adds to debt that profit cannot yet service. Recommendation: no new borrowing until the RM verifies a repayment source.")
    if kind == "hop_dong_lo":
        return "The gap comes from a contract that costs more to fulfil than it is worth. Financing it deepens the loss. Recommendation: do not borrow for this contract."
    if kind == "keo_dai":
        return f"The balance does not return above the safety buffer within 26 weeks and shows no clear improvement. No repayment source for a short-term loan yet: {rec['label'].lower()}."
    # temporary gap
    s = "Temporary shortfall caused by timing: "
    s += (f"{fmt.vnd(big['con_lai'])} is due to {big['ncc']} on {_dm(big['han'])}, before cash comes in" if big else "payments fall due before receipts arrive")
    if plan and plan.get("repayment_date"):
        s += f" (around {_dm(plan['repayment_date'])})"
    s += f". The business is profitable (EBITDA 12 months {fmt.vnd(cap['ebitda_12m'])})." if profitable else "."
    if rec["lending"]:
        p = rec["plan"]
        s += f" Consider short-term financing for {p['days_of_use']} days, matched to the repayment source"
        gp = r.get("gap_plan")
        s += ", combined with asking the supplier for more time or speeding up collections to cut the cost." if gp and gp.get("worth_it") else ", and speed up collections."
    return s


# ---------------------------------------------------------------- evidence chain
def _week_rows(pos, ks):
    rows = []
    for k in sorted({k for k in ks if k and 1 <= k <= len(pos["weeks"])}):
        w = pos["weeks"][k - 1]
        rows.append({"label": _wk(k), "value": f"in {fmt.vnd(w['thu'])}, out {fmt.vnd(w['chi'])}, B = {fmt.vnd(w['B'])}",
                     "src": f"weekly_cashflow_forecast week {k}"})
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
        steps.append({"title": "Business results", "claim": f"Gross margin {fmt.pct(f['gross_margin']['value'])}, operating costs {fmt.pct(f['opex_ratio']['value'])} of revenue; average EBITDA over 3 months {fmt.vnd(f['ebitda_avg_3m']['value'])}.",
                      "records": [{"label": "Gross margin", "value": fmt.pct(f["gross_margin"]["value"]), "src": f["gross_margin"]["source"]},
                                  {"label": "Monthly operating costs", "value": fmt.vnd(f["opex_month"]["value"]), "src": f["opex_month"]["source"] or f["opex_month"]["formula"]},
                                  {"label": "Average EBITDA, 3 months", "value": fmt.vnd(f["ebitda_avg_3m"]["value"]), "src": f["ebitda_avg_3m"]["source"] or f["ebitda_avg_3m"]["formula"]}],
                      "formula": "Gross margin − operating costs / revenue < 0 means the more it sells, the more cash it loses", "verify": False})
        steps.append({"title": "Ability to pay interest", "claim": f"EBITDA 12 months {fmt.vnd(cap['ebitda_12m'])}, interest 12 months {fmt.vnd(cap['interest_12m'])}.",
                      "records": [{"label": "EBITDA, 12 months", "value": fmt.vnd(cap["ebitda_12m"]), "src": f["ebitda_12m"]["source"] or f["ebitda_12m"]["formula"]},
                                  {"label": "Interest, 12 months", "value": fmt.vnd(cap["interest_12m"]), "src": f["interest_12m"]["source"] or f["interest_12m"]["formula"]}],
                      "formula": "Interest cover = EBITDA 12 months ÷ interest 12 months; needs at least " + f"{P('interest_cover_warn'):g}" + "x", "verify": False})
    else:
        big = _big_bill(r)
        if big:
            k = week_of(big["han"])
            steps.append({"title": "Payment obligations", "claim": f"{fmt.vnd(big['con_lai'])} due to {big['ncc']} in {_wk(k)}.",
                          "records": [{"label": big["id"], "value": f"{fmt.vnd(big['con_lai'], False)}, due {fmt.d(big['han'])}", "src": "accounts_payable.con_lai_vnd, han_thanh_toan"},
                                      {"label": "Total payments to the lowest week", "value": fmt.vnd(f["outflow_to_min"]["value"]), "src": f["outflow_to_min"]["formula"] + " (weekly_cashflow_forecast)"}],
                          "formula": "", "verify": big["trang_thai"] == "qua_han"})
        else:
            top = pos["main_outflow_weeks"][0]
            steps.append({"title": "Payment obligations", "claim": f"Payments bunch in {_wk(top['tuan'])}: {fmt.vnd(top['chi'])} out, {fmt.vnd(-top['net'])} more than comes in.",
                          "records": _week_rows(pos, [w["tuan"] for w in pos["main_outflow_weeks"]]), "formula": "", "verify": False})
        plan = rec["plan"] if rec["lending"] else None
        if plan and plan.get("repayment_kind") == "receivable" and plan.get("repayment_invoice"):
            inv = next((i for i in an["receivables"]["items"] if i["id"] == plan["repayment_invoice"]), None)
            recs = [{"label": plan["repayment_invoice"], "value": (f"{fmt.vnd(inv['con_lai'], False)}, expected {fmt.d(inv['du_kien'])}, " + ("confirmed by the buyer" if inv["xac_nhan"] else "not confirmed")) if inv else plan["repayment_source"],
                     "src": "accounts_receivable.con_lai_vnd, ngay_thu_du_kien, xac_nhan_cong_no"}]
            late = [i for i in an["receivables"]["items"] if i["khach"] == plan.get("repayment_buyer") and i["trang_thai"] == "qua_han"]
            if late:
                recs.append({"label": "Same buyer, overdue", "value": fmt.vnd(sum(i["con_lai"] for i in late)), "src": "accounts_receivable.trang_thai = qua_han"})
            steps.append({"title": "Receivable that repays", "claim": f"{fmt.vnd(inv['con_lai'] if inv else 0)} expected from {plan['repayment_buyer']} on {_dm(plan['repayment_date'])}.",
                          "records": recs, "formula": "", "verify": bool(late)})
        elif plan and plan.get("repayment_date"):
            k = week_of(plan["repayment_date"])
            steps.append({"title": "Incoming cash", "claim": f"{plan['repayment_plain'][:1].upper()}{plan['repayment_plain'][1:]}.",
                          "records": _week_rows(pos, [k]) + [{"label": "Receipts above a normal week", "value": fmt.vnd(plan.get("repayment_spike") or 0), "src": "weekly_cashflow_forecast.thu_ky_vong_vnd, against the weekly median"}],
                          "formula": "", "verify": plan.get("repayment_kind") != "receivable",
                          "note": "Inferred from the forecast, no sales invoice or contract yet: the RM should verify." if plan.get("repayment_kind") != "receivable" else ""})
        else:
            ar = an["receivables"]
            steps.append({"title": "Receivables", "claim": f"Open receivables {fmt.vnd(ar['open'])}, of which overdue {fmt.vnd(ar['overdue'])}.",
                          "records": [{"label": "Open receivables", "value": fmt.vnd(ar["open"]), "src": f["ar_open"]["source"] or f["ar_open"]["formula"]}],
                          "formula": "", "verify": bool(ar["overdue"])})
    a = pos["first_negative_week"] or pos["first_below_buffer_week"]
    end = (pos["recovery_week_zero"] or pos["recovery_week"] or len(pos["weeks"]) + 1) - 1
    until = f"to {_wk(end)}" if end < len(pos["weeks"]) else "to the end of week 26"
    claim = (f"Balance negative from {_wk(a)} {until}, lowest {fmt.vnd(pos['min_balance'])} in week {pos['min_week']}." if pos["first_negative_week"]
             else f"Balance below the safety buffer from {_wk(a)}, lowest {fmt.vnd(pos['min_balance'])} in week {pos['min_week']}.")
    steps.append({"title": "Cash-flow forecast", "claim": claim,
                  "records": [{"label": "B(0) available cash", "value": fmt.vnd(pos["opening_balance"]), "src": f["opening_balance"]["source"]}]
                  + _week_rows(pos, [a - 1 if a > 1 else None, a, pos["min_week"], pos["recovery_week"]]),
                  "formula": "B(k) = B(k−1) + thu_ky_vong_vnd(k) − chi_ky_vong_vnd(k), week 1 = 03–09/12/2026 (Appendix A)", "verify": False})
    concl = {"co_cau": "Shortfall from operating losses with no repayment source: do not borrow to cover losses",
             "tra_no_chua_ro": "Profit does not cover current interest: no new borrowing until a repayment source is verified",
             "hop_dong_lo": "Shortfall from a loss-making contract: do not finance this contract",
             "keo_dai": "No repayment source within 26 weeks: no short-term loan yet", "chua_gap": "No need to borrow now"}.get(nat["kind"], rec["label"])
    if rec["lending"]:
        p = rec["plan"]
        concl = (f"Shortfall from timing, with a repayment source: suggested {p['name'][:1].lower()}{p['name'][1:]} "
                 f"of {fmt.vnd(p['amount'])} for {p['days_of_use']} days")
    recs = [{"label": "Actual shortfall", "value": fmt.vnd(pos["factual_deficit"]), "src": f["factual_deficit"]["formula"]},
            {"label": "Safety buffer", "value": fmt.vnd(pos["buffer"]), "src": f["buffer"]["formula"] or f["buffer"]["source"]},
            {"label": "Need incl. safety buffer", "value": fmt.vnd(pos["need"]), "src": f["need"]["formula"]}]
    if rec["lending"]:
        p = rec["plan"]
        recs.append({"label": f"Cost of {p['name'][:1].lower()}{p['name'][1:]}", "value": fmt.vnd(p["cost"]),
                     "src": f"{fmt.vnd(p['amount'])} × ({fmt.pct(p['rate'], 2)} × {p['days_of_use']}/365 + fee {fmt.pct(p['fee'], 2)})"})
    steps.append({"title": "Financial conclusion", "claim": f"{concl}.", "records": recs,
                  "formula": "Need = (safety buffer − lowest balance), rounded up to the million", "verify": False})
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
    add("Cash balance agrees across sources", "bad" if bad else "ok",
        " ".join(codes[c]["text"] + "." for c in bad) if bad else
        f"Available cash in the file {fmt.vnd(f['cash_available']['value'])} matches the VND account total {fmt.vnd(acct)} and the forecast's week-1 opening balance.",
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
    add("Receivables not double-counted or mismatched", "warn" if dup or d07 else "ok",
        ("Invoices with the same buyer, amount and date: " + ", ".join(f"{a} and {b}" for a, b in dup[:3]) + ". " if dup else "")
        + (codes["D07"]["text"] + "." if d07 else "") if dup or d07 else f"{len(items)} open receivable invoices, no pair with the same buyer, amount and date.",
        "accounts_receivable (buyer, con_lai_vnd, ngay_thu_du_kien); working_capital_cases.cong_no_xac_nhan_vnd", codes_=["D07"])
    horizon_end = str(pos["weeks"][-1]["end"])[:10]
    late = sorted([i for i in items if i["trang_thai"] == "qua_han" and str(i["du_kien"])[:10] <= horizon_end], key=lambda i: -i["con_lai"])
    if late:
        top = late[0]
        add("Overdue items are not assumed to be collected on time", "warn",
            f"{len(late)} overdue invoices ({fmt.vnd(sum(i['con_lai'] for i in late))}) still have an expected collection date within 26 weeks, the largest {top['id']} from {top['khach']}, "
            f"{fmt.vnd(top['con_lai'])}, expected {fmt.d(top['du_kien'])}. If the buyer does not pay, the balance from that week is lower by the same amount.",
            "accounts_receivable.trang_thai = qua_han, ngay_thu_du_kien",
            fix={"kind": "customer", "item": top["id"], "days": 120, "label": f"Run the case where {top['id']} is not collected within 26 weeks"})
    else:
        add("Overdue items are not assumed to be collected on time", "ok", "No overdue invoice is counted as collected within 26 weeks.", "accounts_receivable.trang_thai")

    # 3. existing debt service in the cash view
    debt = an["financing"]["du_no"]
    interest_in = "lai_vay" in an["recurring"]
    if "D05" in codes:
        add("Cash flow includes existing debt service", "bad", codes["D05"]["text"] + ".", "recurring_expenses; bank_transactions", codes_=["D05"])
    elif debt:
        add("Cash flow includes existing debt service", "warn",
            f"Interest on the {fmt.vnd(debt)} outstanding is in recurring costs{' and statements' if interest_in else ''}. The data has no principal schedule: the RM should ask for it to check the need and the ability to repay.",
            "recurring_expenses lai_vay; working_capital_cases.du_no_hien_huu_vnd")
    else:
        add("Cash flow includes existing debt service", "ok", "The customer has no existing debt.", "working_capital_cases.du_no_hien_huu_vnd")

    # 4. profile against bank data
    pc = [c for c in ("D03", "D04", "D06", "D08", "D10", "D15", "D16", "D17") if c in codes]
    add("Business file agrees with bank data", "bad" if any(codes[c]["severity"] == "high" for c in pc) else ("warn" if pc else "ok"),
        " ".join(codes[c]["text"] + "." for c in pc) if pc else "Revenue, credit lines, collateral and time in business in the file agree with monthly reports, statements and credit data.",
        "working_capital_cases; monthly_financials; bank_transactions; credit_file_items", codes_=pc)

    n_bad = sum(x["status"] == "bad" for x in out)
    n_warn = sum(x["status"] == "warn" for x in out)
    summary = ("Data is consistent; the analysis can be relied on." if not (n_bad or n_warn) else
               f"{n_bad + n_warn} points for the RM to verify before approving" + (f", {n_bad} of them conflicts" if n_bad else "") + ".")
    return {"checks": out, "bad": n_bad, "warn": n_warn, "ok": not (n_bad or n_warn), "summary": summary, "ran_at": eval_date().isoformat()}


def overview(r):
    """Everything the decision summary needs in one call."""
    return {"nature": nature(r), "evidence": evidence(r), "quality": quality(r)}

