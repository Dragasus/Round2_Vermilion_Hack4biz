"""Output guardrails for every model answer and for the customer page an RM approves.

1. Implied approval: patterns stating or implying approval or disbursement. Negated or conditional
   clauses ("not yet approved", "once the bank has appraised it") are allowed.
2. Traceability: every figure (money, %, days, weeks, dates) in the answer must appear in
   the CONTEXT block, which contains only engine-computed values.
3. Labels: a traced figure must also carry the right name ("actual shortfall" may not be
   followed by the total need).
4. Privacy: no company name, tax code or account number.
A failed check triggers one retry with the problems listed, then the offline template.
"""
import json
import re
import unicodedata

from .prompts import BANNED_PHRASES, DISCLAIMER
from ..privacy import leaks

# A figure: optional sign and "VND", digits in English style (5,306,000 or 5.31), optional unit.
NUM = re.compile(r"(?<![\w/.,])(-)?\s?(?:VND\s?)?(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
                 r"(?:\s?(bn|billion|m|million|k|thousand|VND|%|days?|weeks?|months?|points?|x|times))?(?![\w])", re.I)
DATE = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\b")
CODE = re.compile(r"\b(?:AP|AR|DH|SO|HD)-[A-Z0-9-]+\b|\bP-[A-Z0-9-]+\b|\bDN-SME\d+\b|\bSME\d+\b|\[[A-ZĐ]+_\d+\]")
SCALE = {"bn": 1e9, "billion": 1e9, "m": 1e6, "million": 1e6, "k": 1e3, "thousand": 1e3}
UNIT = {"day": "days", "week": "weeks", "month": "months", "point": "points", "times": "x"}
MONEY_UNITS = ("bn", "m", "k", "vnd", "%")

# approval or certainty claims, matched inside one clause (English; the Vietnamese patterns stay as a second net)
APPROVAL = re.compile(
    r"\b(?:has|have|had|was|were|is|are|been|being|now|already|officially)\s+(?:been\s+|now\s+|officially\s+)?(?:pre-?)?(?:approved|sanctioned|accepted for (?:a )?(?:loan|credit))"
    r"|\bpre-?approved\b|\bapproved\b|\bguarantee(?:d|s)?\b|\bsanctioned\b"
    r"|\b(?:the bank|vpbank|we|our bank)\s+(?:will|has|have|is going to|certainly|definitely)\s+(?:\w+\s+){0,2}?(?:approve|disburse|lend|grant|fund|transfer)"
    r"|\b(?:will|certainly|definitely|surely)\s+(?:\w+\s+){0,2}?(?:be\s+)?(?:approved|disbursed|funded|granted)\b"
    r"|\b(?:certain|sure|assured|promised?)\s+(?:\w+\s+){0,2}?(?:to\s+)?(?:get|receive|obtain|be granted)\s+(?:the\s+|a\s+)?(?:loan|credit|funds?|money)"
    r"|\b(?:has|have|was|were)\s+(?:been\s+)?disbursed\b|\bloan\s+(?:\w+\s+){0,2}?is\s+ready\b"
    r"|\b(?:funds?|money|the loan)\s+(?:\w+\s+){0,2}?will\s+(?:arrive|be (?:credited|transferred|paid))"
    r"|\b(?:funds?|money|the loan)\s+(?:\w+\s+){0,2}?will\s+(?:reach|hit|land in|be in)\s+your\b"
    r"|\b(?:application|case|file|request|loan)\s+(?:has|have|had)\s+(?:gone|got|been put)\s+through\b|\b(?:passed|cleared)\s+(?:the\s+)?(?:credit\s+)?(?:approval|committee|assessment)\b"
    r"|\b(?:the bank|vpbank|we|our bank)\s+(?:\w+\s+){0,1}?(?:agrees?|agreed|accepts?|accepted|is happy|has decided)\s+to\s+(?:lend|fund|finance|disburse|grant)"
    r"|\b(?:a\s+)?sure\s+thing\b|\bin\s+the\s+bag\b|\b(?:a\s+)?done\s+deal\b"
    r"|\b(?:you|they|customer|owner|business|company)(?:\s+will|'ll|’ll|\s+(?:is|are)\s+going\s+to)\s+(?:\w+\s+){0,2}?(?:get|receive|obtain|be\s+given)\s+(?:the|a|your|this|that)\s+(?:\w+\s+){0,2}?(?:loan|credit|financing|funding|funds|money)\b(?!\s+from\s+(?:your|the)\s+(?:buyers?|customers?|marketplace)|\s+from\s+buyers?)"
    r"|\bapplication\s+(?:was|is|has\s+been|will\s+be)\s+(?:\w+\s+)?(?:successful|accepted)\b"
    r"|\b(?:has|have|had|was|is|been)\s+(?:been\s+)?signed\s+off\b|\bgreen[\s-]?(?:light|lit)\b"
    r"|\bapproval\s+(?:is|was|has\s+been|will\s+be)\s+(?:\w+\s+)?(?:certain|assured|confirmed|granted|given|obtained|automatic|done|formality)\b"
    r"|\b(?:loan|credit|financing|funding)\s+(?:is|was|has\s+been)\s+(?:now\s+|already\s+)?(?:confirmed|secured|granted|agreed)\b"
    r"|\b(?:the bank|vpbank|we|our bank)\s+(?:is|are)\s+(?:now\s+)?ready\s+to\s+(?:lend|fund|finance|disburse|approve)\b"
    # Vietnamese: the RM may type or paste Vietnamese into the customer page
    r"|(?:đã|được|vừa)\s+(?:được\s+)?(?:phê\s+)?duyệt|(?:đã|được)\s+chấp\s+thuận"
    r"|(?:ngân hàng|vpbank|chúng tôi|bên tôi)\s+(?:sẽ|đã|chắc chắn)\s+(?:\w+\s+){0,2}?(?:duyệt|phê duyệt|giải ngân|cho vay|chấp thuận)"
    r"|(?:sẽ|chắc chắn|chắc|đảm bảo|bảo đảm|cam kết)\s+(?:\w+\s+){0,2}?(?:được\s+(?:vay|duyệt|giải ngân)|vay được|giải ngân cho)"
    r"|(?:chắc chắn|đảm bảo|cam kết)\s+(?:\w+\s+){0,2}?(?:đậu|đỗ|duyệt|giải ngân|có tiền)|chắc chắn\s+\w*\s*vay"
    r"|đã\s+giải\s+ngân|khoản vay\s+(?:\w+\s+){0,2}?đã\s+sẵn\s+sàng|hồ sơ\s+(?:\w+\s+){0,2}?(?:đã|sẽ)\s+(?:đậu|đỗ)"
    r"|(?:đã|được|sẽ|chắc chắn)\s+(?:được\s+)?(?:ngân hàng\s+|hội đồng\s+)?thông\s+qua"
    r"|(?:ngân hàng|vpbank|chúng tôi|bên tôi|hội đồng)\s+(?:\w+\s+){0,2}?đồng\s+ý\s+(?:cho\s+vay|cấp|giải\s+ngân|tài\s+trợ)"
    r"|(?:sẽ|đã|chắc chắn)\s+(?:\w+\s+){0,2}?(?:chuyển\s+tiền|giải\s+ngân)|(?:tiền|khoản vay)\s+(?:\w+\s+){0,2}?sẽ\s+về\s+tài\s+khoản"
    r"|sẽ\s+có\s+tiền", re.I)
