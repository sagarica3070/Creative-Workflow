"""Step 1: attach each quote's full original comment as `context`, copied by script.

A quote may be an excerpt of a longer comment. The sentence left out can carry the meaning
("I use product A for something else. It was too bright for that..." -> excerpt "It was too bright...").
Agents describing a quote must read its context; precheck accepts a product name only if the quote
or its context says it. Context is the candidate text exactly as collected (never retyped).

  python scripts/quote_context.py --project P [--quotes FILE]   # writes quotes.json in place
"""
import argparse
import sys
from pathlib import Path

from lib import WorkflowError, load_config, load_json, read_csv, squash, write_json


def attach(quotes, candidates):
    by_url = {}
    for c in candidates:
        by_url.setdefault(c.get("source_url", ""), []).append(c["quote_verbatim"])
    n = 0
    for q in quotes:
        q.pop("context", None)
        full = next((t for t in by_url.get(q["source_url"], []) + [t for ts in by_url.values() for t in ts]
                     if squash(q["quote_verbatim"]) in squash(t)), None)
        if full and squash(full) != squash(q["quote_verbatim"]):
            q["context"] = full
            n += 1
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--project", required=True)
    ap.add_argument("--quotes")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(project=a.project)
        path = Path(a.quotes) if a.quotes else cfg["_state_dir"] / "quotes.json"
        cands = [r for f in sorted(cfg["_raw_dir"].glob("candidates_*.csv")) for r in read_csv(f)]
        if not cands:
            raise WorkflowError(f"no candidates_*.csv in {cfg['_raw_dir']}")
        quotes = load_json(path)
        n = attach(quotes, cands)
    except (WorkflowError, OSError) as e:
        print(f"FAIL: {e}")
        return 1
    write_json(path, quotes)
    print(f"context attached to {n} of {len(quotes)} quotes (excerpts of a longer comment) [COUNT]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
