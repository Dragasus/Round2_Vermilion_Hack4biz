"""Flask UI + JSON API. Run: python -m app.server  (http://127.0.0.1:8000)

Journey: morning radar -> choose case -> record consent (CIC + data) -> Analyze / Forecast /
Evaluate / Recommend -> AI drafts (guarded) -> RM review and approval -> customer view.
The app never disburses, signs or transacts, and never states that a loan is approved.
"""
import base64
import csv
import hashlib
import hmac
import io
import json
import os
import secrets
import uuid
from collections import OrderedDict
import re
import sys
from datetime import date, timedelta
from functools import lru_cache, wraps
from pathlib import Path

from flask import Flask, Response, abort, g, jsonify, redirect, render_template, request, url_for
import time
from urllib.parse import urlsplit

from itsdangerous import BadSignature, URLSafeTimedSerializer
from markupsafe import Markup, escape

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from wcf import audit, feedback, fmt, identity, labels, pii, radar, review as rm_review  # noqa: E402
from wcf import prefs as PR  # noqa: E402
from wcf.agent.agent import read_constraints, run_portfolio, run_task  # noqa: E402
from wcf.agent.llm import settings as llm_settings  # noqa: E402
from wcf.agent.prompts import DISCLAIMER  # noqa: E402
from wcf.customer import customer_page, guide_items, page_text  # noqa: E402
from wcf.data import DatasetMissing, repo  # noqa: E402
from wcf.forecast import STRESS_LIMITS, clean_stress, week_dates, week_of  # noqa: E402
from wcf.params import P, eval_date  # noqa: E402
from wcf.pipeline import parse_as_of, run_case  # noqa: E402
from wcf.privacy import alias, mask_tax  # noqa: E402

from . import view  # noqa: E402
from .charts import balance_chart, flows_chart, starts_chart  # noqa: E402

app = Flask(__name__)


def _secret_key():
    """Signs the RM cookie and the form tokens. WCF_SECRET_KEY in .env; else a sandbox key in runtime/secret.key."""
    raw = os.environ.get("WCF_SECRET_KEY")
    if raw:
        return raw
    p = audit.RUNTIME / "secret.key"
    if not p.exists():
        audit.RUNTIME.mkdir(parents=True, exist_ok=True)
        p.write_text(secrets.token_urlsafe(32), encoding="utf-8")
    return p.read_text(encoding="utf-8").strip()


app.secret_key = _secret_key()
_signer = URLSafeTimedSerializer(app.secret_key, salt="wcf-rm")
COOKIE_DAYS = 30  # a browser not used for 30 days must sign in again (with WCF_ACCESS_CODE) or gets a new code
app.config["MAX_CONTENT_LENGTH"] = 256 * 1024  # no request needs more; larger bodies get 413
INLINE_JS = 'document.documentElement.className = "js"'  # the one inline script (base.html), allowed by its hash
CSP = ("default-src 'self'; script-src 'self' 'sha256-" + base64.b64encode(hashlib.sha256(INLINE_JS.encode()).digest()).decode() + "'; "
       "style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; "
       "frame-ancestors 'none'; form-action 'self'; base-uri 'self'; object-src 'none'")
DEMO = [
    {"id": "SME0009", "title": "Short of cash, many options", "scope": "Market", "note": "Consumer goods distributor stocking up before Tet"},
    {"id": "SME1091", "title": "Advice within VPBank", "scope": "VPBank", "note": "Large customer with heavy existing debt"},
    {"id": "SME0007", "title": "Borrowing not advised", "scope": "Market", "note": "Profit does not cover operating costs"},
    {"id": "SME1319", "title": "Household business (team's pick)", "scope": "VPBank", "note": "Pharma distributor household, no financial statements"},
]
RADAR_LIMIT = 10
GROUP_NAMES = {"goi_ngay": "Call today", "hen_lich": "Book a meeting", "xac_minh": "Verify first", "theo_doi": "Monitor", "khong_can": "No funding need"}


@lru_cache(maxsize=128)
def _cached(sme_id, scenario_json):
    return run_case(sme_id, json.loads(scenario_json) or None)


def result_for(sme_id, scenario=None):
    sc = audit.get_scenario(sme_id) if scenario is None else scenario
    return _cached(sme_id, json.dumps(sc, sort_keys=True))


def _case_or_404(sme_id):
    try:
        return repo().case(sme_id)
    except KeyError:
        abort(404, description=f"No case {sme_id}")


def needs_consent(view):
    """Every route that reads or changes one customer's analysis goes through this gate (case 6.4)."""
    @wraps(view)
    def inner(sme_id, *a, **k):
        _case_or_404(sme_id)
        if not audit.has_consent(sme_id):
            abort(409, description="The customer's consent to the CIC check and data sharing has not been recorded")
        return view(sme_id, *a, **k)
    return inner


app.template_filter("vnd")(fmt.vnd)
app.template_filter("reveal")(lambda text, sme_id: pii.reveal(sme_id, text))  # RM pages only: tokens in a stored note back to names
app.template_filter("pct")(fmt.pct)
app.template_filter("d")(fmt.d)
app.template_filter("vi")(labels.label)
app.template_filter("tsbd")(labels.collateral_req)
app.jinja_env.globals["balance_chart"] = balance_chart


@app.template_filter("soft")
def _soft(text, names=None):
    """Engine sentences with short amounts, and product names in place of product codes."""
    for code, name in (names or {}).items():
        text = text.replace(code, name)
    return view.soft(text)


@app.template_filter("ts")
def _ts(s):
    return f"{s[11:16]} on {fmt.d(s[:10])}"


@app.template_filter("nb")
def _nb(s):
    """Keep an amount and its unit on one line in large type."""
    return re.sub(r"VND (?=-?\d)", "VND\u00a0", str(s))


@app.template_filter("lcap")
def _lcap(s):
    return fmt.lc(s)


@app.template_filter("cap")
def _cap(s):
    return s[:1].upper() + s[1:]


@app.template_filter("pt")
def _pt(x):
    return str(x)


@app.template_filter("dm")
def _dm(x):
    return f"{date.fromisoformat(str(x)[:10]):%d/%m}" if x else "–"


@app.template_filter("week")
def _week(k):
    s, e = week_dates(int(k))
    return f"week {k} ({s:%d/%m}–{e:%d/%m/%Y})"