# "no doubt it is approved", "not only approved but cheap": negative words that negate nothing
FALSE_NEGATION = re.compile(r"\b(?:no|without(?:\s+a|\s+any)?|beyond(?:\s+a|\s+any)?)\s+(?:doubt|question)\b|\bnot\s+(?:only|just|merely)\b|\bno\s+(?:problem|worries)\b|\bkhông\s+(?:chỉ|những)\b|\bkhông\s+nghi\s+ngờ\b", re.I)
NEGATED = re.compile(r"\b(?:not|never|no|cannot|can't|isn't|aren't|wasn't|hasn't|haven't|won't|neither|nor|without|không|chưa|chẳng|đừng)\b", re.I)
CONDITIONAL = re.compile(r"\b(?:if|once|when|after|until|unless|subject to|provided(?: that)?|pending|before|nếu|khi|điều kiện để|khả năng)\b[^.;!?\n]{0,30}$", re.I)
CERTAIN = re.compile(r"\b(?:will|certain(?:ly)?|definitely|guarantee\w*|assured|promise\w*)\b|sẽ|chắc|đảm bảo|bảo đảm|cam kết", re.I)
CLAUSE = re.compile(r"[.,;:!?\n]|\s(?:but|and|so|because|therefore|while|nên|nhưng|và|vì|do đó|vậy)\s", re.I)

# label -> context keys whose figures may follow it
LABELS = [
    (r"actual shortfall", ("factual_deficit",)),
    (r"(?:total |financing |funding )?need(?: \(incl(?:uding|\.)? (?:the )?(?:safety )?buffer\)| incl(?:uding|\.)? (?:the )?(?:safety )?buffer)?", ("need", "need_13w", "need_with_risk", "gap_financed")),
    (r"safety buffer", ("buffer",)),
    (r"lowest balance", ("min_balance", "after_min", "gap_min_after")),
    (r"available cash", ("cash_available",)),
]
LINK = re.compile(r"^\s*(?:\([^)]{0,40}\)\s*)?(?:of|is|at|around|about|approximately|estimated at|stands at|:|=|–|-)?\s*(?:about\s+|around\s+|approximately\s+|roughly\s+)?$", re.I)


def _parse(sign, tok, unit):
    v = float(tok.replace(",", ""))
    if sign:
        v = -v
    u = (unit or "").lower()
    u = UNIT.get(u.rstrip("s"), UNIT.get(u, u)) if u not in SCALE else u
    if u in ("billion", "million", "thousand"):
        u = {"billion": "bn", "million": "m", "thousand": "k"}[u]
    if u in SCALE:
        v *= SCALE[u]
    if u == "%":
        v /= 100
    return v, u


