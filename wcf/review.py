"""The RM's decision: approve, or do not approve and flag the case with a reason and a next step.

Both lists are in config/review_options.json and are stored as codes, so flagged cases can be counted
and sorted later. The web form and the API both use submit()."""
import csv
import hashlib
import io
import json
from collections import Counter
from functools import lru_cache

from . import audit, fmt, insight
from .agent import guard
from .agent.context import build_context
from .customer import customer_page, page_text
from .params import ROOT
from . import pii
from .privacy import alias


class ReviewError(ValueError):
    def __init__(self, issues):
        super().__init__("; ".join(issues))
        self.issues = issues


@lru_cache(maxsize=1)
def options():
    o = json.loads((ROOT / "config" / "review_options.json").read_text(encoding="utf-8"))
    adj = o.get("adjust_reasons") or []
    return {"reasons": o["reasons"], "next_steps": o["next_steps"], "adjust_reasons": adj,
            "reason": {x["code"]: x["label"] for x in o["reasons"]}, "step": {x["code"]: x["label"] for x in o["next_steps"]},
            "adjust": {x["code"]: x["label"] for x in adj}}


def rules_version():
    """Short fingerprint of the rules a decision was made under (parameters + review lists).
    A later change of the rules can then be told apart from a change of mind."""
    h = hashlib.sha256()
    for name in ("parameters.json", "review_options.json", "documents.json"):
        p = ROOT / "config" / name
        if p.exists():
            h.update(p.read_bytes())
    return h.hexdigest()[:10]


def plan_of(result):
    """What the engine proposes, in the terms an RM would change: decision, product(s), amount."""
    rec = result["recommendation"]
    return {"decision": rec["decision"], "label": rec["label"], "product": rec["codes"] if rec["lending"] else None,
            "need": result["forecast"]["need"]}


def differs(base, final):
    return base["decision"] != final["decision"] or base["product"] != final["product"] or abs((base["need"] or 0) - (final["need"] or 0)) >= 1_000_000


# What the RM may rewrite on the customer page before approving. Figures in the new text must still trace to the engine (guard).
EDITABLE = {"situation": "Customer situation", "explain": "Why this proposal", "rm_note": "Message from your relationship manager"}


def originals(page):
    return {"situation": page.get("situation") or "", "explain": page.get("advice_sub") or page.get("reason") or "", "rm_note": page.get("rm_note") or ""}


def apply_edits(page, draft):
    """The customer page with the RM's saved edits, and a record of which parts the RM wrote."""
    edits = (draft or {}).get("edits") or {}
    if not edits:
        return page
    page = dict(page)
    if "situation" in edits:
        page["situation"] = edits["situation"]
    if "explain" in edits:
        page["advice_sub" if page.get("advice_sub") or page.get("tone") == "vay" else "reason"] = edits["explain"]
    if "rm_note" in edits:
        page["rm_note"] = edits["rm_note"]
    page["edited"] = {"fields": sorted(edits), "by": draft.get("by"), "ts": draft.get("ts")}
    return page


def draft_page(result, ctx=None):
    """The page the RM is reviewing: the system's draft plus any saved edits."""
    return apply_edits(customer_page(result, ctx), audit.get_draft(result["sme_id"]))


def save_draft(result, case, fields, reason="", actor=None):
    """Save the RM's edits as a draft. Unchanged fields are dropped; a change needs a reason; the edited page must pass the guard."""
    ctx = build_context(result)
    base = customer_page(result, ctx)
    orig = originals(base)
    edits = {}
    for k in EDITABLE:
        if k not in (fields or {}):
            continue  # a field the caller did not send stays as drafted
        v = " ".join(guard.clean(fields[k]).split())[:600]  # no invisible characters in text the customer will read
        if v != " ".join(orig[k].split()):
            edits[k] = v
    if not edits:
        audit.clear_draft(result["sme_id"])
        return None
    reason = " ".join(guard.clean(reason).split())[:300]
    if not reason:
        raise ReviewError(["Enter a reason for the edit so it is kept in the log"])
    if "situation" in edits and not edits["situation"]:
        raise ReviewError(["The customer situation cannot be empty"])
    page = apply_edits(base, {"edits": edits})
    issues = guard.check(page_text(page), ctx, case)["issues"]
    if issues:
        raise ReviewError(["The edit did not pass the checks: " + x for x in issues])
    return audit.save_draft(result["sme_id"], {"edits": edits, "original": {k: orig[k] for k in edits}, "reason": reason, "by": audit.who(actor),
                                               "basis": {"decision": result["recommendation"]["decision"], "need": result["forecast"]["need"]}})


def blockers(result):
    """Data-quality checks that found a contradiction. Policy: approval needs the RM to confirm each was verified with the
    customer and to say how in the note; a warning (to verify) does not block, it shows in the pre-approval checklist."""
    return [c["title"] for c in insight.quality(result)["checks"] if c["status"] == "bad"]


