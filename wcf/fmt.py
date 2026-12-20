"""Number and date formatting used by the UI, templates and offline narrator (English, amounts in VND)."""
from datetime import date


def vnd(x, short=True):
    """5306000000 -> 'VND 5.31bn' (short) or 'VND 5,306,000,000'. 474000000 -> 'VND 474m'."""
    if x is None:
        return "–"
    x = float(x)
    sign = "-" if x < 0 else ""
    a = abs(x)
    if not short:
        return f"{sign}VND {a:,.0f}"
    if a >= 999.5e6:  # 999,600,000 reads as 'VND 1.00bn', not 'VND 1,000m'
        return f"{sign}VND {a / 1e9:,.2f}bn"
    if a >= 1e6:
        return f"{sign}VND {a / 1e6:,.0f}m"
    return f"{sign}VND {a:,.0f}"


def pct(x, digits=1):
    if x is None:
        return "–"
    return f"{x * 100:.{digits}f}%"


def d(x):
    if x is None:
        return "–"
    if isinstance(x, str):
        x = date.fromisoformat(x[:10])
    return x.strftime("%d/%m/%Y")


def num(x):
    return f"{x:,.0f}"


def dec(x, digits=2):
    """A plain decimal in English style: 1.5 -> '1.50'."""
    return f"{x:.{digits}f}"


def lc(s):
    """Lower the first letter to use a label inside a sentence. Names and acronyms (VPBank, VND, CIC, B2B) stay as they are."""
    s = str(s or "")
    first = s.split(" ", 1)[0]
    return s if any(c.isupper() or c.isdigit() for c in first[1:]) else s[:1].lower() + s[1:]


def count(n, word):
    """'1 document', '3 documents'."""
    return f"{n} {word}{'' if n == 1 else 's'}"