def fig(facts, key, short=True, tr=False):
    """Render a traced figure: value + tooltip with its source / formula (case 6.4). tr=True: money in millions, for a table column."""
    f = facts.get(key)
    if not f:
        return Markup('<span class="na" title="No data">—</span>')
    v, u = f["value"], f["unit"]
    if v is None:
        return Markup(f'<span class="na" title="{escape(f["label"])}: no data">—</span>')
    disp = {"VND": lambda: str(_tr(v)) if tr else fmt.vnd(v, short), "%": lambda: fmt.pct(v, 2 if "rate" in key else 1), "date": lambda: fmt.d(v),
            "week": lambda: f"week {v}", "weeks": lambda: f"{v} weeks", "days": lambda: f"{v} days", "months": lambda: f"{v} months",
            "x": lambda: f"{v:.2f}x", "points": lambda: _pt(v)}.get(u, lambda: f"{v} {u}" if u not in ("text", "group") else str(v))()
    tip = f["label"] + (f" | Source: {f['source']}" if f["source"] else "") + (f" | Formula: {f['formula']}" if f["formula"] else "")
    return Markup(f'<span class="fig" tabindex="0" data-tip="{escape(tip)}">{escape(disp)}</span>')


app.jinja_env.globals["fig"] = fig
app.jinja_env.globals["guide_items"] = guide_items
app.jinja_env.globals["as_of"] = eval_date


@app.template_filter("tr")
def _tr(x):
    """Money in a table column headed 'VND m': 5517712000 -> '5,518'. Missing is a dash, zero is 0."""
    if x is None or x != x:
        return Markup('<span class="na" title="No data">—</span>')
    v = round(float(x) / 1e6)
    return ("−" if v < 0 else "") + f"{abs(v):,.0f}"


def llm_label():
    s = llm_settings()
    return ""


# ---------------------------------------------------------------- who is using the web (demo: codes in order of first visit; real system: SSO)
def rm_cookie(code):
    """Signed, dated cookie value for an RM code: a hand-written 'RM002' is refused, and it expires after COOKIE_DAYS."""
    return _signer.dumps(code)


def _cookie_rm(raw):
    """(rm, age in seconds) from a cookie value, or (None, None)."""
    try:
        rm, ts = _signer.loads(raw or "", max_age=COOKIE_DAYS * 86400, return_timestamp=True)
    except BadSignature:  # also covers an expired signature
        return None, None
    if not (isinstance(rm, str) and identity.valid(rm)):
        return None, None
    return rm, time.time() - ts.timestamp()


def current_rm():
    return _cookie_rm(request.cookies.get("rm"))[0]


def csrf_token(cookie=None):
    """Form token bound to this browser's signed cookie (not just the RM code): another site cannot know it,
    and it changes whenever the cookie is issued again."""
    cookie = cookie or getattr(g, "new_cookie", None) or request.cookies.get("rm")
    return hmac.new(app.secret_key.encode(), f"csrf:{cookie}".encode(), hashlib.sha256).hexdigest()[:40] if cookie else ""


def csrf_field():
    return Markup(f'<input type="hidden" name="csrf_token" value="{csrf_token()}">')


app.jinja_env.globals["csrf_field"] = csrf_field


def access_code():
    """Optional shared code (WCF_ACCESS_CODE) a new browser must type before it gets an RM code. Off by default for the demo."""
    return os.environ.get("WCF_ACCESS_CODE") or None


def _local(url, default="/"):
    """Only a path on this site: no scheme or host, no backslash, no control characters (browsers drop tabs and
    newlines, so '/\t/evil.com' would become '//evil.com')."""
    if not url or not url.startswith("/") or "\\" in url or any(ord(ch) < 32 or ord(ch) == 127 for ch in url):
        return default
    parts = urlsplit(url)
    return default if parts.scheme or parts.netloc or url.startswith("//") else url


def _give_rm():
    rm = identity.new_rm()
    g.new_rm = rm
    g.new_cookie = rm_cookie(rm)
    audit.ACTOR.set(rm)
    audit.log("rm_first_visit", "PORTFOLIO", {"rm": rm})
    return rm


PUBLIC = (None, "static", "customer_public", "login")


@app.before_request
def _who():
    """Who acts: the RM in the signed cookie, never a name sent in the request body.

    - JSON API: needs a signed-in RM (401 otherwise). Cross-site requests do not carry the cookie (SameSite=Lax).
    - Forms (POST): need the RM's form token (400 otherwise), so another site cannot submit them.
    - Pages: a new browser gets the next RM code (demo sign-in), or the login page when WCF_ACCESS_CODE is set."""
    rm, age = _cookie_rm(request.cookies.get("rm"))
    audit.ACTOR.set(rm)
    if rm and age > 86400 and request.method == "GET" and not request.path.startswith("/api/"):
        g.new_cookie = rm_cookie(rm)  # a page view renews the cookie once a day: 30 days counts from the last use
    if request.endpoint in PUBLIC:
        return None
    if request.path.startswith("/api/"):
        if not rm:
            return _err(401, "RM sign-in required")
        if request.method == "POST" and not request.is_json:
            return _err(415, "Send the data as JSON")
        return None
    if not rm:
        if access_code():
            return redirect(url_for("login", next=request.full_path if request.method == "GET" else "/"))
        if request.method != "GET":
            abort(400, description="Invalid session: reload the page and try again")
        rm = _give_rm()
    if request.method == "POST" and not hmac.compare_digest(request.form.get("csrf_token", ""), csrf_token(request.cookies.get("rm"))):
        abort(400, description="The form expired or was not sent from this app: reload the page and try again")
    return None


@app.route("/login", methods=["GET", "POST"])
def login():
    """Only used when WCF_ACCESS_CODE is set: the shared code gives this browser the next RM code."""
    nxt = _local(request.values.get("next"), url_for("index"))
    if not access_code() or current_rm():
        return redirect(nxt)
    error = None
    if request.method == "POST":
        who = request.remote_addr or "?"
        wait = _login_wait(who)
        if wait:
            return render_template("login.html", next=nxt, error=f"Too many wrong attempts. Try again in {wait} seconds."), 429
        if hmac.compare_digest(request.form.get("code", "").encode(), access_code().encode()):
            _login_fails.pop(who, None)
            _give_rm()
            return redirect(nxt)
        n = _login_failed(who)
        if n in (5, 10) or n % 50 == 0:  # not one log line per guess
            audit.log("rm_login_failed", "PORTFOLIO", {"from": who, "failures": n})
        error = "Wrong access code"
    return render_template("login.html", next=nxt, error=error), (401 if error else 200)


