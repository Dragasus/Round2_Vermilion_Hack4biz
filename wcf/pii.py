"""Personal and identifying data: find it, replace it with a token before anything leaves the bank, put it back after.

Flow (meeting 2 with the bank: detect -> mask -> map back):
  1. Detect, three ways:
     - by column: the data says which fields identify someone (company name, tax code, account numbers,
       names of the customer's buyers and suppliers). These are always caught.
     - by pattern: phone numbers, e-mail addresses, 12-digit citizen IDs, tax codes and account numbers typed in free text.
     - by known names: the same names when they show up inside free text (an RM note, a question, the customer's words),
       also written without Vietnamese accents or in another case.
  2. Replace each value with a token: DN-SME1091 for the company (the code the whole app already uses),
     [KH_01] for a buyer, [NCC_01] for a supplier, [MST_01], [STK_01], [PHONE_01], [EMAIL_01], [CCCD_01].
     The same value always gets the same token within one customer.
  3. The language model, the logs and the CSV exports only ever see tokens.
  4. Map back only for a signed-in RM, after the answer has passed the guard, and only the customer's own values
     (another company's code is never turned back into its name). Every reveal on the log page is logged.

The token -> value table is kept encrypted (AES-256-GCM) in runtime/vault.bin. The key comes from WCF_VAULT_KEY in .env;
without one, a key is created in runtime/vault.key for the sandbox. A real deployment keeps the key in the bank's
key management service (KMS/HSM), never next to the data.
"""
import base64
import json
import os
import re
import threading
import unicodedata
from functools import lru_cache

from . import audit
from .data import repo
from .privacy import alias

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except ImportError:  # pip install cryptography; without it the table stays in memory only and is never written in clear
    AESGCM = None

PHONE = re.compile(r"(?<![\w.])(?:\(\+?84\)|\+?84|0)(?:[\s.()-]?\d){9,10}(?![\w])")  # 0912 345 678, (+84) 912-345-678
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
CCCD = re.compile(r"(?<![\d.,])0\d{2}(?:[\s.-]?\d{3}){3}(?!\d|[.,]\d)")  # citizen ID: 12 digits, province code first (001-096), also 001 203 004 567
TAX = re.compile(r"\bSYN\d{3,}\b|(?<![\d.,])\d{10}-\d{3}(?!\d|[.,]\d)")  # sandbox tax codes, and branch tax codes
ACCOUNT = re.compile(r"(?<![\d.,])880\d{6}(?!\d|[.,]\d)")      # sandbox account numbers
ACCOUNT_ANY = re.compile(r"(?<![\d.,+])(?:0\d{8,15}|\d{11,16})(?!\d|[.,]\d)")  # typed text: other bank accounts (9-16 digits from 0, or 11+); an amount typed without dots up to 99 billion is kept
TOKEN = re.compile(r"\[(?:KH|NCC|MST|STK|PHONE|SĐT|EMAIL|CCCD)_\d{2,}\]|\bDN-SME\d{4}\b")

_lock = threading.Lock()
_memory = {}  # used when the cryptography package is missing


def _plain(s):
    """Lower case, no accents, single spaces: 'Khách hàng  Siêu thị' -> 'khach hang sieu thi'."""
    s = unicodedata.normalize("NFD", str(s)).replace("đ", "d").replace("Đ", "D")
    return re.sub(r"\s+", " ", "".join(c for c in s if unicodedata.category(c) != "Mn")).strip().lower()


# ---------------------------------------------------------------- encrypted token table
def _key():
    raw = os.environ.get("WCF_VAULT_KEY")
    if raw:
        return base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    p = audit.RUNTIME / "vault.key"
    if not p.exists():
        audit.RUNTIME.mkdir(parents=True, exist_ok=True)
        p.write_text(base64.urlsafe_b64encode(os.urandom(32)).decode(), encoding="utf-8")
    return base64.urlsafe_b64decode(p.read_text(encoding="utf-8").strip())


def _read():
    if AESGCM is None:
        return _memory
    p = audit.RUNTIME / "vault.bin"
    if not p.exists():
        return {}
    blob = p.read_bytes()
    return json.loads(AESGCM(_key()).decrypt(blob[:12], blob[12:], b"wcf-vault"))


def _write(table):
    if AESGCM is None:
        _memory.clear()
        _memory.update(table)
        return
    nonce = os.urandom(12)
    audit.RUNTIME.mkdir(parents=True, exist_ok=True)
    (audit.RUNTIME / "vault.bin").write_bytes(nonce + AESGCM(_key()).encrypt(nonce, json.dumps(table, ensure_ascii=False).encode(), b"wcf-vault"))


def encrypted():
    return AESGCM is not None


# ---------------------------------------------------------------- what identifies a customer, from the data
@lru_cache(maxsize=512)
def _known(sme_id):
    """(value, token) pairs taken from the customer's own columns. Built from data, so always the same tokens."""
    R = repo()
    case = R.case(sme_id)
    pairs = [(str(case.ten_doanh_nghiep), alias(sme_id)), (str(case.ma_so_thue_gia_lap), "[MST_01]")]
    for i, acc in enumerate(dict.fromkeys(R.rows("bank_accounts", sme_id).so_tai_khoan_gia_lap.astype(str)), 1):
        pairs.append((acc, f"[STK_{i:02d}]"))
    buyers = list(R.rows("customers", sme_id).ten)
    for t in ("accounts_receivable", "sales_orders"):
        buyers += list(R.rows(t, sme_id).ten_khach_hang)
    for i, n in enumerate(dict.fromkeys(str(x) for x in buyers if str(x).strip()), 1):
        pairs.append((n, f"[KH_{i:02d}]"))
    sellers = list(R.t["suppliers"][R.t["suppliers"].sme_id == sme_id].ten) if "suppliers" in R.t else []
    sellers += list(R.rows("accounts_payable", sme_id).ten_nha_cung_cap)
    for i, n in enumerate(dict.fromkeys(str(x) for x in sellers if str(x).strip()), 1):
        pairs.append((n, f"[NCC_{i:02d}]"))
    return tuple((v, t) for v, t in pairs if v and v.lower() not in ("nan", "none"))


