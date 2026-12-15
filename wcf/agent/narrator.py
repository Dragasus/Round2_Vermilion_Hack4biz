"""Offline template narrator: deterministic texts built only from the CONTEXT block.
Used when no model key is configured, in tests, and as the fallback when a model answer
fails the guardrails twice."""
import re


def _s(ctx, key, default="–"):
    v = ctx["so_lieu"].get(key)
    return v["hien_thi"] if v else default


def _val(ctx, key):
    v = ctx["so_lieu"].get(key)
    return v["value"] if v else None


def _low(s):
    return s[:1].lower() + s[1:] if s else s


def _missing(ctx):
    return [g["ten"] for g in ctx["giay_to"] if g["trang_thai"] in ("thieu", "can_bo_sung") and not g["ngan_hang_tu_lay"]]


def _named(o, low=True):
    """Product name with its provider, unless the name already says it."""
    n = _low(o["ten"]) if low else o["ten"]
    return n if o["nha_cung_cap"] in o["ten"] else f"{n} ({o['nha_cung_cap']})"


def _plan_name(ctx, p):
    """One product, or both parts of a combination with their amounts."""
    k = ctx.get("ket_hop")
    return " kết hợp ".join(k["ten"]) if k else _named(p, low=False)


def _no_codes(ctx, text):
    """Product names in place of product codes; invoice codes dropped (they stay in the memo and the tables)."""
    for o in ctx["phuong_an_xep_hang"] + ctx["san_pham_bi_loai"]:
        text = text.replace(o["ma"], _named(o))
    return re.sub(r" ?\(?(?:A[PR]|DH|SO)-[A-Z0-9]+-\d+\)?", "", text)


def _first_action(ctx):
    return next((a for a in ctx["viec_nen_lam"] if a["loai"] == "lam_ngay"), None)


# ------------------------------------------------------------------ RM
def rm_brief(ctx):
    """Five short points in the order an RM needs them: what happens, why, what to do, what else, what to check."""
    L = []
    d, p, t = ctx["quyet_dinh"], ctx.get("phuong_an_de_xuat"), ctx["moc_thoi_gian"]
    if d == "khong_can_von":
        L.append(f"1. Tình hình: khách đủ tiền trong 26 tuần tới. Lúc thấp nhất vẫn còn {_s(ctx, 'min_balance')}, trên mức an toàn {_s(ctx, 'buffer')}.")
    elif t["bat_dau_am_tien"]:
        L.append(f"1. Tình hình: khách thiếu tiền từ {t['bat_dau_am_tien']}, lúc nhiều nhất thiếu {_s(ctx, 'factual_deficit')}. Cộng {_s(ctx, 'buffer')} dự phòng thì cần {_s(ctx, 'need')}.")
    else:
        L.append(f"1. Tình hình: khách chưa hết tiền nhưng từ {t['duoi_muc_an_toan_tu']} số dư xuống dưới mức an toàn {_s(ctx, 'buffer')}. Cần {_s(ctx, 'need')} để giữ mức này.")
    if ctx["tuan_chi_lon"]:
        w = ctx["tuan_chi_lon"][0]
        signs = "; ".join(_low(x["mo_ta"]) for x in ctx["drivers"][:2])
        L.append(f"2. {'Tuần chi nhiều nhất' if d == 'khong_can_von' else 'Vì sao'}: tuần {w['khoang']} phải chi {w['chi']}, nhiều nhất trong kỳ." + (f" Ngoài ra: {signs}." if signs else ""))
    if p:
        L.append(f"3. Đề xuất: {_low(_plan_name(ctx, p))}, số tiền {_s(ctx, 'rec_amount')}, tốn khoảng {_s(ctx, 'rec_cost')} cho {p['so_ngay_dung_von']}. "
                 f"Nộp hồ sơ muộn nhất {_filing(p)}. Trả nợ bằng {_low(p['nguon_tra_no_de_hieu'])}.")
        k = ctx.get("ke_hoach_lap_lo_hong")
        if k:
            first = k["cac_buoc"][0]
            L.append(f"   Cách rẻ hơn{', nếu nhà cung cấp đồng ý' if first['can_xac_nhan'] else ''}: {_low(_no_codes(ctx, first['viec']))}. Tổng chi phí còn {k['tong_chi_phi']}, tiết kiệm {k['tiet_kiem']}.")
    else:
        L.append(f"3. Đề xuất: {_low(ctx['quyet_dinh_mo_ta'])}. " + _no_codes(ctx, " ".join(ctx["ly_do_quyet_dinh"])))
        todo = [a for a in ctx["viec_nen_lam"] if a["loai"] == "lam_ngay"]
        if todo:
            L.append("   Việc nên làm: " + "; ".join(_low(_no_codes(ctx, a["viec"])) + (f" ({a['so_tien']})" if a["so_tien"] else "") for a in todo[:3]) + ".")
    others = [o for o in ctx["phuong_an_xep_hang"] if not p or o["ma"] != p["ma"]][:2]
    if others and p:
        L.append("4. Phương án khác: " + "; ".join(f"{_named(o)} được {o['so_tien']}, đáp ứng {o['ty_le_dap_ung']}, tốn {o['chi_phi']}" for o in others) + ".")
    elif others:
        L.append("4. Khách vẫn đủ điều kiện " + ", ".join(_named(o) for o in others) + ", nhưng không nên vay vì lý do ở mục 3.")
    v = _vpbank(ctx)
    if v:
        L.append("   " + v)
    risks = [w["mo_ta"] for w in ctx["canh_bao"] if w["muc_do"] in ("cao", "trung bình")][:3]
    if p and p.get("rui_ro") and len(risks) < 3:
        risks.append(p["rui_ro"])
    risks += [c["mo_ta"] + "." for c in ctx["data_checks"] if c["muc_do"] == "cao"][:2]
    L.append("5. Cần kiểm tra: " + (_no_codes(ctx, " ".join(risks)) if risks else "đối chiếu lại dự báo với khách trước khi trình."))
    n = 0
    for i, line in enumerate(L):  # a missing point leaves no gap in the numbering
        if line[0].isdigit():
            n += 1
            L[i] = f"{n}{line[1:]}"
    return "\n".join(L)


