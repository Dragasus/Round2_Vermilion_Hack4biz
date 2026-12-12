"""Offline template narrator: deterministic texts built only from the CONTEXT block.
Used when no model key is configured, in tests, and as the fallback when a model answer
fails the guardrails twice."""


def _s(ctx, key, default="–"):
    v = ctx["so_lieu"].get(key)
    return v["hien_thi"] if v else default


def rm_brief(ctx):
    L = []
    d = ctx["quyet_dinh"]
    if d == "khong_can_von":
        L.append(f"1. Tình hình: số dư thấp nhất {_s(ctx, 'min_balance')} vẫn trên mức an toàn {_s(ctx, 'buffer')}; không thiếu vốn trong 26 tuần.")
    else:
        L.append(f"1. Tình hình: số dư bắt đầu âm ở {_s(ctx, 'first_negative_week', 'không có tuần nào')}, thấp nhất {_s(ctx, 'min_balance')} "
                 f"({_s(ctx, 'min_week')}). Thiếu hụt thực tế {_s(ctx, 'factual_deficit')}; cộng mức an toàn {_s(ctx, 'buffer')} thành nhu cầu {_s(ctx, 'need')}.")
    if ctx["tuan_chi_lon"]:
        w = ctx["tuan_chi_lon"][0]
        drv = "; ".join(x["mo_ta"] for x in ctx["drivers"][:2]) or "chưa xác định"
        L.append(f"2. Nguyên nhân chính: tuần {w['tuan']} ({w['khoang']}) chi {w['chi']}. Dấu hiệu: {drv}.")
    p = ctx.get("phuong_an_de_xuat")
    if p:
        L.append(f"3. Khuyến nghị: {ctx['quyet_dinh_mo_ta']} - {p['ten']} ({p['nha_cung_cap']}), {p['so_tien']}, chi phí ước tính {p['chi_phi']} "
                 f"trong {p['so_ngay_dung_von']}, giải ngân {p['giai_ngan']}. Nguồn trả nợ: {p['nguon_tra_no']}.")
    else:
        L.append(f"3. Khuyến nghị: {ctx['quyet_dinh_mo_ta']}. " + " ".join(ctx["ly_do_quyet_dinh"]))
        nc = [o for o in ctx["phuong_an_phi_tin_dung"] if o["ma"] != "NC-OWNER"]
        if nc:
            L.append("   Hành động thay thế: " + "; ".join(f"{o['ten']} ({o['so_tien_giam_nhu_cau']})" for o in nc[:3]) + ".")
    others = [o for o in ctx["phuong_an_xep_hang"] if not p or o["ma"] != p["ma"]][:2]
    if others:
        L.append("4. Phương án khác: " + "; ".join(f"{o['ma']} {o['so_tien']} (đáp ứng {o['ty_le_dap_ung']}, chi phí {o['chi_phi']}, điểm {o['diem']})" for o in others) + ".")
    v = ctx.get("phuong_an_vpbank")
    if v and v.get("trang_thai") == "eligible":
        L.append(f"   Phương án VPBank {v['san_pham']}: đắt hơn {_s(ctx, 'vpb_cost_diff')}; tốt hơn nếu " + "; hoặc ".join(v["dieu_kien_de_tot_hon"] or ["không có điều kiện rõ"]) + ".")
    elif v and v.get("trang_thai") == "blocked":
        L.append(f"   Không có sản phẩm VPBank đủ điều kiện; gần nhất là {v['san_pham']}, bị chặn bởi {v['chan_boi']}.")
    risks = []
    if p and p.get("rui_ro"):
        risks.append(p["rui_ro"])
    risks += [c["mo_ta"] for c in ctx["data_checks"] if c["muc_do"] in ("cao", "trung bình")][:2]
    risks += [a for a in ctx["assumptions"] if "chưa gắn" in a]
    L.append("5. Rủi ro và cần kiểm tra: " + (" ".join(risks) if risks else "đối chiếu lại dự báo với khách trước khi trình."))
    return "\n".join(L)


