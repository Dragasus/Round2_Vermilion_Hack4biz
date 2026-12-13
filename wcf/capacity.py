"""Can the business carry its debt? Shared by the case engine and the morning radar so both
always give the same answer for the same customer."""
from .params import P


def repayment_capacity(ebitda_12m, interest_12m, debt, revenue_12m):
    """EBITDA / interest paid over 12 months. Not a DSCR: principal schedules are not in the data."""
    cover = ebitda_12m / interest_12m if interest_12m and interest_12m > 0 and ebitda_12m is not None else None
    level = ("khong_co_lai" if cover is None else "khong_du" if cover < P("interest_cover_min")
             else "canh_bao" if cover < P("interest_cover_warn") else "du")
    return {"ebitda_12m": ebitda_12m, "interest_12m": interest_12m, "cover": cover, "level": level,
            "debt_to_revenue": debt / revenue_12m if revenue_12m else None}


def is_structural_loss(case, need):
    """Gross margin below the opex ratio and a need above one month of opex (reference logic)."""
    return bool(float(case.loi_nhuan_gop_pct) < float(case.chi_phi_van_hanh_tren_doanh_thu) - P("structural_margin_gap")
                and need > P("structural_need_months_opex") * float(case.chi_phi_van_hanh_thang_vnd))
