"""Advice quality: repayment capacity, deadlines, what-if, customer limits, cheapest plan, documents, radar."""
import pytest

from wcf import prefs as PR
from wcf import radar
from wcf.data import repo
from wcf.forecast import simulate_financing, summarize
from wcf.pipeline import run_case

BILL = {"SME0009": ("AP-SME0009-0037", 4), "SME1091": ("AP-SME1091-0036", 3)}


@pytest.fixture(scope="module")
def r9():
    return run_case("SME0009")


@pytest.fixture(scope="module")
def r1091():
    return run_case("SME1091")


def _weeks(flows, b0=0.0):
    out, b = [], b0
    for i, (thu, chi) in enumerate(flows, 1):
        b += thu - chi
        out.append({"tuan": i, "thu": thu, "chi": chi, "B": b})
    return out


# ---------------------------------------------------------------- forecast
def test_one_off_receipt_is_not_a_trend():
    """One large receipt after the low point must not be read as a recovery that repeats."""
    flows = [(0, 100)] + [(10, 12)] * 24 + [(60, 12)]
    pos = summarize(_weeks(flows), 0.0, 10.0)
    assert pos["persistent"] and pos["est_days_after_horizon"] is None


def test_loan_repaid_too_early_is_reported():
    pos = {"weeks": _weeks([(0, 100)] + [(0, 0)] * 25), "buffer": 10.0}
    ok = simulate_financing(pos, [(1, 120)], [])
    assert ok["status"] == "an_toan" and not ok["reshort"]
    early = simulate_financing(pos, [(1, 120)], [(5, 121)])
    assert early["reshort"] and early["reshort_week"] == 5 and early["reshort_amount"] == pytest.approx(101)


def test_recommended_loan_closes_the_gap(r9, r1091):
    for r in (r9, r1091):
        after = r["recommendation"]["after"]
        assert after["status"] == "an_toan" and not after["reshort"]


# ---------------------------------------------------------------- deadlines
def test_filing_deadline_and_fallback_product(r9):
    rec = r9["recommendation"]
    assert r9["timing"]["needed_by"] == "2026-12-25"
    assert rec["plan"]["submit_by"] == "2026-12-15"                 # 10 days to disburse
    assert rec["tipping"]["to"] == "P-VPB-REV" and rec["tipping"]["extra_cost"] > 0
    late = run_case("SME0009", {"as_of": "2026-12-16"}, extras=False)["recommendation"]
    assert late["plan"]["code"] == "P-VPB-REV"                            # MB no longer arrives in time


def test_days_the_customer_can_bridge_are_explained(r1091):
    p = r1091["recommendation"]["plan"]
    assert p["bridge_days"] == 7 and p["submit_by"] == "2026-12-22"
    assert p["on_time_by"] == "2026-12-15" and p["start_by"] <= p["on_time_by"]


# ---------------------------------------------------------------- what-if
@pytest.mark.parametrize("sme,need,needed_by", [("SME0009", 4_806_000_000, "2027-01-24"), ("SME1091", 3_498_000_000, "2027-01-18")])
def test_supplier_extension_moves_the_date_needed(agreed, sme, need, needed_by):
    import app.server as server
    agreed.post(f"/case/{sme}/whatif", data={"kind": "supplier", "item": BILL[sme][0], "days": "30"})
    r = server.result_for(sme)
    assert r["forecast"]["need"] == need and r["timing"]["needed_by"] == needed_by
    base = run_case(sme, extras=False)["recommendation"]["plan"]
    assert r["recommendation"]["plan"]["days_of_use"] < base["days_of_use"]
    assert r["recommendation"]["plan"]["cost"] < base["cost"]


# ---------------------------------------------------------------- customer limits
@pytest.mark.parametrize("text,key,value", [
    ("Tôi không muốn thế chấp hàng tồn", "no_collateral", True),
    ("đừng vay mấy công ty tài chính", "no_fintech", True),
    ("không muốn người mua biết", "no_buyer_notice", True),
    ("cần tiền trong 9 ngày", "max_disb_days", 9),
])
def test_customer_limits_are_read(text, key, value):
    assert PR.parse_text(text).get(key) == value


def test_not_minding_collateral_is_not_a_refusal():
    assert not PR.parse_text("Anh không ngại thế chấp").get("no_collateral")
    assert not PR.parse_text("chào em, hôm nay trời đẹp")


def test_customer_limit_changes_the_choice_and_says_what_is_missing():
    r = run_case("SME0009", {"prefs": {"no_collateral": True}}, extras=False)
    rec = r["recommendation"]
    assert all(o["code"] != "P-MB-WC" for o in rec["ranked"])
    mb = next(o for o in r["options"]["products"] if o["code"] == "P-MB-WC")
    assert "Customer does not want" in mb["gate"]
    if rec["lending"] and r["facts"]["rec_amount"]["value"] < r["forecast"]["need"]:
        assert r["facts"]["uncovered"]["value"] > 0


# ---------------------------------------------------------------- cheapest plan
@pytest.mark.parametrize("sme", ["SME0009", "SME1091"])
def test_gap_plan_is_cheaper_safe_and_has_a_fallback(sme, r9, r1091):
    r = {"SME0009": r9, "SME1091": r1091}[sme]
    g = r["gap_plan"]
    assert g["worth_it"] and g["total_cost"] < r["recommendation"]["plan"]["cost"]
    assert g["saving"] == pytest.approx(r["recommendation"]["plan"]["cost"] - g["total_cost"])
    assert min(g["after"]) >= g["buffer"] - 1                             # never below the safety level
    assert g["needs_confirm"] and g["fallback"]["code"] == r["recommendation"]["plan"]["code"]


# ---------------------------------------------------------------- price of a document
def test_confirmed_receivable_is_cheaper_but_does_not_solve_sme0009(r9):
    fact = [u for u in r9["unlocks"] if u["product"] == "P-BIDV-FACT"]
    assert fact and all(u["verdict"] in ("khong_giai_quyet", "phu_mot_phan") and not u["value"] for u in fact)


def test_document_value_is_a_cost_difference(r1091):
    plan = r1091["recommendation"]["plan"]
    for u in r1091["unlocks"]:
        if u["value"]:
            assert u["value"] == pytest.approx(plan["cost"] - u["cost"])


# ---------------------------------------------------------------- warnings
def test_late_buyer_as_repayment_source_is_flagged(r1091):
    assert any(w["code"] == "R02" and w["level"] == "high" for w in r1091["recommendation"]["warnings"])


def test_not_lending_comes_with_actions():
    rec = run_case("SME0007")["recommendation"]
    assert {"lam_ngay", "tranh_duoc"} <= {a["kind"] for a in rec["actions"]}
    assert rec["actions"][0]["per"] == "per month"


# ---------------------------------------------------------------- morning radar
def test_radar_covers_vpbank_customers_without_cic_or_products():
    s = radar.scan()
    vpb = (repo().cases["pham_vi_tu_van"] == "chi_vpbank").sum()
    assert s["total"] == vpb and sum(g["count"] for g in s["summary"]) == vpb
    assert not {"cic", "nhom_no_cic", "product", "code"} & set(s["rows"][0])
    urgent = radar.scan(group="goi_ngay")
    assert urgent["rows"] and all(x["group"] == "goi_ngay" for x in urgent["rows"])
