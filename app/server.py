"""Flask UI + JSON API. Run: python -m app.server  (http://127.0.0.1:8000)

Journey: choose case -> record consent (CIC + data) -> Analyze / Forecast / Evaluate /
Recommend -> AI drafts (guarded) -> RM review and approval -> customer view.
The app never disburses, signs or transacts, and never states that a loan is approved.
"""
import json
import os
import sys
from functools import lru_cache
from pathlib import Path

from flask import Flask, abort, jsonify, redirect, render_template, request, url_for

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except Exception:  # optional
    pass

from wcf import audit, fmt  # noqa: E402
from wcf.agent.agent import run_task  # noqa: E402
from wcf.agent.llm import settings as llm_settings  # noqa: E402
from wcf.agent.prompts import DISCLAIMER  # noqa: E402
from wcf.data import repo  # noqa: E402
from wcf.forecast import week_of  # noqa: E402
from wcf.pipeline import run_case  # noqa: E402
from wcf.privacy import alias  # noqa: E402

from .charts import balance_chart, flows_chart  # noqa: E402

app = Flask(__name__)
DEMO = [
    {"id": "SME0009", "title": "Thiếu vốn, nhiều lựa chọn", "scope": "Thị trường", "note": "Nhà phân phối nhập hàng trước mùa cao điểm"},
    {"id": "SME1091", "title": "Tư vấn trong phạm vi VPBank", "scope": "VPBank", "note": "Khách lớn còn nợ nhiều"},
    {"id": "SME0007", "title": "Không nên vay", "scope": "Thị trường", "note": "Biên lợi nhuận mỏng so với chi phí vận hành"},
    {"id": "SME1301", "title": "Hộ kinh doanh (tình huống đội chọn)", "scope": "VPBank", "note": "Không có báo cáo tài chính, dùng dữ liệu thay thế"},
]
TASK_ORDER = ["rm_brief", "data_review", "customer_message"]


@lru_cache(maxsize=64)
def _cached(sme_id, scenario_json):
    return run_case(sme_id, json.loads(scenario_json) or None)


def result_for(sme_id):
    return _cached(sme_id, json.dumps(audit.get_scenario(sme_id), sort_keys=True))


def _case_or_404(sme_id):
    try:
        return repo().case(sme_id)
    except KeyError:
        abort(404, description=f"Không có hồ sơ {sme_id}")


@app.template_filter("vnd")
def _vnd(x, short=True):
    return fmt.vnd(x, short)


@app.template_filter("pct")
def _pct(x, digits=1):
    return fmt.pct(x, digits)


@app.template_filter("d")
def _d(x):
    return fmt.d(x)


def fig(facts, key, short=True):
    """Render a traced figure: value + tooltip with its source / formula (case 6.4)."""
    from markupsafe import Markup, escape
    f = facts.get(key)
    if not f:
        return Markup('<span class="fig na">–</span>')
    v, u = f["value"], f["unit"]
    disp = {"VND": lambda: fmt.vnd(v, short), "%": lambda: fmt.pct(v, 2 if "rate" in key else 1), "date": lambda: fmt.d(v),
            "tuần": lambda: f"tuần {v}", "số tuần": lambda: f"{v} tuần", "ngày": lambda: f"{v} ngày"}.get(u, lambda: f"{v} {u}" if u not in ("text", "nhóm", "điểm") else str(v))()
    tip = f["label"] + (f" | Nguồn: {f['source']}" if f["source"] else "") + (f" | Công thức: {f['formula']}" if f["formula"] else "")
    return Markup(f'<span class="fig" tabindex="0" data-tip="{escape(tip)}">{escape(disp)}<sup>ⓘ</sup></span>')


app.jinja_env.globals["fig"] = fig


@app.context_processor
def _inject():
    return {"llm": llm_settings(), "alias": alias, "DISCLAIMER": DISCLAIMER}


# ---------------------------------------------------------------- pages
@app.get("/")
def index():
    q, scope = request.args.get("q", ""), request.args.get("scope", "")
    rows = repo().list_cases(scope or None, q or None, limit=60).to_dict("records") if (q or scope) else []
    return render_template("index.html", demo=DEMO, rows=rows, q=q, scope=scope)


