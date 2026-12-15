"""Masked audit trail and workflow state (consent, RM review). Stored as JSON files under
runtime/ so the sandbox needs no database. Nothing here disburses, signs or transacts."""
import contextvars
import json
import os
import threading
from datetime import datetime
from pathlib import Path

from .params import ROOT
from .privacy import alias, mask_text

PAGE_VERSION = 3  # layout of the frozen customer page; an older copy needs a new decision
RUNTIME = Path(os.environ.get("WCF_RUNTIME_DIR", ROOT / "runtime"))
_lock = threading.Lock()
# Who is acting in this request: the RM code picked on the web (demo) or the SSO user (real system). Set by the web layer.
ACTOR = contextvars.ContextVar("actor", default=None)


def who(actor=None):
    return actor or ACTOR.get() or "RM-demo"


def _touch(s, what, actor=None):
    """Every change to a customer's state raises its version, so a page opened before the change can be told it is stale."""
    s["ver"] = int(s.get("ver") or 0) + 1
    s["last"] = {"by": who(actor), "ts": _now(), "what": what}


def version(sme_id):
    s = _load().get(sme_id) or {}
    return int(s.get("ver") or 0), s.get("last")


def _now():
    return datetime.now().isoformat(timespec="seconds")


def log(event, sme_id, details=None):
    RUNTIME.mkdir(parents=True, exist_ok=True)
    rec = {"ts": _now(), "event": event, "case": alias(sme_id), "by": ACTOR.get(), "details": json.loads(mask_text(json.dumps(details or {}, ensure_ascii=False)))}
    with _lock, open(RUNTIME / "audit.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def read_log(sme_id=None, limit=200):
    p = RUNTIME / "audit.jsonl"
    if not p.exists():
        return []
    rows = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
    if sme_id:
        rows = [r for r in rows if r["case"] == alias(sme_id)]
    return rows[-limit:][::-1]


def _state_path():
    return RUNTIME / "state.json"


def _load():
    p = _state_path()
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _save(st):
    RUNTIME.mkdir(parents=True, exist_ok=True)
    _state_path().write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


def get_state(sme_id):
    s = _load().get(sme_id, {"consent": None, "review": None})
    rv = s.get("review")
    if rv and rv["status"] != "flagged" and (rv.get("page") or {}).get("v") != PAGE_VERSION:
        s["review"] = None  # decision saved by an earlier version: the RM decides again
    return s


def record_consent(sme_id, cic, data_sharing, actor=None):
    with _lock:
        st = _load()
        s = st.setdefault(sme_id, {"consent": None, "review": None})
        s["consent"] = {"cic": bool(cic), "data_sharing": bool(data_sharing), "by": who(actor), "ts": _now(),
                        "note": "Sandbox: đồng ý được giả định là đã có từ khách hàng (case 6.4)."}
        _touch(s, "ghi nhận đồng ý", actor)
        _save(st)
    log("consent_recorded", sme_id, s["consent"])
    return s["consent"]


def has_consent(sme_id):
    c = get_state(sme_id).get("consent")
    return bool(c and c["cic"] and c["data_sharing"])


def record_review(sme_id, review):
    """review["status"]: approved (releases the customer page) | flagged (reason + next step).

    Flags are also kept in a history list: a later decision closes the open flag, never deletes it."""
    if review["status"] not in ("approved", "flagged"):
        raise ValueError("invalid status")
    review = {**review, "by": who(review.get("by")), "ts": _now()}
    with _lock:
        st = _load()
        s = st.setdefault(sme_id, {"consent": None, "review": None})
        for f in s.setdefault("flags", []):
            f["closed_ts"] = f.get("closed_ts") or review["ts"]
        if review["status"] == "flagged":
            s["flags"].append({k: v for k, v in review.items() if k != "status"})
        s["review"] = review
        fb = review.get("feedback")
        if fb:  # every decision, kept for the weekly feedback table (wcf/feedback.py); no free text in it
            s.setdefault("decisions", []).append({"ts": review["ts"], "by": review["by"], "status": review["status"],
                                                  "next_step": review.get("next_step"), **fb})
        _touch(s, "duyệt" if review["status"] == "approved" else "gắn cờ", review["by"])
        _save(st)
    log("rm_review", sme_id, {k: review.get(k) for k in ("status", "reason", "next_step", "note", "edits", "blockers_confirmed", "by") if review.get(k)}
        | ({"agreed": review["feedback"].get("agreed"), "adjust_reason": review["feedback"].get("adjust_reason"),
            "rules": review["feedback"].get("rules")} if review.get("feedback") else {}))
    return review


def all_states():
    """Consent and review state of every customer touched so far (for the portfolio list)."""
    return _load()


def all_decisions():
    return [(sid, d) for sid, s in _load().items() for d in s.get("decisions") or []]


def all_flags():
    return [(sid, f) for sid, s in _load().items() for f in s.get("flags") or []]


def get_draft(sme_id):
    return get_state(sme_id).get("draft")


def save_draft(sme_id, draft):
    """The RM's edits to the customer text before deciding: original, edited text, reason, who and when."""
    draft = {**draft, "ts": _now()}
    with _lock:
        st = _load()
        s = st.setdefault(sme_id, {"consent": None, "review": None})
        s["draft"] = draft
        _touch(s, "sửa bản nháp", draft.get("by"))
        _save(st)
    log("rm_draft_saved", sme_id, {"fields": sorted(draft.get("edits") or {}), "reason": draft.get("reason"), "by": draft.get("by")})
    return draft


def clear_draft(sme_id):
    with _lock:
        st = _load()
        s = st.get(sme_id) or {}
        had = s.pop("draft", None)
        if had:
            _touch(s, "bỏ bản nháp")
        _save(st)
    if had:
        log("rm_draft_cleared", sme_id, {})


def reset_review(sme_id, reason):
    """New numbers withdraw an approval. A flag stays open until the RM decides again. A saved draft is kept but marked."""
    with _lock:
        st = _load()
        d = (st.get(sme_id) or {}).get("draft")
        if d:
            d["changed"] = reason
            _save(st)
        rv = (st.get(sme_id) or {}).get("review")
        if not rv:
            return  # nothing had been decided, nothing to log
        if rv["status"] == "flagged":
            rv["changed"] = reason
            _save(st)
            return
        st[sme_id]["review"] = None
        _touch(st[sme_id], "thu hồi duyệt do số liệu đổi")
        _save(st)
    log("review_reset", sme_id, {"reason": reason})


def get_scenario(sme_id):
    return get_state(sme_id).get("scenario") or {}


def set_scenario(sme_id, scenario):
    with _lock:
        st = _load()
        s = st.setdefault(sme_id, {"consent": None, "review": None})
        s["scenario"] = scenario
        _touch(s, "đổi giả định")
        _save(st)
    log("scenario_set", sme_id, scenario)