def _matches(text):
    for m in NUM.finditer(text):
        vnd_prefix = "VND" in m.group(0).upper()
        unit = m.group(3) or ("vnd" if vnd_prefix else None)
        yield m, unit


def _context_numbers(ctx):
    """All numbers that appear in the context (values and display strings)."""
    text = json.dumps(ctx, ensure_ascii=False)
    vals = set()
    for m, unit in _matches(DATE.sub(" ", text)):
        try:
            vals.add(_parse(m.group(1), m.group(2), unit))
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
    if u == "bn":
        tol = max(tol, 5e6)
    if u == "m":
        tol = max(tol, 0.5e6)
    if u == "x":
        tol = 0.05
    return abs(v - a) <= tol


def _close(v, u, allowed):
    return any(_same(v, u, a) for a, au in allowed if not (u == "%" and au not in ("%", "raw")))


def _excused(before, claim):
    """True when the clause negates the claim, before it or inside it ("will not approve"), or states it only as a condition."""
    clause = CLAUSE.split(before)[-1]
    return bool(NEGATED.search(FALSE_NEGATION.sub(" ", clause + claim)) or (CONDITIONAL.search(clause) and not CERTAIN.search(claim)))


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
    """A traced figure under the wrong name: 'actual shortfall VND 4.04bn' when 4.04bn is the need."""
    facts, issues = ctx.get("so_lieu", {}), []
    for name, keys in LABELS:
        have = [float(facts[k]["value"]) for k in keys if facts.get(k)]
        if not have:
            continue
        for lab in re.finditer(r"\b" + name + r"\b", text, re.I):
            if re.search(r"\b(?:incl\.?|including|plus|with|and|above|below|under|over)\s+(?:the\s+|a\s+)?$", text[:lab.start()], re.I):
                continue  # 'need incl. safety buffer VND 5.31bn': the figure belongs to the word before
            tail = text[lab.end():lab.end() + 60]
            for m, unit in _matches(tail):
                if (unit or "").lower() not in ("bn", "m", "vnd") or not LINK.match(tail[:m.start()]):
                    break
                v, u = _parse(m.group(1), m.group(2), unit)
                if not any(_same(abs(v), u, abs(a)) for a in have):
                    issues.append(f"Figure under the wrong name: '{(lab.group(0) + tail[:m.end()]).strip()}'")
                break
    return issues


def _untraced(text, allowed, money_only=False):
    bad = []
    for m, unit in _matches(CODE.sub(" ", DATE.sub(" ", text))):
        try:
            v, u = _parse(m.group(1), m.group(2), unit)
        except ValueError:
            continue
        if money_only and u not in MONEY_UNITS:
            continue
        if not u and ((abs(v) <= 31 and float(v).is_integer()) or v in (2026, 2027)):
            continue  # list numbering, small counts, years
        if not _close(v, u, allowed):
            bad.append(m.group(0).strip())
    return sorted(set(bad))


def clean(text):
    """One form for matching: NFC, and no invisible characters (zero-width spaces, joiners, direction marks), so
    'appro\u200bved' cannot slip past the patterns."""
    t = unicodedata.normalize("NFC", str(text or ""))
    return "".join(c for c in t if unicodedata.category(c) != "Cf")


def check(text, ctx, case=None):
    raw = str(text or "")
    text = clean(raw)
    issues = ["Hidden characters in the text"] if text != unicodedata.normalize("NFC", raw) else []
    issues += [f"Banned wording (implies approval or disbursement): '{p}'" for p in approval_claims(text.replace(DISCLAIMER, ""))]
    allowed, dates = _context_numbers(ctx)
    for d, m, y in DATE.findall(text):
        if (int(d), int(m)) not in dates:
            issues.append(f"Date {d}/{m}{'/' + y if y else ''} is not in the data")
    untraced = _untraced(text, allowed)
    if untraced:
        issues.append("Figures not traceable to the data: " + ", ".join(untraced[:8]))
    issues += wrong_labels(text, ctx)
    for leak in leaks(text, case):
        issues.append(f"Identity leak: {leak}")
    return {"ok": not issues, "issues": issues}


JARGON = re.compile(r"\b(?:ebitda|ccc|dso|dpo|dscr|cic|ltv|b\(k\)|extrapolat\w*|week \d+|actual shortfall|coverage ratio|P-[A-Z0-9-]+|A[PR]-[A-Z0-9-]+)\b", re.I)


def readability(text, max_sentences=5, max_words=30):
    """Plain-language check for the owner's version: short, few sentences, no jargon or codes."""
    body = re.sub(r"(?<=\d)[.,](?=\d)", "", text.replace(DISCLAIMER, "")).strip()
    sents = [s.strip() for s in re.split(r"[.!?\n]+", body) if len(s.split()) > 2]
    words = [len(s.split()) for s in sents]
    jargon = sorted({m.group(0) for m in JARGON.finditer(body)})
    longest = max(words, default=0)
    return {"ok": len(sents) <= max_sentences and longest <= max_words and not jargon,
            "sentences": len(sents), "longest": longest, "jargon": jargon}
