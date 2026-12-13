"""Evidence gate between Step 1 and Step 2.

Counts recent usable quotes (verified, not duplicate or over the thread cap, under the insight
age limit), distinct people and source types, per source and in total, against
settings.evidence_gate. Exit 0 = enough evidence for Step 2; exit 1 = top up Step 1 first.

usage: python scripts/evidence_check.py --project P
"""
import argparse
import sys
from collections import defaultdict

from lib import WorkflowError, load_config, load_json

EXCLUDE = {"duplicate", "over_thread_cap", "unverified"}
RECENT = {"hooks_ok", "insights_only"}


def check(quotes, plan, gate):
    usable = [q for q in quotes if q.get("verified") and not EXCLUDE & set(q.get("flags", []))
              and q.get("age_band") in RECENT]
    users = {q.get("author_hash") or q["quote_id"] for q in usable}
    types = {q["source_type"] for q in usable}
    per = defaultdict(list)
    for q in usable:
        per[q.get("source_id") or "-"].append(q)
    rows = []
    for s in plan:
        n = len(per.get(s["source_id"], []))
        rows.append((s["source_id"], s.get("target", "")[:60], n, n < gate["flag_source_below"]))
    fails = []
    if len(usable) < gate["min_recent_usable_quotes"]:
        fails.append(f"recent usable quotes {len(usable)} < {gate['min_recent_usable_quotes']}")
    if len(users) < gate["min_unique_users"]:
        fails.append(f"distinct people {len(users)} < {gate['min_unique_users']}")
    if len(types) < gate["min_source_types"]:
        fails.append(f"source types {len(types)} < {gate['min_source_types']}")
    return {"usable": len(usable), "users": len(users), "types": sorted(types), "rows": rows, "fails": fails}


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--project")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(project=a.project)
        d = cfg["_state_dir"]
        res = check(load_json(d / "quotes.json"), load_json(d / "source_plan.json"), cfg["evidence_gate"])
    except (WorkflowError, FileNotFoundError, KeyError) as e:
        print(f"ERROR: {e}")
        return 2
    print("| Source | What | Recent usable quotes |\n|---|---|---|")
    for sid, what, n, low in res["rows"]:
        print(f"| {sid} | {what} | {n}{' (thin)' if low else ''} | [COUNT]")
    print(f"Total: {res['usable']} recent usable quotes from {res['users']} distinct people, "
          f"source types: {', '.join(res['types'])} [COUNT]")
    if res["fails"]:
        print("FAIL: not enough evidence for Step 2: " + "; ".join(res["fails"])
              + ". Top up Step 1 with recent sources for the thin topics. [COUNT]")
        return 1
    print("PASS: enough evidence for Step 2 [COUNT]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
