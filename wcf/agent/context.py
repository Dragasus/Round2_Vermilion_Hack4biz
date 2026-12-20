"""Builds the CONTEXT block sent to the language model from the engine result.
Only masked, pre-computed figures go in; each carries its display string so the model can
copy it exactly, and the guard can check every figure in the answer against this block."""
from .. import fmt
from ..forecast import week_dates
from ..story import money_gap


def _bridge_note(o):
    """Why the last filing date can be later than the payment date."""
    if not o.get("submit_by") or not o.get("bridge_days"):
        return None
    if o["on_time_by"]:
        return f"includes {o['bridge_days']} days the customer can cover itself; to have the money on the payment date, submit by {fmt.d(o['on_time_by'])}"
    return f"includes {o['bridge_days']} days the customer can cover itself; too late to have the money on the payment date"


def _f(facts, key):
    f = facts.get(key)
    if not f:
        return None
    v, u = f["value"], f["unit"]
    if u == "VND":
        disp = fmt.vnd(v)
    elif u == "%":
        disp = fmt.pct(v, 2 if "rate" in key else 1)
    elif u == "weeks":
        disp = f"{v} weeks"
    elif u == "date":
        disp = fmt.d(v)
    elif u == "x":
        disp = f"{v:.2f}x"
    elif u in ("days", "months"):
        disp = f"{v} {u}"
    elif u == "week":
        disp = f"week {v}"
    else:
        disp = str(v)
    return {"value": v, "hien_thi": disp, "nhan": f["label"]}


def _opt(o):
    if o.get("type") == "non_credit":
        return {"ma": o["code"], "ten": o["name"], "so_tien_giam_nhu_cau": fmt.vnd(o["amount"]) if o.get("amount") else ("does not reduce the need, only brings cash in earlier" if o.get("pull_forward") else "not determined"),
                "chi_phi": "0", "muc_do_chac_chan": o["certainty"], "chi_tiet": o.get("detail")}
    return {"ma": o["code"], "ten": o["name"], "nha_cung_cap": o["provider"], "nhom": o["group_label"],
            "so_tien": fmt.vnd(o["amount"]), "ty_le_dap_ung": fmt.pct(o["coverage"], 0), "lai_suat_nam": fmt.pct(o["rate"], 2),
            "so_ngay_dung_von": f"{o['days_of_use']} days", "chi_phi": fmt.vnd(o["cost"]), "giai_ngan": f"{o['disb_days']} days",
            "kip_ngay_chi": "yes" if o["on_time"] else "no", "diem": str(o.get("score")), "hang": o.get("rank"),
            "nguon_tra_no": o.get("repayment_source"), "nguon_tra_no_de_hieu": o.get("repayment_plain"), "loai_nguon_tra_no": o.get("repayment_kind"),
            "han_nop_ho_so": fmt.d(o["submit_by"]) if o.get("submit_by") else None, "han_chuan_bi_giay_to": fmt.d(o["start_by"]) if o.get("start_by") else None,
            "nen_nop_truoc": fmt.d(o.get("on_time_by") or o["submit_by"]) if o.get("submit_by") else None,
            "ghi_chu_han_nop": _bridge_note(o),
            "giay_to_con_thieu": o.get("missing_docs"), "khi_tien_ve_tre": [f"{fmt.count(x['weeks'], 'week')} late: cost {fmt.vnd(x['cost'])}" for x in o.get("stress") or []],
            "rui_ro": o.get("risk"), "la_vpbank": o["vpbank"]}