_login_fails = {}  # address -> (failures, last failure time); in memory, one server process


def _login_failed(who):
    n = _login_fails.get(who, (0, 0))[0] + 1
    _login_fails[who] = (n, time.time())
    if len(_login_fails) > 10000:
        _login_fails.clear()
    return n


def _login_wait(who):
    """Seconds to wait before the next try: none for 4 failures, then 30 s doubling up to 15 minutes."""
    n, last = _login_fails.get(who, (0, 0))
    if n < 5:
        return 0
    left = min(900, 30 * 2 ** (n - 5)) - (time.time() - last)
    return int(left) + 1 if left > 0 else 0


ONE = re.compile(r"(?<![\d.,])\b1 ((?:data|overdue|open|other|real|sample|ineligible) )?(day|week|month|point|customer|task|case|document|decision|section|item|invoice|sentence|question|buyer|supplier|product|action|check|contradiction)s\b")


@app.after_request
def _singular(resp):
    """English plurals on rendered pages: '1 days' -> '1 day'. Engine text is written for counts above one."""
    if resp.mimetype == "text/html" and not resp.direct_passthrough:
        body = resp.get_data(as_text=True)
        fixed = ONE.sub(lambda m: f"1 {m.group(1) or ''}{m.group(2)}", body)
        if fixed != body:
            resp.set_data(fixed)
    return resp


@app.after_request
def _remember(resp):
    if getattr(g, "new_cookie", None):
        resp.set_cookie("rm", g.new_cookie, max_age=COOKIE_DAYS * 86400, httponly=True, samesite="Lax",
                        secure=request.is_secure or os.environ.get("WCF_COOKIE_SECURE") == "1")
    resp.headers.setdefault("Content-Security-Policy", CSP)
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")  # the customer link carries a secret token
    if request.endpoint not in ("static",):
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


def stale(sme_id, ver):
    """None when the page the RM decided on is still current, else a message naming who changed it and when."""
    try:
        seen = int(ver)
    except (TypeError, ValueError):
        return None  # API or old page: no version sent, no check
    now, last = audit.version(sme_id)
    if now == seen:
        return None
    if not last:
        return "The case changed after you opened the page. The page now shows the new figures: review them, then decide."
    return (f"{identity.display(last['by'])} updated the case at {last['ts'][11:16]} on {fmt.d(last['ts'])} ({last['what']}) "
            "after you opened the page. The page now shows the new figures: review them, then decide.")


@app.context_processor
def _inject():
    return {"current_rm": getattr(g, "new_rm", None) or current_rm(), "rm_name": identity.display, "llm": llm_settings(), "llm_label": llm_label(), "alias": alias, "open_flags": rm_review.flags()["open"], "DISCLAIMER": DISCLAIMER}


# ---------------------------------------------------------------- pages
@app.get("/")
def index():
    a = request.args
    q, scope = a.get("q", "").strip(), a.get("scope", "")
    seg, group, industry, show_all = a.get("seg", ""), a.get("group", ""), a.get("industry", ""), a.get("all") == "1"
    rows = repo().list_cases(scope or None, q or None, limit=60).to_dict("records") if (q or scope) else None
    found = radar.scan(seg or None, group or None, industry or None, limit=None if show_all else RADAR_LIMIT)
    bulk = _bulk_results.get(a.get("bulk", ""))
    state = audit.all_states()
    marks = {sid: st["review"] for sid, st in state.items() if (st.get("review") or {}).get("status")}
    vers = {sid: int(st.get("ver") or 0) for sid, st in state.items()}
    return render_template("index.html", demo=DEMO, rows=rows, q=q, scope=scope, radar=found, seg=seg, group=group, industry=industry,
                           industries=radar.industries(), show_all=show_all, starts=starts_chart(found["by_week"], GROUP_NAMES), names=GROUP_NAMES,
                           options=rm_review.options(), bulk=bulk, marks=marks, vers=vers, consents={sid for sid, st in state.items() if st.get("consent")},
                           back=request.full_path.split("bulk=")[0].rstrip("?&"))


def engine_base(sme_id, res):
    """The engine's own proposal for this customer, before any RM assumption or customer constraint (only the date kept)."""
    return result_for(sme_id, {k: v for k, v in res["scenario"].items() if k == "as_of"})


def _what_changed(sme_id, res):
    """Before / after line when the RM applied a what-if or the customer's constraints."""
    if not (res["scenario"].get("moves") or res["prefs"] or res["scenario"].get("stress")):
        return None
    base = result_for(sme_id, {k: v for k, v in res["scenario"].items() if k == "as_of"})

    def short(r):
        rec = r["recommendation"]
        out = {"label": rec["label"], "need": r["forecast"]["need"], "code": None, "cost": None, "needed_by": r["timing"]["needed_by"]}
        if rec["lending"]:
            out.update(code=rec["codes"], cost=rec["benefit"]["cost"])
        return out
    return {"before": short(base), "after": short(res)}


def _mil(v):
    """The buffer slider moves in whole millions: the case's own buffer, rounded the same way, counts as unchanged."""
    return int(round(v / 1e6)) * 1_000_000


def _stress_default(res):
    """Slider start values: the saved assumption, else none, with the case's own safety buffer."""
    st = res["scenario"].get("stress") or {}
    return {"delay_days": st.get("delay_days", 0), "revenue_drop": st.get("revenue_drop", 0), "buffer": st.get("buffer", _mil(res["forecast"]["buffer"]))}


def _sens(sme_id, res):
    """Scenario panel content: the saved base against the saved stress (equal when no stress is saved)."""
    stress = res["scenario"].get("stress") or {}
    base = result_for(sme_id, {k: v for k, v in res["scenario"].items() if k != "stress"}) if stress else res
    return {"base": base, "new": res, "x": view.explain_change(base, res, stress), "sc": view.sens_chart(base, res), "rows": view.sens_rows(base, res)}


def _history(sme_id):
    keep = {"rm_review", "rm_draft_saved", "rm_draft_cleared", "review_reset", "rm_review_blocked", "consent_recorded"}
    return [audit_row(x) for x in audit.read_log(sme_id) if x["event"] in keep][:8]


