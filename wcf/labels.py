"""English wording for codes that come from the dataset. No raw code is ever shown on screen."""

LABELS = {
    # collateral held by the customer (working_capital_cases.loai_tsbd)
    "khong": "No collateral", "bat_dong_san": "Real estate", "hang_ton": "Inventory", "kho_nong_san": "Agricultural warehouse",
    "dat_nong_nghiep": "Agricultural land", "may_moc": "Machinery",
    # rate basis (financing_products.co_so_lai_suat)
    "minh_hoa": "Illustrative rate", "cong_khai": "Published rate", "theo_han_muc_da_cap": "Rate of the existing line",
    "mot_phan_cong_khai": "Partly published rate",
    # document status
    "co_san": "On file", "thieu": "Missing", "can_bo_sung": "To be updated",
    # deadlines
    "con_kip": "In time", "gap": "Urgent", "het_kip": "Too late",
    # bank transaction types
    "thu_khach_hang": "Buyer payment", "chi_nha_cung_cap": "Supplier payment", "chi_luong": "Payroll", "chi_lai_vay": "Loan interest",
    "chi_mat_bang": "Rent", "chi_dien_nuoc": "Utilities", "chi_van_hanh_khac": "Other operating", "phi_ngan_hang": "Bank fees",
    "chi_thue": "Tax payment", "rut_von_chu": "Owner withdrawal", "thu_san": "Marketplace payout", "gop_von_chu": "Owner contribution",
}

# what a product asks for (financing_products.yeu_cau_tsbd) - same codes, different meaning
COLLATERAL_REQ = {"khong": "Not required", "cung": "Real estate or machinery", "hang_ton": "Inventory or other assets", "tuy_chon": "Depends on the file",
                  "dat_nong_nghiep": "Land or agricultural warehouse"}


def label(code):
    s = str(code)
    return LABELS.get(s, s.replace("_", " ").capitalize() if "_" in s else s)


def collateral_req(code):
    return COLLATERAL_REQ.get(str(code), label(code))
