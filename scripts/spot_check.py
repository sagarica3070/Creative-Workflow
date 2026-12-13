"""Spot check of AI tagging (ingredients, intensity, region) on a random sample of quotes.

  sample: pick ceil(n * settings.spot_check_sample_rate) quote IDs (seeded, repeatable)
          and write state/spot_check.json for a human or the verifier agent to review.
  score:  record which sampled IDs were wrong; pass if error rate <= spot_check_max_error_rate.

Usage:
  python scripts/spot_check.py sample [--seed 7]
  python scripts/spot_check.py score --errors Q004,Q017
"""
import argparse
import math
import random
import sys

from pathlib import Path

from lib import ROOT, WorkflowError, load_config, load_json, write_json



def sample(quotes, rate, seed):
    pool = [q["quote_id"] for q in quotes if "duplicate" not in q["flags"]]
    k = min(len(pool), max(1, math.ceil(len(pool) * rate))) if pool else 0
    return sorted(random.Random(seed).sample(pool, k))


def score(sample_ids, error_ids, max_rate):
    unknown = sorted(set(error_ids) - set(sample_ids))
    if unknown:
        raise WorkflowError(f"error IDs not in the sample: {unknown}")
    rate = len(set(error_ids)) / len(sample_ids) if sample_ids else 0
    return rate, rate <= max_rate


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["sample", "score"])
    ap.add_argument("--quotes", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--errors", default="")
    ap.add_argument("--project")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(project=a.project)
        a.quotes = a.quotes or str(cfg["_state_dir"] / "quotes.json")
        a.out = a.out or str(cfg["_state_dir"] / "spot_check.json")
        if a.action == "sample":
            prev = load_json(a.out) if Path(a.out).exists() else {}
            if prev.get("approved_snapshot") or prev.get("passed") is not None:
                raise WorkflowError(f"{a.out} holds an approved spot check; keep it (later changes are flagged "
                                    "by precheck.py), never re-sample over it")
            ids = sample(load_json(a.quotes), cfg["spot_check_sample_rate"], a.seed)
            write_json(a.out, {"sample": ids, "seed": a.seed, "errors": None, "passed": None})
            print(f"sampled {len(ids)} quote(s) for review: {', '.join(ids)}")
            return 0
        state = load_json(a.out)
        errors = [e.strip() for e in a.errors.split(",") if e.strip()]
        rate, ok = score(state["sample"], errors, cfg["spot_check_max_error_rate"])
    except WorkflowError as e:
        print(f"FAIL: {e}")
        return 1
    state.update({"errors": errors, "error_rate": round(rate, 4), "passed": ok})
    write_json(a.out, state)
    print(f"spot check error rate {rate:.0%} (limit {cfg['spot_check_max_error_rate']:.0%}): {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
