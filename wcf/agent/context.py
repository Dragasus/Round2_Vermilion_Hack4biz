"""Builds the CONTEXT block sent to the language model from the engine result.
Only masked, pre-computed figures go in; each carries its display string so the model can
copy it exactly, and the guard can check every figure in the answer against this block."""
from .. import fmt
from ..forecast import week_dates


def _f(facts, key):
    f = facts.get(key)
    if not f:
        return None
    v, u = f["value"], f["unit"]
    if u == "VND":
        disp = fmt.vnd(v)
    elif u == "%":
        disp = fmt.pct(v, 2 if "rate" in key else 1)
    elif u == "số tuần":
        disp = f"{v} tuần"
    elif u == "date":
        disp = fmt.d(v)
    elif u in ("ngày", "tuần", "tháng"):
        disp = f"{v} {u}" if u != "tuần" else f"tuần {v}"
    else:
        disp = str(v)
    return {"value": v, "hien_thi": disp, "nhan": f["label"]}


def _opt(o):
    if o.get("type") == "non_credit":
        return {"ma": o["code"], "ten": o["name"], "so_tien_giam_nhu_cau": fmt.vnd(o["amount"]) if o.get("amount") else "chưa xác định",
                "chi_phi": "0", "muc_do_chac_chan": o["certainty"], "chi_tiet": o.get("detail")}
    return {"ma": o["code"], "ten": o["name"], "nha_cung_cap": o["provider"], "nhom": o["group_label"],
            "so_tien": fmt.vnd(o["amount"]), "ty_le_dap_ung": fmt.pct(o["coverage"], 0), "lai_suat_nam": fmt.pct(o["rate"], 2),
            "so_ngay_dung_von": f"{o['days_of_use']} ngày", "chi_phi": fmt.vnd(o["cost"]), "giai_ngan": f"{o['disb_days']} ngày",
            "kip_ngay_chi": "có" if o["on_time"] else "không", "diem": o.get("score"), "hang": o.get("rank"),
            "nguon_tra_no": o.get("repayment_source"), "rui_ro": o.get("risk"), "la_vpbank": o["vpbank"]}


def build_context(result, case_meta=None):
    facts = result["facts"]
    rec = result["recommendation"]
    fc = result["forecast"]
    an = result["analysis"]
    keys = ["cash_available", "buffer", "min_balance", "min_week", "factual_deficit", "need", "buffer_part", "need_13w",
            "first_negative_week", "first_below_buffer_week", "recovery_week", "weeks_below_buffer", "closing_balance",
            "needed_by", "days_available", "gross_margin", "opex_ratio", "margin_gap", "opex_month", "ebitda_avg_3m",
            "loss_months", "cic_group", "debt_outstanding", "limit_unused", "limit_utilization", "ar_open", "ar_overdue",
            "ar_confirmed", "ar_unconfirmed_anchor", "ap_due_13w", "ap_largest", "rec_amount", "rec_cost", "rec_rate",
            "rec_days", "rec_coverage", "rec_disb_days", "rec_repay_date", "gp_preserved", "net_benefit", "vpb_cost",
            "vpb_rate", "vpb_cost_diff", "vpb_break_even_rate", "bank_method_need", "monthly_operating_loss"]
    so_lieu = {k: _f(facts, k) for k in keys if facts.get(k)}
    big_weeks = []
    for w in fc["main_outflow_weeks"]:
        s, e = week_dates(w["tuan"])
        big_weeks.append({"tuan": w["tuan"], "khoang": f"{s:%d/%m}-{e:%d/%m/%Y}", "chi": fmt.vnd(w["chi"]), "dong_tien_rong": fmt.vnd(w["net"])})
    ranked = [_opt(o) for o in rec["ranked"][:4]]
    blocked = [{"ma": o["code"], "ly_do": o["reason"], "dieu_kien": o["blocking_condition"]}
               for o in result["options"]["products"] if not o["eligible"]][:8]
    vpb = rec.get("vpbank_alt") or {}
    vpb_ctx = None
    if vpb:
        vpb_ctx = {"trang_thai": vpb.get("status"), "san_pham": (vpb.get("product") or {}).get("code"),
                   "chan_boi": vpb.get("blocking"), "dieu_kien_de_tot_hon": vpb.get("what_would_make_it_better")}
    plan = rec.get("plan") or {}
    combo = rec.get("combo")
    assumptions = [
        "Mức an toàn = 14 ngày chi phí vận hành, tối thiểu 30 triệu.",
        "Lãi suất sản phẩm là minh họa (trừ khi ghi công khai), nội suy theo nhóm CIC.",
        "Dự báo tuần đã gồm các hóa đơn đang mở; không cộng lại lần nữa.",
    ]
    if plan.get("repayment_kind") in ("forecast", "extrapolated"):
        assumptions.append("Nguồn trả nợ dựa trên dự báo, chưa gắn với hóa đơn cụ thể.")
    return {
        "ho_so": result["case_alias"], "pham_vi": "chỉ sản phẩm VPBank" if result["scope"] == "chi_vpbank" else "toàn thị trường (tư vấn trung lập)",
        "loai_hinh": an["profile"]["loai_hinh"], "nganh": an["profile"]["nganh"], "so_nam_hoat_dong": an["profile"]["so_nam"],
        "quyet_dinh": rec["decision"], "quyet_dinh_mo_ta": rec["label"], "ly_do_quyet_dinh": rec["reasons"],
        "so_lieu": so_lieu, "tuan_chi_lon": big_weeks,
        "phuong_an_xep_hang": ranked,
        "phuong_an_de_xuat": _opt(plan) if plan and rec["lending"] else None,
        "ket_hop": {"thanh_phan": [p["code"] for p in combo["parts"]], "tong_so_tien": fmt.vnd(combo["amount"]), "tong_chi_phi": fmt.vnd(combo["cost"])} if combo else None,
        "phuong_an_phi_tin_dung": [_opt(o) for o in result["options"]["non_credit"]],
        "san_pham_bi_loai": blocked, "phuong_an_vpbank": vpb_ctx,
        "tu_van_co_dieu_kien": rec.get("conditional"),
        "drivers": [{"ma": d["code"], "mo_ta": d["title"], "bang_chung": d["evidence"]} for d in an["drivers"]],
        "data_checks": [{"ma": c["code"], "muc_do": c["severity"], "mo_ta": c["text"]} for c in an["data_checks"]],
        "giay_to": [{"ten": d["name"], "trang_thai": d["status"], "ngan_hang_tu_lay": d["fetch"]} for d in result.get("documents", [])],
        "assumptions": assumptions,
        "kich_ban_what_if": result.get("forecast", {}).get("scenario_applied") or None,
    }
