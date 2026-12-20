"""What the RM reads first on a case: one answer, the deal, what to ask, then evidence by step.
Wording and picking only; every figure comes from the engine result."""
import re

from wcf import fmt, insight, story
from wcf.forecast import week_dates
from wcf.labels import collateral_req
from wcf.params import P

MONEY = re.compile(r"VND (-?\d{1,3}(?:,\d{3})+)")
ITEM = re.compile(r" ?\((?:A[PR]|DH|SO)-[A-Z0-9-]+\)| (?:A[PR]|DH|SO)-[A-Z0-9]+-\d+")


def soft(text):
    """Long amounts to short ones and no invoice codes: 'VND 2,881,755,000' -> 'VND 2.88bn'."""
    text = re.sub(r"(\d\d/\d\d)-(\d\d/\d\d/\d{4})", r"\1 to \2", text)
    return ITEM.sub("", MONEY.sub(lambda m: fmt.vnd(float(m.group(1).replace(",", ""))), text))


def _dm(x):
    return fmt.d(str(x)[:10])[:5]


def answer(r):
    """Headline (the situation) and the line under it (the advice)."""
    pos, rec = r["forecast"], r["recommendation"]
    if not pos["need"]:
        return {"head": "The customer has enough cash for the next 26 weeks", "sub": f"The lowest balance is still {fmt.vnd(pos['min_balance'])}. There is no need to offer a loan yet.", "tone": "ok"}
    start = _dm(pos["weeks"][(pos["first_negative_week"] or pos["first_below_buffer_week"]) - 1]["start"])
    head = (f"The customer will be short of cash from {start}, by up to {fmt.vnd(pos['factual_deficit'])}" if pos["factual_deficit"]
            else f"The customer's balance will fall below the safety buffer from {start}")
    if not rec["lending"]:
        return {"head": head, "sub": {"khong_nen_vay_thieu_hut_co_cau": "Do not lend more: the business is losing money on its operations, so a loan would only cover losses.",
                                      "can_xac_minh_kha_nang_tra_no": "Do not lend more yet: current profit does not cover interest on existing debt.",
                                      "khong_nen_vay_hop_dong_lo": "Do not lend: the contract the customer is about to fulfil loses money.",
                                      "khong_nen_vay_ngan_han": "Do not offer a short-term loan: no repayment source in sight.",
                                      "khong_du_dieu_kien_tin_dung": "The customer is not eligible for any product yet.",
                                      "chua_can_vay_ngay": "No need to borrow yet: the shortfall is still some way off.",
                                      "khong_vay_dung_dem_ncc": "No need to borrow: more time from the supplier is enough to keep the safety buffer."}.get(rec["decision"], rec["label"] + "."), "tone": "stop"}
    p = rec["plan"]
    amount = fmt.vnd(rec["combo"]["amount"] if rec["combo"] else p["amount"])
    if p["deadline_status"] == "het_kip":
        return {"head": head, "sub": f"Borrow {amount}, but it is already too late: the money is needed on {_dm(r['timing']['needed_by'])} and disbursement takes {p['disb_days']} days.", "tone": "warn"}
    return {"head": head, "sub": f"Borrow {amount}; submit the application by {_dm(p['on_time_by'] or p['submit_by'])}.", "tone": "lend"}


ASK = {
    "R09": "The repayment source is only a forecast. Ask whether the customer already has an order or sales contract for this stock.",
    "D16": "The customer has not signed the CIC check authorisation. A signed copy is needed before submission.",
    "D09": "The customer has a contract that costs more to fulfil than it pays. Ask why they took it.",
}


