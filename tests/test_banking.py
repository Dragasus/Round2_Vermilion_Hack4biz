"""Banking views added on top of the reference forecast (wcf/debt.py): principal of existing loans, value for the bank."""
import re

import pytest

from wcf.data import repo
from wcf.pipeline import run_case


@pytest.fixture(scope="module")
def cases():
    return {s: run_case(s) for s in ("SME0009", "SME1091", "SME0007", "SME1319")}


def test_rollover_stress_never_changes_the_reference_figures(cases):
    r = cases["SME0009"]
    assert round(r["forecast"]["factual_deficit"] / 1e7) == 496 and r["forecast"]["need"] == 5_306_000_000  # Appendix A figures as before
    assert r["recommendation"]["plan"]["code"] == "P-MB-WC"
    ds = r["analysis"]["debt_service"]
    debt = float(repo().case("SME0009").du_no_hien_huu_vnd)
    assert ds["principal_26w"] == pytest.approx(debt * 26 / 52)
    assert ds["after_loan"] and ds["min_after"] < r["recommendation"]["after"]["min_after"]
    assert r["facts"]["debt_principal_26w"]["formula"]  # traceable


def test_rollover_warning_names_the_assumption_and_the_question(cases):
    w = [x for x in cases["SME0009"]["recommendation"]["warnings"] if x["code"] == "R10"]
    assert w and "giả định" in w[0]["text"] and "lịch trả gốc" in w[0]["text"]
    # CIC group 1 and EBITDA above 1.2x interest: the line is likely renewed, so not a high-level warning
    assert not cases["SME0009"]["analysis"]["debt_service"]["renewal_at_risk"] and w[0]["level"] == "trung bình"


def test_rollover_warning_is_high_only_when_renewal_is_at_risk(cases):
    r = cases["SME1091"]  # CIC group 2
    ds = r["analysis"]["debt_service"]
    w = [x for x in r["recommendation"]["warnings"] if x["code"] == "R10"]
    assert ds["renewal_at_risk"] and w and w[0]["level"] == ("cao" if ds["first_negative_week"] and min(x["B"] for x in r["recommendation"]["after"]["weeks"]) >= 0 else "trung bình")


def test_assumed_dscr_is_lower_than_interest_cover(cases):
    for s in ("SME0009", "SME1091"):
        r = cases[s]
        assert r["analysis"]["debt_service"]["dscr"] < r["analysis"]["capacity"]["cover"]


def test_bank_value_for_a_recommended_vpbank_product(cases):
    b = cases["SME1091"]["recommendation"]["bank_value"]
    assert b["basis"] == "phương án đề xuất" and b["code"] == "P-VPB-FACT"
    assert b["profit"] == pytest.approx(b["income"] - b["funding"] - b["expected_loss"] - b["opex"])
    assert b["parts"][0]["lgd"] == 0.20 and b["parts"][0]["pd"] == 0.10  # receivable-backed, CIC group 2


def test_bank_value_shows_the_vpbank_alternative_but_never_changes_the_ranking(cases):
    r = cases["SME0009"]
    b = r["recommendation"]["bank_value"]
    assert b["code"] == "P-VPB-REV" and "thay thế" in b["basis"]
    assert r["recommendation"]["ranked"][0]["code"] == "P-MB-WC"  # the market product stays first


def test_no_bank_value_when_borrowing_is_not_advised(cases):
    assert cases["SME0007"]["recommendation"]["bank_value"] is None
    assert cases["SME1319"]["recommendation"]["bank_value"] is None


def test_bank_value_stays_off_the_customer_page(cases):
    from wcf.customer import customer_page, page_text
    text = page_text(customer_page(cases["SME1091"]))
    assert not re.search(r"tổn thất dự kiến|chi phí vốn của ngân hàng|Giá trị cho VPBank", text, re.I)


# ---------------------------------------------------------------- second business review
def test_vpbank_comparison_states_direction_and_coverage():
    from wcf.agent.context import build_context
    from wcf.agent import narrator
    txt = narrator._vpbank(build_context(run_case("SME0001")))
    assert "phương án đề xuất -" not in txt and "rẻ hơn" in txt and "chỉ phủ" in txt


def test_vpbank_alternative_prefers_coverage_and_always_names_a_condition():
    a = run_case("SME0058")["recommendation"]["vpbank_alt"]
    assert a["what_would_make_it_better"] and a.get("main_blocked")


def test_recommended_plan_is_rank_one():
    for s in ("SME0823", "SME1070", "SME1325"):
        rec = run_case(s)["recommendation"]
        if rec.get("plan") and not rec.get("combo"):
            assert rec["plan"]["rank"] == 1, s


def test_missing_papers_that_cannot_be_ready_in_time_are_flagged():
    w = {x["code"]: x for x in run_case("SME0031")["recommendation"]["warnings"]}
    assert w["R11"]["level"] == "cao"


def test_not_borrowing_still_sizes_the_cash_hole():
    acts = run_case("SME0007")["recommendation"]["actions"]
    hole = next(a for a in acts if a["title"].startswith("Chuẩn bị nguồn bù"))
    assert hole["amount"] > 3e9


def test_supplier_extension_replaces_a_loan_when_cash_never_goes_negative():
    for s in ("SME0119", "SME0293"):
        r = run_case(s)
        rec = r["recommendation"]
        assert rec["decision"] == "khong_vay_dung_dem_ncc" and not rec["lending"]
        assert r["facts"]["factual_deficit"]["value"] == 0
        assert any(a["kind"] == "dieu_kien" and a["title"].startswith("Vay dự phòng") for a in rec["actions"])


def _row(code, amount, cost, cap=None, src="khac"):
    return {"code": code, "amount": amount, "cost": cost, "capacity": cap, "source_type": src}


def test_combination_rules_on_built_rows():
    from wcf.recommend import try_combo, try_two
    lim = _row("P-EXIST", 400, 4, src="han_muc_hien_huu")
    loan = _row("P-X", 1000, 30, cap=1000)
    c = try_combo([loan, lim], 1000)
    assert [p["code"] for p in c["parts"]] == ["P-EXIST", "P-X"] and c["parts"][1]["amount"] == 600 and c["cost"] == 4 + 18
    assert try_combo([loan], 1000) is None                                 # no existing limit
    two = try_two([_row("P-A", 600, 12), _row("P-B", 800, 16, cap=300)], 1000)
    assert two["amount"] == 900 and abs(two["coverage"] - 0.9) < 1e-9 and two["cost"] == 12 + 6
