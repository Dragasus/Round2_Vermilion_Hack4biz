"""What RMs decided, given back to them (second workshop: the system should learn from RM decisions).

Every decision stores structured feedback (wcf/review.py, submit): did the RM keep the engine's proposal,
what changed, why (a code from config/review_options.json), under which rules version. This module reads only
those fields, never the free-text notes, and gives them back in two places:

  weekly()   the table on /flags: decisions per week, share kept as proposed, most frequent reasons.
             For the manager (is the advice trusted?) and the policy owner (which rule keeps being overridden?).
  similar()  one line in the assistant when a case is open: what RMs did with cases of the same industry and the
             same proposal, under the rules in force now. Reference only: it never changes the ranking or the advice,
             is shown with counts (not as an answer) and only from MIN_SIMILAR decisions up, so one RM's choice
             does not steer the next one.

Demo data: demo/feedback_seed.jsonl holds synthetic decisions (scripts/seed_feedback.py), marked "synthetic" and
labelled as sample data wherever they are counted. WCF_FEEDBACK_SEED=0 leaves them out.
"""
import json
import os
from collections import Counter
from datetime import date, datetime, timedelta
from functools import lru_cache

from .fmt import count, lc
from . import audit
from .data import repo
from .params import ROOT
from .privacy import alias

SEED = ROOT / "demo" / "feedback_seed.jsonl"
MIN_SIMILAR = 3


def use_seed():
    return os.environ.get("WCF_FEEDBACK_SEED", "1") != "0" and SEED.exists()


@lru_cache(maxsize=1)
def _seed_rows():
    if not SEED.exists():
        return ()
    return tuple(json.loads(line) for line in SEED.read_text(encoding="utf-8").splitlines() if line.strip())


@lru_cache(maxsize=1)
def _industry():
    c = repo().cases
    return dict(zip(c.sme_id, c.nganh))


def rows(include_seed=None):
    """Every decision with its industry, oldest first. Live decisions come from the workflow state."""
    include_seed = use_seed() if include_seed is None else include_seed
    ind = _industry()
    out = [{**d, "sme_id": sid, "synthetic": False} for sid, d in audit.all_decisions()]
    if include_seed:
        out += [dict(d) for d in _seed_rows()]
    for d in out:
        d["nganh"] = ind.get(d["sme_id"], "")
        d["alias"] = alias(d["sme_id"])
        d["kind"] = "flagged" if d["status"] == "flagged" else ("kept" if d.get("agreed") else "adjusted")
    return sorted(out, key=lambda d: d["ts"])


def _monday(ts):
    d = datetime.fromisoformat(ts[:19]).date()
    return d - timedelta(days=d.weekday())


def _top(counter, labels):
    if not counter:
        return None
    code, n = counter.most_common(1)[0]
    return {"code": code, "label": labels.get(code, code), "count": n}


def weekly(include_seed=None):
    """Decisions per week (Monday to Sunday), newest week first, plus totals and the reasons overall."""
    from .review import options
    o = options()
    all_rows = rows(include_seed)
    weeks = {}
    for d in all_rows:
        weeks.setdefault(_monday(d["ts"]), []).append(d)
    table = []
    for monday in sorted(weeks, reverse=True):
        ws = weeks[monday]
        k = Counter(d["kind"] for d in ws)
        decided = k["kept"] + k["adjusted"]
        table.append({"start": monday.isoformat(), "end": (monday + timedelta(days=6)).isoformat(), "decisions": len(ws),
                      "kept": k["kept"], "adjusted": k["adjusted"], "flagged": k["flagged"],
                      "kept_share": round(k["kept"] / len(ws), 3) if ws else None,
                      "approved_kept_share": round(k["kept"] / decided, 3) if decided else None,
                      "top_adjust": _top(Counter(d["adjust_reason"] for d in ws if d["kind"] == "adjusted" and d.get("adjust_reason")), o["adjust"]),
                      "top_flag": _top(Counter(d["flag_reason"] for d in ws if d["kind"] == "flagged" and d.get("flag_reason")), o["reason"]),
                      "synthetic": sum(d["synthetic"] for d in ws)})
    k = Counter(d["kind"] for d in all_rows)
    adjust = Counter(d["adjust_reason"] for d in all_rows if d["kind"] == "adjusted" and d.get("adjust_reason"))
    flag = Counter(d["flag_reason"] for d in all_rows if d["kind"] == "flagged" and d.get("flag_reason"))
    # which proposal is changed most often: the rule to look at first
    by_proposal = Counter((d.get("engine") or {}).get("label") for d in all_rows if d["kind"] != "kept" and d.get("engine"))
    return {"weeks": table, "total": len(all_rows), "kept": k["kept"], "adjusted": k["adjusted"], "flagged": k["flagged"],
            "kept_share": round(k["kept"] / len(all_rows), 3) if all_rows else None,
            "adjust_reasons": [{"code": c, "label": o["adjust"].get(c, c), "count": n} for c, n in adjust.most_common()],
            "flag_reasons": [{"code": c, "label": o["reason"].get(c, c), "count": n} for c, n in flag.most_common()],
            "most_changed": [{"label": lab, "count": n} for lab, n in by_proposal.most_common(3) if lab],
            "synthetic": sum(d["synthetic"] for d in all_rows), "seed_on": use_seed() if include_seed is None else include_seed}