def submit(result, case, status, reason="", next_step="", note="", actor=None, ack=False, base=None, adjust_reason=None):
    """Record a decision. Raises ReviewError when it is incomplete, a data contradiction is not confirmed, or the customer page is unsafe."""
    rec, o = result["recommendation"], options()
    note = pii.protect(result["sme_id"], str(note or "").strip()[:500])  # stored with names, phones and IDs as tokens
    snap = {"decision": rec["decision"], "label": rec["label"], "product": rec["codes"], "need": result["forecast"]["need"],
            "factual_deficit": result["forecast"]["factual_deficit"], "scenario": result["scenario"]}
    if status == "approved":
        block = blockers(result)
        if block and not (ack and note):
            issues = [f"The case still has {fmt.count(len(block), 'data contradiction')}: {'; '.join(map(fmt.lc, block))}. Before approving, confirm that you checked with the customer and note what you verified"]
            audit.log("rm_review_blocked", result["sme_id"], {"issues": issues, "blockers": block})
            raise ReviewError(issues)
        final = plan_of(result)
        first = plan_of(base) if base is not None else final
        changed = differs(first, final)
        if changed and adjust_reason not in o["adjust"]:
            raise ReviewError(["The approved plan differs from the system's original recommendation: choose an adjustment reason"])
        if changed and adjust_reason == "khac" and not note:
            raise ReviewError(["Explain the adjustment in the note"])
        feedback = {"agreed": not changed, "engine": first, "final": final, "adjust_reason": adjust_reason if changed else None,
                    "rules": rules_version()}
        ctx = build_context(result)
        draft = audit.get_draft(result["sme_id"])
        page = apply_edits(customer_page(result, ctx), draft)
        issues = guard.check(page_text(page), ctx, case)["issues"]
        if issues:
            audit.log("rm_review_blocked", result["sme_id"], {"issues": issues})
            raise ReviewError(issues)
        edits = {k: draft[k] for k in ("edits", "original", "reason", "by", "ts")} if draft and draft.get("edits") else None
        return audit.record_review(result["sme_id"], {"status": "approved", "note": note, "by": actor, "snapshot": snap, "page": page, "edits": edits,
                                                      "feedback": feedback,
                                                      "blockers_confirmed": block or None})
    if status != "flagged":
        raise ReviewError(["Choose Approve or Flag"])
    issues = []
    if reason not in o["reason"]:
        issues.append("Choose a reason for flagging")
    if next_step not in o["step"]:
        issues.append("Choose the next step")
    if reason == "khac" and not note:
        issues.append("Describe the other reason in the note")
    if issues:
        raise ReviewError(issues)
    feedback = {"agreed": False, "engine": plan_of(base) if base is not None else plan_of(result), "final": None, "flag_reason": reason,
                "rules": rules_version()}
    return audit.record_review(result["sme_id"], {"status": "flagged", "reason": reason, "next_step": next_step, "note": note, "by": actor,
                                                  "snapshot": snap, "feedback": feedback})


def check_flag(reason, next_step, note):
    """The same rules as one flag: a reason and a next step from the lists, and a note when the reason is 'other'."""
    o, issues = options(), []
    if reason not in o["reason"]:
        issues.append("Choose a reason for flagging")
    if next_step not in o["step"]:
        issues.append("Choose the next step")
    if reason == "khac" and not str(note or "").strip():
        issues.append("Describe the other reason in the note")
    return issues


def flag_from_radar(row, reason, next_step, note="", actor=None):
    """Flag a customer who has not agreed to the CIC check yet. The snapshot holds only what the portfolio page shows
    (group, need, start date): no CIC and no product, because those need the customer's consent."""
    issues = check_flag(reason, next_step, note)
    if issues:
        raise ReviewError(issues)
    snap = {"decision": "radar_" + row["group"], "label": "Portfolio: " + row["reason"], "product": None, "need": row["need"],
            "factual_deficit": None, "scenario": None, "before_consent": True}
    feedback = {"agreed": False, "engine": None, "final": None, "flag_reason": reason, "rules": rules_version(), "before_consent": True}
    return audit.record_review(row["sme_id"], {"status": "flagged", "reason": reason, "next_step": next_step,
                                               "note": pii.protect(row["sme_id"], str(note or "").strip()[:500]), "by": actor, "snapshot": snap,
                                               "feedback": feedback})


def flags(reason=None, next_step=None, state=None):
    """Every flag ever set, newest first, with counts per reason for the open ones."""
    o = options()
    rows = [{**f, "sme_id": sid, "alias": alias(sid), "open": not f.get("closed_ts"),
             "reason_label": o["reason"].get(f["reason"], f["reason"]), "next_label": o["step"].get(f["next_step"], f["next_step"])}
            for sid, f in audit.all_flags()]
    counts = Counter(r["reason"] for r in rows if r["open"])
    summary = [{"code": x["code"], "label": x["label"], "count": counts[x["code"]]} for x in o["reasons"] if counts[x["code"]]]
    shown = [r for r in rows if (not reason or r["reason"] == reason) and (not next_step or r["next_step"] == next_step)
             and (not state or r["open"] == (state == "open"))]
    return {"open": sum(counts.values()), "total": len(rows), "summary": summary, "rows": sorted(shown, key=lambda r: r["ts"], reverse=True)}


def flags_csv(rows):
    """CSV for later analysis. Text a spreadsheet could run as a formula gets a leading quote."""
    def cell(x):
        s = str(x if x is not None else "")
        return "'" + s if isinstance(x, str) and s[:1] in ("=", "+", "-", "@", "\t", "\r") else s
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["ho_so", "thoi_diem", "nguoi_gan_co", "ma_ly_do", "ly_do", "ma_buoc_tiep_theo", "buoc_tiep_theo", "ghi_chu",
                "khuyen_nghi", "san_pham", "nhu_cau_vnd", "trang_thai", "dong_luc"])
    for r in rows:
        s = r["snapshot"]
        w.writerow([cell(x) for x in (r["alias"], r["ts"], r["by"], r["reason"], r["reason_label"], r["next_step"], r["next_label"], r["note"],
                                      s["label"], s["product"], s["need"], "dang_xu_ly" if r["open"] else "da_dong", r.get("closed_ts"))])
    return "﻿" + buf.getvalue()
