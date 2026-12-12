"""End-to-end deterministic pipeline: Analyze -> Forecast -> Evaluate -> Recommend.
Returns one JSON-serialisable dict per case. The AI layer only reads this dict."""
from datetime import date

from .analyze import analyze
from .data import repo as default_repo
from .evaluate import evaluate_products, non_credit_options, timing
from .forecast import cash_position, week_dates
from .recommend import decide
from .trace import TraceBook


def _register_forecast(tb, pos, tm):
    tb.add("buffer", "Mức an toàn", pos["buffer"], formula="max(14/30 × chi phí vận hành tháng; 30.000.000), làm tròn nghìn", inputs=["opex_month"])
    tb.add("opening_balance", "Số dư đầu kỳ B(0)", pos["opening_balance"], source="working_capital_cases.tien_kha_dung_vnd")
    tb.add("min_balance", f"Số dư thấp nhất (tuần {pos['min_week']})", pos["min_balance"],
           formula="min B(k), B(k) = B(k-1) + thu_ky_vong_vnd - chi_ky_vong_vnd", source="weekly_cashflow_forecast")
    tb.add("min_week", "Tuần có số dư thấp nhất", pos["min_week"], unit="tuần")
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
               formula="ngày cần tiền - 03/12/2026 + số ngày tự xoay", source="working_capital_cases.so_ngay_co_the_tu_xoay")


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


def run_case(sme_id, scenario=None, repo=None):
    repo = repo or default_repo()
    case = repo.case(sme_id)
    tb = TraceBook(sme_id)
    fc = repo.rows("weekly_cashflow_forecast", sme_id)
    pos = cash_position(case, fc, scenario)
    tm = timing(case, pos)
    analysis = analyze(repo, case, tb, pos)
    _register_forecast(tb, pos, tm)
    products = evaluate_products(repo, case, pos, tm)
    ncs = non_credit_options(repo, case, pos, tm, fc, analysis)
    rec = decide(repo, case, tb, pos, tm, products, ncs, analysis)
    plan = rec["plan"]
    result = {
        "sme_id": sme_id, "case_alias": f"DN-{sme_id}",
        "scope": case.pham_vi_tu_van, "scenario": scenario or {},
        "analysis": analysis, "forecast": pos, "timing": tm,
        "options": {"products": products, "non_credit": ncs},
        "recommendation": rec,
        "documents": plan["documents"] if plan and rec["lending"] else [],
        "facts": tb.to_dict(),
    }
    return _jsonable(result)
