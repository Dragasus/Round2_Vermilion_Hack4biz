"""The RM's decision: approve, or do not approve and flag the case with a reason and a next step.

Both lists are in config/review_options.json and are stored as codes, so flagged cases can be counted
and sorted later. The web form and the API both use submit()."""
import csv
import io
import json
from collections import Counter
from functools import lru_cache

from . import audit
from .agent import guard
from .agent.context import build_context
from .customer import customer_page, page_text
from .params import ROOT
from .privacy import alias


class ReviewError(ValueError):
    def __init__(self, issues):
        super().__init__("; ".join(issues))
        self.issues = issues


@lru_cache(maxsize=1)
def options():
    o = json.loads((ROOT / "config" / "review_options.json").read_text(encoding="utf-8"))
    return {"reasons": o["reasons"], "next_steps": o["next_steps"],
            "reason": {x["code"]: x["label"] for x in o["reasons"]}, "step": {x["code"]: x["label"] for x in o["next_steps"]}}


def submit(result, case, status, reason="", next_step="", note="", actor="RM-demo"):
    """Record a decision. Raises ReviewError when it is incomplete or the customer page is unsafe."""
    rec, o = result["recommendation"], options()
    note = str(note or "").strip()[:500]
    snap = {"decision": rec["decision"], "label": rec["label"], "product": rec["codes"], "need": result["forecast"]["need"],
            "factual_deficit": result["forecast"]["factual_deficit"], "scenario": result["scenario"]}
    if status == "approved":
        ctx = build_context(result)
        page = customer_page(result, ctx)
        issues = guard.check(page_text(page), ctx, case)["issues"]
        if issues:
            audit.log("rm_review_blocked", result["sme_id"], {"issues": issues})
            raise ReviewError(issues)
        return audit.record_review(result["sme_id"], {"status": "approved", "note": note, "by": actor, "snapshot": snap, "page": page})
    if status != "flagged":
        raise ReviewError(["Chọn Duyệt hoặc Không duyệt"])
    issues = []
    if reason not in o["reason"]:
        issues.append("Chọn lý do không duyệt")
    if next_step not in o["step"]:
        issues.append("Chọn bước xử lý tiếp theo")
    if reason == "khac" and not note:
        issues.append("Ghi rõ lý do khác vào ô ghi chú")
    if issues:
        raise ReviewError(issues)
    return audit.record_review(result["sme_id"], {"status": "flagged", "reason": reason, "next_step": next_step, "note": note, "by": actor, "snapshot": snap})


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
