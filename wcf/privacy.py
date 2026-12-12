"""Masking of identifying data in prompts, logs and the UI (case 6.4).

The dataset is synthetic, but we treat it as real customer data: company names, tax codes
and account numbers never reach the language model or the logs.
"""
import re

TAX = re.compile(r"\bSYN\d{3,}\b")
ACCOUNT = re.compile(r"\b880\d{4,}\b")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PHONE = re.compile(r"(?<!\d)(?:\+?84|0)\d{9,10}(?!\d)")


def alias(sme_id):
    return f"DN-{sme_id}"


def mask_tax(x):
    s = str(x)
    return s[:3] + "*" * max(0, len(s) - 5) + s[-2:]


def mask_account(x):
    s = str(x)
    return s[:3] + "*" * max(0, len(s) - 5) + s[-2:]


def mask_text(text, case=None):
    if text is None:
        return text
    s = str(text)
    if case is not None:
        name = str(case.ten_doanh_nghiep)
        if name:
            s = s.replace(name, alias(case.sme_id))
    s = TAX.sub(lambda m: mask_tax(m.group(0)), s)
    s = ACCOUNT.sub(lambda m: mask_account(m.group(0)), s)
    s = EMAIL.sub("[email]", s)
    s = PHONE.sub("[điện thoại]", s)
    return s


def leaks(text, case):
    """Return identifying strings that should not appear in model output or logs."""
    found = []
    if case is not None and str(case.ten_doanh_nghiep) in str(text):
        found.append("tên doanh nghiệp")
    if TAX.search(str(text)):
        found.append("mã số thuế")
    if ACCOUNT.search(str(text)):
        found.append("số tài khoản")
    return found