def render_case(sme_id, error=None, draft=None, status=200, notice=None, edit_error=None, edit_draft=None):
    res = result_for(sme_id)
    pos, rec, gp = res["forecast"], res["recommendation"], res["gap_plan"]
    names = {o["code"]: f"{fmt.lc(o['name'])}" + ("" if o["provider"] in o["name"] else f" ({o['provider']})") for o in res["options"]["products"]}
    after = [w["B"] for w in rec["after"]["weeks"]] if rec["after"] else None
    plan = gp["after"] if gp and gp["worth_it"] else None
    st = audit.get_state(sme_id)
    draft_pg = rm_review.draft_page(res)
    html = render_template("case.html", r=res, sme_id=sme_id, tab="rm", st=st, options=rm_review.options(), facts=res["facts"], similar=feedback.similar(res),
                           editable=rm_review.EDITABLE, orig=rm_review.originals(customer_page(res)), cur=rm_review.originals(draft_pg),
                           edit_error=edit_error, edit_draft=edit_draft or {}, stress=res["scenario"].get("stress") or {}, limits=STRESS_LIMITS,
                           base_stress=_stress_default(res), history=_history(sme_id), **_sens(sme_id, res),
                           case=repo().case(sme_id), stage=view.stage(st, rm_review.options()), v=view.build(res), names=names, flows=flows_chart(pos["weeks"]), after=after, plan_line=plan,
                           scenario=res["scenario"], changed=_what_changed(sme_id, res), error=error, draft=draft or {}, notice=notice,
                           date_min=eval_date(), date_max=week_dates(P("horizon_weeks"))[1])
    return html, status


@app.get("/case/<sme_id>")
def case_page(sme_id):
    _case_or_404(sme_id)
    if not audit.has_consent(sme_id):
        return render_template("consent.html", sme_id=sme_id)
    return render_case(sme_id, notice=request.args.get("notice"))


@app.post("/case/<sme_id>/consent")
def consent(sme_id):
    _case_or_404(sme_id)
    audit.record_consent(sme_id, request.form.get("cic") == "on", request.form.get("data") == "on")
    if not audit.has_consent(sme_id):
        return render_template("consent.html", sme_id=sme_id, error="Both consents are needed to continue."), 422
    return redirect(url_for("case_page", sme_id=sme_id))


def _build_move(sme_id, kind, item_id, days):
    """Move one open bill or invoice; the item is always moved from its original date."""
    an = result_for(sme_id)["analysis"]
    supplier = kind == "supplier"
    it = next(i for i in an["payables" if supplier else "receivables"]["items"] if i["id"] == item_id)
    d0 = date.fromisoformat(it["han" if supplier else "du_kien"])
    d1 = d0 + timedelta(days=days)
    if supplier:
        text = f"Supplier allows paying {item_id} {days} days later" if days > 0 else f"Pay {item_id} {-days} days early"
    else:
        text = f"Buyer pays {item_id} {days} days late" if days > 0 else f"Buyer pays {item_id} {-days} days early"
    return {"direction": "outflow" if supplier else "inflow", "amount": it["con_lai"], "from_week": week_of(d0), "to_week": max(1, week_of(d1)),
            "to_date": d1.isoformat(), "item": item_id, "label": text}


MAX_MOVES = 20


def _save_scenario(sme_id, sc, reason):
    sc = {k: v for k, v in sc.items() if v}
    with audit._lock:  # one step: new numbers and the withdrawal of an approval are never split by a failure
        audit.set_scenario(sme_id, sc)
        audit.reset_review(sme_id, reason)


def _back(sme_id, anchor="top", **args):
    return redirect(url_for("case_page", sme_id=sme_id, **args) + "#" + anchor)


@app.post("/case/<sme_id>/whatif")
@needs_consent
def whatif(sme_id):
    sc = dict(audit.get_scenario(sme_id))
    if request.form.get("clear"):
        sc.pop("moves", None)
    else:
        try:
            days = int(request.form["days"])
            if not days or abs(days) > 120:
                raise ValueError
            mv = _build_move(sme_id, request.form["kind"], request.form["item"], days)
        except (KeyError, StopIteration, ValueError):
            abort(422, description="Invalid scenario: pick an invoice and a number of days from 1 to 120")
        if not 1 <= mv["from_week"] <= P("horizon_weeks"):
            abort(422, description="This item is outside the 26-week forecast")
        sc["moves"] = [m for m in sc.get("moves", []) if m.get("item") != mv["item"]] + [mv]
        if len(sc["moves"]) > MAX_MOVES:
            abort(422, description=f"At most {MAX_MOVES} date moves in one scenario")
    _save_scenario(sme_id, sc, "Forecast scenario changed")
    return _back(sme_id)


@app.post("/case/<sme_id>/today")
@needs_consent
def set_today(sme_id):
    sc = dict(audit.get_scenario(sme_id))
    try:
        d = parse_as_of(request.form.get("as_of"))
    except ValueError:
        abort(422, description="The date must be within the 26-week forecast")
    sc["as_of"] = d.isoformat() if d != eval_date() else None
    _save_scenario(sme_id, sc, "Review date changed")
    return _back(sme_id)


@app.post("/case/<sme_id>/constraints")
@needs_consent
def constraints(sme_id):
    sc = dict(audit.get_scenario(sme_id))
    if request.form.get("clear"):
        sc.pop("prefs", None)
    else:
        got = read_constraints(request.form.get("text", "")[:500], sme_id, repo().case(sme_id))
        if not got["constraints"]:
            return _back(sme_id, notice="constraints")
        sc["prefs"] = {**(sc.get("prefs") or {}), **got["constraints"]}
    _save_scenario(sme_id, sc, "Customer constraints changed")
    return _back(sme_id)


@app.post("/case/<sme_id>/draft")
@needs_consent
def save_draft(sme_id):
    """RM edits the customer text (HITL step 4): original, edit and reason go to the audit trail."""
    f = request.form
    if f.get("clear"):
        audit.clear_draft(sme_id)
        return _back(sme_id, "approve")
    fields = {k: f.get(k, "") for k in rm_review.EDITABLE}
    try:
        rm_review.save_draft(result_for(sme_id), repo().case(sme_id), fields, f.get("edit_reason"))
    except rm_review.ReviewError as e:
        return render_case(sme_id, edit_error=e.issues, edit_draft={**fields, "edit_reason": f.get("edit_reason", "")}, status=422)
    return _back(sme_id, "approve")