@app.get("/case/<sme_id>")
def case_page(sme_id):
    case = _case_or_404(sme_id)
    if not audit.has_consent(sme_id):
        return render_template("consent.html", sme_id=sme_id, case=case)
    res = result_for(sme_id)
    st = audit.get_state(sme_id)
    pos = res["forecast"]
    return render_template("case.html", r=res, case=case, st=st, facts=res["facts"],
                           chart=balance_chart(pos["weeks"], pos["buffer"]), flows=flows_chart(pos["weeks"]),
                           scenario=audit.get_scenario(sme_id), tasks=TASK_ORDER)


@app.post("/case/<sme_id>/consent")
def consent(sme_id):
    _case_or_404(sme_id)
    audit.record_consent(sme_id, request.form.get("cic") == "on", request.form.get("data") == "on")
    if not audit.has_consent(sme_id):
        return render_template("consent.html", sme_id=sme_id, case=repo().case(sme_id), error="Cần cả hai đồng ý để tiếp tục.")
    return redirect(url_for("case_page", sme_id=sme_id))


def _build_scenario(sme_id, kind, item_id, days):
    res = result_for(sme_id)
    an = res["analysis"]
    from datetime import date, timedelta
    if kind == "supplier":
        it = next(i for i in an["payables"]["items"] if i["id"] == item_id)
        d0 = date.fromisoformat(it["han"])
        return {"direction": "outflow", "amount": it["con_lai"], "from_week": week_of(d0), "to_week": week_of(d0 + timedelta(days=days)),
                "label": f"NCC giãn {item_id} thêm {days} ngày"}
    it = next(i for i in an["receivables"]["items"] if i["id"] == item_id)
    d0 = date.fromisoformat(it["du_kien"])
    return {"direction": "inflow", "amount": it["con_lai"], "from_week": week_of(d0), "to_week": week_of(d0 + timedelta(days=days)),
            "label": f"Khách trả {item_id} chậm {days} ngày" if days > 0 else f"Khách trả {item_id} sớm {-days} ngày"}


@app.post("/case/<sme_id>/whatif")
def whatif(sme_id):
    _case_or_404(sme_id)
    if request.form.get("clear"):
        audit.set_scenario(sme_id, {})
    else:
        try:
            mv = _build_scenario(sme_id, request.form["kind"], request.form["item"], int(request.form["days"]))
        except (KeyError, StopIteration, ValueError):
            abort(422, description="Kịch bản không hợp lệ")
        if not (1 <= mv["from_week"] <= 26):
            abort(422, description="Khoản này nằm ngoài 26 tuần dự báo")
        sc = audit.get_scenario(sme_id) or {"moves": []}
        sc.setdefault("moves", []).append(mv)
        audit.set_scenario(sme_id, sc)
    audit.reset_review(sme_id, "Kịch bản dự báo thay đổi")
    return redirect(url_for("case_page", sme_id=sme_id) + "#forecast")


@app.post("/case/<sme_id>/review")
def review(sme_id):
    _case_or_404(sme_id)
    if not audit.has_consent(sme_id):
        abort(409)
    res = result_for(sme_id)
    rec = res["recommendation"]
    snap = {"decision": rec["decision"], "label": rec["label"], "product": (rec.get("plan") or {}).get("code") if rec["lending"] else None,
            "need": res["forecast"]["need"], "factual_deficit": res["forecast"]["factual_deficit"], "scenario": res["scenario"]}
    msg = request.form.get("message", "").strip()
    if msg and DISCLAIMER not in msg:
        msg += "\n\n" + DISCLAIMER
    audit.record_review(sme_id, request.form["status"], request.form.get("note", ""), msg, snapshot=snap)
    return redirect(url_for("case_page", sme_id=sme_id) + "#review")