def asks(r):
    """Things to settle before approving, most serious first."""
    rank = {"high": 0, "medium": 1}
    items = [(w["code"], w["level"], w["text"]) for w in r["recommendation"]["warnings"]] + [(c["code"], c["severity"], c["text"]) for c in r["analysis"]["data_checks"]]
    rows = [{"code": c, "level": lv, "full": t, "text": ASK.get(c) or soft(t).replace(" The system uses the figure in the application to size the advance", " Ask the customer which figure is right").rstrip(".") + "."}
            for c, lv, t in items if lv in rank]
    plan = r["recommendation"]["plan"]
    if r["recommendation"]["lending"] and plan["missing_docs"]:
        docs = [d.replace(" / ", " or ") for d in plan["missing_docs"]]
        rows.append({"code": "", "level": "medium", "full": "", "text": f"{fmt.count(len(docs), 'document')} still missing: " + "; ".join(fmt.lc(x) for x in docs) + "."})
    return sorted(rows, key=lambda x: rank[x["level"]])


def health(r):
    """Four ratios against their limit. 'at' and 'limit' are positions on the bar, 0-100."""
    an, f, out = r["analysis"], r["facts"], []

    def add(label, text, at, limit, ok, words, note):
        out.append({"label": label, "text": text, "at": max(0, min(100, at * 100)), "limit": min(100, limit * 100), "ok": ok, "word": words[0 if ok else 1], "note": note})
    cap, warn = an["capacity"], P("interest_cover_warn")
    if cap["cover"] is not None:
        neg = cap["ebitda_12m"] < 0
        add("Profit vs interest", "Loss-making" if neg else f"{cap['cover']:.1f}x", 0 if neg else cap["cover"] / 5, warn / 5, cap["cover"] >= warn,
            ("Covers interest", "Does not cover interest" if cap["cover"] < P("interest_cover_min") else "Barely covers interest"), "12-month EBITDA divided by interest, needs " + f"{warn:g}x or more")
    gm, ox = f["gross_margin"]["value"], f["opex_ratio"]["value"]
    top = max(gm, ox, 0.01) * 1.25
    add("Gross margin vs operating costs", f"{fmt.pct(gm)} and {fmt.pct(ox)}", gm / top, ox / top, gm > ox, ("Sales are profitable", "Sales are loss-making"), "The black mark is operating costs as a share of revenue")
    fin = an["financing"]
    if fin["han_muc_tong"]:
        add("Bank credit lines used", fmt.pct(fin["utilization"], 0), fin["utilization"], 0.9, fin["utilization"] < 0.9, ("Headroom left", "Lines nearly used up"), "Watch from 90%")
    if an["receivables"]["open"]:
        s, lim = an["receivables"]["top_share"], P("concentration_warn")
        add("Largest buyer's share", fmt.pct(s, 0), s, lim, s <= lim, ("Receivables spread out", "Depends on one buyer"), f"Watch above {fmt.pct(lim, 0)} of receivables")
    return out


def why_plan(r):
    """Why this product is first, against the next one."""
    rec = r["recommendation"]
    if not rec["lending"]:
        return ""
    p, n = rec["plan"], len(rec["ranked"])
    s = (f"Top of {n} options the customer qualifies for: " if n > 1 else "The only option the customer qualifies for: ") + (
        f"covers {fmt.pct(p['coverage'], 0)} of the need, costs {fmt.vnd(p['cost'])}, money in {p['disb_days']} days" + (", in time for the payment date." if p["on_time"] else ", later than the payment date."))
    nxt = next((o for o in rec["ranked"] if o["code"] != p["code"]), None)
    if nxt:
        s += f" Next is {fmt.lc(nxt['name'])}{'' if nxt['provider'] in nxt['name'] else ' from ' + nxt['provider']}: covers {fmt.pct(nxt['coverage'], 0)}, costs {fmt.vnd(nxt['cost'])}, money in {nxt['disb_days']} days."
    return s


