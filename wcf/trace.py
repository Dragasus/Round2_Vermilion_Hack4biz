"""Trace book: every figure shown to the RM or the customer is registered here with its
source (table/column/row) or formula, so it can be traced back (case 6.4)."""
from dataclasses import dataclass, field, asdict


@dataclass
class Fact:
    key: str
    label: str
    value: object
    unit: str = "VND"          # VND | % | days | week | weeks | months | date | text | x | group | points
    source: str = ""           # e.g. "working_capital_cases.tien_kha_dung_vnd (SME0009)"
    formula: str = ""          # e.g. "max(14/30 × monthly opex; 30,000,000)"
    inputs: list = field(default_factory=list)  # keys of facts used by the formula

    def to_dict(self):
        d = asdict(self)
        if hasattr(self.value, "isoformat"):
            d["value"] = self.value.isoformat()
        elif hasattr(self.value, "item"):  # numpy scalar
            d["value"] = self.value.item()
        return d


class TraceBook:
    def __init__(self, sme_id):
        self.sme_id = sme_id
        self.facts = {}

    def add(self, key, label, value, unit="VND", source="", formula="", inputs=None):
        if hasattr(value, "item"):
            value = value.item()
        self.facts[key] = Fact(key, label, value, unit, source, formula, list(inputs or []))
        return value

    def src(self, table, column, row=None):
        return f"{table}.{column} ({row or self.sme_id})"

    def get(self, key):
        return self.facts[key].value

    def to_dict(self):
        return {k: f.to_dict() for k, f in self.facts.items()}

    def numeric_values(self):
        out = []
        for f in self.facts.values():
            if isinstance(f.value, (int, float)) and not isinstance(f.value, bool):
                out.append((f.key, float(f.value), f.unit))
        return out
