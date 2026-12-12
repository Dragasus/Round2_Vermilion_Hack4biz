"""Vietnamese number formatting used by the UI, templates and offline narrator."""
from datetime import date


def vnd(x, short=True):
    """5306000000 -> '5,31 tỷ' (short) or '5.306.000.000 đ'."""
    if x is None:
        return "–"
    x = float(x)
    if not short:
        return f"{x:,.0f}".replace(",", ".") + " đ"
    a = abs(x)
    sign = "-" if x < 0 else ""
    if a >= 1e9:
        return f"{sign}{a / 1e9:,.2f}".replace(".", ",") + " tỷ"
    if a >= 1e6:
        return f"{sign}{a / 1e6:,.0f}".replace(",", ".") + " triệu"
    return f"{sign}{a:,.0f}".replace(",", ".") + " đ"


def pct(x, digits=1):
    if x is None:
        return "–"
    return f"{x * 100:.{digits}f}".replace(".", ",") + "%"


def d(x):
    if x is None:
        return "–"
    if isinstance(x, str):
        x = date.fromisoformat(x[:10])
    return x.strftime("%d/%m/%Y")


def num(x):
    return f"{x:,.0f}".replace(",", ".")
