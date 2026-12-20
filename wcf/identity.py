"""Who is using the web.

Demo: the first browser that opens the web becomes RM001, the next RM002, and so on. The code is kept in a cookie,
so the same browser stays the same RM. Real system: the bank's single sign-on (SSO) gives the user; only
display() and the web layer's lookup change, every decision and log line already stores the code.

The counter lives in runtime/rms.json next to the other workflow files. SSO names can be filled in
config/rms.json ("sso_names") later; until then the code is shown."""
import json
import re

from . import audit
from .params import ROOT

CODE = re.compile(r"^RM\d{3,}$")


def _reg_path():
    return audit.RUNTIME / "rms.json"


def valid(code):
    return bool(code and CODE.match(code))


def new_rm():
    """Next free code: RM001 for the first browser, then RM002..."""
    with audit._lock:
        p = _reg_path()
        reg = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"next": 1, "rms": {}}
        code = f"RM{reg['next']:03d}"
        reg["next"] += 1
        reg["rms"][code] = {"first_seen": audit._now()}
        audit.RUNTIME.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(reg, ensure_ascii=False, indent=1), encoding="utf-8")
    return code


def _sso_names():
    p = ROOT / "config" / "rms.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("sso_names") or {}
    except (OSError, ValueError):
        return {}


def display(code):
    """The SSO name when one is set for this code, else the code itself."""
    if not code:
        return "Another RM"
    return _sso_names().get(code) or code
