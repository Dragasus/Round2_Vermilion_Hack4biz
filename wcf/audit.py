"""Masked audit trail and workflow state (consent, RM review). Stored as JSON files under
runtime/ so the sandbox needs no database. Nothing here disburses, signs or transacts."""
import json
import os
import threading
from datetime import datetime
from pathlib import Path

from .params import ROOT
from .privacy import alias, mask_text

RUNTIME = Path(os.environ.get("WCF_RUNTIME_DIR", ROOT / "runtime"))
_lock = threading.Lock()


def _now():
    return datetime.now().isoformat(timespec="seconds")


def log(event, sme_id, details=None):
    RUNTIME.mkdir(parents=True, exist_ok=True)
    rec = {"ts": _now(), "event": event, "case": alias(sme_id), "details": json.loads(mask_text(json.dumps(details or {}, ensure_ascii=False)))}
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
    return _load().get(sme_id, {"consent": None, "review": None})


def record_consent(sme_id, cic, data_sharing, actor="RM-demo"):
    with _lock:
        st = _load()
        s = st.setdefault(sme_id, {"consent": None, "review": None})
        s["consent"] = {"cic": bool(cic), "data_sharing": bool(data_sharing), "by": actor, "ts": _now(),
                        "note": "Sandbox: đồng ý được giả định là đã có từ khách hàng (case 6.4)."}
        _save(st)
    log("consent_recorded", sme_id, s["consent"])
    return s["consent"]


def has_consent(sme_id):
    c = get_state(sme_id).get("consent")
    return bool(c and c["cic"] and c["data_sharing"])


def record_review(sme_id, status, note, message, actor="RM-demo", snapshot=None):
    """status: approved | changes_requested | rejected. Only 'approved' releases the customer view."""
    if status not in ("approved", "changes_requested", "rejected"):
        raise ValueError("invalid status")
    with _lock:
        st = _load()
        s = st.setdefault(sme_id, {"consent": None, "review": None})
        s["review"] = {"status": status, "note": note, "message": message, "by": actor, "ts": _now(), "snapshot": snapshot}
        _save(st)
    log("rm_review", sme_id, {"status": status, "note": note})
    return s["review"]


def reset_review(sme_id, reason):
    with _lock:
        st = _load()
        if sme_id in st and st[sme_id].get("review"):
            st[sme_id]["review"] = None
            _save(st)
    log("review_reset", sme_id, {"reason": reason})


def get_scenario(sme_id):
    return get_state(sme_id).get("scenario") or {}


def set_scenario(sme_id, scenario):
    with _lock:
        st = _load()
        s = st.setdefault(sme_id, {"consent": None, "review": None})
        s["scenario"] = scenario
        _save(st)
    log("scenario_set", sme_id, scenario)