def credit_memo(ctx):
    """Draft of the RM's credit proposal (bank voice). Not a decision."""
    p = ctx.get("phuong_an_de_xuat")
    fin = (f"Doanh thu 12 tháng {_s(ctx, 'revenue_12m')}; biên gộp {_s(ctx, 'gross_margin')}, chi phí vận hành {_s(ctx, 'opex_ratio')} doanh thu; "
           f"EBITDA 12 tháng {_s(ctx, 'ebitda_12m')}")
    if (_val(ctx, "ebitda_12m") or 0) < 0:
        fin += f", tức là lỗ vận hành; lãi vay đã trả {_s(ctx, 'interest_12m')}"
    elif _val(ctx, "interest_cover") is not None:
        fin += f", bằng {_s(ctx, 'interest_cover')} lãi vay đã trả ({_s(ctx, 'interest_12m')})"
    fin += f". Dư nợ {_s(ctx, 'debt_outstanding')}, hạn mức chưa dùng {_s(ctx, 'limit_unused')}. CIC nhóm {_s(ctx, 'cic_group')}."
    need = f"Thiếu hụt thực tế {_s(ctx, 'factual_deficit')}, nhu cầu gồm phần dự phòng {_s(ctx, 'need')}, cần tiền trước {_s(ctx, 'needed_by')}."
    risks = [f"- {w['mo_ta']}" for w in ctx["canh_bao"][:4]] or ["- Chưa có cảnh báo tự động; RM bổ sung theo thực tế."]
    risks += [f"- Dữ liệu cần làm rõ: {c['mo_ta']}." for c in ctx["data_checks"] if c["muc_do"] in ("cao", "trung bình")][:3]
    if not p:
        L = ["GHI NHẬN TƯ VẤN (chưa trình vay)", f"Khách hàng: {ctx['ho_so']}, {ctx['loai_hinh']}, {ctx['nganh']}, hoạt động {ctx['thoi_gian_hoat_dong']}.",
             "1. Nhu cầu: " + (need if ctx["quyet_dinh"] != "khong_can_von" else f"không thiếu vốn, số dư thấp nhất {_s(ctx, 'min_balance')}."),
             "2. Kết luận: " + ctx["quyet_dinh_mo_ta"] + ". " + " ".join(ctx["ly_do_quyet_dinh"]), "3. Tài chính: " + fin]
        if ctx["viec_nen_lam"]:
            L += ["4. Việc đề nghị khách làm:"] + [f"- {a['viec']}" + (f" ({a['so_tien']})" if a["so_tien"] else "") + f": {_low(a['chi_tiet'])}." for a in ctx["viec_nen_lam"] if a["loai"] != "tranh_duoc"]
        return "\n".join(L + ["5. Rủi ro và điểm cần xác minh:"] + risks)
    miss = _missing(ctx)
    L = ["TỜ TRÌNH NHÁP (RM bổ sung trước khi trình)", f"Khách hàng: {ctx['ho_so']}, {ctx['loai_hinh']}, {ctx['nganh']}, hoạt động {ctx['thoi_gian_hoat_dong']}.",
         f"1. Đề nghị: {_plan_name(ctx, p)}, tổng {_s(ctx, 'rec_amount')}, lãi ước tính {p['lai_suat_nam']} một năm, dùng {p['so_ngay_dung_von']}, chi phí ước tính {_s(ctx, 'rec_cost')}.",
         f"2. Mục đích: bù thiếu hụt vốn lưu động ngắn hạn. {need}", f"3. Nguồn trả nợ: {p['nguon_tra_no']}."]
    if p["khi_tien_ve_tre"]:
        L.append("   Nếu tiền về trễ: " + "; ".join(p["khi_tien_ve_tre"]) + ".")
    L += [f"4. Tài chính: {fin}", f"5. Chu kỳ tiền ước tính {_s(ctx, 'ccc_days')} (số ngày tồn kho là giả định, RM hỏi lại khách).",
          f"6. Tài sản bảo đảm ghi trong hồ sơ: {_s(ctx, 'collateral_value') if _val(ctx, 'collateral_value') else 'không có'}. Công nợ đã xác nhận: {_s(ctx, 'ar_confirmed') if _val(ctx, 'ar_confirmed') else 'không có'}.",
          "7. Rủi ro và biện pháp:"] + risks
    L.append("8. Hồ sơ: " + (f"khách còn thiếu {'; '.join(miss)}" if miss else "khách đã đủ giấy tờ theo danh mục") + f". Nộp muộn nhất {_filing(p)}.")
    return "\n".join(L)


