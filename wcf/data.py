"""Data access layer. Reads the organiser's package (SQLite preferred, CSV fallback).

External systems (core banking, CIC, e-invoice) are simulated by these tables: the
`mock_systems` property documents which table stands in for which system.
"""
import os
import sqlite3
from functools import lru_cache
from pathlib import Path

import pandas as pd

from .i18n_data import translate

from .params import ROOT

DEFAULT_DIR = ROOT / "data" / "ai-working-capital-financing"

SMALL_TABLES = [
    "working_capital_cases", "financing_products", "weekly_cashflow_forecast",
    "accounts_receivable", "accounts_payable", "customers", "suppliers",
    "bank_accounts", "recurring_expenses", "sales_orders", "monthly_financials",
    "credit_file_items", "pain_points",
]

MOCK_SYSTEMS = {
    "core_banking": ["bank_accounts", "bank_transactions", "working_capital_cases (du_no, han_muc)"],
    "cic": ["working_capital_cases (nhom_no_cic, no_qua_han)"],
    "e_invoice": ["accounts_receivable", "working_capital_cases.co_hoa_don_dien_tu"],
    "erp_or_accounting": ["accounts_payable", "recurring_expenses", "monthly_financials", "sales_orders"],
    "product_catalogue": ["financing_products"],
    "document_store": ["credit_file_items"],
}


KEEP_TEXT = ("so_tai_khoan_gia_lap", "ma_so_thue_gia_lap")


def _coerce_numeric(df):
    """SQLite may return numeric columns as text; convert them, keep identifiers and dates as text."""
    for col in df.columns:
        if df[col].dtype == object or str(df[col].dtype).startswith("str"):
            if col in KEEP_TEXT or col.endswith("_id"):
                continue
            conv = pd.to_numeric(df[col], errors="coerce")
            if conv.notna().sum() == df[col].replace("", None).notna().sum() and conv.notna().any():
                df[col] = conv
    return df


class DatasetMissing(FileNotFoundError):
    """The dataset is not on disk (it is not in git). The web app answers 503 with setup instructions."""


class Repository:
    def __init__(self, data_dir=None):
        self.dir = Path(data_dir or os.environ.get("WCF_DATA_DIR") or DEFAULT_DIR)
        if not self.dir.is_absolute():  # relative paths in .env are relative to the repository, not the shell
            self.dir = ROOT / self.dir
        self.sqlite = self.dir / "data" / "working_capital.sqlite"
        if not (self.sqlite.exists() or (self.dir / "data" / "working_capital_cases.csv").exists()):
            raise DatasetMissing(
                f"Dataset not found under {self.dir}. Run: python scripts/setup_data.py <path-to-dataset.zip>")
        self.t = {name: self._load(name) for name in SMALL_TABLES}
        self.cases = self.t["working_capital_cases"].set_index("sme_id", drop=False)
        self.products = self.t["financing_products"]
        self._idx = {}
        for name in ["weekly_cashflow_forecast", "accounts_receivable", "accounts_payable", "customers",
                     "bank_accounts", "recurring_expenses", "sales_orders", "monthly_financials",
                     "credit_file_items"]:
            self._idx[name] = {k: g for k, g in self.t[name].groupby("sme_id")}

    def _load(self, name):
        if self.sqlite.exists():
            with sqlite3.connect(self.sqlite) as con:
                df = pd.read_sql(f"SELECT * FROM {name}", con)
        else:
            df = pd.read_csv(self.dir / "data" / f"{name}.csv", encoding="utf-8-sig")
        return translate(name, _coerce_numeric(df))  # the dataset's Vietnamese text, in English (wcf/i18n_data.py)

    def rows(self, table, sme_id):
        g = self._idx[table].get(sme_id)
        return g.copy() if g is not None else self.t[table].iloc[0:0].copy()

    def case(self, sme_id):
        if sme_id not in self.cases.index:
            raise KeyError(sme_id)
        return self.cases.loc[sme_id]

    def transactions(self, sme_id):
        if self.sqlite.exists():
            with sqlite3.connect(self.sqlite) as con:
                return pd.read_sql("SELECT * FROM bank_transactions WHERE sme_id = ?", con, params=(sme_id,))
        df = pd.read_csv(self.dir / "data" / "bank_transactions.csv", encoding="utf-8-sig")
        return df[df.sme_id == sme_id]

    def list_cases(self, scope=None, query=None, limit=200):
        # no CIC group and no revenue here: both need the customer's consent first (case 6.4)
        df = self.cases[["sme_id", "loai_hinh", "nganh", "pham_vi_tu_van"]]
        if scope:
            df = df[df.pham_vi_tu_van == scope]
        if query:
            q = query.strip().lower()
            df = df[df.sme_id.str.lower().str.contains(q) | df.nganh.str.lower().str.contains(q)
                    | df.loai_hinh.str.lower().str.contains(q)]
        return df.head(limit)

    @property
    def mock_systems(self):
        return MOCK_SYSTEMS


class RepoView:
    """A read-only view of a repository with a few rows replaced for one case. Used for
    'what if this document existed' pricing: the real tables are never modified."""

    def __init__(self, base, sme_id, case=None, tables=None):
        self._base, self._sme, self._case, self._tables = base, sme_id, case, tables or {}

    def __getattr__(self, name):
        return getattr(self._base, name)

    def case(self, sme_id):
        return self._case if sme_id == self._sme and self._case is not None else self._base.case(sme_id)

    def rows(self, table, sme_id):
        if sme_id == self._sme and table in self._tables:
            return self._tables[table].copy()
        return self._base.rows(table, sme_id)


@lru_cache(maxsize=1)
def repo():
    return Repository()
