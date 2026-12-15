"""Write demo/feedback_seed.jsonl: synthetic RM decisions so the weekly feedback table and the
"similar cases" line in the assistant have something to show in the demo.

SYNTHETIC. These are not decisions anyone made. Every row is marked "synthetic": true, and the app labels
them as sample data wherever they are counted (wcf/feedback.py). Turn them off with WCF_FEEDBACK_SEED=0.

How the rows are made, so they look like a real book of decisions and nothing else:
- 180 cases spread over the 1,350, run through the real engine; "engine" is its actual proposal.
- Six weeks, 02/11 to 13/12/2026. The share of flags and adjustments falls a little each week, as when
  RMs get used to a tool; the trend is chosen, not measured.
- Flag reasons follow the case: a repayment source only inferred from the forecast -> "nguon_tra_no",
  a data contradiction -> "du_lieu_mau_thuan", otherwise missing documents.
- Adjustments follow the case: a market product when a VPBank one exists -> the customer asked for VPBank
  ("khach_yeu_cau"); an inferred repayment source -> lower amount after checking ("so_lieu_thuc_te");
  otherwise a larger buffer ("than_trong").
Deterministic (hash of the case id), so the file only changes when the engine or the rules change.

Run: python scripts/seed_feedback.py   (about a minute)
"""
import hashlib
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from wcf.data import repo  # noqa: E402
from wcf.feedback import SEED, weeks_back  # noqa: E402
from wcf.pipeline import run_case  # noqa: E402
from wcf.review import blockers, plan_of, rules_version  # noqa: E402

N_CASES, N_WEEKS = 180, 6
LAST_WEEK = date(2026, 12, 7)


def rnd(*parts):
    """A number in [0, 1) from the inputs: the same every run."""
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:8], 16) / 0x100000000


def decide(res, week, sid):
    engine = plan_of(res)
    rec = res["recommendation"]
    top = (rec.get("ranked") or [{}])[0]
    inferred = top.get("repayment_kind") == "forecast"
    p_flag = 0.24 - 0.02 * week
    p_adj = (0.22 - 0.025 * week) if rec["lending"] else 0.0
    r = rnd(sid, "outcome")
    row = {"engine": engine, "final": None, "adjust_reason": None, "flag_reason": None, "next_step": None}
    if r < p_flag:
        if blockers(res):
            row.update(flag_reason="du_lieu_mau_thuan", next_step="goi_khach_xac_minh")
        elif inferred:
            row.update(flag_reason="nguon_tra_no", next_step="xac_nhan_nguoi_mua")
        elif not rec["lending"]:
            row.update(flag_reason="phuong_an_chua_hop", next_step="tinh_lai")
        else:
            row.update(flag_reason="thieu_giay_to", next_step="bo_sung_giay_to")
        return {**row, "status": "flagged", "agreed": False}
    if r < p_flag + p_adj:
        alt = (rec.get("vpbank_alt") or {}).get("product") or {}
        if alt.get("code") and "P-VPB" not in (engine["product"] or ""):
            final, why = {**engine, "product": alt["code"]}, "khach_yeu_cau"
        elif inferred:
            final, why = {**engine, "need": round(engine["need"] * 0.85 / 1e6) * 1e6}, "so_lieu_thuc_te"
        else:
            final, why = {**engine, "need": round(engine["need"] * 1.1 / 1e6) * 1e6}, "than_trong"
        return {**row, "status": "approved", "agreed": False, "final": final, "adjust_reason": why}
    return {**row, "status": "approved", "agreed": True, "final": engine}


def main():
    ids = sorted(repo().cases.sme_id)
    step = len(ids) / N_CASES
    picked = [ids[int(i * step)] for i in range(N_CASES)]
    mondays = weeks_back(N_WEEKS, LAST_WEEK)
    rules = rules_version()
    out = []
    for n, sid in enumerate(picked):
        res = run_case(sid)
        if res["recommendation"]["decision"] in ("khong_can_von", "khong_du_dieu_kien_tin_dung"):
            continue  # nothing for an RM to decide
        week = min(N_WEEKS - 1, int(rnd(sid, "week") * N_WEEKS))
        day = mondays[week] + timedelta(days=int(rnd(sid, "day") * 5))
        ts = datetime(day.year, day.month, day.day, 8 + int(rnd(sid, "hour") * 9), int(rnd(sid, "min") * 60)).isoformat()
        d = decide(res, week, sid)
        out.append({"ts": ts, "sme_id": sid, "by": f"RM{1 + int(rnd(sid, 'rm') * 6):03d}", **d, "rules": rules, "synthetic": True})
        if n % 30 == 0:
            print(f"{n}/{len(picked)}", file=sys.stderr)
    out.sort(key=lambda d: d["ts"])
    SEED.parent.mkdir(exist_ok=True)
    SEED.write_text("".join(json.dumps(d, ensure_ascii=False) + "\n" for d in out), encoding="utf-8")
    print(f"{len(out)} synthetic decisions written to {SEED.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