def customer_message(ctx):
    d = ctx["quyet_dinh"]
    p = ctx.get("phuong_an_de_xuat")
    L = ["Kính gửi Anh/Chị,", ""]
    if d == "khong_can_von":
        L.append(f"Theo dự báo 26 tuần, số dư tài khoản của doanh nghiệp vẫn trên mức an toàn (thấp nhất {_s(ctx, 'min_balance')}). Hiện chưa cần vay thêm vốn lưu động.")
    else:
        L.append(f"Theo dự báo dòng tiền 26 tuần, doanh nghiệp có thể thiếu tiền từ {_s(ctx, 'first_negative_week', 'các tuần tới')}, "
                 f"khoảng {_s(ctx, 'factual_deficit')}; để giữ một khoản dự phòng an toàn, tổng nhu cầu là {_s(ctx, 'need')}.")
        if p:
            L.append(f"Phương án phù hợp nhất hiện nay là {p['nhom'].lower()} khoảng {p['so_tien']}, chi phí ước tính {p['chi_phi']} trong {p['so_ngay_dung_von']}. "
                     f"Khoản này sẽ được hoàn trả từ: {p['nguon_tra_no']}.")
        elif d == "khong_nen_vay_thieu_hut_co_cau":
            L.append("Nguyên nhân chính là chi phí vận hành đang cao hơn lợi nhuận gộp, nên vay thêm lúc này chỉ bù lỗ và làm tăng gánh nặng trả nợ. "
                     "Chúng tôi đề nghị cùng rà soát giá bán và chi phí, đẩy nhanh thu các khoản phải thu và cân nhắc góp thêm vốn chủ.")
        else:
            L.append(ctx["quyet_dinh_mo_ta"] + ". " + " ".join(ctx["ly_do_quyet_dinh"]))
    miss = [g["ten"] for g in ctx["giay_to"] if g["trang_thai"] in ("thieu", "can_bo_sung") and not g["ngan_hang_tu_lay"]]
    if miss:
        L.append("Giấy tờ Anh/Chị cần chuẩn bị: " + "; ".join(miss[:5]) + ". Sao kê, hóa đơn điện tử và thông tin CIC ngân hàng sẽ tự tra cứu sau khi Anh/Chị đồng ý.")
    L.append("")
    L.append("Chuyên viên quan hệ khách hàng sẽ liên hệ để trao đổi chi tiết.")
    return "\n".join(L)


def data_review(ctx):
    Q = []
    for c in ctx["data_checks"]:
        if c["muc_do"] == "thông tin" and c["ma"] not in ("D13", "D14"):
            continue
        Q.append(f"- {c['mo_ta']}: đề nghị khách giải thích hoặc cung cấp chứng từ. (Ảnh hưởng: độ tin cậy của số liệu {c['ma']}.)")
    p = ctx.get("phuong_an_de_xuat")
    if p and ("dự báo" in (p.get("nguon_tra_no") or "") or "ngoại suy" in (p.get("nguon_tra_no") or "")):
        Q.append("- Khoản thu nào sẽ trả khoản vay này? Đề nghị khách nêu hợp đồng hoặc đơn hàng cụ thể. (Nguồn trả nợ hiện chỉ dựa trên dự báo.)")
    if ctx["so_lieu"].get("ar_unconfirmed_anchor") and ctx["so_lieu"]["ar_unconfirmed_anchor"]["value"] > 0:
        Q.append(f"- Khách lớn có sẵn sàng xác nhận công nợ {_s(ctx, 'ar_unconfirmed_anchor')} không? (Mở ra kênh bao thanh toán rẻ hơn.)")
    for dr in ctx["drivers"]:
        if dr["ma"] in ("P01", "P12", "P16"):
            Q.append(f"- {dr['mo_ta']}: {dr['bang_chung']}. Kế hoạch xử lý của doanh nghiệp là gì?")
    if not Q:
        Q.append("- Xác nhận lại các khoản chi lớn trong dự báo và ngày chi bắt buộc với khách.")
    return "\n".join(Q[:6])


def qa(ctx, question):
    q = (question or "").lower()
    if any(w in q for w in ("duyệt", "approve", "chắc chắn")):
        return "Tôi không thể khẳng định khoản vay được duyệt: việc cấp tín dụng phụ thuộc thẩm định của ngân hàng. Tôi chỉ có thể nói hồ sơ đủ hay chưa đủ điều kiện để trình."
    if "bao nhiêu" in q or "thiếu" in q:
        return f"Thiếu hụt thực tế {_s(ctx, 'factual_deficit')}, nhu cầu gồm mức an toàn {_s(ctx, 'need')}."
    if "vpbank" in q:
        v = ctx.get("phuong_an_vpbank")
        return f"Phương án VPBank: {v}" if v else "Hồ sơ này không cần phương án VPBank thay thế."
    if "trả nợ" in q:
        p = ctx.get("phuong_an_de_xuat")
        return f"Nguồn trả nợ: {p['nguon_tra_no']}" if p else "Chưa có phương án vay nên không có nguồn trả nợ."
    return "Chế độ offline chỉ trả lời các câu hỏi về số tiền thiếu, nguồn trả nợ và phương án VPBank. Bật mô hình ngôn ngữ để hỏi tự do."


TEMPLATES = {"rm_brief": rm_brief, "customer_message": customer_message, "data_review": data_review}