@app.post("/case/<sme_id>/stress")
@needs_consent
def save_stress(sme_id):
    """Keep the slider assumptions as the case scenario: the recommendation and the customer page then use them."""
    sc = dict(audit.get_scenario(sme_id))
    if request.form.get("clear"):
        sc.pop("stress", None)
    else:
        st = clean_stress({k: request.form.get(k) for k in STRESS_LIMITS})
        if st.get("buffer") == _mil(result_for(sme_id, {k: v for k, v in sc.items() if k != "stress"})["forecast"]["buffer"]):
            st.pop("buffer")
        sc["stress"] = st or None
    _save_scenario(sme_id, sc, "Scenario assumptions changed")
    return _back(sme_id, "forecast")


# ---------------------------------------------------------------- several customers at once, from the portfolio list
BULK_MAX = 400
_bulk_results = OrderedDict()  # last few outcomes, shown once after the redirect


def bulk_review(ids, status, reason="", next_step="", note="", read_ack=False, actor=None, seen=None):
    """Flag or approve several customers with the same rules as one at a time.

    Flag: customers with consent get the full snapshot (wcf/review.py submit); the others are flagged from the
    portfolio figures only. Approve: only customers with consent, no open data contradiction and a customer page
    that passes the checks; everyone else is skipped and listed with the reason, never approved silently."""
    rows = {r["sme_id"]: r for r in radar.scan()["rows"]}
    ids = [i for i in dict.fromkeys(ids) if i in rows][:BULK_MAX]
    if not ids:
        raise rm_review.ReviewError(["No customers selected"])
    if status == "flagged":
        issues = rm_review.check_flag(reason, next_step, note)
    elif status == "approved":
        issues = [] if read_ack else ["Confirm you have read the recommendation and the customer page for every selected customer"]
    else:
        issues = ["Choose Flag or Approve"]
    if issues:
        raise rm_review.ReviewError(issues)
    done, skipped = [], []
    for sid in ids:
        msg = stale(sid, (seen or {}).get(sid))
        if msg:
            skipped.append({"sme_id": sid, "why": msg.replace("The page now shows the new figures: review them, then decide.", "Open the case, review it and decide on it separately.")})
            continue
        consent = audit.has_consent(sid)
        try:
            if status == "flagged":
                if consent:
                    res = result_for(sid)
                    rm_review.submit(res, repo().case(sid), "flagged", reason, next_step, note, actor, base=engine_base(sid, res))
                else:
                    rm_review.flag_from_radar(rows[sid], reason, next_step, note, actor)
            else:
                cur = audit.get_state(sid).get("review") or {}
                if cur.get("status") == "approved":
                    skipped.append({"sme_id": sid, "why": "Already approved"})
                    continue
                if not consent:
                    skipped.append({"sme_id": sid, "why": "No consent to the CIC check and data sharing yet: open the case to record it"})
                    continue
                res = result_for(sid)
                if rm_review.blockers(res):
                    skipped.append({"sme_id": sid, "why": "Data contradictions remain: open the case, verify with the customer, then approve it separately"})
                    continue
                if rm_review.differs(rm_review.plan_of(engine_base(sid, res)), rm_review.plan_of(res)):
                    skipped.append({"sme_id": sid, "why": "The plan was changed from the system's recommendation: open the case to approve it with an adjustment reason"})
                    continue
                rm_review.submit(res, repo().case(sid), "approved", note=note, actor=actor, base=res)
            done.append(sid)
        except rm_review.ReviewError as e:
            skipped.append({"sme_id": sid, "why": "; ".join(e.issues)})
    audit.log("bulk_review", "PORTFOLIO", {"status": status, "reason": reason or None, "next_step": next_step or None,
                                           "selected": len(ids), "done": len(done), "skipped": len(skipped)})
    return {"status": status, "selected": len(ids), "done": done, "skipped": skipped}


@app.post("/bulk/review")
def bulk_review_form():
    f = request.form
    try:
        st = f.get("status")
        out = bulk_review(f.getlist("ids"), st, f.get("reason") if st == "flagged" else "", f.get("next_step") if st == "flagged" else "",
                          f.get(f"note_{st}", f.get("note", "")), f.get("read_ack") == "1",
                          seen={k[2:]: v for k, v in f.items() if k.startswith("v_")})
    except rm_review.ReviewError as e:
        out = {"error": e.issues, "status": f.get("status"), "keep": f.getlist("ids")}
    key = uuid.uuid4().hex[:12]
    _bulk_results[key] = out
    while len(_bulk_results) > 50:
        _bulk_results.popitem(last=False)
    back = _local(request.form.get("back"), url_for("index"))
    sep = "&" if "?" in back else "?"
    return redirect(f"{back.split('#')[0]}{sep}bulk={key}#calls")


@app.post("/api/bulk/review")
def api_bulk_review():
    b = _body()
    try:
        return jsonify(bulk_review(b.get("ids") or [], b.get("status"), b.get("reason"), b.get("next_step"), b.get("note"),
                                   b.get("read_ack") is True, current_rm()))
    except rm_review.ReviewError as e:
        return jsonify({"error": str(e), "issues": e.issues}), 422


@app.post("/case/<sme_id>/review")
@needs_consent
def review(sme_id):
    f = request.form
    view = {"customer": render_preview, "profile": render_profile}.get(f.get("from"), render_case)
    msg = stale(sme_id, f.get("ver"))
    if msg:
        audit.log("rm_review_conflict", sme_id, {"seen": f.get("ver"), "now": audit.version(sme_id)[0]})
        return view(sme_id, error=[msg], draft={k: f.get(k, "") for k in ("reason", "next_step", "note", "status")}, status=409)
    try:
        res = result_for(sme_id)
        rm_review.submit(res, repo().case(sme_id), f.get("status"), f.get("reason"), f.get("next_step"), f.get("note"), ack=f.get("ack") == "1",
                         base=engine_base(sme_id, res), adjust_reason=f.get("adjust_reason"))
    except rm_review.ReviewError as e:
        return view(sme_id, error=e.issues, draft={k: f.get(k, "") for k in ("reason", "next_step", "note", "status")}, status=422)
    if f.get("from") == "customer":
        return redirect(url_for("customer_preview", sme_id=sme_id) + "#review")
    if f.get("from") == "profile":
        return redirect(url_for("customer_profile", sme_id=sme_id))
    return _back(sme_id, "review")


