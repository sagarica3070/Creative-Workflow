"""Steps 3-4 script: how many ads the test budget can fund.

min spend per ad = target_cpa x settings.min_spend_cpa_multiplier [low, high].
fundable = test_budget // (target_cpa x low). With --count N, fails if N > fundable.

Usage: python scripts/budget_gate.py [--count 6]
"""
import argparse
import sys

from lib import WorkflowError, load_config


def budget(cfg):
    lo, hi = cfg["min_spend_cpa_multiplier"]
    cpa = cfg["target_cpa"]
    return cpa * lo, cpa * hi, int(cfg["test_budget"] // (cpa * lo)), int(cfg["test_budget"] // (cpa * hi))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, help="number of ads (variants) planned")
    ap.add_argument("--project")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(project=a.project)
    except WorkflowError as e:
        print(f"FAIL: {e}")
        return 1
    lo, hi, max_ads, safe_ads = budget(cfg)
    cur = cfg.get("currency", "")
    print(f"min spend per ad {cur} {lo:g}-{hi:g}; test budget {cur} {cfg['test_budget']:g} "
          f"funds {safe_ads}-{max_ads} ads")
    if a.count is not None:
        if a.count > max_ads:
            print(f"FAIL: {a.count} ads planned, budget funds at most {max_ads}")
            return 1
        print(f"OK: {a.count} ads planned")
    return 0


if __name__ == "__main__":
    sys.exit(main())