# data conflict code -> (what may explain it, what the engine did with it)
WHY = {
    "D01": ("có tài khoản chưa liệt kê, hoặc số dư lấy khác thời điểm", "dự báo dùng số trong hồ sơ"),
    "D03": ("có hóa đơn điều chỉnh, hoặc kỳ báo cáo lệch tháng", "điều kiện doanh thu dùng số trong hồ sơ"),
    "D04": ("khách trả bằng tiền mặt, qua tài khoản khác, hoặc doanh thu khai báo cao hơn thực thu", "dự báo tuần không đổi, nhưng nguồn trả nợ cần chứng từ"),
    "D05": ("nợ được ân hạn, hoặc lãi trả từ tài khoản khác", "dự báo có thể đang thiếu khoản trả nợ"),
    "D06": ("hạn mức vừa được nâng, hoặc nhập sai số", "chỉ dùng phần chưa dùng ghi trong hồ sơ"),
    "D07": ("hồ sơ chỉ ghi khoản dự định đem tài trợ, hoặc có hóa đơn đã tài trợ ở nơi khác", "số tiền ứng tính theo số trong hồ sơ, thấp hơn nên thận trọng hơn"),
    "D08": ("có đơn hàng chưa đưa vào hồ sơ", "số tiền tài trợ tính theo số trong hồ sơ"),
    "D09": ("giá vốn tăng sau khi ký, hoặc hợp đồng lấy lỗ để giữ khách", "không tài trợ hợp đồng lỗ"),
    "D10": ("tài sản chưa được định giá", "chỉ dùng tài sản có cả loại và giá trị"),
    "D11": ("dự báo lập khác ngày với hồ sơ", "dự báo bắt đầu từ tiền khả dụng trong hồ sơ"),
    "D12": ("lệnh chuyển tiền chưa về", "chưa cộng vào số dư"),
    "D13": ("khách chưa nêu khoản chi bắt buộc", "mốc này có thể sớm hơn ngày khách thật sự phải chi"),
    "D15": ("khách kinh doanh trước khi đăng ký, hoặc dùng tài khoản cá nhân", "điều kiện thời gian hoạt động dùng số trong hồ sơ"),
    "D16": ("khách chưa ký bản giấy", "chưa nên nộp hồ sơ khi thiếu bản ký"),
    "D17": ("nợ đầu tư dài hạn, hoặc nợ cá nhân đi vào hộ kinh doanh", "khả năng trả lãi được kiểm tra riêng"),
}