def plan_steps(r):
    """The cheapest plan as a short to-do list; repayments on the same day are one line."""
    gp, rows = r["gap_plan"], []
    if not gp or not gp["worth_it"]:
        return rows
    for s in gp["steps"]:
        text = soft(s["action"])
        if s["needs_confirm"]:
            rows.append({"when": "Before " + _dm(gp["fallback"]["decide_by"]), "text": text, "amount": s["amount"]})
        elif text.startswith("Repay principal"):
            src = text.split(" from ", 1)[-1]
            if rows and rows[-1].get("pay") == s["date"]:
                rows[-1]["amount"] += s["amount"]
            else:
                rows.append({"when": _dm(s["date"]), "text": "Repay in full from " + src, "amount": s["amount"], "pay": s["date"]})
        else:
            rows.append({"when": _dm(s["date"]), "text": re.sub(r"^Draw: ", "Use ", text), "amount": s["amount"]})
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
        rows = rows[:top - 1] + [{"name": f"{len(rest)} other buyers", "total": sum(x["total"] for x in rest), "late": sum(x["late"] for x in rest)}]
    m = max((x["total"] for x in rows), default=1) or 1
    return [{**x, "w_late": x["late"] / m * 100, "w_rest": (x["total"] - x["late"]) / m * 100} for x in rows]


def tiles(r):
    """Decision summary: four figures that answer how much, from when, with the buffer, for how long. 'key' is the traced fact."""
    pos, rec = r["forecast"], r["recommendation"]
    if not pos["need"]:
        return []
    k = pos["first_negative_week"] or pos["first_below_buffer_week"]
    s, e = week_dates(k)
    out = [{"label": "Actual shortfall", "key": "factual_deficit", "sub": "Excludes the safety buffer" if pos["factual_deficit"] else "Never negative, only below the safety buffer", "tone": "bad" if pos["factual_deficit"] else "warn"},
           {"label": "Shortfall starts" if pos["first_negative_week"] else "Below safety buffer from", "key": "first_negative_week" if pos["first_negative_week"] else "first_below_buffer_week",
            "sub": f"{s:%d/%m} – {e:%d/%m/%Y}", "tone": "bad" if k <= 4 else "warn"},
           {"label": "Need (incl. buffer)", "key": "need", "sub": f"Safety buffer {fmt.vnd(pos['buffer'])}", "tone": ""}]
    if rec["lending"]:
        out.append({"label": "Financing period", "key": "rec_days", "sub": "Until " + fmt.d(rec["plan"]["repayment_date"]) if rec["plan"].get("repayment_date") else "Until the balance recovers", "tone": ""})
    else:
        out.append({"label": "Time short", "key": "weeks_below_buffer", "sub": f"Balance recovers in week {pos['recovery_week']}" if pos["recovery_week"] else "No recovery within 26 weeks",
                    "tone": "" if pos["recovery_week"] else "bad"})
    return out


ROWS = [("kind", "Type"), ("amount", "Amount available"), ("coverage", "Covers need"), ("cost", "Total cost"), ("speed", "Money in"),
        ("tenor", "Tenor used / max"), ("collateral", "Collateral"), ("eligibility", "Eligibility"), ("docs", "Missing documents"),
        ("risk", "Main risk"), ("score", "Ranking score")]


def _cell(text, tone="", tip=""):
    return {"text": text, "tone": tone, "tip": tip}


def _blocked_col(o, rec, tag, reason):
    """A product the customer does not qualify for: the engine sizes and prices only eligible products, so amount, cover and cost stay blank."""
    blank = _cell("–")
    return {"key": o["code"], "name": o["name"], "provider": "VPBank" if o["vpbank"] else o["provider"], "tag": tag, "tone": "", "vpbank": o["vpbank"], "cells": {
        "kind": _cell("Loan"), "amount": blank, "coverage": blank, "cost": blank, "speed": blank,
        "tenor": _cell(f"Maximum {o['tenor_max']} days"), "collateral": _cell(collateral_req(o["collateral"])),
        "eligibility": _cell("Not eligible: " + (reason or "conditions not met"), "bad"), "docs": blank, "risk": blank, "score": _cell("Not ranked")}}


