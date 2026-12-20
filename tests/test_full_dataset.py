"""Every one of the 1,350 cases, end to end (about 2 minutes). Not run by default: `pytest -m slow`.

Checks that hold for every case, not only the four situations: no crash, no NaN, a decision for every need,
the recommended plan ranked first, no loan advised while the balance never goes negative and a supplier
extension covers the need, and VPBank comparison wording that matches the sign of the difference."""
import math

import pytest

from app import view
from wcf.agent import narrator
from wcf.agent.context import build_context
from wcf.data import repo
from wcf.pipeline import run_case

pytestmark = pytest.mark.slow


def _numbers(x):
    if isinstance(x, dict):
        for v in x.values():
            yield from _numbers(v)
    elif isinstance(x, (list, tuple)):
        for v in x:
            yield from _numbers(v)
    elif isinstance(x, float):
        yield x


def test_every_case_runs_and_stays_consistent():
    bad = []
    for s in repo().cases.sme_id:
        r = run_case(s, extras=False)
        view.build(r)  # the screens too: they must open for every case
        rec, need = r["recommendation"], r["facts"]["need"]["value"]
        if need and not rec["decision"]:
            bad.append((s, "no decision"))
        if any(math.isnan(v) or math.isinf(v) for v in _numbers(r["facts"])):
            bad.append((s, "NaN or inf in facts"))
        plan = rec.get("plan")
        if rec["lending"] and plan and not rec.get("combo") and plan.get("rank") != 1:
            bad.append((s, f"plan ranked {plan.get('rank')}"))
        if rec["lending"] and r["facts"]["factual_deficit"]["value"] <= 0 and any(
                o["code"] == "NC-SUPPLIER" and (o.get("coverage") or 0) >= 0.7 for o in r["options"]["non_credit"]):
            bad.append((s, "loan advised although the supplier extension covers a buffer-only need"))
        alt = rec.get("vpbank_alt")
        if alt and alt.get("status") == "eligible":
            if not alt["what_would_make_it_better"]:
                bad.append((s, "VPBank alternative without a condition"))
            if "than the proposed plan -" in (narrator._vpbank(build_context(r)) or ""):
                bad.append((s, "negative cost difference in the wording"))
    assert not bad, bad[:10]