def data_review(ctx):
    Q = []
    for c in ctx["data_checks"]:
        if c["ma"] in WHY:
            why, used = WHY[c["ma"]]
            Q.append(f"- {c['mo_ta']}. Có thể do {why}. Cách hệ thống đang tính: {used}. Đề nghị khách giải thích và đưa chứng từ.")
    p = ctx.get("phuong_an_de_xuat")
    if p and p["loai_nguon_tra_no"] in ("forecast", "extrapolated"):
        Q.insert(0, "- Hợp đồng bán hoặc đơn hàng nào sẽ trả khoản vay này? Nguồn trả nợ hiện chỉ dựa trên dự báo.")
    for w in ctx["canh_bao"]:
        if w["ma"] in ("R02", "R01"):
            Q.append(f"- {w['mo_ta']} Khách có kế hoạch gì nếu người mua này tiếp tục trả trễ?")
    for dr in ctx["drivers"]:
        if dr["ma"] in ("P12", "P16"):
            Q.append(f"- {dr['mo_ta']}: {dr['bang_chung']}. Kế hoạch xử lý của khách là gì?")
    if not Q:
        Q.append("- Xác nhận lại các khoản chi lớn trong dự báo và ngày chi bắt buộc với khách.")
    return "\n".join(Q[:6])


def negotiation(ctx):
    n = ctx.get("dam_phan_nha_cung_cap")
    if not n:
        return "Không có hóa đơn nhà cung cấp nào đến hạn đúng tuần cần tiền, nên chưa cần kịch bản đàm phán."
    L = [f"Khả năng nhà cung cấp đồng ý: {n['kha_nang']} (đánh giá theo lịch sử mua hàng, RM hỏi lại khách).",
         f"Khoản cần dời: {n['hoa_don']} của {n['nha_cung_cap']}, {n['so_tien']}, hạn {n['han']}.",
         "Điểm mạnh: " + ("; ".join(n["diem_manh"]) or "chưa thấy") + ".", "Điểm yếu: " + ("; ".join(n["diem_yeu"]) or "chưa thấy") + ".", "Cách đề nghị:"]
    k = ctx.get("ke_hoach_lap_lo_hong")
    step = next((s for s in k["cac_buoc"] if s["can_xac_nhan"]), None) if k else None
    L.append(f"- Nêu ngày trả cụ thể: {_low(step['viec'])}." if step else "- Nêu ngày trả cụ thể thay vì xin chung chung.")
    L.append("- Đổi lại: trả trước một phần, hoặc cam kết đơn hàng kế tiếp.")
    if step:
        L.append(f"- Giới hạn chấp nhận: phần nhường lại cho nhà cung cấp nên dưới {k['tiet_kiem']}, vì đó là số tiền tiết kiệm được so với vay một sản phẩm.")
    L.append("- Xin xác nhận bằng văn bản trước khi thay đổi kế hoạch vay.")
    return "\n".join(L)


# ------------------------------------------------------------------ customer
def _shortage(ctx):
    t = ctx["moc_thoi_gian"]
    if t["bat_dau_am_tien"] and t["thap_nhat_vao_tuan_bat_dau"] != t["bat_dau_am_tien"]:
        return f"từ khoảng ngày {t['bat_dau_am_tien']}, tài khoản bắt đầu thiếu tiền, lúc nhiều nhất thiếu khoảng {_s(ctx, 'factual_deficit')}"
    if t["bat_dau_am_tien"]:
        return f"từ khoảng ngày {t['bat_dau_am_tien']}, tài khoản có thể thiếu khoảng {_s(ctx, 'factual_deficit')}"
    return f"từ khoảng ngày {t['duoi_muc_an_toan_tu']}, số dư tài khoản sẽ xuống thấp, dưới khoản dự phòng nên có {_s(ctx, 'buffer')}"


