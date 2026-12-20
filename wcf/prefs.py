"""Customer constraints ("no collateral", "VPBank only"). They only remove options;
they can never make an ineligible product eligible or change a figure."""
import re

BOOL_KEYS = ("no_collateral", "no_fintech", "only_vpbank", "no_buyer_notice")
LABEL = {"no_collateral": "no assets or inventory as collateral", "no_fintech": "no fintech lenders",
         "only_vpbank": "VPBank only", "no_buyer_notice": "buyers must not know about the loan (no factoring or supply chain finance)"}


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
        L.append(f"disbursed within {prefs['max_disb_days']} days")
    if prefs.get("exclude"):
        L.append("exclude " + ", ".join(prefs["exclude"]))
    return L


def blocked_by(row, prefs):
    """Reason why a customer constraint removes this product, or None."""
    if not prefs:
        return None
    if prefs.get("no_collateral") and row.get("uses_collateral"):
        return "Customer does not want to pledge assets or inventory"
    if prefs.get("no_fintech") and row["group"] == "fintech" and not row["vpbank"]:
        return "Customer does not want a fintech lender"
    if prefs.get("only_vpbank") and not row["vpbank"]:
        return "Customer considers VPBank only"
    if prefs.get("no_buyer_notice") and row["source_type"] in ("khoan_phai_thu", "chuoi_cung_ung"):
        return "Customer does not want buyers to know about the loan"
    if prefs.get("max_disb_days") and row["disb_days"] > prefs["max_disb_days"]:
        return f"Customer needs the money within {prefs['max_disb_days']} days; this product takes {row['disb_days']} days"
    if row["code"] in prefs.get("exclude", []):
        return "Customer asked to exclude this product"
    return None


_NEG = r"(?:không|ko|k|chưa|đừng|tránh|ngại)\s+(?:\w+\s+){0,4}?"
_NEG_EN = r"\b(?:no|not|don't|doesn't|do not|does not|won't|will not|never|without|avoid|rather not)\s+(?:\w+\s+){0,4}?"


def parse_text(text):
    """Offline parser for common requests in English or Vietnamese. The model (when configured) covers the rest."""
    t = " " + (text or "").lower() + " "
    t = re.sub(r"(?:không|ko|chưa)\s+(?:ngại|phản đối|có vấn đề|từ chối)\s", " đồng ý ", t)  # "không ngại thế chấp" is a yes
    t = re.sub(r"\b(?:don't|do not|doesn't|does not)\s+mind\s", " agree ", t)  # "don't mind pledging" is a yes
    raw = {}
    if (re.search(_NEG + r"(?:thế chấp|cầm cố|tài sản bảo đảm|tsbđ|bảo đảm bằng)", t) or "tín chấp thôi" in t or "chỉ tín chấp" in t
            or re.search(_NEG_EN + r"(?:collateral|pledg\w*|mortgag\w*|secur(?:e|ed|ity)\b)", t) or re.search(r"\b(?:unsecured only|only unsecured)\b", t)):
        raw["no_collateral"] = True
    if re.search(_NEG + r"(?:fintech|app|công ty tài chính|nhanhvon|vonlinhhoat)", t) or re.search(_NEG_EN + r"(?:fintech|apps?\b|finance compan\w*|nhanhvon|vonlinhhoat)", t):
        raw["no_fintech"] = True
    if ((re.search(r"(?:chỉ|muốn)\s+(?:\w+\s+){0,3}?vpbank", t) and not re.search(_NEG + r"vpbank", t))
            or re.search(r"\b(?:only|just)\s+(?:\w+\s+){0,3}?vpbank|\bvpbank\s+only\b", t)):
        raw["only_vpbank"] = True
    if (re.search(_NEG + r"(?:người mua|khách hàng|khách|siêu thị|đối tác)\s+(?:\w+\s+){0,2}?biết", t) or re.search(_NEG + r"bao thanh toán", t)
            or re.search(r"\b(?:buyers?|customers?|clients?|supermarkets?)\s+(?:\w+\s+){0,2}?(?:must not|mustn't|shouldn't|should not|can't|cannot|not to)\s+know", t)
            or re.search(_NEG_EN + r"(?:let|want)\s+(?:\w+\s+){0,3}?(?:buyers?|customers?|clients?)\s+(?:\w+\s+){0,2}?know", t)
            or re.search(_NEG_EN + r"factoring", t)):
        raw["no_buyer_notice"] = True
    m = re.search(r"(?:trong|trong vòng|tối đa|dưới)\s+(\d{1,2})\s*ngày", t) or re.search(r"\b(?:within|in|max(?:imum)?|under|no more than)\s+(\d{1,2})\s*days?\b", t)
    if m:
        raw["max_disb_days"] = int(m.group(1))
    codes = re.findall(r"p-[a-z0-9-]{2,16}", t)
    if codes and re.search(r"(?:loại|bỏ|không)\s|\b(?:exclude|remove|drop|not|no|without)\b", t):
        raw["exclude"] = [c.upper() for c in codes]
    return clean(raw)
