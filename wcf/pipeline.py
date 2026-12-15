"""End-to-end deterministic pipeline: Analyze -> Forecast -> Evaluate -> Recommend.
Returns one JSON-serialisable dict per case. The AI layer only reads this dict."""
from datetime import date

from . import debt as DEBT
from .analyze import analyze
from .data import repo as default_repo
from .evaluate import evaluate_products, non_credit_options, timing
from .forecast import cash_position, clean_stress, stress_forecast, week_dates
from .params import P, eval_date
from .planner import build_plan
from .prefs import clean, describe
from .story import money_gap
from .recommend import conditional_advice, decide
from .suppliers import negotiation
from .trace import TraceBook
from .unlock import price_documents


def _register_forecast(tb, pos, tm, stress=None):
    if stress and "buffer" in stress:
        tb.add("buffer", "Mức an toàn (RM đặt trong kịch bản)", pos["buffer"], source="Giả định của RM khi thử kịch bản")
    else:
        tb.add("buffer", "Mức an toàn", pos["buffer"], formula="max(14/30 × chi phí vận hành tháng; 30.000.000), làm tròn nghìn", inputs=["opex_month"])
    tb.add("opening_balance", "Số dư đầu kỳ B(0)", pos["opening_balance"], source="working_capital_cases.tien_kha_dung_vnd")
    tb.add("min_balance", f"Số dư thấp nhất (tuần {pos['min_week']})", pos["min_balance"],
           formula="min B(k), B(k) = B(k-1) + thu_ky_vong_vnd - chi_ky_vong_vnd", source="weekly_cashflow_forecast")
    tb.add("min_week", "Tuần có số dư thấp nhất", pos["min_week"], unit="tuần")
    gap = money_gap(pos)
    until = f"từ nay đến hết tuần {pos['min_week']}"
    tb.add("inflow_to_min", f"Tiền thu về {until}", gap["in"], formula="Σ thu_ky_vong_vnd", source="weekly_cashflow_forecast")
    tb.add("outflow_to_min", f"Tiền phải trả {until}", gap["out"], formula="Σ chi_ky_vong_vnd", source="weekly_cashflow_forecast")
    tb.add("funds_to_min", f"Tiền đang có và tiền thu về {until}", gap["funds"], formula="số dư đầu kỳ + tiền thu về", inputs=["opening_balance", "inflow_to_min"])
    tb.add("factual_deficit", "Thiếu hụt thực tế", pos["factual_deficit"], formula="max(0; -số dư thấp nhất)", inputs=["min_balance"])
    tb.add("need", "Nhu cầu vốn (gồm mức an toàn)", pos["need"], formula="làm tròn lên triệu của max(0; mức an toàn - số dư thấp nhất)", inputs=["buffer", "min_balance"])
    tb.add("need_13w", "Nhu cầu trong 13 tuần", pos["need_13w"], formula="như trên, chỉ xét tuần 1-13")
    tb.add("buffer_part", "Phần đệm an toàn trong nhu cầu", max(0, pos["need"] - pos["factual_deficit"]) if pos["need"] else 0,
           formula="nhu cầu - thiếu hụt thực tế", inputs=["need", "factual_deficit"])
    if pos["first_negative_week"]:
        s, e = week_dates(pos["first_negative_week"])
        tb.add("first_negative_week", f"Tuần bắt đầu âm tiền ({s:%d/%m}-{e:%d/%m/%Y})", pos["first_negative_week"], unit="tuần")
    if pos["first_below_buffer_week"]:
        tb.add("first_below_buffer_week", "Tuần đầu tiên dưới mức an toàn", pos["first_below_buffer_week"], unit="tuần")
    if pos["recovery_week"]:
        s, e = week_dates(pos["recovery_week"])
        tb.add("recovery_week", f"Tuần số dư trở lại trên mức an toàn ({s:%d/%m}-{e:%d/%m/%Y})", pos["recovery_week"], unit="tuần")
    tb.add("weeks_below_buffer", "Số tuần dưới mức an toàn", pos["weeks_below_buffer"], unit="số tuần")
    tb.add("closing_balance", "Số dư cuối tuần 26", pos["closing_balance"])
    if tm["needed_by"]:
        tb.add("needed_by", "Ngày cần tiền", tm["needed_by"], unit="date", source=tm["needed_by_basis"])
        tb.add("days_available", "Số ngày còn lại (gồm ngày tự xoay)", tm["days_available"], unit="ngày",
               formula=f"ngày cần tiền - {tm['as_of']:%d/%m/%Y} + số ngày tự xoay", source="working_capital_cases.so_ngay_co_the_tu_xoay")


def _jsonable(x):
    if isinstance(x, dict):
        return {k: _jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_jsonable(v) for v in x]
    if isinstance(x, date):
        return x.isoformat()
    if hasattr(x, "item"):
        return x.item()
    if x != x:  # NaN
        return None
    return x


