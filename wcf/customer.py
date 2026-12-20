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


# actions and documents as the owner would say them
OWNER_WORDS = {
    "Line up funds to cover the negative balance before": "Find money to cover the shortfall before",
    "Collect overdue receivables": "Collect overdue invoices from your buyers",
    "Authorisation to check CIC": "Authorisation for the bank to view your credit history",
    "Drawdown request with proof of use (supplier invoice or contract)": "Request to draw on your credit line, with a supplier invoice or contract",
    "Buyer's confirmation of the receivable / consent to assignment": "Buyer's confirmation of the amount it owes you, or its consent to transfer that debt to the bank",
    "Anchor buyer's confirmation of supply chain programme membership": "Buyer's confirmation that you are in its supply chain programme",
}


def _plain(s):
    """Bank wording -> the owner's wording."""
    for bank, owner in OWNER_WORDS.items():
        s = s.replace(bank, owner)
    s = re.sub(r"Negotiate (\d+) more days with the supplier", r"Ask the supplier for \1 more days to pay", s).replace(" until operations break even", " to stop making a loss")
    return re.sub(r"(\d\d/\d\d)-(\d\d/\d\d/\d{4})", r"\1 to \2", s.replace(" / ", " or "))


# the product's main risk in the owner's words; the RM page keeps the bank wording
OWNER_RISK = {
    "P-MB-WC": "The bank takes your inventory as security and lends up to 40% of its value. You can still sell the goods if you restock, or pay the sales money into the loan account",
    "P-VCB-OD": "An overdraft charges interest by the day. Every day sales money comes in late costs another day of interest",
    "P-VPB-OD-TSBD": "An overdraft charges interest by the day. Every day sales money comes in late costs another day of interest",
    "P-BIDV-FACT": "If your buyer pays late, you still have to repay the bank on time",
    "P-VPB-FACT": "If your buyer pays late, you still have to repay the bank on time",
    "P-EXIST": "Using up your existing credit line leaves nothing to fall back on for unexpected costs",
    "P-VPB-LIMIT": "Using up your existing credit line leaves nothing to fall back on for unexpected costs",
    "P-BIDV-PO": "If the order is cancelled or delivered late, there is no money from it to repay the loan",
    "P-VPB-PO": "If the order is cancelled or delivered late, there is no money from it to repay the loan",
    "P-TPB-ECOM": "The loan is very short and depends on when the marketplace pays you",
    "P-VPB-ECOM": "The loan is very short and depends on when the marketplace pays you",
    "P-NV-FAST": "This option is expensive; use it only when nothing else arrives in time",
    "P-VPB-GROW": "This option is expensive; use it only when nothing else arrives in time",
    "P-STB-EXP": "Errors in the export documents or a change in the exchange rate can mean less money comes in",
    "P-VPB-EXP": "Errors in the export documents or a change in the exchange rate can mean less money comes in",
    "P-AGR-SEA": "If the harvest fails or crop prices fall, the money coming in may not cover the loan",
    "P-VPB-AGR": "If the harvest fails or crop prices fall, the money coming in may not cover the loan",
    "P-VPB-SCF": "The loan depends on your buyer's programme with the bank",
    "P-CTG-SCF": "The loan depends on your buyer's programme with the bank",
}


def _todo(a):
    if a["viec"].startswith("Review existing debt"):
        return f"Talk to your lending bank about your existing loan: the interest is about {a['so_tien']}"
    return _plain(a["viec"]) + (f": about {a['so_tien']}" if a["so_tien"] else "")


def _opening(ctx, page):
    """Headline and one sentence: when, how deep, until when."""
    t, deficit = ctx["moc_thoi_gian"], _val(ctx, "factual_deficit")
    start, low = t["bat_dau_am_tien"] or t["duoi_muc_an_toan_tu"], t["thap_nhat_vao_tuan_bat_dau"]
    when = "From this week" if page["chart"]["first"] == 1 else f"From {_dm(start)}"
    back = f" The account should have enough money again around {t['hoi_phuc_tu']}." if t["hoi_phuc_tu"] else " The account does not recover within the next 26 weeks."
    if deficit:
        page["headline"] = f"{when}, your account may run short of money"
        page["situation"] = f"The shortfall could reach about {_s(ctx, 'factual_deficit')} in the week from {_dm(low)}." + back
    else:
        page["headline"] = f"{when}, your account will run low"
        page["situation"] = f"It could drop to about {_s(ctx, 'min_balance')} in the week from {_dm(low)}." + back


