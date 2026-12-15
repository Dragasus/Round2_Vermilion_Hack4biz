import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
# set before wcf is imported: tests never touch runtime/ and never call a language model
os.environ["WCF_RUNTIME_DIR"] = tempfile.mkdtemp(prefix="wcf-test-")
os.environ["WCF_LLM_PROVIDER"] = "offline"
os.environ.pop("WCF_ACCESS_CODE", None)


def pytest_configure(config):
    """Every test client behaves like a browser on the app's own pages: it sends the form token with each form."""
    import app.server as server
    from webutil import RMClient
    server.app.test_client_class = RMClient


from webutil import sign_in  # noqa: E402


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Flask test client with its own empty consent, review and audit files."""
    import app.server as server
    from wcf import audit
    monkeypatch.setattr(audit, "RUNTIME", tmp_path)
    c = server.app.test_client()
    sign_in(c, "RM001")  # this browser is RM001 (demo sign-in, signed cookie)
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
