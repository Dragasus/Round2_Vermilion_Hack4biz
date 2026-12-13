"""Customer constraints ("khách không muốn thế chấp hàng tồn"). They only remove options;
they can never make an ineligible product eligible or change a figure."""
import re

BOOL_KEYS = ("no_collateral", "no_fintech", "only_vpbank", "no_buyer_notice")
LABEL = {"no_collateral": "không dùng tài sản hoặc hàng tồn để bảo đảm", "no_fintech": "không vay công ty tài chính công nghệ",
         "only_vpbank": "chỉ xét VPBank", "no_buyer_notice": "không muốn người mua biết việc vay (loại bao thanh toán, tài trợ chuỗi)"}


def clean(raw):
    """Keep only known keys with valid types; anything else (including model output) is dropped."""
    raw = raw if isinstance(raw, dict) else {}
    out = {k: True for k in BOOL_KEYS if raw.get(k) is True}
    d = raw.get("max_disb_days")
    if isinstance(d, (int, float)) and not isinstance(d, bool) and 0 < d <= 60:
        out["max_disb_days"] = int(d)
    ex = raw.get("exclude")
    if isinstance(ex, list):
        ex = sorted({x for x in ex if isinstance(x, str) and re.fullmatch(r"P-[A-Z0-9-]{2,16}", x)})
        if ex:
            out["exclude"] = ex[:10]
    return out


def describe(prefs):
    L = [LABEL[k] for k in BOOL_KEYS if prefs.get(k)]
    if prefs.get("max_disb_days"):
        L.append(f"giải ngân trong {prefs['max_disb_days']} ngày")
    if prefs.get("exclude"):
        L.append("loại " + ", ".join(prefs["exclude"]))
    return L


def blocked_by(row, prefs):
    """Reason (vi) why a customer constraint removes this product, or None."""
    if not prefs:
        return None
    if prefs.get("no_collateral") and row.get("uses_collateral"):
        return "Khách không muốn dùng tài sản hoặc hàng tồn để bảo đảm"
    if prefs.get("no_fintech") and row["group"] == "fintech" and not row["vpbank"]:
        return "Khách không muốn vay công ty tài chính công nghệ"
    if prefs.get("only_vpbank") and not row["vpbank"]:
        return "Khách chỉ xét VPBank"
    if prefs.get("no_buyer_notice") and row["source_type"] in ("khoan_phai_thu", "chuoi_cung_ung"):
        return "Khách không muốn người mua biết việc vay"
    if prefs.get("max_disb_days") and row["disb_days"] > prefs["max_disb_days"]:
        return f"Khách cần tiền trong {prefs['max_disb_days']} ngày, sản phẩm giải ngân {row['disb_days']} ngày"
    if row["code"] in prefs.get("exclude", []):
        return "Khách đề nghị loại sản phẩm này"
    return None


_NEG = r"(?:không|ko|k|chưa|đừng|tránh|ngại)\s+(?:\w+\s+){0,4}?"


def parse_text(text):
    """Offline parser for common Vietnamese requests. The model (when configured) covers the rest."""
    t = " " + (text or "").lower() + " "
    t = re.sub(r"(?:không|ko|chưa)\s+(?:ngại|phản đối|có vấn đề|từ chối)\s", " đồng ý ", t)  # "không ngại thế chấp" is a yes
    raw = {}
    if re.search(_NEG + r"(?:thế chấp|cầm cố|tài sản bảo đảm|tsbđ|bảo đảm bằng)", t) or "tín chấp thôi" in t or "chỉ tín chấp" in t:
        raw["no_collateral"] = True
    if re.search(_NEG + r"(?:fintech|app|công ty tài chính|nhanhvon|vonlinhhoat)", t):
        raw["no_fintech"] = True
    if re.search(r"(?:chỉ|muốn)\s+(?:\w+\s+){0,3}?vpbank", t) and not re.search(_NEG + r"vpbank", t):
        raw["only_vpbank"] = True
    if re.search(_NEG + r"(?:người mua|khách hàng|khách|siêu thị|đối tác)\s+(?:\w+\s+){0,2}?biết", t) or re.search(_NEG + r"bao thanh toán", t):
        raw["no_buyer_notice"] = True
    m = re.search(r"(?:trong|trong vòng|tối đa|dưới)\s+(\d{1,2})\s*ngày", t)
    if m:
        raw["max_disb_days"] = int(m.group(1))
    codes = re.findall(r"p-[a-z0-9-]{2,16}", t)
    if codes and re.search(r"(?:loại|bỏ|không)\s", t):
        raw["exclude"] = [c.upper() for c in codes]
    return clean(raw)