def parse_as_of(value):
    """'Today' used by the deadline countdown. Must fall inside the forecast horizon."""
    if not value:
        return eval_date()
    d = date.fromisoformat(str(value)[:10])
    if not eval_date() <= d <= week_dates(P("horizon_weeks"))[1]:
        raise ValueError("as_of outside the forecast horizon")
    return d


def _register_plan(tb, g):
    tb.add("gap_cost", "Tổng chi phí kế hoạch lấp lỗ hổng", g["total_cost"], formula="Σ số tiền × (lãi × ngày / 365 + phí) của từng phần")
    tb.add("gap_saving", "Tiết kiệm so với vay một sản phẩm", g["saving"], formula="chi phí phương án đề xuất - chi phí kế hoạch", inputs=["rec_cost", "gap_cost"])
    tb.add("gap_financed", "Số tiền vay trong kế hoạch", g["financed"], formula="nhu cầu tính lại sau khi dời hạn trả nhà cung cấp")
    tb.add("gap_min_after", "Số dư thấp nhất sau kế hoạch", g["min_after"], formula="min B(k) sau khi dời hạn trả, rút vốn và trả nợ")


def run_case(sme_id, scenario=None, repo=None, extras=True):
    """scenario = {"moves": [...], "as_of": "YYYY-MM-DD", "prefs": {...}}, all optional.
    extras=False skips the closing plan and document pricing (faster for portfolio scans)."""
    repo = repo or default_repo()
    scenario = scenario or {}
    as_of, prefs = parse_as_of(scenario.get("as_of")), clean(scenario.get("prefs"))
    case = repo.case(sme_id)
    tb = TraceBook(sme_id)
    fc = repo.rows("weekly_cashflow_forecast", sme_id)
    stress = clean_stress(scenario.get("stress"))
    if stress:  # the RM's sensitivity test: same rows, other assumptions (forecast.stress_forecast)
        fc = stress_forecast(fc, stress)
        if "buffer" in stress:
            case = case.copy()
            case["buffer_override"] = stress["buffer"]
        scenario = {**scenario, "stress": stress}
    pos = cash_position(case, fc, scenario)
    base_pos = cash_position(case, fc) if scenario.get("moves") else pos
    tm = timing(case, pos, as_of, base_pos)
    analysis = analyze(repo, case, tb, pos, tm["needed_by"])
    _register_forecast(tb, pos, tm, stress)
    analysis["negotiation"] = negotiation(repo, case, tm["needed_by"]) if pos["need"] else None
    products = evaluate_products(repo, case, pos, tm, prefs)
    ncs = non_credit_options(repo, case, pos, tm, fc, analysis)
    rec = decide(repo, case, tb, pos, tm, products, ncs, analysis, prefs)
    # banking views the reference forecast does not give: principal of existing loans, value for the bank (wcf/debt.py)
    analysis["debt_service"] = DEBT.rollover_stress(case, pos, rec, analysis, tb)
    rec["bank_value"] = DEBT.bank_value(case, rec, tb)
    plan = rec["plan"]
    unlocks, gap_plan = [], None
    if extras and (rec["lending"] or rec["decision"] == "khong_du_dieu_kien_tin_dung"):
        unlocks = price_documents(repo, case, pos, tm, prefs, products, plan if rec["lending"] else None)
        rec["conditional"] = conditional_advice(unlocks)
        for i, u in enumerate(unlocks):
            if u["value"]:
                tb.add(f"doc_value_{i}", "Giá trị giấy tờ: " + u["title"], u["value"], formula=f"chi phí {plan['code']} - chi phí {u['product']} khi chạy lại với giấy tờ này")
    if extras and rec["lending"]:
        gap_plan = build_plan(repo, case, fc, base_pos, scenario, as_of, prefs, analysis,
                              {"code": plan["code"], "name": plan["name"], "cost": rec["combo"]["cost"] if rec["combo"] else plan["cost"],
                               "submit_by": plan["submit_by"], "start_by": plan["start_by"]})
        if gap_plan:
            _register_plan(tb, gap_plan)
    result = {
        "sme_id": sme_id, "case_alias": f"DN-{sme_id}",
        "scope": case.pham_vi_tu_van, "scenario": scenario, "prefs": prefs, "prefs_text": describe(prefs), "as_of": as_of,
        "analysis": analysis, "forecast": pos, "timing": tm,
        "options": {"products": products, "non_credit": ncs},
        "recommendation": rec, "gap_plan": gap_plan, "unlocks": unlocks,
        "documents": plan["documents"] if plan and rec["lending"] else [],
        "facts": tb.to_dict(),
    }
    return _jsonable(result)
