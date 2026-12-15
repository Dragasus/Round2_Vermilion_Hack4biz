import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
# set before wcf is imported: tests never touch runtime/ and never call a language model
os.environ["WCF_RUNTIME_DIR"] = tempfile.mkdtemp(prefix="wcf-test-")
os.environ["WCF_LLM_PROVIDER"] = "offline"


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Flask test client with its own empty consent, review and audit files."""
    import app.server as server
    from wcf import audit
    monkeypatch.setattr(audit, "RUNTIME", tmp_path)
    c = server.app.test_client()
    c.set_cookie("rm", "RM001")  # this browser is RM001 (demo sign-in)
    return c


@pytest.fixture
def agreed(client):
    """Client whose customers have already agreed to the analysis."""
    for sme in ("SME0009", "SME1091", "SME0007", "SME1319"):
        client.post(f"/api/cases/{sme}/consent", json={"cic": True, "data_sharing": True})
    return client


@pytest.fixture(autouse=True)
def _fresh_rate_limit():
    """Each test starts with empty model-call counters (wcf/agent/ratelimit.py keeps them in memory)."""
    from wcf.agent import ratelimit
    ratelimit.reset()
    yield
    ratelimit.reset()