def _product_col(o, rec, tag, tone=""):
    late = o.get("deadline_status") == "het_kip" or not o.get("on_time", True)
    miss = o.get("missing_docs") or []
    elig = "Eligible" + (f", {fmt.count(len(miss), 'document')} missing" if miss else "")
    if late:
        elig = "Eligible, but too late for the payment date"
    return {"key": o["code"], "name": o["name"], "provider": "VPBank" if o["vpbank"] else o["provider"], "tag": tag, "tone": tone, "vpbank": o["vpbank"], "cells": {
        "kind": _cell("Loan" if o.get("type") == "credit" else o.get("group_label", "Loan")),
        "amount": _cell(fmt.vnd(o["amount"])),
        "coverage": _cell(fmt.pct(o["coverage"], 0), "ok" if o["coverage"] >= 0.999 else ("warn" if o["coverage"] >= 0.45 else "bad")),
        "cost": _cell(fmt.vnd(o["cost"]), "", f"{fmt.vnd(o['amount'])} × ({fmt.pct(o['rate'], 2)} × {o['days_of_use']}/365 + fee {fmt.pct(o['fee'], 2)})"),
        "speed": _cell(f"{o['disb_days']} days", "bad" if late else "ok", f"Submit by {fmt.d(o.get('on_time_by') or o['submit_by'])}" if o.get("submit_by") else ""),
        "tenor": _cell(f"{o['days_of_use']} / {o['tenor_max']} days", "bad" if o["days_of_use"] > o["tenor_max"] else ""),
        "collateral": _cell(collateral_req(o["collateral"])),
        "eligibility": _cell(elig, "bad" if late else ("warn" if miss else "ok")),
        "docs": _cell("; ".join(miss) if miss else "Complete"),
        "risk": _cell(("Balance turns negative again after repayment. " if (o.get("after") or {}).get("reshort") else "") + o["risk"], "bad" if (o.get("after") or {}).get("reshort") else ""),
        "score": _cell(_pt(o.get("score")) if rec["lending"] else "Not ranked"),
    }}


def _pt(x):
    return "–" if x is None else f"{x:.1f}"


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
        tag = "Proposed" if top else (f"Rank {o.get('rank')}" if rec["lending"] else "Eligible, not advised")
        cols.append(_product_col(o, rec, tag, "go" if top else ""))
    a = rec.get("vpbank_alt")
    if a and a.get("product") and not any(c["key"] == a["product"].get("code") for c in cols):
        full = next((o for o in r["options"]["products"] if o["code"] == a["product"].get("code")), None)
        if a["status"] == "eligible" and full:
            cols.append(_product_col(full, rec, "Closest VPBank"))
        elif full:
            reason = a.get("blocking") or "; ".join(f"Condition {x['condition']}: {x['reason']}" for x in full.get("violations", []))
            tag = "Closest VPBank, not eligible"
            if full.get("amount") is None:
                col = _blocked_col(full, rec, tag, reason)
            else:  # meets the conditions but cannot be ranked (amount below the minimum, loss-making contract...)
                col = _product_col(full, rec, tag)
                col["cells"]["eligibility"] = _cell("Not eligible: " + (reason or "conditions not met"), "bad")
                col["cells"]["score"] = _cell("Not ranked")
            cols.append(col)
    ncs = [o for o in r["options"]["non_credit"] if o.get("amount")]
    if ncs:
        o = max(ncs, key=lambda x: x["amount"])
        cols.append({"key": o["code"], "name": o["name"], "provider": "No loan", "tag": "Non-credit", "tone": "", "vpbank": False, "cells": {
            "kind": _cell(o["group_label"]), "amount": _cell(fmt.vnd(o["amount"])),
            "coverage": _cell(fmt.pct(o["coverage"], 0), "ok" if o["coverage"] >= 0.999 else "warn"),
            "cost": _cell("No interest" if not o["cost"] else fmt.vnd(o["cost"]), "ok"), "speed": _cell("Once the other side agrees"),
            "tenor": _cell("–"), "collateral": _cell("Not needed"), "eligibility": _cell("Conditional: " + fmt.lc(o["certainty"]), "warn"),
            "docs": _cell(o.get("docs_note") or "–"), "risk": _cell(o["risk"]), "score": _cell("Not ranked")}})
    big = insight._big_bill(r)
    s, _ = week_dates(pos["first_negative_week"] or pos["first_below_buffer_week"])
    consequence = (f"Short by {fmt.vnd(pos['factual_deficit'])} from {s:%d/%m}" + (f": cannot pay {big['ncc']} {fmt.vnd(big['con_lai'])} due {fmt.d(big['han'])}" if big else "")
                   if pos["factual_deficit"] else f"Balance below the safety buffer from {s:%d/%m}, no cushion for unexpected costs")
    if not rec["lending"]:
        consequence = "No new debt. " + {"co_cau": "Operating losses still need cutting, or the balance keeps falling",
                                                     "tra_no_chua_ro": "Existing debt still needs handling and a repayment source"}.get(insight.nature(r)["kind"], consequence)
    cols.append({"key": "none", "name": "No loan and no other action" if rec["lending"] else "No loan; take the actions under Recommendation", "provider": "",
                 "tag": "Proposed" if not rec["lending"] else "Baseline", "tone": "go" if not rec["lending"] else "", "vpbank": False, "cells": {
                     "kind": _cell("No loan"), "amount": _cell("0"), "coverage": _cell("0%", "bad" if rec["lending"] else ""), "cost": _cell("No interest"),
                     "speed": _cell("–"), "tenor": _cell("–"), "collateral": _cell("Not needed"), "eligibility": _cell("–"), "docs": _cell("Not needed"),
                     "risk": _cell(consequence, "bad" if rec["lending"] else "warn"), "score": _cell("–")}})
    return {"rows": ROWS, "cols": cols, "why": ranking_why(r)}


