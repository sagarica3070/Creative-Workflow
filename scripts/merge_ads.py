"""Step 1: build state/<project>/competitors.json from collected ads plus the agent's judgments.

The ad text, brand, URL and dates come only from raw/<project>/ads_candidates.csv (collect.py ads);
hook_text is the ad's first line, cut by this script. The agent supplies only judgments in
state/<project>/tagging/ads_tags.csv (AI judgment, not raw input): ad_archive_id (stable across rebuilds; row_id also accepted), format (STAT|DEMO|UGC|SBS|TEX|OTHER), angle,
claims_made (claims as the ad states them, ';'-separated, each copied from the ad text),
awareness (UN|PA|SA|PRA|MA, optional). days_live and is_winner come from competitor_winners.

usage: python scripts/merge_ads.py --project P [--tags state/P/tagging/ads_tags.csv]
"""
import argparse
import csv
import re
import sys
from pathlib import Path

from competitor_winners import compute
from lib import WorkflowError, load_config, load_schema, validate, write_json

FORMATS = {"STAT", "DEMO", "UGC", "SBS", "TEX", "OTHER"}
AWARE = {"UN", "PA", "SA", "PRA", "MA", ""}


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip().lower()


def hook(text, title):
    first = next((l.strip() for l in (text or "").splitlines() if l.strip()), "") or (title or "").strip()
    return first[:200]


def claim_problem(claim, ad_text, keep_pattern, other_pattern):
    """Why a claim cannot count as a category claim, or None.
    - keyword list: the line is a run of short comma-separated phrases (SEO / hashtags);
    - other product: the line names another product type and never the category."""
    line = next((l for l in ad_text.splitlines() if norm(claim) in norm(l)), ad_text)
    parts = [p for p in re.split(r"[,#|]", line) if p.strip()]
    if len(parts) >= 5 and sum(len(p.split()) <= 3 for p in parts) >= 0.8 * len(parts):
        return "comes from a keyword or hashtag list, not a statement about the product"
    if other_pattern and re.search(other_pattern, line, re.I) and not re.search(keep_pattern, line, re.I):
        return "is said about another product in the ad, not the category product"
    return None


def build(cands, tags, min_days, keep_pattern=r"\bblush\b", other_pattern=None):
    by_ad = {c["ad_archive_id"]: c for c in cands}
    by_row = {c["row_id"]: c for c in cands}
    errs, out = [], []
    for n, t in enumerate(tags, 1):
        key = (t.get("ad_archive_id") or "").strip()
        c = by_ad.get(key) if key else by_row.get(t.get("row_id", ""))
        t["row_id"] = key or t.get("row_id", "")
        if not c:
            errs.append(f"{t['row_id']}: not in ads_candidates.csv")
            continue
        if str(c.get("blush_related")) != "True":
            errs.append(f"{t['row_id']}: ad is not about the category (settings.collection.ads_keep_pattern); remove its row")
            continue
        fmt, aw = t.get("format", "").strip().upper(), t.get("awareness", "").strip().upper()
        if fmt not in FORMATS:
            errs.append(f"{t['row_id']}: format {fmt!r} not one of {sorted(FORMATS)}")
        if aw not in AWARE:
            errs.append(f"{t['row_id']}: awareness {aw!r} not one of {sorted(AWARE - {''})}")
        claims = [x.strip() for x in re.split(r"[;|]", t.get("claims_made", "")) if x.strip()]
        body = norm(c["ad_text"] + " " + c["title"])
        # whole words only: a claim cut off mid-word ("first purc") is not what the ad says
        bad = [x for x in claims if not re.search(r"(?<!\w)" + re.escape(norm(x)) + r"(?!\w)", body)]
        if bad:
            errs.append(f"{t['row_id']}: claims not found word for word in the ad: {bad}")
        for x in claims:
            why = None if x in bad else claim_problem(x, c["ad_text"] + "\n" + c["title"], keep_pattern, other_pattern)
            if why:
                errs.append(f"{t['row_id']}: claim {x!r} {why}; remove it")
        if not t.get("angle", "").strip():
            errs.append(f"{t['row_id']}: angle is empty")
        rec = {"competitor_id": f"C{len(out) + 1:03d}", "brand": c["brand"], "ad_url": c["ad_url"],
               "platform": "meta:" + c["platforms"].lower().replace("|", ","), "first_seen": c["first_seen"],
               "last_seen": c["last_seen"], "days_live": 0, "is_winner": False,
               "hook_text": hook(c["ad_text"], c["title"]), "format": fmt, "angle": t["angle"].strip(),
               "claims_made": claims, "source_tags": []}
        if aw:
            rec["awareness"] = aw
        rec["source_tags"] = [f"[{rec['competitor_id']}]"]
        out.append(rec)
    errs += compute(out, min_days)
    return out, errs


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--project")
    ap.add_argument("--tags")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(project=a.project)
        raw = cfg["_raw_dir"]
        with open(raw / "ads_candidates.csv", encoding="utf-8", newline="") as f:
            cands = list(csv.DictReader(f))
        with open(Path(a.tags) if a.tags else cfg["_state_dir"] / "tagging" / "ads_tags.csv", encoding="utf-8", newline="") as f:
            tags = list(csv.DictReader(f))
        col = cfg["collection"]
        recs, errs = build(cands, tags, cfg["competitor_winner_min_days"],
                           col.get("ads_keep_pattern", r"\bblush\b"), col.get("ads_other_products_pattern"))
        errs += validate(recs, load_schema("competitors"))
    except (WorkflowError, FileNotFoundError) as e:
        print(f"FAIL: {e}")
        return 1
    if errs:
        print(f"FAIL: {len(errs)} problem(s); nothing written")
        for e in errs[:20]:
            print(f"  - {e}")
        return 1
    write_json(cfg["_state_dir"] / "competitors.json", recs)
    w = sum(r["is_winner"] for r in recs)
    print(f"competitors.json: {len(recs)} ads, {w} running {cfg['competitor_winner_min_days']}+ days")
    return 0


if __name__ == "__main__":
    sys.exit(main())
