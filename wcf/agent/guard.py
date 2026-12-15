"""Output guardrails for every model answer and for the customer page an RM approves.

1. Implied approval: patterns stating or implying approval or disbursement. Negated sentences
   ("chưa được phê duyệt", "không phải là đã được duyệt") are allowed.
2. Traceability: every figure (money, %, days, weeks, dates) in the answer must appear in
   the CONTEXT block, which contains only engine-computed values.
3. Labels: a traced figure must also carry the right name ("thiếu hụt thực tế" may not be
   followed by the total need).
4. Privacy: no company name, tax code or account number.
A failed check triggers one retry with the problems listed, then the offline template.
"""
import json
import re
import unicodedata

from .prompts import BANNED_PHRASES, DISCLAIMER
from ..privacy import leaks

NUM = re.compile(r"(?<![\w/])(-?\d{1,3}(?:\.\d{3})+|-?\d+(?:,\d+)?)(?:\s*(tỷ|triệu|nghìn|đồng|đ\b|VND|%|ngày|tuần|tháng|điểm|lần))?", re.I)
DATE = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\b")
CODE = re.compile(r"\b(?:AP|AR|DH|SO|HD)-[A-Z0-9-]+\b|\bP-[A-Z0-9-]+\b|\bDN-SME\d+\b")
SCALE = {"tỷ": 1e9, "triệu": 1e6, "nghìn": 1e3}

# approval or certainty claims, matched inside one clause
APPROVAL = re.compile(
    r"(?:đã|được|vừa)\s+(?:được\s+)?(?:phê\s+)?duyệt|(?:đã|được)\s+chấp\s+thuận"
    r"|(?:ngân hàng|vpbank|chúng tôi|bên tôi)\s+(?:sẽ|đã|chắc chắn)\s+(?:\w+\s+){0,2}?(?:duyệt|phê duyệt|giải ngân|cho vay|chấp thuận)"
    r"|(?:sẽ|chắc chắn|chắc|đảm bảo|bảo đảm|cam kết)\s+(?:\w+\s+){0,2}?(?:được\s+(?:vay|duyệt|giải ngân)|vay được|giải ngân cho)"
    r"|(?:chắc chắn|đảm bảo|cam kết)\s+(?:\w+\s+){0,2}?(?:đậu|đỗ|duyệt|giải ngân|có tiền)|chắc chắn\s+\w*\s*vay"
    r"|đã\s+giải\s+ngân|khoản vay\s+(?:\w+\s+){0,2}?đã\s+sẵn\s+sàng|hồ sơ\s+(?:\w+\s+){0,2}?(?:đã|sẽ)\s+(?:đậu|đỗ)"
    r"|(?:đã|được|sẽ|chắc chắn)\s+(?:được\s+)?(?:ngân hàng\s+|hội đồng\s+)?thông\s+qua"
    r"|(?:ngân hàng|vpbank|chúng tôi|bên tôi|hội đồng)\s+(?:\w+\s+){0,2}?đồng\s+ý\s+(?:cho\s+vay|cấp|giải\s+ngân|tài\s+trợ)"
    r"|(?:sẽ|đã|chắc chắn)\s+(?:\w+\s+){0,2}?(?:chuyển\s+tiền|giải\s+ngân)|(?:tiền|khoản vay)\s+(?:\w+\s+){0,2}?sẽ\s+về\s+tài\s+khoản"
    r"|sẽ\s+có\s+tiền|\bapproved\b|\bguaranteed\b|\bpre-approved\b", re.I)
NEGATED = re.compile(r"\b(?:không|chưa|chẳng|đừng|not|never)\b", re.I)
CONDITIONAL = re.compile(r"\b(?:nếu|khi|điều kiện để|khả năng)\b[^.;!?\n]{0,25}$", re.I)   # "sau khi được phê duyệt"
CERTAIN = re.compile(r"sẽ|chắc|đảm bảo|bảo đảm|cam kết", re.I)
CLAUSE = re.compile(r"[.,;:!?\n]|\s(?:nên|nhưng|và|vì|do đó|vậy)\s", re.I)

# label -> context keys whose figures may follow it
LABELS = [
    (r"thiếu hụt thực tế", ("factual_deficit",)),
    (r"(?:tổng )?nhu cầu(?: vốn)?(?: gồm mức an toàn)?", ("need", "need_13w", "need_with_risk", "gap_financed")),
    (r"mức an toàn", ("buffer",)),
    (r"số dư thấp nhất", ("min_balance", "after_min", "gap_min_after")),
    (r"tiền khả dụng", ("cash_available",)),
]
LINK = r"\s*(?:\((?:gồm|đã gồm)[^)]{0,40}\)\s*)?(?:hiện\s+)?(?:là|khoảng|vào khoảng|ước tính|ở mức|bằng|:|=)?\s*(?:khoảng\s+)?"
MONEY = r"(-?\d{1,3}(?:\.\d{3})+|-?\d+(?:,\d+)?)\s*(tỷ|triệu|đồng|đ\b|VND)"


def _parse(tok, unit):
    tok = tok.strip()
    if re.fullmatch(r"-?\d{1,3}(?:\.\d{3})+", tok):
        v = float(tok.replace(".", ""))
    else:
        v = float(tok.replace(",", "."))
    u = (unit or "").lower()
    if u in SCALE:
        v *= SCALE[u]
    if u == "%":
        v /= 100
    return v, u