NOT_LENDING_PLAIN = {
    "khong_nen_vay_thieu_hut_co_cau": "Hiện lợi nhuận từ bán hàng chưa đủ bù chi phí vận hành, nên vay thêm lúc này chỉ bù lỗ và làm nợ lớn hơn.",
    "can_xac_minh_kha_nang_tra_no": "Hiện lợi nhuận chưa đủ trả lãi của khoản nợ đang có, nên vay thêm lúc này sẽ làm gánh nặng trả nợ lớn hơn.",
    "khong_nen_vay_ngan_han": "Hiện chúng tôi chưa thấy khoản thu nào đủ để trả một khoản vay ngắn hạn, nên chưa khuyên vay thêm.",
    "khong_nen_vay_hop_dong_lo": "Hợp đồng đang chuẩn bị thực hiện có chi phí cao hơn giá bán, nên vay để làm hợp đồng này sẽ bị lỗ. Nên thương lượng lại giá trước.",
    "khong_du_dieu_kien_tin_dung": "Hiện chưa có khoản vay nào phù hợp với điều kiện hồ sơ, nên cần dùng các cách khác để bù phần thiếu.",
    "chua_can_vay_ngay": "Thời điểm thiếu tiền còn xa, nên chưa cần vay ngay. Chúng tôi đề nghị xem lại dự báo sau 4 tuần.",
    "khong_vay_dung_dem_ncc": "Số dư dự báo không bị âm, chỉ xuống thấp hơn mức an toàn một thời gian. Nếu nhà cung cấp cho trả chậm thêm thì không cần vay và không tốn lãi.",
}


def customer_message(ctx):
    d, p = ctx["quyet_dinh"], ctx.get("phuong_an_de_xuat")
    L = ["Kính gửi Quý khách,", ""]
    if d == "khong_can_von":
        L.append(f"Theo dự báo 26 tuần tới, tài khoản của Quý khách luôn còn ít nhất {_s(ctx, 'min_balance')}. Hiện chưa cần vay thêm vốn.")
    else:
        L.append(f"Theo dự báo dòng tiền 26 tuần tới, {_shortage(ctx)}.")
    if p:
        L.append(f"Cách phù hợp nhất hiện nay là {p['nhom'].lower()} khoảng {_s(ctx, 'rec_amount')}{', đã gồm một khoản dự phòng' if not _val(ctx, 'uncovered') else ''}. Chi phí ước tính {_s(ctx, 'rec_cost')} trong {p['so_ngay_dung_von']}. "
                 f"Khoản vay được trả bằng {p['nguon_tra_no_de_hieu']}.")
        if _val(ctx, "uncovered"):
            L.append(f"Khoản này chưa đủ: còn khoảng {_s(ctx, 'uncovered')} Quý khách cần bù bằng vốn của mình hoặc xin nhà cung cấp cho trả chậm.")
        k = ctx.get("ke_hoach_lap_lo_hong")
        if k and k["cac_buoc"][0]["can_xac_nhan"]:
            L.append(f"Nếu nhà cung cấp đồng ý cho trả chậm hơn, tổng chi phí có thể giảm còn {k['tong_chi_phi']}. Quý khách nên hỏi nhà cung cấp trước.")
    elif d in NOT_LENDING_PLAIN:
        L.append(NOT_LENDING_PLAIN[d])
        acts = [a for a in ctx["viec_nen_lam"] if a["loai"] == "lam_ngay"][:3]
        if acts:
            L.append("Việc nên làm trước: " + "; ".join(_low(a["viec"]) + (f" (khoảng {a['so_tien']})" if a["so_tien"] else "") for a in acts) + ".")
    miss = _missing(ctx)
    if p and miss:
        L.append("Giấy tờ Quý khách cần chuẩn bị: " + "; ".join(miss[:5]) + (f". Hồ sơ nên nộp trước ngày {p['nen_nop_truoc']}" if p["han_nop_ho_so"] else "") + ".")
        if any(g["ngan_hang_tu_lay"] for g in ctx["giay_to"]):
            L.append("Các giấy tờ còn lại ngân hàng sẽ tự tra cứu sau khi Quý khách đồng ý.")
    L += ["", "Chuyên viên của chúng tôi sẽ liên hệ để trao đổi chi tiết."]
    return "\n".join(L)


