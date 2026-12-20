"""The few numbers a reader needs, in reading order: the gap, its cause, the cost, the dates.

Shared by the RM summary and the customer page, so both always show the same figures. Everything is
picked or summed from the engine result; nothing here estimates a new number."""
from datetime import date

from . import fmt


def balance(result):
    """Series for the balance chart."""
    pos, rec, gp = result["forecast"], result["recommendation"], result["gap_plan"]
    return {"starts": [str(w["start"])[:10] for w in pos["weeks"]], "ends": [str(w["end"])[:10] for w in pos["weeks"]],
            "now": [w["B"] for w in pos["weeks"]], "after": [w["B"] for w in rec["after"]["weeks"]] if rec["after"] else None,
            "plan": gp["after"] if gp and gp["worth_it"] else None, "thu": [w["thu"] for w in pos["weeks"]], "chi": [w["chi"] for w in pos["weeks"]],
            "buffer": pos["buffer"], "low": pos["min_week"], "first": pos["first_negative_week"] or pos["first_below_buffer_week"],
            "back": pos["recovery_week"], "short": pos["factual_deficit"] > 0, "events": events(result)}


def events(result):
    """Dated cash events to mark on the RM's chart: the bill that opens the gap and the receipt that repays the loan."""
    from .forecast import week_of
    pos, rec = result["forecast"], result["recommendation"]
    if not pos["need"]:
        return []
    out = []
    g = money_gap(pos, result["analysis"]["payables"]["items"])
    if g["big"]:
        out.append({"week": week_of(g["big"]["due"]), "kind": "out", "label": f"Pay supplier {fmt.vnd(g['big']['amount'])}, {g['big']['due'][8:10]}/{g['big']['due'][5:7]}"})
    p = rec["plan"] if rec["lending"] else None
    if p and p.get("repayment_date"):
        k = week_of(p["repayment_date"])
        if 1 <= k <= len(pos["weeks"]):
            out.append({"week": k, "kind": "in", "label": "Money in, repay " + p["repayment_date"][8:10] + "/" + p["repayment_date"][5:7]})
    return out


def money_gap(pos, payables=()):
    """Money in hand + money coming in, against money going out, up to the lowest week."""
    weeks = pos["weeks"][:pos["min_week"]]
    end = str(weeks[-1]["end"])[:10]
    out = sum(w["chi"] for w in weeks)
    big = max((i for i in payables if str(i["han"])[:10] <= end), key=lambda i: i["con_lai"], default=None)
    if pos["scenario_applied"] or not big or not 0.2 * out <= big["con_lai"] <= out:
        big = None  # only name a bill that really drives the gap
    inflow = sum(w["thu"] for w in weeks)
    return {"end": end, "have": pos["opening_balance"], "in": inflow, "out": out, "funds": pos["opening_balance"] + inflow, "left": pos["min_balance"],
            "big": {"who": big["ncc"], "amount": big["con_lai"], "due": str(big["han"])[:10], "id": big["id"]} if big else None}


def costs(result, late=1):
    """Cost of each way to close the gap, plus what a late payment does to it."""
    rec, gp = result["recommendation"], result["gap_plan"]
    if not rec["lending"]:
        return []
    rows = [{"kind": "loan", "label": "Borrow as proposed", "value": rec["combo"]["cost"] if rec["combo"] else rec["plan"]["cost"]}]
    if gp and gp["worth_it"]:
        rows.insert(0, {"kind": "plan", "label": ("Supplier gives more time" + (", borrow less" if gp["financed"] else "")) if gp["needs_confirm"] else "Split the loan into parts", "value": gp["total_cost"]})
    if not rec["combo"]:
        rows += [{"kind": "late", "label": f"Borrow, but sales money arrives {fmt.count(s['weeks'], 'week')} late", "value": s["cost"]} for s in rec["plan"]["stress"][:late]]
    return rows


def milestones(result):
    """Dates to remember, in time order. Empty when no loan is proposed."""
    rec, as_of = result["recommendation"], str(result["as_of"])[:10]
    if not rec["lending"]:
        return []
    p = rec["plan"]
    rows = [(as_of, "today", "Today (data date)"), (p["on_time_by"] or p["submit_by"], "file", "Application deadline"),
            (result["timing"]["needed_by"], "need", "Money needed by"), (p["repayment_date"], "repay", "Money in, repay")]
    today = date.fromisoformat(as_of)
    out = [{"date": str(d)[:10], "kind": k, "label": t, "days": (date.fromisoformat(str(d)[:10]) - today).days} for d, k, t in rows if d]
    return sorted(out, key=lambda x: (x["date"], x["kind"] != "today"))
