"""Write state/<project>/quotes_review.md: every usable quote in a plain table for the reviewer.

Built by script from quotes.json so no quote is retyped. Columns: ID, exact words, source,
date, ingredient (plain names), intensity (number and meaning), place. Grouped by source;
spot-check sample IDs are marked. Excluded quotes (duplicate, over thread cap, unverified)
are counted at the end, not listed.

Usage: python scripts/quotes_table.py --project P
"""
import argparse
import sys

from lib import WorkflowError, load_config, load_json

NAMES = {"moment": "Moment", "words": "Words", "failed_attempt": "Failed attempt", "belief": "Belief",
         "desire": "Desire", "objection": "Objection"}
INTENSITY = {1: "1 (passing mention)", 2: "2 (clear frustration)", 3: "3 (changed behaviour)"}
AGE = {"hooks_ok": "", "insights_only": " (12-24 mo)", "stale": " (over 24 mo: support only)", "unknown": ""}
EXCLUDE = {"duplicate", "over_thread_cap", "unverified"}


def cell(text):
    return " ".join(str(text).replace("|", "/").split())


def render(quotes, sample):
    usable = [q for q in quotes if not set(q["flags"]) & EXCLUDE]
    out = ["# Quotes for review", "",
           f"{len(usable)} usable quotes. Exact customer words; tagged by the research agent, checked word for "
           "word against the saved pages. Rows marked * are in the spot-check sample. [COUNT]", ""]
    groups = {}
    for q in usable:
        groups.setdefault(f"{q.get('source_id') or '-'} {q.get('source_type', q['platform'])} / {q['platform']}", []).append(q)
    for name, qs in sorted(groups.items()):
        out += [f"## {name} ({len(qs)})", "",
                "| ID | Exact words | Date | Ingredient | Intensity | Place |", "|---|---|---|---|---|---|"]
        for q in qs:
            place = ", ".join(x for x in (q.get("city"), q.get("state")) if x) or "unknown"
            out.append(f"| {q['quote_id']}{'*' if q['quote_id'] in sample else ''} | \"{cell(q['quote_verbatim'])}\" "
                       f"| {q['date']}{AGE.get(q['age_band'], '')} | "
                       f"{', '.join(NAMES.get(i, i) for i in q['ingredients'])} | {INTENSITY.get(q['intensity'], q['intensity'])} "
                       f"| {place} | [{q['quote_id']}]")
        out.append("")
    left = len(quotes) - len(usable)
    out.append(f"Left out: {left} (duplicates, over the 3-per-thread cap, or not found word for word). [COUNT]")
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--project")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(project=a.project)
        quotes = load_json(cfg["_state_dir"] / "quotes.json")
        sc = cfg["_state_dir"] / "spot_check.json"
        sample = set(load_json(sc).get("sample", [])) if sc.exists() else set()
    except WorkflowError as e:
        print(f"FAIL: {e}")
        return 1
    path = cfg["_state_dir"] / "quotes_review.md"
    path.write_text(render(quotes, sample), encoding="utf-8")
    print(f"wrote {path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
