"""Cash Gap Closing Plan: the cheapest mix of supplier extension, existing limit and ONE new
product that keeps B(k) at or above the safety buffer in every week after the first drawdown.

Method: enumerate the few realistic mixes (extension of 0 / 15 / 30 days on the largest bill or
on all bills in the shortage window; with or without the existing limit; each eligible product),
re-run the forecast for each, drop mixes that arrive late or leave the balance below the buffer,
and keep the lowest total cost. The search space is small, so it is exhaustive, not heuristic.
A supplier extension is never assumed to be agreed: it is marked 'needs confirmation' and the plan
carries a fallback (the single product) with the last date to switch to it.
"""
from datetime import timedelta

from .evaluate import _date, evaluate_products, timing
from .fmt import num
from .forecast import cash_position, simulate_financing, week_dates, week_of
from .params import P
from .recommend import rank

# products repaid by one named receivable, order or harvest: their repayment date cannot be moved
INVOICE_BOUND = ("khoan_phai_thu", "chuoi_cung_ung", "don_hang", "chung_tu_xuat", "san_tmdt", "nong_san")


def _variants(analysis, pos, tm):
    """Supplier-extension candidates as (bills, days); the first one is 'no extension'."""
    first, low = pos["first_below_buffer_week"] or 1, pos["min_week"]
    bills = []
    for it in analysis["payables"]["items"]:
        d = _date(it["han"])
        if d and d >= tm["as_of"] and first <= week_of(d) <= low:
            bills.append({**it, "due": d})
    bills.sort(key=lambda b: -b["con_lai"])
    out = [([], 0)]
    for days in P("plan_extension_days"):
        if bills:
            out.append((bills[:1], days))
        if len(bills) > 1:
            out.append((bills, days))
    return out


def _cost(row, amount, days):
    return amount * (row["rate"] * days / 365 + row["fee"])


def _fit(pos, start, parts):
    """Repayment dates for the mix. General lines wait until the balance can absorb principal + cost."""
    total = sum(a for _, a in parts)
    out = []
    for row, amount in parts:
        end = row["repayment_date"]
        days = max(P("min_days_of_use"), (end - start).days)
        if row["source_type"] not in INVOICE_BOUND:
            for w in pos["weeks"]:
                s, _ = week_dates(w["tuan"])
                if s < end:
                    continue
                days = max(P("min_days_of_use"), (s - start).days)
                # B(k) excludes the plan, so the drawn cash is already available to repay itself
                if w["B"] >= pos["buffer"] + sum(_cost(r, a, days) for r, a in parts) and total:
                    end = s
                    break
        if days > row["tenor_max"]:
            return None
        out.append({"row": row, "amount": amount, "repay": end, "days": days, "cost": _cost(row, amount, days)})
    return out


def _mixes(ranked, need):
    """Each eligible product alone, and the existing limit plus each other product."""
    def cap(r):
        return r["capacity"] if r["capacity"] is not None else need
    out = [[(r, float(need))] for r in ranked if cap(r) >= need]
    lim = next((r for r in ranked if r["source_type"] == "han_muc_hien_huu"), None)
    if lim and lim["amount"] < need:
        rest = need - lim["amount"]
        out += [[(lim, lim["amount"]), (r, rest)] for r in ranked
                if r is not lim and cap(r) >= rest and rest >= P("min_ticket_vnd")]
    return out


