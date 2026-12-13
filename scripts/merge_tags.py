"""Step 1: merge the research agent's tags into the candidates, producing the quotes CSV for ingest.

The agent never copies or types quote text. It writes a small tags CSV:
  row_id, ingredients, intensity, excerpt (optional)
  - ingredients: one or more of moment/words/failed_attempt/belief/desire/objection, ';' separated
  - intensity: 1-3
  - excerpt: optional shorter part of the text; must appear word for word in the candidate text
Rows not listed in the tags file are left out (not relevant). Every listed row_id must exist.

Usage: python scripts/merge_tags.py --project P raw/P/candidates_<date>.csv state/P/tagging/tags_<date>.csv
       (writes state/P/tagging/quotes_<date>.csv, ready for ingest_quotes.py)
"""
import argparse
import csv
import sys
from pathlib import Path

from lib import WorkflowError, load_config, exact_span, read_csv

OUT_COLS = ["quote_verbatim", "platform", "source_url", "date", "city", "state", "region_confidence",
            "ingredients", "intensity", "thread_id", "source_type", "language", "gloss_en", "author", "source_id"]


def merge(candidates, tags):
    by_id = {r["row_id"]: r for r in candidates}
    out, errs = [], []
    for t in tags:
        rid = (t.get("row_id") or "").strip()
        c = by_id.get(rid)
        if not c:
            errs.append(f"{rid or '(blank)'}: no such candidate row")
            continue
        text = c["quote_verbatim"]
        excerpt = (t.get("excerpt") or "").strip()
        if excerpt:
            span = exact_span(text, excerpt)
            if span is None:
                errs.append(f"{rid}: excerpt is not word for word in the candidate text")
                continue
            text = span  # the customer's own characters, never the agent's retyping
        if not c.get("date"):
            errs.append(f"{rid}: candidate has no date; leave it out")
            continue
        out.append({**{k: c.get(k, "") for k in OUT_COLS}, "quote_verbatim": text,
                    "ingredients": t.get("ingredients", ""), "intensity": t.get("intensity", "")})
    return out, errs


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("candidates")
    ap.add_argument("tags")
    ap.add_argument("--out")
    ap.add_argument("--project")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(project=a.project)
        rows, errs = merge(read_csv(a.candidates), read_csv(a.tags))
    except WorkflowError as e:
        print(f"FAIL: {e}")
        return 1
    if errs:
        print(f"FAIL: {len(errs)} problem(s); nothing written")
        for e in errs[:20]:
            print(f"  - {e}")
        return 1
    out = Path(a.out) if a.out else cfg["_state_dir"] / "tagging" / Path(a.candidates).name.replace("candidates_", "quotes_")
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, OUT_COLS)
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {out.name}: {len(rows)} tagged quotes from {len(read_csv(a.candidates))} candidates")
    return 0


if __name__ == "__main__":
    sys.exit(main())