def owner_explain(ctx):
    """At most five short sentences and exactly one action, no jargon."""
    d, p = ctx["quyet_dinh"], ctx.get("phuong_an_de_xuat")
    if d == "khong_can_von":
        return f"Tài khoản của Quý khách đủ tiền trong 26 tuần tới. Lúc thấp nhất vẫn còn {_s(ctx, 'min_balance')}. Việc cần làm: chưa cần vay, chỉ cần báo chúng tôi khi có khoản chi lớn mới."
    S = [_shortage(ctx)[:1].upper() + _shortage(ctx)[1:] + "."]
    if p:
        S.append(f"Lý do là tiền phải trả ra trước khi tiền bán hàng về. Có thể vay khoảng {_s(ctx, 'rec_amount')} trong {p['so_ngay_dung_von']}, tốn khoảng {_s(ctx, 'rec_cost')}.")
        S.append(f"Tiền trả nợ là {p['nguon_tra_no_de_hieu']}.")
        miss = _missing(ctx)
        todo = f"chuẩn bị {_low(miss[0]).split(' / ')[0].replace('tra cứu CIC', 'để ngân hàng xem lịch sử tín dụng')}" if miss else "gọi chuyên viên để hoàn tất hồ sơ"
        S.append(f"Việc cần làm: {todo}" + (f" trước ngày {p['nen_nop_truoc']}." if p["han_nop_ho_so"] else "."))
    else:
        S.append(NOT_LENDING_PLAIN.get(d, "Hiện chưa nên vay thêm."))
        a = _first_action(ctx)
        S.append("Việc cần làm: " + (_low(a["viec"]) + (f", khoảng {a['so_tien']}" if a["so_tien"] else "") if a else "gặp chuyên viên để cùng xem lại kế hoạch") + ".")
    return " ".join(S)


# ------------------------------------------------------------------ questions
def _vpbank(ctx):
    v = ctx.get("phuong_an_vpbank")
    if not v:
        return None
    if v.get("trang_thai") == "eligible":
        better = "; hoặc ".join(v["dieu_kien_de_tot_hon"] or []) or "chưa thấy điều kiện rõ"
        diff = _val(ctx, "vpb_cost_diff") or 0
        cmp = (f"{'đắt' if diff > 0 else 'rẻ'} hơn phương án đề xuất {_s(ctx, 'vpb_cost_diff_abs')}" if diff else "chi phí bằng phương án đề xuất")
        cov = _val(ctx, "vpb_coverage")
        if cov is not None and cov < (_val(ctx, "rec_coverage") or 1) - 0.005:  # costs of unlike amounts: say so first
            cmp = f"chỉ phủ {_s(ctx, 'vpb_coverage')} nhu cầu, {cmp} nhưng cho vay ít hơn"
        return _no_codes(ctx, f"Nếu vay VPBank: {v['san_pham']}, {cmp}. VPBank sẽ tốt hơn nếu {better}.")
    if v.get("trang_thai") in ("blocked", "eligible_not_rankable"):
        return _no_codes(ctx, f"Chưa có sản phẩm VPBank phù hợp. Gần nhất là {v['san_pham']}, chưa được vì: {v['chan_boi']}.")
    return "Trong phạm vi hồ sơ này không có sản phẩm VPBank để so sánh."


def _filing(p):
    return (p["han_nop_ho_so"] or "–") + (f" ({p['ghi_chu_han_nop']})" if p.get("ghi_chu_han_nop") else "")


