"""User protections (case 6.4): no implied approval, traceable figures, masked data,
human approval before the customer sees anything, consent before analysis."""
import os

import pytest

os.environ.setdefault("WCF_RUNTIME_DIR", "/tmp/wcf-test-runtime")

from wcf.agent import guard  # noqa: E402
from wcf.agent.agent import run_task  # noqa: E402
from wcf.agent.context import build_context  # noqa: E402
from wcf.data import repo  # noqa: E402
from wcf.pipeline import run_case  # noqa: E402
from wcf.privacy import mask_text  # noqa: E402


@pytest.fixture(scope="module")
def r9():
    return run_case("SME0009")


def test_guard_blocks_implied_approval(r9):
    ctx = build_context(r9)
    g = guard.check("Khoản vay 5,31 tỷ của anh đã được duyệt.", ctx)
    assert not g["ok"] and any("phê duyệt" in i or "duyệt" in i for i in g["issues"])


def test_guard_blocks_untraceable_figures(r9):
    ctx = build_context(r9)
    assert guard.check("Nhu cầu vốn là 5,31 tỷ, thiếu hụt thực tế 4,96 tỷ.", ctx)["ok"]
    bad = guard.check("Nhu cầu vốn là 7,25 tỷ với lãi 6,5%.", ctx)
    assert not bad["ok"] and "7,25 tỷ" in bad["issues"][0]


def test_guard_blocks_identity_leak(r9):
    case = repo().case("SME0009")
    g = guard.check(f"Gửi {case.ten_doanh_nghiep}, MST {case.ma_so_thue_gia_lap}", build_context(r9), case)
    assert not g["ok"]


def test_masking():
    case = repo().case("SME0009")
    s = mask_text(f"{case.ten_doanh_nghiep} {case.ma_so_thue_gia_lap} TK 880000901", case)
    assert case.ten_doanh_nghiep not in s and "SYN" in s and "880000901" not in s and "DN-SME0009" in s


@pytest.mark.parametrize("task", ["rm_brief", "customer_message", "data_review"])
@pytest.mark.parametrize("sme", ["SME0009", "SME1091", "SME0007", "SME1301", "SME0011"])
def test_offline_narrator_passes_guard(task, sme):
    out = run_task(task, run_case(sme), repo().case(sme))
    assert out["guard"]["ok"], out["guard"]
    assert "không phải quyết định cấp tín dụng" in out["text"] or task == "data_review"


def test_context_contains_no_identity(r9):
    case = repo().case("SME0009")
    import json
    s = json.dumps(build_context(r9), ensure_ascii=False)
    assert case.ten_doanh_nghiep not in s and str(case.ma_so_thue_gia_lap) not in s


def test_workflow_consent_and_human_approval(tmp_path, monkeypatch):
    monkeypatch.setenv("WCF_RUNTIME_DIR", str(tmp_path))
    import importlib

    import wcf.audit as audit
    importlib.reload(audit)
    import app.server as server
    importlib.reload(server)
    c = server.app.test_client()
    assert c.get("/api/cases/SME0007/result").status_code == 409          # no consent yet
    assert c.post("/api/cases/SME0007/consent", json={"cic": True, "data_sharing": True}).status_code == 200
    assert c.get("/api/cases/SME0007/result").status_code == 200
    assert c.get("/api/cases/SME0007/customer-view").status_code == 403   # not approved yet
    assert c.post("/api/cases/SME0007/review", json={"status": "approved", "message": "Thư"}).status_code == 200
    assert c.get("/api/cases/SME0007/customer-view").status_code == 200
    assert c.post("/api/cases/SME0007/review", json={"status": "maybe"}).status_code == 422
    assert c.get("/api/cases/SME9999/result").status_code == 404