def _context_numbers(ctx):
    """All numbers that appear in the context (values and display strings)."""
    text = json.dumps(ctx, ensure_ascii=False)
    vals = set()
    for m in NUM.finditer(DATE.sub(" ", text)):
        try:
            vals.add(_parse(m.group(1), m.group(2)))
        except ValueError:
            pass

    def walk(x):
        if isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, (int, float)) and not isinstance(x, bool):
            vals.add((float(x), "raw"))
    walk(ctx)
    dates = {(int(d), int(m)) for d, m, _ in DATE.findall(text)}
    return vals, dates


def _same(v, u, a):
    tol = max(abs(a) * 0.006, 0.0006 if u == "%" else 0.5)
    if u == "tỷ":
        tol = max(tol, 5e6)
    if u == "triệu":
        tol = max(tol, 0.5e6)
    if u == "lần":
        tol = 0.05
    return abs(v - a) <= tol


def _close(v, u, allowed):
    return any(_same(v, u, a) for a, au in allowed if not (u == "%" and au not in ("%", "raw")))


def _excused(before, claim):
    """True when the clause before the claim negates it, or states it only as a condition."""
    clause = CLAUSE.split(before)[-1]
    return bool(NEGATED.search(clause) or (CONDITIONAL.search(clause) and not CERTAIN.search(claim)))


def approval_claims(text):
    """Approval or certainty wording that is not negated in its own clause."""
    text = clean(text)
    out = {m.group(0).strip() for m in APPROVAL.finditer(text) if not _excused(text[:m.start()], m.group(0))}
    low = text.lower()
    for p in BANNED_PHRASES:
        hits = [m for m in re.finditer(re.escape(p), low) if not _excused(low[:m.start()], p)]
        if hits and not any(x.lower() in p or p in x.lower() for x in out):
            out.add(p)
    return sorted(out)


def wrong_labels(text, ctx):
    facts, issues = ctx.get("so_lieu", {}), []
    for name, keys in LABELS:
        have = [float(facts[k]["value"]) for k in keys if facts.get(k)]
        if not have:
            continue
        for m in re.finditer(name + LINK + MONEY, text, re.I):
            v, u = _parse(m.group(1), m.group(2))
            if not any(_same(abs(v), u, abs(a)) for a in have):
                issues.append(f"Số liệu gắn sai tên gọi: '{m.group(0).strip()}'")
    return issues


def _untraced(text, allowed, money_only=False):
    bad = []
    for m in NUM.finditer(CODE.sub(" ", DATE.sub(" ", text))):
        try:
            v, u = _parse(m.group(1), m.group(2))
        except ValueError:
            continue
        if money_only and u not in ("tỷ", "triệu", "nghìn", "đồng", "đ", "vnd", "%"):
            continue
        if not u and ((abs(v) <= 31 and float(v).is_integer()) or v in (2026, 2027)):
            continue  # list numbering, small counts, years
        if not _close(v, u, allowed):
            bad.append(m.group(0).strip())
    return sorted(set(bad))


def clean(text):
    """One form for matching: NFC, and no invisible characters (zero-width spaces, joiners, direction marks), so
    'du\u200byệt' or a decomposed 'duyệt' cannot slip past the patterns."""
    t = unicodedata.normalize("NFC", str(text or ""))
    return "".join(c for c in t if unicodedata.category(c) != "Cf")


def check(text, ctx, case=None):
    raw = str(text or "")
    text = clean(raw)
    issues = ["Có ký tự ẩn trong văn bản"] if text != unicodedata.normalize("NFC", raw) else []
    issues += [f"Cụm từ bị cấm (ngụ ý phê duyệt/giải ngân): '{p}'" for p in approval_claims(text.replace(DISCLAIMER, ""))]
    allowed, dates = _context_numbers(ctx)
    for d, m, y in DATE.findall(text):
        if (int(d), int(m)) not in dates:
            issues.append(f"Ngày {d}/{m}{'/' + y if y else ''} không có trong dữ liệu")
    untraced = _untraced(text, allowed)
    if untraced:
        issues.append("Số liệu không truy được về dữ liệu: " + ", ".join(untraced[:8]))
    issues += wrong_labels(text, ctx)
    for leak in leaks(text, case):
        issues.append(f"Lộ thông tin định danh: {leak}")
    return {"ok": not issues, "issues": issues}


JARGON = re.compile(r"\b(?:ebitda|ccc|dso|dpo|dscr|cic|tsbđ|b\(k\)|ngoại suy|tuần \d+|thiếu hụt thực tế|tỷ lệ đáp ứng|P-[A-Z0-9-]+|A[PR]-[A-Z0-9-]+)\b", re.I)


def readability(text, max_sentences=5, max_words=30):
    """Plain-language check for the owner's version: short, few sentences, no jargon or codes."""
    body = re.sub(r"(?<=\d)\.(?=\d)", "", text.replace(DISCLAIMER, "")).strip()
    sents = [s.strip() for s in re.split(r"[.!?\n]+", body) if len(s.split()) > 2]
    words = [len(s.split()) for s in sents]
    jargon = sorted({m.group(0) for m in JARGON.finditer(body)})
    longest = max(words, default=0)
    return {"ok": len(sents) <= max_sentences and longest <= max_words and not jargon,
            "sentences": len(sents), "longest": longest, "jargon": jargon}