def ranking_why(r):
    """Why the first product beats the second: the four sub-scores with their weights, and what would change the order."""
    rec = r["recommendation"]
    if not rec["lending"] or len(rec["ranked"]) < 2:
        return None
    a, b = rec["plan"], next(o for o in rec["ranked"] if o["code"] != rec["plan"]["code"])
    w = P("weights_urgent") if a["score_parts"]["weights"] == "urgent" else P("weights_normal")
    names = {"coverage": "Covers need", "cost": "Cost", "timeliness": "On time for payment date", "tenor": "Tenor matches repayment source"}
    rows = [{"name": names[k], "weight": fmt.pct(w[k], 0), "a": _pt(a["score_parts"][k] * 100), "b": _pt(b["score_parts"][k] * 100),
             "lead": "a" if a["score_parts"][k] > b["score_parts"][k] + 1e-9 else ("b" if b["score_parts"][k] > a["score_parts"][k] + 1e-9 else "")} for k in names]
    diff = []
    if b["cost"] > a["cost"]:
        diff.append(f"{fmt.vnd(b['cost'] - a['cost'])} more expensive")
    elif b["cost"] < a["cost"]:
        diff.append(f"{fmt.vnd(a['cost'] - b['cost'])} cheaper")
    if b["disb_days"] != a["disb_days"]:
        diff.append(f"{abs(b['disb_days'] - a['disb_days'])} days {'faster' if b['disb_days'] < a['disb_days'] else 'slower'}")
    if abs(b["coverage"] - a["coverage"]) > 0.005:
        diff.append(f"covers {fmt.pct(b['coverage'], 0)} instead of {fmt.pct(a['coverage'], 0)}")
    better = []
    alt = rec.get("vpbank_alt") or {}
    if b["vpbank"] and alt.get("what_would_make_it_better"):
        better = alt["what_would_make_it_better"]
    else:
        if b["cost"] > a["cost"] and b["amount"]:
            better.append(f"the cost of {fmt.lc(b['name'])} fell by another {fmt.vnd(b['cost'] - a['cost'])}")
        if b["disb_days"] < a["disb_days"]:
            better.append(f"the application could only be submitted after {fmt.d(a.get('on_time_by') or a['submit_by'])}, when the top option can no longer pay out by the payment date")
        if a.get("uses_collateral") and not b.get("uses_collateral"):
            better.append("the customer did not want to pledge assets")
    return {"a": a["name"], "b": b["name"], "sa": _pt(a["score"]), "sb": _pt(b["score"]), "rows": rows, "diff": ", ".join(diff), "better": better,
            "weights": a["score_parts"]["weights"]}


