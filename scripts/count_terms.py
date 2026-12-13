"""Count how many competitor ads or quotes mention a theme, so reports never guess.

Use it for every sentence like "most ads claim X", "no competitor mentions Y" or "N people say Z".
Each theme is a regular expression matched on whole words, case ignored, e.g. "oily|sweat(y|ing)?".
Ads: matched on the ad's full text (raw/<project>/ads_candidates.csv) of every ad in competitors.json.
Quotes: matched on quote_verbatim; --usable keeps only recent usable quotes (as evidence_check).
Prints one line per theme with the count and the IDs; paste the lines as printed (they end in [COUNT]).

usage: python scripts/count_terms.py --project P ads "long[- ]lasting|all day" "oily|sweat"
       python scripts/count_terms.py --project P quotes --usable "fad(e|es|ing)|vanish"
"""
import argparse
import csv
import re
import sys

from lib import WorkflowError, load_config, load_json

EXCLUDE = {"duplicate", "over_thread_cap", "unverified"}
RECENT = {"hooks_ok", "insights_only"}


def items(cfg, kind, usable):
    d = cfg["_state_dir"]
    if kind == "ads":
        with open(cfg["_raw_dir"] / "ads_candidates.csv", encoding="utf-8", newline="") as f:
            text = {r["ad_url"]: f"{r['ad_text']} {r['title']}" for r in csv.DictReader(f)}
        return [(c["competitor_id"], text.get(c["ad_url"], c["hook_text"])) for c in load_json(d / "competitors.json")]
    qs = load_json(d / "quotes.json")
    if usable:
        qs = [q for q in qs if q.get("verified") and not EXCLUDE & set(q.get("flags", [])) and q.get("age_band") in RECENT]
    return [(q["quote_id"], q["quote_verbatim"]) for q in qs]


def count(pool, themes):
    out = []
    for t in themes:
        rx = re.compile(rf"\b(?:{t})\b", re.I)
        ids = [i for i, txt in pool if rx.search(txt or "")]
        out.append((t, ids))
    return out


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--project")
    ap.add_argument("kind", choices=["ads", "quotes"])
    ap.add_argument("themes", nargs="+")
    ap.add_argument("--usable", action="store_true")
    a = ap.parse_args(argv)
    try:
        pool = items(load_config(project=a.project), a.kind, a.usable)
    except (WorkflowError, FileNotFoundError) as e:
        print(f"ERROR: {e}")
        return 2
    what = "recent usable quotes" if a.kind == "quotes" and a.usable else a.kind
    for t, ids in count(pool, a.themes):
        print(f'"{t}": {len(ids)} of {len(pool)} {what}{": " + ", ".join(ids) if ids else ""} [COUNT]')
    return 0


if __name__ == "__main__":
    sys.exit(main())
