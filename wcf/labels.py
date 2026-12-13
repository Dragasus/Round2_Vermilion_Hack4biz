"""Vietnamese wording for codes that come from the dataset. No raw code is ever shown on screen."""

LABELS = {
    # collateral held by the customer (working_capital_cases.loai_tsbd)
    "khong": "Không có", "bat_dong_san": "Bất động sản", "hang_ton": "Hàng tồn kho", "kho_nong_san": "Kho nông sản",
    "dat_nong_nghiep": "Đất nông nghiệp", "may_moc": "Máy móc",
    # rate basis (financing_products.co_so_lai_suat)
    "minh_hoa": "Lãi suất minh họa", "cong_khai": "Lãi suất công khai", "theo_han_muc_da_cap": "Lãi suất theo hạn mức đã cấp",
    "mot_phan_cong_khai": "Lãi suất công khai một phần",
    # document status
    "co_san": "Đã có", "thieu": "Còn thiếu", "can_bo_sung": "Cần bổ sung",
    # deadlines
    "con_kip": "Còn kịp", "gap": "Gấp", "het_kip": "Hết kịp",
    # bank transaction types
    "thu_khach_hang": "Khách hàng trả tiền", "chi_nha_cung_cap": "Trả nhà cung cấp", "chi_luong": "Trả lương", "chi_lai_vay": "Trả lãi vay",
    "chi_mat_bang": "Thuê mặt bằng", "chi_dien_nuoc": "Điện nước", "chi_van_hanh_khac": "Vận hành khác", "phi_ngan_hang": "Phí ngân hàng",
    "chi_thue": "Nộp thuế", "rut_von_chu": "Chủ rút vốn", "thu_san": "Doanh thu sàn", "gop_von_chu": "Chủ góp vốn",
}

# what a product asks for (financing_products.yeu_cau_tsbd) - same codes, different meaning
COLLATERAL_REQ = {"khong": "Không cần", "cung": "Bất động sản hoặc máy móc", "hang_ton": "Hàng tồn hoặc tài sản", "tuy_chon": "Tùy hồ sơ",
                  "dat_nong_nghiep": "Đất hoặc kho nông sản"}


def label(code):
    s = str(code)
    return LABELS.get(s, s.replace("_", " ").capitalize() if "_" in s else s)


def collateral_req(code):
    return COLLATERAL_REQ.get(str(code), label(code))