def _why(ctx):
    t, big = ctx["moc_thoi_gian"], ctx["khoan_chi_lon_nhat"]
    s = (f"Between now and {_dm(t['thap_nhat_den_het'])}, you have to pay about {_s(ctx, 'outflow_to_min')}. "
         f"The money you have, plus what is due to come in, is about {_s(ctx, 'funds_to_min')}.")
    return s + (f" The largest payment is {big['so_tien']} to {_low(big['tra_cho'])}, due {_dm(big['han'])}." if big else "")


def _compare(ctx, d):
    """Two bars that show why borrowing more would not help."""
    if d == "khong_nen_vay_thieu_hut_co_cau" and _val(ctx, "opex_ratio"):
        return {"title": "As a share of sales", "rows": [
            {"label": "Gross profit on sales", "value": _val(ctx, "gross_margin"), "text": _s(ctx, "gross_margin"), "kind": "now"},
            {"label": "Running costs", "value": _val(ctx, "opex_ratio"), "text": _s(ctx, "opex_ratio"), "kind": "gap"}]}
    if d == "can_xac_minh_kha_nang_tra_no" and _val(ctx, "interest_month"):
        e = _val(ctx, "ebitda_month")
        return {"title": "Average per month", "rows": [
            {"label": "Profit before interest" if e >= 0 else "Loss before interest", "value": max(0, e), "text": _s(ctx, "ebitda_month"), "kind": "now"},
            {"label": "Interest to pay", "value": _val(ctx, "interest_month"), "text": _s(ctx, "interest_month"), "kind": "gap"}]}
    return None