def render_preview(sme_id, error=None, draft=None, status=200):
    st = audit.get_state(sme_id)
    res = result_for(sme_id)
    rv = st.get("review") or {}
    page = rv.get("page") if rv.get("status") == "approved" else rm_review.draft_page(res)
    return render_template("customer_preview.html", sme_id=sme_id, tab="customer", st=st, page=page, options=rm_review.options(), changed=_what_changed(sme_id, res),
                           r=res, v=view.build(res), facts=res["facts"], case=repo().case(sme_id), stage=view.stage(st, rm_review.options()),
                           error=error, draft=draft or {}), status


def render_profile(sme_id, error=None, draft=None, status=200):
    res = result_for(sme_id)
    st = audit.get_state(sme_id)
    accounts = repo().rows("bank_accounts", sme_id).to_dict("records")
    return render_template("profile.html", r=res, sme_id=sme_id, tab="profile", st=st, options=rm_review.options(), facts=res["facts"], changed=_what_changed(sme_id, res),
                           similar=feedback.similar(res),
                           v=view.build(res), p=view.profile(res, accounts, st, rm_review.options()), case=repo().case(sme_id),
                           mask_tax=mask_tax, error=error, draft=draft or {}), status


@app.get("/case/<sme_id>/profile")
@needs_consent
def customer_profile(sme_id):
    """The analyst's view of who the customer is: identity, business, credit, counterparties, what to verify."""
    return render_profile(sme_id)


@app.get("/case/<sme_id>/customer")
@needs_consent
def customer_preview(sme_id):
    """The RM's preview of the customer page; the customer's own address is /khach/<id>."""
    return render_preview(sme_id)


@app.get("/khach/<token>")
def customer_public(token):
    """The customer's own page. The address carries a random token made at approval (not the guessable case code);
    a new approval makes a new token, a withdrawn approval closes the page. Unknown and not-yet-approved look the same."""
    sme_id, rv = audit.find_share(token)
    if not rv:
        return render_template("blocked.html"), 403
    return render_template("customer.html", page=rv["page"], ts=rv["ts"])


@app.get("/flags")
def flags_page():
    a = {k: request.args.get(k) or None for k in ("reason", "next_step", "state")}
    seed = None if request.args.get("mau") != "0" else False
    return render_template("flags.html", f=rm_review.flags(**a), options=rm_review.options(), fb=feedback.weekly(seed),
                           seed_file=feedback.SEED.exists(), mau=request.args.get("mau"), **a)


@app.get("/api/feedback")
def api_feedback():
    """Decisions per week: kept as proposed, adjusted, flagged, and the reasons. ?mau=0 leaves the sample data out."""
    return jsonify(feedback.weekly(None if request.args.get("mau") != "0" else False))


