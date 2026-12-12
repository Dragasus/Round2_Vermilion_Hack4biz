"""The engine must reproduce the organiser's practice set exactly (Appendix A)."""
import pandas as pd
import pytest

from wcf import eligibility as EL
from wcf.data import repo
from wcf.forecast import cash_position


@pytest.fixture(scope="module")
def R():
    return repo()


def test_reference_cash_position_matches_practice_set(R):
    ref = pd.read_csv(R.dir / "practice_set" / "practice_t1_cashflow.csv", encoding="utf-8-sig")
    for r in ref.itertuples():
        pos = cash_position(R.case(r.case_id), R.rows("weekly_cashflow_forecast", r.case_id))
        assert abs(pos["min_balance"] - r.so_du_thap_nhat_vnd) <= 1, r.case_id
        assert pos["min_week"] == r.tuan_so_du_thap_nhat, r.case_id
        expected_neg = None if pd.isna(r.tuan_am_dau_tien) else int(r.tuan_am_dau_tien)
        assert pos["first_negative_week"] == expected_neg, r.case_id


def test_eligibility_matches_practice_set(R):
    ref = pd.read_csv(R.dir / "practice_set" / "practice_t1_eligibility.csv", encoding="utf-8-sig")
    products = R.products.set_index("ma_san_pham")
    mismatches = []
    for r in ref.itertuples():
        p = products.loc[r.ma_san_pham]
        p = p.copy()
        p["ma_san_pham"] = r.ma_san_pham
        ok, _, why = EL.check(R.case(r.case_id), p)
        if int(ok) != int(r.phu_hop):
            mismatches.append((r.case_id, r.ma_san_pham, r.ly_do, why))
    assert not mismatches, mismatches[:5]
    assert len(ref) == 684