def _find_product(ctx, q):
    """A product named in the question by code or by provider."""
    for o in ctx["phuong_an_xep_hang"] + ctx["san_pham_bi_loai"]:
        names = [o["ma"].lower(), o["ma"].lower().removeprefix("p-")] + [w.lower() for w in [o["nha_cung_cap"]] if w != "VPBank"]
        if any(re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", q) for n in names):
            return o
    return None


def qa(ctx, question):
    q, p = (question or "").lower(), ctx.get("phuong_an_de_xuat")
    has = lambda *w: any(x in q for x in w)
    if has("được duyệt", "đã duyệt", "approve", "chắc chắn", "đảm bảo", "cam kết"):
        return "Tôi không khẳng định được khoản vay sẽ được duyệt, vì việc cấp tín dụng phụ thuộc thẩm định của ngân hàng. Điều tôi nói được là hồ sơ đã đủ điều kiện để trình hay chưa."
    o = _find_product(ctx, q)
    if o and "ly_do" in o:
        return f"{o['ma']} không được xếp hạng vì: {o['ly_do']}" + (f" (điều kiện {o['dieu_kien']}, Phụ lục A)." if o.get("dieu_kien") else ".")
    if o:
        head = f"{o['ma']} xếp hạng {o['hang']} với {o['diem']} điểm: {o['so_tien']}, đáp ứng {o['ty_le_dap_ung']}, chi phí {o['chi_phi']}, giải ngân {o['giai_ngan']}."
        return head + (f" Phương án đề xuất là {p['ma']} vì {_low(ctx['ly_do_quyet_dinh'][0]) if ctx['ly_do_quyet_dinh'] else 'đứng đầu bảng điểm'}" if p and p["ma"] != o["ma"] else "")
    if re.search(r"(?<![\w-])(p-[a-z]+-[a-z]+|mb|bidv|vcb|vietcombank|techcombank|tcb|tpbank|vietinbank)(?![\w-])", q):
        return (f"Sản phẩm này không nằm trong danh sách đã xét. Phạm vi hồ sơ: {ctx['pham_vi']}."
                + (f" Phương án đề xuất là {p['ma']}." if p else " Hồ sơ này chưa khuyến nghị vay."))
    if "vpbank" in q:
        return _vpbank(ctx) or ("Phương án đề xuất đã là sản phẩm VPBank." if p and p["la_vpbank"] else "Hồ sơ này chưa khuyến nghị vay nên không so sánh phương án VPBank.")
    if has("hạn chót", "muộn nhất", "khi nào nộp", "bao giờ nộp", "kịp", "deadline"):
        if not p:
            return "Chưa khuyến nghị vay nên không có hạn nộp hồ sơ."
        t = ctx.get("moc_doi_san_pham")
        return (f"Hồ sơ {p['ma']} cần nộp muộn nhất {_filing(p)}. Bắt đầu chuẩn bị giấy tờ từ {p['han_chuan_bi_giay_to']}."
                + (f" Sau ngày {t['sau_ngay']} nên chuyển sang {t['chuyen_sang']}, đắt thêm {t['dat_them']}." if t else ""))
    if has("trễ", "chậm", "không trả") and p:
        return "Nếu tiền về " + "; ".join(p["khi_tien_ve_tre"]) + "." if p["khi_tien_ve_tre"] else f"Nguồn trả nợ: {p['nguon_tra_no']}."
    if has("nhà cung cấp", "giãn", "đàm phán"):
        return negotiation(ctx)
    if has("trả nợ", "lấy gì trả", "nguồn trả"):
        return f"Nguồn trả nợ: {p['nguon_tra_no']}." if p else "Chưa khuyến nghị vay nên không có nguồn trả nợ."
    if has("giấy tờ", "hồ sơ cần", "chuẩn bị gì", "thiếu gì"):
        miss = _missing(ctx)
        return "Khách còn cần chuẩn bị: " + "; ".join(miss) + "." if miss else "Khách đã đủ giấy tờ theo danh mục, hoặc hồ sơ chưa khuyến nghị vay."
    if has("rủi ro", "cảnh báo"):
        return " ".join(w["mo_ta"] for w in ctx["canh_bao"]) or "Không có cảnh báo tự động cho hồ sơ này."
    if has("chi phí", "tốn", "lãi suất") and p:
        return f"{p['ma']}: chi phí ước tính {p['chi_phi']} trong {p['so_ngay_dung_von']}, lãi {p['lai_suat_nam']} một năm."
    if has("nên vay", "vì sao", "tại sao", "lý do"):
        why = _no_codes(ctx, " ".join(ctx["ly_do_quyet_dinh"]))
        m = ctx["quyet_dinh_mo_ta"]
        head = ("Nên " if m.startswith("Vay") else "Nên dùng ") + _low(m) if p else m
        return f"{head}. {why[:1].upper()}{why[1:]}"
    if has("bao nhiêu", "thiếu", "nhu cầu"):
        return f"Thiếu hụt thực tế {_s(ctx, 'factual_deficit')}, nhu cầu gồm mức an toàn {_s(ctx, 'need')}."
    return ("Ở chế độ mẫu, tôi trả lời được các câu về số tiền thiếu, vì sao chọn hoặc loại một sản phẩm, VPBank, hạn nộp hồ sơ, giấy tờ, nguồn trả nợ, "
            "khách trả trễ, nhà cung cấp và rủi ro. Muốn hỏi tự do thì cần bật mô hình ngôn ngữ.")


TEMPLATES = {"rm_brief": rm_brief, "customer_message": customer_message, "data_review": data_review, "credit_memo": credit_memo,
             "owner_explain": owner_explain, "negotiation": negotiation}
