"""VERMILION - AI Working Capital Financing Agent (HACK4BIZ Round 2, Topic 1).

Numbers are produced only by the deterministic engine (wcf.forecast, wcf.eligibility,
wcf.evaluate, wcf.recommend). The language model (wcf.agent) explains, questions and
drafts; it never computes or changes a figure, and every figure it writes is checked
against the trace book before it is shown.
"""
from pathlib import Path as _Path

try:  # one place for every entry point (server, pytest, scripts); real environment variables win
    from dotenv import load_dotenv as _load_dotenv
    _load_dotenv(_Path(__file__).resolve().parent.parent / ".env")
except ImportError:  # optional dependency
    pass

__version__ = "0.2.0"