def explain_change(base, new, stress):
    """What the RM's assumption changed, in sentences: the gap, the need, the product, and whether the tenor still fits."""
    pb, pn, rb, rn = base["forecast"], new["forecast"], base["recommendation"], new["recommendation"]
    said = []
    parts = []
    if stress.get("delay_days"):
        parts.append(f"buyers pay {stress['delay_days']} days late")
    if stress.get("revenue_drop"):
        parts.append(f"receipts down {fmt.pct(stress['revenue_drop'], 0)}")
    if "buffer" in stress:
        parts.append(f"safety buffer {fmt.vnd(stress['buffer'])}")
    head = "With " + ", ".join(parts) + ":" if parts else "Base case:"

    def wk(p):
        return p["first_negative_week"] or p["first_below_buffer_week"]
    a, b = wk(pb), wk(pn)
    if b and a and b != a:
        said.append(f"the shortfall starts {fmt.count(abs(a - b), 'week')} {'earlier' if b < a else 'later'} (week {a} to week {b})")
    elif b and not a:
        said.append(f"a shortfall appears from week {b}")
    elif a and not b:
        said.append("no shortfall any more")
    if pn["weeks_negative"] != pb["weeks_negative"]:
        said.append(f"negative weeks go from {pb['weeks_negative']} to {pn['weeks_negative']}")
    if pn["need"] != pb["need"]:
        said.append(f"the need {'rises' if pn['need'] > pb['need'] else 'falls'} by {fmt.vnd(abs(pn['need'] - pb['need']))} to {fmt.vnd(pn['need'])}")
    if rn["decision"] != rb["decision"]:
        said.append(f"the recommendation changes from “{fmt.lc(rb['label'])}” to “{fmt.lc(rn['label'])}”")
    elif rn["lending"] and rb["lending"] and rn["plan"]["code"] != rb["plan"]["code"]:
        said.append(f"the top product changes to {fmt.lc(rn['plan']['name'])}")
    if rn["lending"] and rb["lending"]:
        dc = rn["plan"]["cost"] - rb["plan"]["cost"]
        if abs(dc) >= 1e6:
            said.append(f"the cost {'rises' if dc > 0 else 'falls'} by {fmt.vnd(abs(dc))}")
    warn = []
    if rn["lending"]:
        p = rn["plan"]
        if p["days_of_use"] > p["tenor_max"]:
            warn.append(f"The tenor no longer fits: funds needed for {p['days_of_use']} days, the product allows {p['tenor_max']} days.")
        if rb["lending"] and p.get("repayment_date") and rb["plan"].get("repayment_date") and p["repayment_date"] > rb["plan"]["repayment_date"]:
            warn.append(f"The repayment source arrives later: {fmt.d(p['repayment_date'])} instead of {fmt.d(rb['plan']['repayment_date'])}.")
        if (p.get("after") or {}).get("reshort"):
            warn.append("After repayment the balance turns negative again: the loan ends before enough money comes in.")
        if p.get("deadline_status") == "het_kip":
            warn.append("Too late to disburse before the money is needed.")
    elif rb["lending"]:
        warn.append(f"Under this assumption the recommendation becomes “{rn['label']}”: a short-term loan no longer fits, so do not submit it as in the base case.")
    if not parts:
        return {"text": "No changes yet: move a slider to see how the shortfall, the need and the recommendation change.", "warn": []}
    text = head + " " + ("; ".join(said) + "." if said else "the result is the same as the base case.")
    return {"text": text[:1].upper() + text[1:], "warn": warn}


