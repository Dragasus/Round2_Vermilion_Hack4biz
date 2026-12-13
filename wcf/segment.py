"""Layer for the team's focus segment (B2B distribution of consumer goods and pharmaceuticals).
It adds flags and a separately labelled collection-risk line. It never changes the Appendix A
figures (B(k), factual deficit, need)."""
from datetime import timedelta

from .forecast import week_of
from .params import P, tet_date


def is_focus(case):
    return case.ma_nganh in P("focus_industries")


def collection_risk(repo, case):
    """Expected shortfall on open receivables: sum of amount x (1 - probability of collection)."""
    ar = repo.rows("accounts_receivable", case.sme_id)
    ar = ar[ar.con_lai_vnd > 0]
    prob = repo.rows("customers", case.sme_id).set_index("customer_id").xac_suat_thu
    return float((ar.con_lai_vnd * (1 - ar.customer_id.map(prob).fillna(1.0))).sum())


def tet_flag(case, needed_by):
    """Shortage falls in the weeks before Tet, when distributors pay for stock before selling it."""
    tet = tet_date()
    if not is_focus(case) or needed_by is None:
        return None
    if tet - timedelta(weeks=P("tet_warn_weeks")) <= needed_by <= tet:
        return {"tet": tet, "week": week_of(tet), "days_before": (tet - needed_by).days}
    return None
