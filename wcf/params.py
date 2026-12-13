"""Loads business-rule parameters from config/ (single source of truth)."""
import json
from datetime import date
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@lru_cache(maxsize=1)
def _raw():
    with open(ROOT / "config" / "parameters.json", encoding="utf-8") as f:
        return {k: v for k, v in json.load(f).items() if not k.startswith("_")}


def P(name):
    """Value of a parameter."""
    return _raw()[name]["value"]


def rationale(name):
    return _raw()[name]["rationale"]


def all_params():
    return _raw()


@lru_cache(maxsize=1)
def documents():
    with open(ROOT / "config" / "documents.json", encoding="utf-8") as f:
        return json.load(f)


def eval_date():
    return date.fromisoformat(P("evaluation_date"))


def tet_date():
    return date.fromisoformat(P("tet_date"))


def week1_start():
    return date.fromisoformat(P("week1_start"))