def sens_chart(base, new):
    """Scenario line against the saved base line, for the scenario panel."""
    d = story.balance(new)
    same = [w["B"] for w in base["forecast"]["weeks"]] == d["now"]
    return {**d, "after": None, "plan": None if same else [w["B"] for w in base["forecast"]["weeks"]], "events": [],
            "names": {"now": "With your changes" if not same else "Base case", "plan": "Base case"}}


def sens_rows(base, new):
    """Base against scenario, the figures the RM needs to judge the sensitivity."""
    def pick(r):
        p, rec = r["forecast"], r["recommendation"]
        k = p["first_negative_week"] or p["first_below_buffer_week"]
        plan = rec["plan"] if rec["lending"] else None
        return [("Shortfall starts", f"Week {k}" if k else "No shortfall"), ("Negative weeks", f"{p['weeks_negative']}/26"),
                ("Actual shortfall", fmt.vnd(p["factual_deficit"])), ("Safety buffer", fmt.vnd(p["buffer"])), ("Need (incl. buffer)", fmt.vnd(p["need"])),
                ("Recommendation", rec["label"]), ("Plan, cost", f"{plan['name']}, {fmt.vnd(plan['cost'])}" if plan else "No loan"),
                ("Repayment source arrives", fmt.d(plan["repayment_date"]) if plan and plan.get("repayment_date") else "–"),
                ("Back above safety buffer", f"Week {p['recovery_week']}" if p["recovery_week"] else "Not within 26 weeks")]
    a, b = pick(base), pick(new)
    return [{"label": x[0], "base": x[1], "new": y[1], "diff": x[1] != y[1]} for x, y in zip(a, b)]


FIT = {"full": "Covers all", "part": "Covers part", "blocked": "Not eligible", "nc": "Not a loan", "none": "Baseline"}


def when(o):
    """Filing dates of one product, the date that gets the money in on the payment day first.
    submit_by counts the days the customer can bridge alone, so on its own it reads later than the payment date."""
    if not o or not o.get("submit_by"):
        return None
    if o.get("deadline_status") == "het_kip":
        return {"head": "Too late", "sub": f"Needs {o['disb_days']} days to disburse", "tone": "bad"}
    if o.get("on_time_by"):
        late = o["submit_by"] != o["on_time_by"] and o.get("bridge_days")
        return {"head": f"Submit by {_dm(o['on_time_by'])}", "tone": "ok",
                "sub": f"At the latest {_dm(o['submit_by'])} if the customer can cover {o['bridge_days']} days itself" if late else f"Money in {o['disb_days']} days"}
    return {"head": f"Submit by {_dm(o['submit_by'])}", "tone": "warn",
            "sub": f"Even if submitted today, the money arrives after the payment date; the customer must cover {fmt.count(o.get('bridge_days') or 0, 'day')} itself"}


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
    more = [_product_col(o, rec, f"Rank {o.get('rank')}" if rec["lending"] else "Eligible, not advised") for o in rec["ranked"][3:]]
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
        out.append({**c, "opt": o if o and o.get("amount") is not None else None, "fit": fit, "fit_label": FIT[fit], "when": when(o) if o and rec["lending"] else None})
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
BUYER = {"dai_ly_sme": "SME dealer", "sieu_thi": "Supermarket chain", "nha_nhap_khau": "Importer", "doanh_nghiep_fdi": "FDI company",
         "nha_may": "Factory", "san_tmdt": "E-commerce marketplace"}
ACCOUNT = {"thanh_toan": "Current account", "thanh_toan_ngoai_te": "Foreign currency account"}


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
    return {"buyers": _fold(list(by.values()), top, "{} other buyers"), "buyer_count": len(by),
            "suppliers": _fold(list(sup.values()), top, "{} other suppliers"), "supplier_count": len(sup)}