def _steps(best):
    steps = []
    for b in best["bills"]:
        new = b["due"] + timedelta(days=best["days"])
        steps.append({"date": b["due"], "week": week_of(b["due"]), "kind": "supplier", "needs_confirm": True, "amount": b["con_lai"], "cost": 0.0,
                      "action": f"Ask {b['ncc']} to move invoice {b['id']} from {b['due']:%d/%m} to {new:%d/%m/%Y} ({best['days']} days)",
                      "source": f"accounts_payable.bill_id = {b['id']}"})
    start = best["tm"]["needed_by"]
    for p in best["parts"]:
        row = p["row"]
        steps.append({"date": start, "week": week_of(start), "kind": "loan", "needs_confirm": False, "amount": p["amount"], "cost": p["cost"], "code": row["code"],
                      "action": f"Draw: {row['name']}{'' if row['provider'] in row['name'] else ' (' + row['provider'] + ')'}, for {p['days']} days",
                      "source": f"financing_products {row['code']}: {num(p['amount'])} × ({row['rate']:.4f} × {p['days']}/365 + {row['fee']})"})
        steps.append({"date": p["repay"], "week": week_of(p["repay"]), "kind": "repay", "needs_confirm": False, "amount": p["amount"], "cost": None, "code": row["code"],
                      "action": f"Repay principal and costs of {row['code']} from {row['repayment_plain']}", "source": row["repayment_source"]})
    order = {"supplier": 0, "loan": 1, "repay": 2}
    return sorted(steps, key=lambda x: (x["date"], order[x["kind"]]))


def build_plan(repo, case, fc, base_pos, scenario, as_of, prefs, analysis, baseline):
    """baseline = {'code','name','cost','submit_by','start_by'} of the single recommended product."""
    user_moves = list((scenario or {}).get("moves", []))
    pos0 = cash_position(case, fc, scenario)
    tm0 = timing(case, pos0, as_of, base_pos)
    best = None
    for bills, ext in _variants(analysis, pos0, tm0):
        moves = []
        for b in bills:
            new = b["due"] + timedelta(days=ext)
            moves.append({"direction": "outflow", "amount": b["con_lai"], "from_week": week_of(b["due"]), "to_week": week_of(new),
                          "to_date": new.isoformat(), "label": f"Extend {b['id']} by {ext} days"})
        pos = cash_position(case, fc, {"moves": user_moves + moves}) if moves else pos0
        tm = timing(case, pos, as_of, base_pos)
        common = {"bills": bills, "days": ext, "pos": pos, "tm": tm}
        if pos["need"] == 0:
            after = simulate_financing(pos, [], [])
            if after["status"] == "an_toan" and (best is None or best["cost"] > 0):
                best = {"cost": 0.0, "parts": [], "after": after, **common}
            continue
        start = tm["needed_by"]
        ranked = rank(evaluate_products(repo, case, pos, tm, prefs), tm, prefs)
        for mix in _mixes([r for r in ranked if r["on_time"]], pos["need"]):
            parts = _fit(pos, start, mix)
            if not parts:
                continue
            after = simulate_financing(pos, [(week_of(start), p["amount"]) for p in parts],
                                       [(week_of(p["repay"]), p["amount"] + p["cost"]) for p in parts])
            if after["status"] != "an_toan":
                continue
            cost = sum(p["cost"] for p in parts)
            # inside one variant take the cheapest; a longer or wider request to suppliers must earn its place
            margin = P("combo_min_saving_vnd") if best and best["bills"] is not bills else 0
            if best is None or cost < best["cost"] - margin:
                best = {"cost": cost, "parts": parts, "after": after, **common}
    if best is None:
        return None
    saving = baseline["cost"] - best["cost"]
    return {"steps": _steps(best), "total_cost": best["cost"], "financed": sum(p["amount"] for p in best["parts"]), "need_after_moves": best["pos"]["need"],
            "baseline": baseline, "saving": saving, "worth_it": saving >= P("combo_min_saving_vnd"),
            "needs_confirm": bool(best["bills"]), "extension_days": best["days"],
            "supplier_ids": [b["id"] for b in best["bills"]], "codes": [p["row"]["code"] for p in best["parts"]],
            "before": [w["B"] for w in pos0["weeks"]], "after": [w["B"] for w in best["after"]["weeks"]],
            "min_after": best["after"]["min_after"], "buffer": pos0["buffer"],
            "draw_week": week_of(best["tm"]["needed_by"]) if best["parts"] else None,
            "fallback": {"code": baseline["code"], "name": baseline["name"], "decide_by": baseline["start_by"]} if best["bills"] else None}
