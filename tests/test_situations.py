"""The four demonstration situations (case section 7) and edge cases.
Expected values are the engine's documented method, not a hidden answer key."""
import pytest

from wcf.pipeline import run_case


@pytest.fixture(scope="module")
def res():
    return {s: run_case(s) for s in ["SME0009", "SME1091", "SME0007", "SME1319", "SME0011", "SME0006", "SME0003", "SME0018"]}


def test_sme0009_shortage_with_several_alternatives(res):
    r = res["SME0009"]
    f, rec = r["forecast"], r["recommendation"]
    assert f["first_negative_week"] == 4 and f["min_week"] == 4
    assert f["factual_deficit"] == pytest.approx(4_959_512_000)
    assert f["need"] == 5_306_000_000 and f["buffer"] == 345_848_000
    assert f["recovery_week"] == 21
    eligible = {o["code"] for o in rec["ranked"]}
    assert {"P-MB-WC", "P-VPB-REV", "P-TCB-OD"} <= eligible  # at least two alternatives compared
    assert rec["lending"] and rec["plan"]["code"] == "P-MB-WC"
    alt = rec["vpbank_alt"]
    assert alt["status"] == "eligible" and alt["product"]["code"] == "P-VPB-REV"
    assert alt["cost_diff"] > 0 and alt["what_would_make_it_better"]
    assert rec["plan"]["repayment_source"] and r["facts"]["rec_amount"]["value"] == 5_306_000_000


def test_sme1091_vpbank_scope_only(res):
    r = res["SME1091"]
    rec = r["recommendation"]
    assert r["scope"] == "chi_vpbank"
    assert all(o["provider"] == "VPBank" for o in r["options"]["products"])
    assert rec["plan"]["code"] == "P-VPB-FACT"
    assert "AR-SME1091-0061" in rec["plan"]["repayment_source"]  # named receivable that ends the shortage
    rev = next(o for o in r["options"]["products"] if o["code"] == "P-VPB-REV")
    assert not rev["eligible"] and rev["blocking_condition"] == 10  # CIC 2, no collateral
    assert {o["code"] for o in r["options"]["non_credit"]} >= {"NC-SUPPLIER", "NC-OWNER"}
    assert rec["vpbank_alt"] is None  # not needed in VPBank scope


def test_sme0007_do_not_borrow(res):
    r = res["SME0007"]
    rec = r["recommendation"]
    assert rec["decision"] == "khong_nen_vay_thieu_hut_co_cau"
    assert not rec["lending"]
    assert rec["bank_would_consider"]  # a bank could lend, the agent still advises against it
    assert r["facts"]["ebitda_avg_3m"]["value"] < 0
    assert r["forecast"]["recovery_week"] is None


def test_household_business_alternative_data(res):
    r = res["SME1319"]
    rec = r["recommendation"]
    assert r["analysis"]["profile"]["household"]
    assert {"D15", "D16", "D17"} <= {c["code"] for c in r["analysis"]["data_checks"]}
    assert all(o["code"] != "P-VPB-REV" or not o["eligible"] for o in r["options"]["products"])
    # profit covers 0.14 of the interest already being paid: a bank may consider it, the agent does not advise it
    assert r["analysis"]["capacity"]["cover"] < 0.2
    assert rec["decision"] == "can_xac_minh_kha_nang_tra_no" and not rec["lending"]
    assert rec["bank_would_consider"] and rec["actions"]
    household = next(o for o in r["options"]["products"] if o["code"] == "P-VPB-HKD")
    assert not any("financial statements" in d.lower() for d in household["missing_docs"])  # households have no financial statements


def test_loss_making_contract_is_not_financed(res):
    rec = res["SME0011"]["recommendation"]
    assert rec["decision"] == "khong_nen_vay_hop_dong_lo" and not rec["lending"]


def test_overdue_debt_not_eligible(res):
    r = res["SME0006"]
    assert r["recommendation"]["decision"] == "khong_du_dieu_kien_tin_dung"
    assert all(not o["eligible"] for o in r["options"]["products"])


def test_no_shortage(res):
    r = res["SME0003"]
    assert r["forecast"]["need"] == 0 and r["recommendation"]["decision"] == "khong_can_von"


def test_marketplace_pending_blocks_unsecured(res):
    r = res["SME0018"]
    nv = next(o for o in r["options"]["products"] if o["code"] == "P-NV-FAST")
    assert not nv["eligible"] and nv["blocking_condition"] == 9
    assert r["recommendation"]["plan"]["group"] == "tmdt"


def test_factual_deficit_separate_from_buffer(res):
    for r in res.values():
        f = r["forecast"]
        if f["need"]:
            assert f["need"] >= f["factual_deficit"]
            assert r["facts"]["buffer_part"]["value"] == pytest.approx(f["need"] - f["factual_deficit"])


def test_what_if_supplier_extension_reduces_need():
    base = run_case("SME0009")
    mv = {"moves": [{"direction": "outflow", "amount": 5_779_504_000, "from_week": 4, "to_week": 10, "label": "test"}]}
    alt = run_case("SME0009", mv)
    assert alt["forecast"]["need"] < base["forecast"]["need"]
    assert alt["forecast"]["scenario_applied"]


def test_every_recommendation_figure_is_traceable(res):
    for r in res.values():
        for k, f in r["facts"].items():
            assert f["source"] or f["formula"] or f["label"], k