def stage(state, options):
    """Where the case stands in the five-step advisory workflow, and what the RM does next.
    1 consent -> 2 AI analysis -> 3 draft recommendation -> 4 RM review -> 5 approved advisory."""
    c, rv, dr = state.get("consent") or {}, state.get("review"), state.get("draft")
    ok = bool(rv and rv["status"] == "approved")
    steps = [{"name": "Consent to CIC check and data use", "done": bool(c), "note": f"{c.get('by')}, {fmt.d(c['ts'])}" if c else "Not yet"},
             {"name": "AI analysis, forecast, evaluation", "done": True, "note": "The engine recalculates every time the case opens"},
             {"name": "Draft recommendation", "done": True,
              "note": (f"RM edited {fmt.count(len(dr.get('edits') or {}), 'section')} at {dr['ts'][11:16]} {fmt.d(dr['ts'])}" + (", figures changed since" if dr.get("changed") else ""))
              if dr and dr.get("edits") else "Written by the system, with data sources, reasons and risks"},
             {"name": "RM review and decision", "done": bool(rv), "bad": bool(rv and rv["status"] == "flagged"),
              "note": (f"{rv['by']}, {fmt.d(rv['ts'])}" if ok else (options["reason"].get(rv["reason"], rv["reason"]) if rv else "Waiting: edit, recalculate, approve or flag"))},
             {"name": "Approved advice, visible to the customer", "done": ok, "note": "The customer views it by link" if ok else "Locked until an RM approves"}]
    current = next((i for i, x in enumerate(steps) if not x["done"]), len(steps) - 1)
    if rv and rv["status"] == "flagged":
        current = 3
    for i, x in enumerate(steps):
        x["current"] = i == current and not ok
    if ok:
        return {"code": "approved", "label": "Approved", "steps": steps, "at": 5, "next": "Send the customer page link to the customer."}
    if rv:
        return {"code": "flagged", "label": "Flagged", "steps": steps, "at": 4,
                "next": options["step"].get(rv["next_step"], rv["next_step"]) + "." + (" The figures have changed since it was flagged; please review again." if rv.get("changed") else "")}
    return {"code": "draft" if dr and dr.get("edits") else "open", "label": "RM editing draft" if dr and dr.get("edits") else "Awaiting RM review", "steps": steps, "at": 4,
            "next": "Verify the open points, edit the content if needed, then approve or flag."}


def sources(r, accounts, state):
    """Each block of data with its date, so the analyst knows how fresh it is and what is estimated."""
    an = r["analysis"]
    months = an["pnl"]["months"]
    stm = max((a["ngay_sao_ke"] for a in accounts), default=None)
    c = state.get("consent") or {}
    rows = [("Company and loan application", f"Evaluated on {fmt.d(r['as_of'] or P('evaluation_date'))}"),
            ("Bank statements", f"12 months, to {fmt.d(stm)}" if stm else None),
            ("Monthly results", f"{months[0]['thang'][5:]}/{months[0]['thang'][:4]} to {months[-1]['thang'][5:]}/{months[-1]['thang'][:4]}" if months else None),
            ("Receivables and payables ledger", f"{len(an['receivables']['items'])} open sales invoices, {len(an['payables']['items'])} open purchase invoices"),
            ("CIC (simulated)", f"Consent since {fmt.d(c['ts'])}" if c else None),
            ("26-week cash flow forecast", "Expected weekly receipts and payments")]
    missing = ["Ownership structure, shareholders", "Management, legal representative"]
    if an["cross_check"].get("assumption"):
        missing.append("Inventory: days of inventory are an assumption")
    return {"rows": [{"name": n, "note": t} for n, t in rows], "missing": missing}


def documents(r):
    rows = [{"name": d["name"].replace(" / ", " or "), "code": d["status"] if d["status"] == "co_san" else ("fetch" if d["fetch"] else d["status"]),
             "label": {"co_san": "On file", "can_bo_sung": "Needs update", "thieu": "Customer to submit"}[d["status"]] if not (d["status"] != "co_san" and d["fetch"]) else "Bank retrieves it"}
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
