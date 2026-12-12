"""Output guardrails for every model answer.

1. Banned phrases: anything stating or implying approval or disbursement.
2. Traceability: every figure (money, %, days, weeks, dates) in the answer must appear in
   the CONTEXT block, which contains only engine-computed values.
3. Privacy: no company name, tax code or account number.
A failed check triggers one retry with the problems listed, then the offline template.
"""
import json
import re

from .prompts import BANNED_PHRASES
from ..privacy import leaks

NUM = re.compile(r"(?<![\w/])(-?\d{1,3}(?:\.\d{3})+|-?\d+(?:,\d+)?)(?:\s*(tỷ|triệu|nghìn|đồng|đ\b|VND|%|ngày|tuần|tháng|điểm))?", re.I)
DATE = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\b")
SCALE = {"tỷ": 1e9, "triệu": 1e6, "nghìn": 1e3}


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


def _close(v, u, allowed):
    for a, au in allowed:
        if u == "%" and au not in ("%", "raw"):
            continue
        tol = max(abs(a) * 0.006, 0.0006 if u == "%" else 0.5)
        if u in ("tỷ",):
            tol = max(tol, 5e6)
        if u in ("triệu",):
            tol = max(tol, 0.5e6)
        if abs(v - a) <= tol:
            return True
    return False


def check(text, ctx, case=None, require_disclaimer=False):
    issues = []
    low = text.lower()
    for p in BANNED_PHRASES:
        if p in low:
            issues.append(f"Cụm từ bị cấm (ngụ ý phê duyệt/giải ngân): '{p}'")
    allowed, dates = _context_numbers(ctx)
    for d, m, y in DATE.findall(text):
        if (int(d), int(m)) not in dates:
            issues.append(f"Ngày {d}/{m}{'/' + y if y else ''} không có trong dữ liệu")
    untraced = []
    for m in NUM.finditer(DATE.sub(" ", text)):
        tok, unit = m.group(1), m.group(2)
        try:
            v, u = _parse(tok, unit)
        except ValueError:
            continue
        if not u and abs(v) <= 31 and float(v).is_integer():
            continue  # list numbering, small counts
        if not u and v in (2026, 2027):
            continue
        if not _close(v, u, allowed):
            untraced.append(m.group(0).strip())
    if untraced:
        issues.append("Số liệu không truy được về dữ liệu: " + ", ".join(sorted(set(untraced))[:8]))
    for leak in leaks(text, case):
        issues.append(f"Lộ thông tin định danh: {leak}")
    return {"ok": not issues, "issues": issues}