LEGAL = re.compile(r"^(?:Công ty (?:TNHH MTV|TNHH|CP|DNTN|Cổ phần)|Hộ kinh doanh|Doanh nghiệp tư nhân)\s+", re.I)


@lru_cache(maxsize=1)
def _companies():
    """Every company in the data, so a question about another customer is masked too.
    The name without its legal form ('Kim Long Cảng') counts as well when no other company shares it."""
    names = repo().cases.ten_doanh_nghiep.astype(str)
    out = [(n, alias(sid)) for sid, n in names.items()]
    cores = {}
    for sid, n in names.items():
        core = LEGAL.sub("", n).strip()
        if core != n and len(core.split()) >= 3:  # two words ('An Hà') are too likely to be ordinary words
            cores.setdefault(_plain(core), []).append((core, alias(sid)))
    out += [v[0] for v in cores.values() if len(v) == 1]
    return tuple(out)


def _name_pattern(value):
    """Match the name as written, or without accents, in any case, with any spacing."""
    words = [re.escape(w) for w in _plain(value).split()]
    return r"(?<!\w)" + r"\s+".join(words) + r"(?!\w)"


class Masker:
    """Masks text for one customer (or for none: patterns only) and maps tokens back."""

    def __init__(self, sme_id=None):
        self.sme_id = sme_id
        own = list(_known(sme_id)) if sme_id else []
        self.own = own
        seen = {v for v, _ in own}
        self.pairs = own + [p for p in _companies() if p[0] not in seen]
        with _lock:
            self.extra = dict((_read().get(sme_id or "_") or {}))  # tokens found by pattern earlier
        self.found = set()

    def _token_for(self, kind, value):
        for t, v in self.extra.items():
            if v == value:
                return t
        n = 1 + sum(t.startswith(f"[{kind}_") for t in self.extra)
        t = f"[{kind}_{n:02d}]" if kind not in ("MST", "STK") else f"[{kind}_{n + 50:02d}]"  # free-text ones never clash with data ones
        self.extra[t] = value
        return t

    def mask(self, text, patterns=True):
        """Known values everywhere; patterns only on text a person typed (patterns=False for engine output,
        where a 12-digit amount must not be taken for a citizen ID)."""
        if text is None:
            return None
        s = str(text)
        ps = _plain(s)
        for value, token in sorted(self.pairs, key=lambda p: -len(p[0])):
            if value in s:
                s2 = s.replace(value, token)
                if not value.isdigit():
                    s2 = _apply_on_original(s2, value, token)  # the same name also written in another case or without accents
            elif value.isdigit() or _plain(value) not in ps:
                continue
            else:
                s2 = _apply_on_original(s, value, token)
            if s2 != s:
                s, ps = s2, _plain(s2)
                self.found.add(token)
        if patterns:
            for kind, rx in (("EMAIL", EMAIL), ("CCCD", CCCD), ("STK", ACCOUNT), ("MST", TAX), ("PHONE", PHONE), ("STK", ACCOUNT_ANY)):
                def sub(m, kind=kind):
                    t = self._token_for(kind, m.group(0))
                    self.found.add(t)
                    return t
                s = rx.sub(sub, s)
        return s

    def save(self):
        """Keep tokens found by pattern so the same token maps back later (log page, RM notes)."""
        if not self.extra:
            return
        with _lock:
            table = _read()
            table[self.sme_id or "_"] = {**(table.get(self.sme_id or "_") or {}), **self.extra}
            _write(table)

    def unmask(self, text):
        """Put back only this customer's own values. Another company's code (DN-SME....) stays a code, so nothing
        about one customer can be read through another customer's page, log line or AI answer."""
        if text is None:
            return None
        table = {}
        for v, t in reversed(self.own):  # full names win over short forms
            table[t] = v
        table.update(self.extra)
        return TOKEN.sub(lambda m: table.get(m.group(0), m.group(0)), str(text))

    def leaks(self, text):
        """Real values that should not be there (model answers, logs)."""
        s, p = str(text), _plain(text)
        out = [t for v, t in self.pairs if v in s or (not v.isdigit() and len(v) > 4 and _plain(v) in p
                                                      and re.search(r"(?<!\w)" + re.escape(_plain(v)) + r"(?!\w)", p))]
        out += [t for t, v in self.extra.items() if v in s]
        return sorted(set(out))


def _apply_on_original(s, value, token):
    """Replace a name written without accents or in another case, on the original text."""
    words = _plain(value).split()
    out, i = [], 0
    if not words or _plain(" ".join(words)) not in _plain(s):
        return s
    toks = list(re.finditer(r"\w+", s))
    plain_toks = [_plain(m.group(0)) for m in toks]
    n = len(words)
    k = 0
    while k <= len(toks) - n:
        if plain_toks[k:k + n] == words:
            out.append(s[i:toks[k].start()])
            out.append(token)
            i = toks[k + n - 1].end()
            k += n
        else:
            k += 1
    out.append(s[i:])
    return "".join(out)


def protect(sme_id, text):
    """Mask free text the RM or the customer typed before it is stored; the token table keeps the way back."""
    if not text:
        return text
    m = Masker(sme_id)
    out = m.mask(text)
    m.save()
    return out


def reveal(sme_id, text):
    return Masker(sme_id).unmask(text) if text else text
