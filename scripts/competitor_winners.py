"""Step 1 script: compute days_live and is_winner for every competitor ad.

Winner = live for >= settings.competitor_winner_min_days.
Usage: python scripts/competitor_winners.py [--file state/competitors.json]
"""
import argparse
import sys
from collections import Counter

from lib import ROOT, WorkflowError, load_config, load_json, parse_date, write_json


def compute(records, min_days):
    errs = []
    for r in records:
        try:
            first, last = parse_date(r.get("first_seen")), parse_date(r.get("last_seen"))
        except WorkflowError as e:
            errs.append(f"{r.get('competitor_id')}: {e}")
            continue
        if first is None or last is None:
            errs.append(f"{r.get('competitor_id')}: first_seen and last_seen are required")
            continue
        if last < first:
            errs.append(f"{r.get('competitor_id')}: last_seen before first_seen")
            continue
        r["days_live"] = (last - first).days
        r["is_winner"] = r["days_live"] >= min_days
    return errs


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=None)
    ap.add_argument("--project")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(project=a.project)
        a.file = a.file or str(cfg["_state_dir"] / "competitors.json")
        recs = load_json(a.file)
    except WorkflowError as e:
        print(f"FAIL: {e}")
        return 1
    errs = compute(recs, cfg["competitor_winner_min_days"])
    if errs:
        print(f"FAIL: {len(errs)} record(s) with bad dates; nothing written")
        for e in errs[:20]:
            print(f"  - {e}")
        return 1
    write_json(a.file, recs)
    winners = [r for r in recs if r["is_winner"]]
    print(f"{len(recs)} ads, {len(winners)} winners (>= {cfg['competitor_winner_min_days']} days)")
    print("winners by brand: " + (", ".join(f"{k}={v}" for k, v in Counter(r['brand'] for r in winners).most_common()) or "none"))
    print("winners by format: " + (", ".join(f"{k}={v}" for k, v in Counter(r['format'] for r in winners).most_common()) or "none"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