def similar(result, include_seed=None):
    """Past decisions on cases like this one: same industry and same proposal, under the rules in force now.

    Returns None below MIN_SIMILAR decisions. Never used by the engine or put in the model's prompt."""
    from .review import options, plan_of, rules_version
    o = options()
    sid = result["sme_id"]
    ind = _industry().get(sid, "")
    plan = plan_of(result)
    now = rules_version()
    # live decisions count only under the rules in force now; sample data is generated for the demo and always shown as such
    pool = [d for d in rows(include_seed) if d["sme_id"] != sid and d.get("engine") and (d["synthetic"] or d.get("rules") == now)]
    same = [d for d in pool if d["nganh"] == ind and d["engine"].get("decision") == plan["decision"]]
    basis = "in " + ind + " with the same proposal (" + lc(plan["label"]) + ")"
    if len(same) < MIN_SIMILAR:  # widen to the same proposal in any industry
        same = [d for d in pool if d["engine"].get("decision") == plan["decision"]]
        basis = "with the same proposal (" + lc(plan["label"]) + ", all industries)"
    if len(same) < MIN_SIMILAR:
        return None
    k = Counter(d["kind"] for d in same)
    adjust = Counter(d["adjust_reason"] for d in same if d["kind"] == "adjusted" and d.get("adjust_reason"))
    flag = Counter(d["flag_reason"] for d in same if d["kind"] == "flagged" and d.get("flag_reason"))
    parts = [f"kept the proposal in {k['kept']}"]
    if k["adjusted"]:
        r = adjust.most_common(1)[0] if adjust else None
        parts.append(f"adjusted it in {k['adjusted']}" + (f" (most often: {lc(o['adjust'].get(r[0], r[0]).split(' (')[0])}, {r[1]})" if r else ""))
    if k["flagged"]:
        r = flag.most_common(1)[0] if flag else None
        parts.append(f"flagged {k['flagged']}" + (f" (most often: {lc(o['reason'].get(r[0], r[0]))}, {r[1]})" if r else ""))
    synthetic = sum(d["synthetic"] for d in same)
    return {"basis": basis, "count": len(same), "kept": k["kept"], "adjusted": k["adjusted"], "flagged": k["flagged"],
            "top_adjust": adjust.most_common(1)[0][0] if adjust else None, "top_flag": flag.most_common(1)[0][0] if flag else None,
            "synthetic": synthetic,
            "text": f"Of {len(same)} cases {basis}, RMs " + ", ".join(parts) + ".",
            "note": "For reference only. It does not change the recommendation, and every case still needs your own review."
                    + (f" Includes {count(synthetic, 'sample decision')} (synthetic data)." if synthetic else "")}


def weeks_back(n, end=None):
    """Mondays of the last n weeks up to `end` (default today), oldest first: used by the seed script."""
    end = end or date.today()
    monday = end - timedelta(days=end.weekday())
    return [monday - timedelta(weeks=i) for i in range(n - 1, -1, -1)]
