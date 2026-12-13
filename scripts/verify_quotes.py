"""Step 1 script: check every quote appears verbatim in its saved source text.

Sources are saved page text in raw/sources/, listed in an index CSV with columns url,file.
A quote is verified when its normalized text is a substring of the normalized source text
(exact characters, including curly quotes and case; only line breaks and repeated spaces may differ).
Unverified quotes get the "unverified" flag. If the unverified share exceeds
settings.spot_check_max_error_rate the run fails: the scrape is not trustworthy.

Usage: python scripts/verify_quotes.py [--quotes state/quotes.json] [--index raw/sources/index.csv]
"""
import argparse
import sys
from pathlib import Path

from lib import ROOT, WorkflowError, load_config, load_json, normalize_text, read_csv, squash, write_json


def verify(quotes, index_rows, sources_dir):
    texts, missing_files = {}, []
    for r in index_rows:
        path = Path(sources_dir) / r["file"]
        if path.exists():
            texts[r["url"].strip()] = squash(path.read_text(encoding="utf-8"))
        else:
            missing_files.append(r["file"])
    no_source = []
    for q in quotes:
        src = texts.get(q["source_url"])
        ok = src is not None and squash(q["quote_verbatim"]) in src  # exact characters; only spacing may differ
        q["verified"] = bool(ok)
        if src is None:
            no_source.append(q["quote_id"])
        if ok:
            q["flags"] = [f for f in q["flags"] if f != "unverified"]
        elif "unverified" not in q["flags"]:
            q["flags"].append("unverified")
    return no_source, missing_files


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--quotes", default=None)
    ap.add_argument("--index", default=None)
    ap.add_argument("--project")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(project=a.project)
        a.quotes = a.quotes or str(cfg["_state_dir"] / "quotes.json")
        a.index = a.index or str(cfg["_raw_dir"] / "sources/index.csv")
        quotes = load_json(a.quotes)
        index_rows = read_csv(a.index)
    except WorkflowError as e:
        print(f"FAIL: {e}")
        return 1
    no_source, missing_files = verify(quotes, index_rows, Path(a.index).parent)
    write_json(a.quotes, quotes)
    bad = [q["quote_id"] for q in quotes if not q["verified"]]
    rate = len(bad) / len(quotes) if quotes else 0
    limit = cfg["spot_check_max_error_rate"]
    print(f"verified {len(quotes) - len(bad)}/{len(quotes)}; unverified rate {rate:.0%} (limit {limit:.0%})")
    if bad:
        print("unverified: " + ", ".join(bad[:15]) + (" ..." if len(bad) > 15 else ""))
    if no_source:
        print(f"no saved source for {len(no_source)} quote(s): " + ", ".join(no_source[:10]))
    if missing_files:
        print(f"index lists {len(missing_files)} missing file(s): " + ", ".join(missing_files[:5]))
    if rate > limit:
        print("FAIL: unverified rate above limit; re-check the scrape before Step 2")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