def _insights(ctx, page, need):
    """The few numbers to read off the chart, put above it, plus what the proposal changes."""
    c, t = page["chart"], ctx["moc_thoi_gian"]
    neg = sum(v < 0 for v in c["now"])
    if not need:
        return [{"label": "Lowest balance", "value": _s(ctx, "min_balance"), "sub": f"Week from {_dm(t['thap_nhat_vao_tuan_bat_dau'])}", "kind": "ok"},
                {"label": "Weeks short of money", "value": "0 of 26 weeks", "sub": "", "kind": "ok"}], ""
    start, deficit = t["bat_dau_am_tien"] or t["duoi_muc_an_toan_tu"], _val(ctx, "factual_deficit")
    rows = [{"label": "Shortfall starts" if deficit else "Running low from", "value": "This week" if c["first"] == 1 else f"Week from {_dm(start)}", "sub": "", "kind": "gap"},
            {"label": "Largest shortfall" if deficit else "Lowest balance", "value": _s(ctx, "factual_deficit" if deficit else "min_balance"),
             "sub": f"Week from {_dm(t['thap_nhat_vao_tuan_bat_dau'])}", "kind": "gap"},
            {"label": "Weeks short of money", "value": f"{neg} of 26 weeks", "sub": "", "kind": "gap" if neg else ""},
            {"label": "Enough money again from", "value": t["hoi_phuc_tu"] or "Not within 26 weeks", "sub": "", "kind": "ok" if t["hoi_phuc_tu"] else "gap"}]
    after, note = c.get("after"), ""
    if after:
        left = sum(v < 0 for v in after)
        note = ("With the suggested loan, no week runs short; at its lowest the account still holds about " + fmt.vnd(min(after)) + "." if not left
                else f"With the suggested loan, weeks short of money fall from {neg} to {left}.")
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
        page.update(headline="Your account has enough money for the next 26 weeks", situation=f"At its lowest it still holds about {_s(ctx, 'min_balance')}.",
                    advice="No need to borrow", reason="If a large payment is coming that is not in the forecast, tell your relationship manager so it can be recalculated.")
        page["gap"] = None
        page["insights"], page["insight_note"] = _insights(ctx, page, need)
        return page
    _opening(ctx, page)
    page["why"] = _why(ctx)
    page["insights"], page["insight_note"] = _insights(ctx, page, need)
    if not p:
        page.update(advice="No need to borrow yet" if d in ("chua_can_vay_ngay", "khong_vay_dung_dem_ncc") else "Better not to borrow more now", reason=NOT_LENDING_PLAIN.get(d, "Borrowing more is not advised for now."),
                    compare=_compare(ctx, d))
        page["todo"] = [_todo(a) for a in ctx["viec_nen_lam"] if a["loai"] == "lam_ngay"][:3]
        return page
    page["advice"] = f"A short-term loan of about {_s(ctx, 'rec_amount')}"
    if _val(ctx, "uncovered"):
        page["advice_sub"] = f"About {_s(ctx, 'uncovered')} is still not covered. You could use your own money or ask your supplier for more time."
    elif _val(ctx, "factual_deficit") and _val(ctx, "buffer_part") and _val(ctx, "rec_amount") == need:
        page["advice_sub"] = f"Of this, {_s(ctx, 'factual_deficit')} covers the shortfall and {_s(ctx, 'buffer_part')} is a safety margin."
    cost = _s(ctx, "rec_cost") if _val(ctx, "rec_cost") else p["chi_phi"]
    page["facts"] = [{"label": "Type of loan", "value": _plan_name(ctx, p)},
                     {"label": "Amount", "value": _s(ctx, "rec_amount")},
                     {"label": "Indicative interest rate", "value": f"{p['lai_suat_nam']} a year"},
                     {"label": "How long you use the money", "value": p["so_ngay_dung_von"]},
                     {"label": "Estimated total cost", "value": f"About {cost} for the whole loan, interest and fees included"},
                     {"label": "Time to receive the money", "value": f"About {p['giai_ngan']} after you submit a complete application"},
                     {"label": "Repaid from", "value": _cap(_plain(p["nguon_tra_no_de_hieu"]))}]
    page["costs"] = [{**c, "text": fmt.vnd(c["value"]) if c["value"] >= 1 else "No interest or fees"} for c in story.costs(result)]
    page["milestones"] = story.milestones(result)
    page["notes"].append(OWNER_RISK.get(p["ma"], _cap(_plain(p["rui_ro"]).rstrip("."))) + ".")
    if result["recommendation"]["after"]["reshort"]:
        page["notes"].append("After the loan is repaid, the account may run short again. Your relationship manager will discuss how to handle it with you.")
    k = ctx.get("ke_hoach_lap_lo_hong")
    if k and k["cac_buoc"][0]["can_xac_nhan"]:
        free = result["gap_plan"]["total_cost"] < 1
        page["cheaper"] = (("If your supplier gives you more time to pay, you may not need a loan" if free else "If your supplier gives you more time to pay, you borrow less")
                           + f" and save about {k['tiet_kiem']}." + (f" Ask before {_dm(k['hoi_xong_truoc'])}." if k["hoi_xong_truoc"] else ""))
        page["todo"].append("Ask your supplier for more time to pay")
    page["todo"] += [f"Prepare: {_low(_plain(m))}" for m in _missing(ctx)] or ["Call your relationship manager to complete the application"]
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
    parts += [f"{c['label']}: {fmt.lc(c['text'])}." for c in page["costs"]] + [page["cheaper"]]
    parts += [f"{m['label']}: {fmt.d(m['date'])}." for m in page["milestones"] if m["kind"] != "today"]
    parts += [s(t) for t in page["todo"]] + page["notes"] + [page.get("rm_note") or ""]
    return "\n".join(x for x in parts if x) + "\n\n" + page["disclaimer"]


def guide_items(page):
    """What the assistant on the customer page can answer: each answer is lines of the approved page, plus where they sit on it."""
    def s(x):
        return x if not x or x.endswith(".") else x + "."
    dates = [f"{m['label']}: {fmt.d(m['date'])}." for m in page["milestones"] if m["kind"] != "today"]
    rows = [("Will my account run short of money?", "c-top", [s(page["headline"]), page["situation"]]),
            ("Why might it run short?", "c-gap", [page["why"]] if page["gap"] else []),
            ("What should I do?", "c-advice", [s(page["advice"]), page["advice_sub"], page["reason"], page.get("rm_note") or ""] + [f"{f['label']}: {f['value']}." for f in page["facts"]]),
            ("How much does it cost?", "c-costs", [f"{c['label']}: {fmt.lc(c['text'])}." for c in page["costs"]] + ([page["cheaper"]] if page["costs"] else [])),
            ("What do I need to do, and when?", "c-todo", dates + [s(t) for t in page["todo"]])]
    return [{"q": q, "at": at, "lines": [x for x in lines if x]} for q, at, lines in rows if any(lines)]
