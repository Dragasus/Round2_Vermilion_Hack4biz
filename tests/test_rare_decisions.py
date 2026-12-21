"""Rare decision branches the sample data never reaches.

SME0009 is forced into each branch by editing the inputs of the real `decide`; the decision rules themselves are
not touched. Each test checks the decision code, the `lending` flag, and that the RM page and the customer preview render.
"""
import pytest

import app.server as server
import wcf.pipeline as pipeline
import wcf.recommend as recommend

SME = "SME0009"


@pytest.fixture(autouse=True)
def _fresh_cache():
    server._cached.cache_clear()
    yield
    server._cached.cache_clear()


def _force(monkeypatch, edit):
    """Replace the `decide` that wcf.pipeline imported by name with one that edits its inputs first."""
    real = recommend.decide

    def wrapper(repo, case, tb, pos, tm, products, ncs, analysis, prefs=None):
        pos = dict(pos)
        edit(pos, products)  # products are edited in place: rank() writes 'gate' into these dicts
        return real(repo, case, tb, pos, tm, products, ncs, analysis, prefs)

    monkeypatch.setattr(pipeline, "decide", wrapper)


def _scale_to(products, coverage, need):
    for r in products:
        if r["eligible"] and r.get("amount"):
            k = coverage * need / r["amount"]
            r["amount"], r["cost"], r["coverage"] = r["amount"] * k, r["cost"] * k, coverage


def _check(agreed, decision, lending):
    rec = server.result_for(SME)["recommendation"]
    assert rec["decision"] == decision
    assert rec["lending"] is lending
    assert agreed.get(f"/case/{SME}").status_code == 200
    assert agreed.get(f"/case/{SME}/customer").status_code == 200


def test_shortfall_only_after_week_13_means_not_yet(agreed, monkeypatch):
    def edit(pos, products):
        pos["shortage_only_after_13w"] = True
        pos["first_below_buffer_week"] = 14
    _force(monkeypatch, edit)
    _check(agreed, "chua_can_vay_ngay", False)


def test_no_recovery_means_no_short_term_loan(agreed, monkeypatch):
    def edit(pos, products):
        pos["persistent"] = True
        pos["recovers_after_horizon"] = False
    _force(monkeypatch, edit)
    _check(agreed, "khong_nen_vay_ngan_han", False)


def test_partial_cover_means_partial_financing_plus_owner_funds(agreed, monkeypatch):
    def edit(pos, products):
        keep = next(r for r in products if r["code"] == "P-MB-WC")
        for r in products:
            if r is not keep and r["eligible"]:
                r["eligible"] = False
        keep["eligible"] = True
        keep["amount"] = keep["amount"] or pos["need"]
        _scale_to([keep], 0.60, pos["need"])
    _force(monkeypatch, edit)
    _check(agreed, "tai_tro_mot_phan_va_von_chu", True)


def test_two_partial_products_together_make_a_combination(agreed, monkeypatch):
    def edit(pos, products):
        _scale_to(products, 0.42, pos["need"])
    _force(monkeypatch, edit)
    _check(agreed, "ket_hop", True)
