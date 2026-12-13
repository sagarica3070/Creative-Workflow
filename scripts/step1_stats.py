"""Every number a Step 1 report needs, printed by script so the report never hand-counts.

Per source: rows collected, rows tagged, quotes usable (not duplicate / over thread cap /
unverified) and recent usable (also under the insight age limit). Then own-product share,
Ingredient counts (recent usable), intensity, age bands, region confidence and flags.
Every line ends in [COUNT]; paste lines as printed.

usage: python scripts/step1_stats.py --project P
"""
import argparse
import csv
import glob
import sys
from collections import Counter

from lib import WorkflowError, load_config, load_json

EXCLUDE = {"duplicate", "over_thread_cap", "unverified"}
RECENT = {"hooks_ok", "insights_only"}
NAMES = {"moment": "Moment", "words": "Words", "failed_attempt": "Failed attempt", "belief": "Belief",
         "desire": "Desire", "objection": "Objection"}


def rows(pattern):
    out = []
    for f in sorted(glob.glob(pattern)):
        with open(f, encoding="utf-8", newline="") as fh:
            out += list(csv.DictReader(fh))
    return out


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--project")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(project=a.project)
        raw, st = cfg["_raw_dir"], cfg["_state_dir"]
        quotes = load_json(st / "quotes.json")
        plan = load_json(st / "source_plan.json")
    except (WorkflowError, FileNotFoundError) as e:
        print(f"ERROR: {e}")
        return 2
    cands = rows(str(raw / "candidates_*.csv"))
    tagged_ids = {t["row_id"] for t in rows(str(cfg["_state_dir"] / "tagging" / "tags_*.csv"))}
    collected = Counter(c["source_id"] for c in cands)
    tagged = Counter(c["source_id"] for c in cands if c["row_id"] in tagged_ids)
    usable = [q for q in quotes if not EXCLUDE & set(q.get("flags", [])) and q.get("verified")]
    recent = [q for q in usable if q.get("age_band") in RECENT]
    u, r = Counter(q.get("source_id") for q in usable), Counter(q.get("source_id") for q in recent)
    print("| Source | Collected | Tagged | Usable | Recent usable |\n|---|---|---|---|---|")
    for s in plan:
        i = s["source_id"]
        print(f"| {i} | {collected[i]} | {tagged[i]} | {u[i]} | {r[i]} | [COUNT]")
    print(f"| Total | {len(cands)} | {len(tagged_ids)} | {len(usable)} | {len(recent)} | [COUNT]")
    own = {s["source_id"] for s in plan if s["source_type"].lower().startswith("brand")}
    n_own = sum(q.get("source_id") in own for q in quotes)
    print(f"Own-product quotes: {n_own} of {len(quotes)} ({n_own / max(len(quotes), 1):.0%}) [COUNT]")
    ing = Counter(i for q in recent for i in q["ingredients"])
    print("Ingredients (recent usable): " + ", ".join(f"{NAMES.get(k, k)} {v}" for k, v in ing.most_common()) + " [COUNT]")
    inten = Counter(q["intensity"] for q in quotes)
    print("Intensity (all quotes): " + ", ".join(f"{k} = {inten[k]}" for k in sorted(inten)) + " [COUNT]")
    ages = Counter(q.get("age_band") for q in quotes)
    print("Age bands (all quotes): " + ", ".join(f"{k} {v}" for k, v in sorted(ages.items())) + " [COUNT]")
    reg = Counter(q.get("region_confidence") for q in quotes)
    print("Region confidence (all quotes): " + ", ".join(f"{k} {v}" for k, v in sorted(reg.items())) + " [COUNT]")
    fl = Counter(f for q in quotes for f in q.get("flags", []))
    print("Flags: " + (", ".join(f"{k} {v}" for k, v in sorted(fl.items())) or "none") + " [COUNT]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