@app.get("/case/<sme_id>/customer")
def customer_view(sme_id):
    case = _case_or_404(sme_id)
    st = audit.get_state(sme_id)
    rv = st.get("review")
    if not rv or rv["status"] != "approved":
        return render_template("blocked.html", sme_id=sme_id), 403
    return render_template("customer.html", sme_id=sme_id, rv=rv, r=result_for(sme_id), case=case)


@app.get("/audit")
def audit_page():
    sme = request.args.get("case")
    return render_template("audit.html", rows=audit.read_log(sme), case=sme)


# ---------------------------------------------------------------- JSON API (docs/API.md)
def _err(code, msg):
    return jsonify({"error": msg}), code


@app.get("/api/cases")
def api_cases():
    df = repo().list_cases(request.args.get("scope"), request.args.get("q"), int(request.args.get("limit", 50)))
    return jsonify([{**r, "alias": alias(r["sme_id"])} for r in df.to_dict("records")])


@app.post("/api/cases/<sme_id>/consent")
def api_consent(sme_id):
    _case_or_404(sme_id)
    b = request.get_json(silent=True) or {}
    c = audit.record_consent(sme_id, b.get("cic", False), b.get("data_sharing", False), b.get("actor", "api"))
    return jsonify(c), (200 if audit.has_consent(sme_id) else 422)


@app.get("/api/cases/<sme_id>/result")
def api_result(sme_id):
    _case_or_404(sme_id)
    if not audit.has_consent(sme_id):
        return _err(409, "Chưa ghi nhận đồng ý tra cứu CIC và chia sẻ dữ liệu")
    return jsonify(result_for(sme_id))


@app.post("/api/cases/<sme_id>/scenario")
def api_scenario(sme_id):
    _case_or_404(sme_id)
    b = request.get_json(silent=True) or {}
    try:
        run_case(sme_id, b)  # validate
    except (ValueError, KeyError) as e:
        return _err(422, f"Kịch bản không hợp lệ: {e}")
    audit.set_scenario(sme_id, b)
    audit.reset_review(sme_id, "Kịch bản dự báo thay đổi")
    return jsonify(result_for(sme_id)["forecast"])


@app.post("/api/cases/<sme_id>/agent/<task>")
def api_agent(sme_id, task):
    case = _case_or_404(sme_id)
    if not audit.has_consent(sme_id):
        return _err(409, "Chưa ghi nhận đồng ý")
    b = request.get_json(silent=True) or {}
    try:
        return jsonify(run_task(task, result_for(sme_id), case, b.get("question")))
    except ValueError as e:
        return _err(400, str(e))


@app.post("/api/cases/<sme_id>/review")
def api_review(sme_id):
    _case_or_404(sme_id)
    if not audit.has_consent(sme_id):
        return _err(409, "Chưa ghi nhận đồng ý")
    b = request.get_json(silent=True) or {}
    try:
        rv = audit.record_review(sme_id, b.get("status"), b.get("note", ""), b.get("message", ""), b.get("actor", "api"))
    except ValueError as e:
        return _err(422, str(e))
    return jsonify(rv)


@app.get("/api/cases/<sme_id>/customer-view")
def api_customer(sme_id):
    _case_or_404(sme_id)
    rv = audit.get_state(sme_id).get("review")
    if not rv or rv["status"] != "approved":
        return _err(403, "Khuyến nghị chưa được RM duyệt")
    return jsonify({"case": alias(sme_id), "message": rv["message"], "approved_by": rv["by"], "ts": rv["ts"], "disclaimer": DISCLAIMER})


@app.get("/api/audit")
def api_audit():
    return jsonify(audit.read_log(request.args.get("case")))


@app.errorhandler(404)
def _404(e):
    if request.path.startswith("/api/"):
        return _err(404, getattr(e, "description", "not found"))
    return render_template("error.html", code=404, msg=getattr(e, "description", "")), 404


@app.errorhandler(422)
def _422(e):
    if request.path.startswith("/api/"):
        return _err(422, getattr(e, "description", "invalid"))
    return render_template("error.html", code=422, msg=getattr(e, "description", "")), 422


if __name__ == "__main__":
    repo()  # load data once
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 8000)), debug=False)