@app.get("/feedback.csv")
def feedback_csv():
    """One row per decision (no free text), for analysis in a spreadsheet."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["ho_so", "thoi_diem", "nguoi_quyet_dinh", "nganh", "quyet_dinh", "giu_nguyen", "khuyen_nghi_he_thong", "san_pham_he_thong",
                "san_pham_chot", "nhu_cau_he_thong_vnd", "nhu_cau_chot_vnd", "ly_do_dieu_chinh", "ly_do_gan_co", "phien_ban_luat", "du_lieu_mau"])
    for d in feedback.rows(None if request.args.get("mau") != "0" else False):
        e, f = d.get("engine") or {}, d.get("final") or {}
        w.writerow([d["alias"], d["ts"], d.get("by"), d["nganh"], d["status"], d.get("agreed"), e.get("label"), e.get("product") or "",
                    f.get("product") or "", e.get("need"), f.get("need"), d.get("adjust_reason"), d.get("flag_reason"), d.get("rules"),
                    "co" if d["synthetic"] else "khong"])
    return Response(buf.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=phan_hoi_rm.csv"})


@app.get("/api/cases/<sme_id>/similar")
@needs_consent
def api_similar(sme_id):
    """What RMs decided on cases like this one (same industry and proposal). Reference only: the advice does not change."""
    return jsonify(feedback.similar(result_for(sme_id)) or {"count": 0, "text": None})


@app.get("/flags.csv")
def flags_csv():
    return Response(rm_review.flags_csv(rm_review.flags()["rows"]), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=ho_so_gan_co.csv"})


EVENTS = {"consent_recorded": "Consent recorded", "agent_call": "AI answer", "constraints_read": "Customer constraints read", "scenario_set": "Assumptions changed",
          "review_reset": "Approval withdrawn: figures changed", "rm_review": "RM decision", "rm_review_blocked": "Approval blocked",
          "rm_draft_saved": "RM edited draft", "rm_draft_cleared": "RM discarded edits", "pii_revealed": "RM viewed real details",
          "bulk_review": "Bulk action", "rm_first_visit": "New RM browser", "rm_review_conflict": "Overwrite blocked"}
TASK_NAMES = {"rm_brief": "RM brief", "credit_memo": "draft credit memo", "owner_explain": "owner version", "customer_message": "customer message",
              "data_review": "data questions", "negotiation": "supplier talking points", "qa": "Q&A",
          "portfolio_qa": "portfolio Q&A"}
REVIEW_NAMES = {"approved": "Approved, shown to customer", "flagged": "Flagged"}


def audit_row(x):
    """One log line in plain English; the raw record stays available underneath."""
    d, ev = x["details"], x["event"]
    if ev == "agent_call":
        s = f"{TASK_NAMES.get(d.get('task'), d.get('task'))}: " + ("passed checks" if d.get("guard_ok") else "failed, blocked")
        if d.get("question"):
            s += f". Question: {d['question']}"
        if d.get("rate_limited"):
            s += ". Model not called: " + ("RM" if d["rate_limited"] == "rm" else "system") + " per-minute limit reached"
        if d.get("masked"):
            s += f". {fmt.count(len(d['masked']), 'item')} masked before sending"
    elif ev == "rm_review":
        o = rm_review.options()
        s = REVIEW_NAMES.get(d.get("status"), "")
        s += f": {o['reason'].get(d['reason'])}. Next: {o['step'].get(d['next_step'])}" if d.get("reason") else ""
        s += (f". Note: {d['note']}" if d.get("note") else "")
        if d.get("edits"):
            s += f". Approved with {fmt.count(len(d['edits'].get('edits') or {}), 'section')} edited by the RM (reason: {d['edits'].get('reason')})"
        if d.get("blockers_confirmed"):
            s += f". RM confirmed verifying {fmt.count(len(d['blockers_confirmed']), 'data contradiction')}: {'; '.join(map(fmt.lc, d['blockers_confirmed']))}"
    elif ev == "rm_draft_saved":
        names = rm_review.EDITABLE
        s = "Edited " + ", ".join(names.get(k, k).lower() for k in d.get("fields") or []) + (f". Reason: {d['reason']}" if d.get("reason") else "")
    elif ev == "consent_recorded":
        s = f"CIC check: {'yes' if d.get('cic') else 'no'}; financial data use: {'yes' if d.get('data_sharing') else 'no'}"
    elif ev == "pii_revealed":
        s = f"Viewed {fmt.count(d.get('count', 0), 'real detail')}: {', '.join(d.get('tokens') or [])}"
    elif ev == "bulk_review":
        s = f"{REVIEW_NAMES.get(d.get('status'), d.get('status'))}: {d.get('selected')} selected, {d.get('done')} done, {d.get('skipped')} skipped"
    elif ev == "rm_first_visit":
        s = f"Code {d.get('rm')} issued to a new browser"
    elif ev == "rm_review_conflict":
        s = "Decision made on an outdated page after someone else had updated the case; nothing was overwritten"
    elif ev == "rm_review_blocked":
        s = "; ".join(d.get("issues") or [])
    elif ev == "scenario_set":
        sc = d.get("scenario") or d
        parts = [m.get("label") or m.get("direction", "") for m in sc.get("moves") or []]
        stv = sc.get("stress") or {}
        if stv:
            parts.append("Scenario: " + ", ".join(x for x in (f"buyers pay {stv['delay_days']} days late" if stv.get("delay_days") else "",
                                                              f"receipts down {fmt.pct(stv['revenue_drop'], 0)}" if stv.get("revenue_drop") else "",
                                                              f"safety buffer {fmt.vnd(stv['buffer'])}" if "buffer" in stv else "") if x))
        s = "; ".join(parts) or "No assumptions left"
    else:
        s = d.get("text") or d.get("reason") or ""
    summary = s[:1].upper() + s[1:]
    sme = x["case"][3:] if str(x.get("case", "")).startswith("DN-SME") else None
    return {**x, "label": EVENTS.get(ev, ev), "summary": summary, "raw": json.dumps({k: v for k, v in d.items() if k != "model"}, ensure_ascii=False, indent=1),
            "sme": sme, "tokens": bool(pii.TOKEN.search(summary.replace(x.get("case", "") or "", "")))}


@app.get("/audit")
def audit_page():
    sme = request.args.get("case")
    rows = [audit_row(x) for x in audit.read_log(sme)]
    head = {}
    if sme and sme in set(repo().cases.sme_id) and audit.has_consent(sme):  # the case header shows figures, so only after the customer agreed
        res, st = result_for(sme), audit.get_state(sme)
        head = dict(r=res, v=view.build(res), facts=res["facts"], st=st, options=rm_review.options(), case=repo().case(sme),
                    stage=view.stage(st, rm_review.options()), sme_id=sme, tab="audit")
    return render_template("audit.html", rows=rows, log_case=sme, **head)



# ---------------------------------------------------------------- JSON API (docs/API.md)
def _err(code, msg):
    return jsonify({"error": msg}), code


def _body():
    b = request.get_json(silent=True)
    return b if isinstance(b, dict) else {}


@app.get("/api/cases")
def api_cases():
    limit = min(200, max(1, request.args.get("limit", 50, type=int)))
    df = repo().list_cases(request.args.get("scope"), request.args.get("q"), limit)
    return jsonify([{**r, "alias": alias(r["sme_id"])} for r in df.to_dict("records")])


@app.get("/api/radar")
def api_radar():
    a = request.args
    out = radar.scan(a.get("segment"), a.get("group"), a.get("industry"), max(1, a.get("limit", 50, type=int)))
    rows = [{**r, "first_date": r["first_date"].isoformat() if r["first_date"] else None} for r in out["rows"]]
    return jsonify({**out, "rows": rows})


@app.post("/api/cases/<sme_id>/consent")
def api_consent(sme_id):
    _case_or_404(sme_id)
    b = _body()
    c = audit.record_consent(sme_id, b.get("cic") is True, b.get("data_sharing") is True, current_rm())
    return jsonify(c), (200 if audit.has_consent(sme_id) else 422)


@app.get("/api/cases/<sme_id>/result")
@needs_consent
def api_result(sme_id):
    return jsonify(result_for(sme_id))


@app.post("/api/cases/<sme_id>/scenario")
@needs_consent
def api_scenario(sme_id):
    b = _body()
    raw = b.get("moves") or []
    if not isinstance(raw, list) or len(raw) > MAX_MOVES:
        return _err(422, f"Invalid scenario: moves must be a list of at most {MAX_MOVES} items")
    try:
        # each move is rebuilt from the open bill or invoice it names, as on the page: no amount, week or label
        # comes from the caller, so no free text reaches the model or the log through a scenario
        moves = []
        for m in raw:
            days = int(m["days"])
            if not days or abs(days) > 120 or m["kind"] not in ("supplier", "customer"):
                raise ValueError("days from 1 to 120, kind = supplier | customer")
            mv = _build_move(sme_id, m["kind"], str(m["item"]), days)
            if not 1 <= mv["from_week"] <= P("horizon_weeks"):
                raise ValueError(f"{mv['item']} is outside the 26-week forecast")
            moves = [x for x in moves if x["item"] != mv["item"]] + [mv]
        sc = {"moves": moves, "as_of": b.get("as_of"), "prefs": PR.clean(b.get("prefs")), "stress": clean_stress(b.get("stress"))}
        sc = {k: v for k, v in sc.items() if v}
        run_case(sme_id, sc, extras=False)  # validate before saving
    except StopIteration:
        return _err(422, "Invalid scenario: no open invoice with this code")
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        return _err(422, f"Invalid scenario: {e}")
    _save_scenario(sme_id, sc, "Forecast scenario changed")
    return jsonify(result_for(sme_id)["forecast"])


@app.get("/api/cases/<sme_id>/sensitivity")
@needs_consent
def api_sensitivity(sme_id):
    """Recompute under the RM's assumptions without saving anything (docs/API.md). ?delay_days=0-30&revenue_drop=0-0.4&buffer=0-500000000"""
    a = request.args
    stress = clean_stress({k: a.get(k) for k in STRESS_LIMITS})
    saved = {k: v for k, v in audit.get_scenario(sme_id).items() if k != "stress"}
    base = result_for(sme_id, saved)
    if stress.get("buffer") == _mil(base["forecast"]["buffer"]):
        stress.pop("buffer")
    new = result_for(sme_id, {**saved, "stress": stress}) if stress else base
    if request.args.get("format") == "html":
        return render_template("_sensitivity.html", base=base, new=new, stress=stress, x=view.explain_change(base, new, stress),
                               sc=view.sens_chart(base, new), rows=view.sens_rows(base, new))
    pick = lambda r: {"first_short_week": r["forecast"]["first_negative_week"] or r["forecast"]["first_below_buffer_week"], "weeks_negative": r["forecast"]["weeks_negative"],
                      "factual_deficit": r["forecast"]["factual_deficit"], "need": r["forecast"]["need"], "buffer": r["forecast"]["buffer"],
                      "decision": r["recommendation"]["decision"], "label": r["recommendation"]["label"],
                      "product": r["recommendation"]["plan"]["code"] if r["recommendation"]["lending"] else None,
                      "cost": r["recommendation"]["plan"]["cost"] if r["recommendation"]["lending"] else None,
                      "repayment_date": r["recommendation"]["plan"].get("repayment_date") if r["recommendation"]["lending"] else None,
                      "balances": [w["B"] for w in r["forecast"]["weeks"]]}
    return jsonify({"stress": stress, "base": pick(base), "scenario": pick(new), "explanation": view.explain_change(base, new, stress)})


