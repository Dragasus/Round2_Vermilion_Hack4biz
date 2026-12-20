"""Binding product conditions - Case Appendix A, conditions 1-10, checked in order.
Validated 684/684 against practice_set/practice_t1_eligibility.csv (tests/test_practice_set.py).
"""
HARD = {"bat_dong_san", "may_moc", "so_tiet_kiem"}
INVENTORY = {"hang_ton"}
AGRI = {"dat_nong_nghiep", "kho_nong_san"}
from .i18n_data import HOUSEHOLD  # noqa: E402  (legal form of a household business, in English)


def in_scope(case, p):
    if case.pham_vi_tu_van == "thi_truong" and p.pham_vi == "tu_van_vpbank":
        return False
    if case.pham_vi_tu_van == "chi_vpbank" and p.nha_cung_cap != "VPBank":
        return False
    return True


def is_vpbank(p, case=None):
    if p.nha_cung_cap == "VPBank":
        return True
    # existing limit at VPBank counts as a VPBank option
    return p.ma_san_pham == "P-EXIST" and case is not None and case.ngan_hang_chinh == "VPBank"


def source_available(case, p):
    """Condition 9: a funding source that matches the product."""
    src = p.nguon_tai_san
    return {
        "han_muc_hien_huu": case.han_muc_chua_dung_vnd > 0,
        "khoan_phai_thu": case.cong_no_xac_nhan_vnd > 0,
        "don_hang": case.chi_phi_don_hang_vnd > 0,
        "chung_tu_xuat": case.chung_tu_xuat_vnd > 0 and case.co_bo_chung_tu_xuat == 1,
        "san_tmdt": case.doanh_thu_san_cho_ve_vnd > 0,
        "chuoi_cung_ung": True,
        "nong_san": case.gia_tri_tsbd_vnd > 0,
        "tsbd_cung": case.gia_tri_tsbd_vnd > 0,
        "hang_ton_hoac_tsbd": case.gia_tri_tsbd_vnd > 0,
        # unsecured products are not considered while marketplace revenue is pending
        "tin_chap": case.doanh_thu_san_cho_ve_vnd == 0,
        "tin_chap_co_dieu_kien": case.doanh_thu_san_cho_ve_vnd == 0,
    }.get(src, True)


def violations(case, p):
    """Yield (condition_no, reason_vi) for every binding condition the case fails, in order."""
    hkd = case.loai_hinh == HOUSEHOLD
    t = case.loai_tsbd
    if not in_scope(case, p):
        yield 1, "Outside the advisory scope of this file"
    if p.doi_tuong == "doanh_nghiep" and hkd:
        yield 1, "Product is for companies only"
    if p.doi_tuong == "ho_kinh_doanh" and not hkd:
        yield 1, "Product is for household businesses only"
    if case.no_qua_han == 1:
        yield 2, "Overdue debt: this channel takes no new applications"
    if case.nhom_no_cic > p.cic_toi_da:
        yield 2, f"CIC debt group {case.nhom_no_cic} above the limit of {p.cic_toi_da}"
    if case.so_thang_hoat_dong < p.so_thang_hoat_dong_toi_thieu or case.so_nam_hoat_dong < p.so_nam_hoat_dong_toi_thieu:
        yield 3, "Not long enough in business"
    if case.doanh_thu_12_thang_vnd < p.doanh_thu_toi_thieu_vnd:
        yield 4, "12-month revenue below the minimum"
    if p.nganh_ap_dung != "all" and case.ma_nganh not in str(p.nganh_ap_dung).split("|"):
        yield 5, "Product does not cover this industry"
    if p.ma_san_pham == "P-VPB-OD-HDDT" and case.co_hoa_don_dien_tu == 0:
        yield 6, "Not using e-invoices"
    if p.ma_san_pham == "P-VPB-LIMIT" and case.ngan_hang_chinh != "VPBank":
        yield 6, "Existing line is not with VPBank"
    if p.yeu_cau_chuong_trinh_scf == 1 and case.co_chuong_trinh_chuoi == 0:
        yield 7, "Buyer has no supply chain finance programme"
    if p.yeu_cau_tsbd == "cung" and t not in HARD:
        yield 8, "No hard collateral"
    if p.yeu_cau_tsbd == "hang_ton" and t not in HARD | INVENTORY:
        yield 8, "No inventory or assets this product accepts"
    if p.yeu_cau_tsbd == "dat_nong_nghiep" and t not in AGRI:
        yield 8, "No agricultural assets"
    if not source_available(case, p):
        if p.nguon_tai_san in ("tin_chap", "tin_chap_co_dieu_kien"):
            yield 9, "Marketplace sales are held, so use a marketplace advance, not general unsecured credit"
        else:
            yield 9, "No funding source that fits this product"
    if p.ma_san_pham == "P-VPB-REV":
        secured = t in HARD | INVENTORY
        strong = case.nhom_no_cic == 1 and case.doanh_thu_12_thang_vnd >= 20e9
        if not (secured or strong):
            yield 10, "A revolving loan needs collateral or inventory, or CIC group 1 and 12-month revenue from VND 20bn"


def check(case, p):
    """Return (eligible, condition_no, reason_vi) for the first failed condition; 0 when eligible."""
    cond, reason = next(violations(case, p), (0, "Meets the file conditions"))
    return cond == 0, cond, reason
