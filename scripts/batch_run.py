"""Run the deterministic pipeline on every case and write outputs/batch_summary.csv.

Usage: python scripts/batch_run.py [--limit N]
Used to check that the engine never crashes and to see the distribution of decisions.
"""
import argparse
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd  # noqa: E402

from wcf.data import repo  # noqa: E402
from wcf.pipeline import run_case  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    a = ap.parse_args()
    r = repo()
    ids = list(r.cases.index)[: a.limit]
    rows, errors = [], []
    t = time.time()
    for sid in ids:
        try:
            res = run_case(sid, extras=False)  # the cheapest plan and document prices do not change the decision
        except Exception as e:  # report, keep going
            errors.append((sid, repr(e)))
            continue
        rec, f = res["recommendation"], res["forecast"]
        plan = rec.get("plan") or {}
        rows.append({"sme_id": sid, "scope": res["scope"], "need": f["need"], "factual_deficit": f["factual_deficit"],
                     "first_negative_week": f["first_negative_week"], "decision": rec["decision"],
                     "product": plan.get("code") if rec["lending"] else None, "amount": plan.get("amount") if rec["lending"] else None,
                     "cost": plan.get("cost") if rec["lending"] else None,
                     "after_loan": (rec.get("after") or {}).get("status"), "warnings": ",".join(w["code"] for w in rec["warnings"]),
                     "vpbank_alt": (rec.get("vpbank_alt") or {}).get("status"),
                     "data_flags": ",".join(c["code"] for c in res["analysis"]["data_checks"])})
    out = Path(__file__).resolve().parent.parent / "outputs"
    out.mkdir(exist_ok=True)
    df = pd.DataFrame(rows)
    df.to_csv(out / "batch_summary.csv", index=False, encoding="utf-8-sig")
    print(f"{len(rows)} cases in {time.time() - t:.0f}s, {len(errors)} errors")
    for e in errors[:10]:
        print("ERROR", e)
    print(Counter(df.decision).most_common())
    print(df.groupby("scope").decision.value_counts().unstack(fill_value=0).T)


if __name__ == "__main__":
    main()