@app.post("/api/cases/<sme_id>/draft")
@needs_consent
def api_draft(sme_id):
    b = _body()
    try:
        d = rm_review.save_draft(result_for(sme_id), repo().case(sme_id), {**((audit.get_draft(sme_id) or {}).get("edits") or {}), **{k: b[k] for k in rm_review.EDITABLE if k in b}}, b.get("reason"), current_rm())
    except rm_review.ReviewError as e:
        return jsonify({"error": str(e), "issues": e.issues}), 422
    return jsonify({"saved": bool(d), "draft": d})


@app.post("/api/cases/<sme_id>/constraints")
@needs_consent
def api_constraints(sme_id):
    """Read the customer's words, apply the constraints found and return the new recommendation."""
    got = read_constraints(str(_body().get("text", ""))[:500], sme_id, repo().case(sme_id))
    if not got["constraints"]:
        return jsonify({**got, "applied": False})
    sc = dict(audit.get_scenario(sme_id))
    sc["prefs"] = {**(sc.get("prefs") or {}), **got["constraints"]}
    _save_scenario(sme_id, sc, "Customer constraints changed")
    rec = result_for(sme_id)["recommendation"]
    return jsonify({**got, "applied": True, "decision": rec["decision"], "label": rec["label"], "product": rec["plan"]["code"] if rec["lending"] else None})


@app.post("/api/cases/<sme_id>/agent/<task>")
@needs_consent
def api_agent(sme_id, task):
    question = str(_body().get("question") or "")[:500] or None
    try:
        return jsonify(run_task(task, result_for(sme_id), repo().case(sme_id), question))
    except ValueError as e:
        return _err(400, str(e))


@app.post("/api/portfolio/ask")
def api_portfolio_ask():
    """The assistant on pages without a case: answers from the portfolio figures shown on the main page."""
    try:
        return jsonify(run_portfolio(str(_body().get("question") or "")))
    except ValueError as e:
        return _err(400, str(e))


@app.post("/api/cases/<sme_id>/review")
@needs_consent
def api_review(sme_id):
    b = _body()
    try:
        res = result_for(sme_id)
        return jsonify(rm_review.submit(res, repo().case(sme_id), b.get("status"), b.get("reason"), b.get("next_step"),
                                        b.get("note"), current_rm(), ack=b.get("ack_blockers") is True,
                                        base=engine_base(sme_id, res), adjust_reason=b.get("adjust_reason")))
    except rm_review.ReviewError as e:
        return jsonify({"error": str(e), "issues": e.issues}), 422


@app.get("/api/cases/<sme_id>/customer-view")
@needs_consent
def api_customer(sme_id):
    rv = audit.get_state(sme_id).get("review")
    if not rv or rv["status"] != "approved":
        return _err(403, "The recommendation has not been approved by an RM")
    return jsonify({"case": alias(sme_id), "page": rv["page"], "text": page_text(rv["page"]), "approved_by": rv["by"], "ts": rv["ts"],
                    "url": url_for("customer_public", token=rv["share"]) if rv.get("share") else None, "disclaimer": DISCLAIMER})


@app.post("/api/cases/<sme_id>/reveal")
@needs_consent
def api_reveal(sme_id):
    """Put the real values back into a masked log line, for an RM only, after the customer agreed. Only this customer's
    own tokens are mapped back: another company's code (DN-SME....) stays a code. Each reveal is itself logged."""
    text = str(_body().get("text") or "")[:4000]
    tokens = sorted(set(pii.TOKEN.findall(text)))
    audit.log("pii_revealed", sme_id, {"tokens": tokens, "count": len(tokens)})
    return jsonify({"text": pii.reveal(sme_id, text), "tokens": tokens})


@app.get("/api/flags")
def api_flags():
    return jsonify(rm_review.flags(*(request.args.get(k) or None for k in ("reason", "next_step", "state"))))


@app.get("/api/audit")
def api_audit():
    return jsonify(audit.read_log(request.args.get("case")))


def _handler(code):
    def handle(e):
        msg = getattr(e, "description", "")
        if request.path.startswith("/api/"):
            return _err(code, msg)
        return render_template("error.html", code=code, msg=msg), code
    return handle


for _code in (400, 401, 403, 404, 409, 413, 415, 422, 429):
    app.register_error_handler(_code, _handler(_code))


SETUP_HINT = "python scripts/setup_data.py <path-to-dataset.zip>"


@app.errorhandler(DatasetMissing)
def dataset_missing(e):
    # the exception text names a folder on the server; the page only says what to run
    msg = f"The dataset is not installed. Run: {SETUP_HINT}, then reload this page."
    if request.path.startswith("/api/"):
        return _err(503, msg)
    return render_template("error.html", code=503, msg=msg), 503


if __name__ == "__main__":
    try:
        radar.scan()  # load the data and prepare the portfolio scan before the first request
    except DatasetMissing as e:
        print(f"{e}\nThe server will start anyway; pages answer 503 until the dataset is installed.")
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 8000)), debug=False)