def build_context(result, case_meta=None):
    facts = result["facts"]
    rec = result["recommendation"]
    fc = result["forecast"]
    an = result["analysis"]
    keys = ["cash_available", "buffer", "min_balance", "min_week", "inflow_to_min", "outflow_to_min", "funds_to_min", "factual_deficit", "need", "buffer_part", "need_13w",
            "first_negative_week", "first_below_buffer_week", "recovery_week", "weeks_below_buffer", "closing_balance",
            "needed_by", "days_available", "gross_margin", "opex_ratio", "margin_gap", "opex_month", "ebitda_avg_3m",
            "loss_months", "cic_group", "debt_outstanding", "limit_unused", "limit_utilization", "ar_open", "ar_overdue",
            "ar_confirmed", "ar_unconfirmed_anchor", "ap_due_13w", "ap_largest", "rec_amount", "uncovered", "rec_cost", "rec_rate",
            "rec_days", "rec_coverage", "rec_disb_days", "rec_repay_date", "gp_preserved", "net_benefit", "vpb_cost",
            "vpb_rate", "vpb_cost_diff", "vpb_cost_diff_abs", "vpb_coverage", "rec_coverage", "vpb_break_even_rate", "bank_method_need", "monthly_operating_loss",
            "ebitda_12m", "interest_12m", "interest_cover", "debt_to_revenue", "revenue_12m", "collection_risk", "need_with_risk", "ccc_days", "collateral_value",
            "limit_total", "gp_low", "net_low", "after_min", "gap_cost", "gap_saving", "gap_financed", "gap_min_after", "gap_close_month", "gap_close_share",
            "gap_close_w26", "interest_month", "ebitda_month", "cover_target_month", "overdue_pull_forward", "ar_top_customer_share"]
    so_lieu = {k: _f(facts, k) for k in keys if facts.get(k)}
    big_weeks = []
    for w in fc["main_outflow_weeks"]:
        s, e = week_dates(w["tuan"])
        big_weeks.append({"tuan": w["tuan"], "khoang": f"{s:%d/%m}-{e:%d/%m/%Y}", "chi": fmt.vnd(w["chi"]), "dong_tien_rong": fmt.vnd(w["net"])})
    ranked = [_opt(o) for o in rec["ranked"][:4]]
    blocked = [{"ma": o["code"], "ten": o["name"], "nha_cung_cap": o["provider"], "ly_do": o["reason"] if not o["eligible"] else o["gate"], "dieu_kien": o.get("blocking_condition") or None}
               for o in result["options"]["products"] if not o["eligible"] or not o.get("rankable")]
    vpb = rec.get("vpbank_alt") or {}
    vpb_ctx = None
    if vpb:
        vpb_ctx = {"trang_thai": vpb.get("status"), "san_pham": (vpb.get("product") or {}).get("code"),
                   "chan_boi": vpb.get("blocking"), "dieu_kien_de_tot_hon": vpb.get("what_would_make_it_better")}
    plan = rec.get("plan") or {}
    gp = result.get("gap_plan")
    nego = an.get("negotiation")
    gap = money_gap(fc, an["payables"]["items"])
    day = lambda w: f"{week_dates(w)[0]:%d/%m/%Y}" if w else None
    combo = rec.get("combo")
    assumptions = [
        "Safety buffer = 14 days of operating costs, at least VND 30m.",
        "Product rates are illustrative (unless marked public), interpolated by CIC group.",
        "The weekly forecast already includes open invoices; do not add them again.",
    ]
    if plan.get("repayment_kind") in ("forecast", "extrapolated"):
        assumptions.append("The repayment source is based on the forecast, not tied to specific invoices.")
    return {
        "ho_so": result["case_alias"], "pham_vi": "VPBank products only" if result["scope"] == "chi_vpbank" else "whole market (neutral advice)",
        "loai_hinh": an["profile"]["loai_hinh"], "nganh": an["profile"]["nganh"], "thoi_gian_hoat_dong": an["profile"]["tuoi"],
        "quyet_dinh": rec["decision"], "quyet_dinh_mo_ta": rec["label"], "ly_do_quyet_dinh": rec["reasons"],
        "so_lieu": so_lieu, "tuan_chi_lon": big_weeks,
        "khoan_chi_lon_nhat": {"tra_cho": gap["big"]["who"], "so_tien": fmt.vnd(gap["big"]["amount"]), "han": fmt.d(gap["big"]["due"])} if gap["big"] else None,
        "phuong_an_xep_hang": ranked,
        "phuong_an_de_xuat": _opt(plan) if plan and rec["lending"] else None,
        "ket_hop": {"thanh_phan": [p["code"] for p in combo["parts"]], "ten": [f"{p['name']}{'' if p['provider'] in p['name'] else ' (' + p['provider'] + ')'} {fmt.vnd(p['amount'])}" for p in combo["parts"]], "tong_so_tien": fmt.vnd(combo["amount"]), "tong_chi_phi": fmt.vnd(combo["cost"])} if combo else None,
        "phuong_an_phi_tin_dung": [_opt(o) for o in result["options"]["non_credit"]],
        "san_pham_bi_loai": blocked, "phuong_an_vpbank": vpb_ctx,
        "tu_van_co_dieu_kien": rec.get("conditional"),
        "drivers": [{"ma": d["code"], "mo_ta": d["title"], "bang_chung": d["evidence"]} for d in an["drivers"]],
        "data_checks": [{"ma": c["code"], "muc_do": c["severity"], "mo_ta": c["text"]} for c in an["data_checks"]],
        "giay_to": [{"ten": d["name"], "trang_thai": d["status"], "ngan_hang_tu_lay": d["fetch"]} for d in result.get("documents", [])],
        "assumptions": assumptions,
        "moc_thoi_gian": {"bat_dau_am_tien": day(fc["first_negative_week"]), "duoi_muc_an_toan_tu": day(fc["first_below_buffer_week"]),
                          "thap_nhat_vao_tuan_bat_dau": day(fc["min_week"]), "thap_nhat_den_het": fmt.d(gap["end"]), "hoi_phuc_tu": day(fc["recovery_week"]), "can_tien_truoc": fmt.d(result["timing"]["needed_by"]) if result["timing"]["needed_by"] else None},
        "canh_bao": [{"ma": w["code"], "muc_do": w["level"], "mo_ta": w["text"]} for w in rec.get("warnings") or []],
        "viec_nen_lam": [{"viec": a["title"], "so_tien": f"{fmt.vnd(a['amount'])} {a['per']}".strip() if a["amount"] is not None else None, "chi_tiet": a["detail"], "loai": a["kind"]} for a in rec.get("actions") or []],
        "moc_doi_san_pham": {"sau_ngay": fmt.d(rec["tipping"]["after"]), "chuyen_sang": rec["tipping"]["to_name"], "dat_them": fmt.vnd(rec["tipping"]["extra_cost"])} if rec.get("tipping") else None,
        "ke_hoach_lap_lo_hong": {"cac_buoc": [{"ngay": fmt.d(s["date"]), "viec": s["action"], "so_tien": fmt.vnd(s["amount"]), "can_xac_nhan": s["needs_confirm"]} for s in gp["steps"]],
                                 "tong_chi_phi": fmt.vnd(gp["total_cost"]), "tiet_kiem": fmt.vnd(gp["saving"]), "hoi_xong_truoc": fmt.d(gp["fallback"]["decide_by"]) if gp["fallback"] else None} if gp and gp["worth_it"] else None,
        "gia_tri_giay_to": [{"giay_to": u["title"], "mo_ra": u["product_name"], "gia_tri": fmt.vnd(u["value"]) if u["value"] else None, "ket_luan": u["note"], "canh_bao": u["pledge_warning"]} for u in result.get("unlocks") or []],
        "dam_phan_nha_cung_cap": {"hoa_don": nego["bill_id"], "nha_cung_cap": nego["supplier"], "so_tien": fmt.vnd(nego["amount"]), "han": fmt.d(nego["due"]),
                                  "so_hoa_don": nego["bills"], "ty_trong_mua_hang": fmt.pct(nego["share"], 0), "kha_nang": nego["level"],
                                  "diem_manh": nego["pros"], "diem_yeu": nego["cons"]} if nego else None,
        "yeu_cau_cua_khach": result.get("prefs_text") or [],
        "kich_ban_what_if": result.get("forecast", {}).get("scenario_applied") or None,
    }
