"""Step 1 script: turn a raw quotes CSV into state/quotes.json.

Does the counting work so the model never does it by hand:
  - assigns Q### IDs in file order
  - computes age_band from date and settings.data_age_months
  - dedupes (exact and near-exact after normalization) -> flag "duplicate"
  - caps quotes per thread at settings.max_quotes_per_thread (keeps highest intensity; ties: most recent) -> "over_thread_cap"
  - flags "stale", "off_region" (state outside the project region), missing location
  - rejects rows with missing required columns or bad enum values (fail fast)

CSV columns: quote_verbatim, platform, source_url, date, city, state, region_confidence,
             ingredients, intensity, thread_id, source_type, language, gloss_en, author (last five optional)
ingredients = one or more of moment/words/failed_attempt/belief/desire/objection, separated by ';'.
author = username as scraped; stored only as author_hash so each user counts once. Never kept.
language = ISO code of the original (default en); gloss_en = English gloss when not English.

Usage: python scripts/ingest_quotes.py raw/quotes.csv [--out state/quotes.json] [--today YYYY-MM-DD]
"""
import argparse
import hashlib
import re
import sys
from collections import Counter, defaultdict
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

from lib import (ROOT, WorkflowError, age_band, load_config, load_schema, normalize_text,
                 parse_date, read_csv, validate, write_json)

REGION_STATES = {
    "india": {
        "andhra pradesh", "arunachal pradesh", "assam", "bihar", "chhattisgarh", "goa", "gujarat",
        "haryana", "himachal pradesh", "jharkhand", "karnataka", "kerala", "madhya pradesh",
        "maharashtra", "manipur", "meghalaya", "mizoram", "nagaland", "odisha", "punjab",
        "rajasthan", "sikkim", "tamil nadu", "telangana", "tripura", "uttar pradesh",
        "uttarakhand", "uttrakhand", "uttaranchal", "west bengal", "orissa", "pondicherry", "jammu & kashmir", "andaman and nicobar islands", "chandigarh",
        "dadra and nagar haveli and daman and diu", "delhi", "jammu and kashmir", "ladakh",
        "lakshadweep", "puducherry",
    }
}
NEAR_DUP_RATIO = 0.92  # text similarity, not a business threshold
KNOWN_URLS = []
MEDIA_HOSTS = ("i.redd.it", "v.redd.it", "preview.redd.it", "i.imgur.com")


def page_url(row):
    """Cite the discussion page, never a bare image or video file."""
    url = row["source_url"]
    if any(h in url for h in MEDIA_HOSTS) and row.get("thread_id"):
        tid = row["thread_id"]
        for u in KNOWN_URLS:  # the post's own saved page, so the quote can be verified
            if f"/comments/{tid}/" in u and "/comment/" not in u:
                return u
        return f"https://www.reddit.com/comments/{row['thread_id']}"
    return url


REQUIRED_COLS = ["quote_verbatim", "platform", "source_url", "date", "ingredients", "intensity"]


def build(rows, cfg, today):
    schema_props = load_schema("quotes")["items"]["properties"]
    ingredients = schema_props["ingredients"]["items"]["enum"]
    imin, imax = schema_props["intensity"]["minimum"], schema_props["intensity"]["maximum"]
    confidences = schema_props["region_confidence"]["enum"]
    region_states = REGION_STATES.get(str(cfg.get("region", "")).lower())

    errors, quotes = [], []
    for n, row in enumerate(rows, start=2):  # row 1 is the header
        row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
        missing = [c for c in REQUIRED_COLS if not row.get(c)]
        if missing:
            errors.append(f"row {n}: missing {', '.join(missing)}")
            continue
        ing = list(dict.fromkeys(x.strip().lower() for x in re.split(r"[;|]", row["ingredients"]) if x.strip()))
        wrong = [x for x in ing if x not in ingredients]
        if wrong or not ing:
            errors.append(f"row {n}: ingredient {wrong or ing!r} not in {ingredients}")
            continue
        try:
            intensity = int(row["intensity"])
            d = parse_date(row["date"])
            band = age_band(d, today, cfg)
        except (ValueError, WorkflowError) as e:
            errors.append(f"row {n}: {e}")
            continue
        if not imin <= intensity <= imax:
            errors.append(f"row {n}: intensity {intensity} outside {imin}-{imax}")
            continue
        city, state = row.get("city") or None, row.get("state") or None
        conf = (row.get("region_confidence") or "").lower()
        if not conf:
            conf = "unknown" if not (city or state) else "inferred"
        if conf not in confidences:
            errors.append(f"row {n}: region_confidence {conf!r} not in {confidences}")
            continue
        if conf != "unknown" and not (city or state):
            errors.append(f"row {n}: region_confidence {conf} but no city/state")
            continue
        flags = []
        if (row.get("language") or "en").lower() != "en" and not row.get("gloss_en"):
            errors.append(f"row {n}: non-English quote needs gloss_en")
            continue
        if band == "stale":
            flags.append("stale")
        if region_states and state and state.lower() not in region_states:
            flags.append("off_region")
        q = {
            "quote_id": f"Q{len(quotes) + 1:03d}",
            "quote_verbatim": row["quote_verbatim"],
            "platform": row["platform"].lower(),
            "source_type": (row.get("source_type") or row["platform"]).lower(),
            "source_url": page_url(row),
            "thread_id": row.get("thread_id") or row["source_url"],
            "date": d.isoformat(),
            "age_band": band,
            "city": city,
            "state": state,
            "region_confidence": conf,
            "ingredients": ing,
            "intensity": intensity,
            "flags": flags,
            "language": (row.get("language") or "en").lower(),
            "gloss_en": row.get("gloss_en") or None,
            "author_hash": (hashlib.sha256(f"{row['platform'].lower()}:{row['author'].lower()}".encode()).hexdigest()[:12]
                            if row.get("author") else None),
            "source_id": row.get("source_id") or None,
            "verified": False,
        }
        quotes.append(q)
    if errors:
        return None, errors

    # dedupe: keep the first occurrence
    kept_norm = []
    for q in quotes:
        norm = normalize_text(q["quote_verbatim"])
        if any(norm == k or SequenceMatcher(None, norm, k).ratio() >= NEAR_DUP_RATIO for k in kept_norm):
            q["flags"].append("duplicate")
        else:
            kept_norm.append(norm)

    # thread cap: among non-duplicates, keep the highest-intensity quotes per thread
    cap = cfg["max_quotes_per_thread"]
    by_thread = defaultdict(list)
    for q in quotes:
        if "duplicate" not in q["flags"]:
            by_thread[q["thread_id"]].append(q)
    for group in by_thread.values():
        # highest intensity first; ties go to the most recent quote (fresher evidence), then file order
        ranked = sorted(group, key=lambda q: q["quote_id"])
        ranked = sorted(ranked, key=lambda q: q.get("date") or "", reverse=True)
        ranked = sorted(ranked, key=lambda q: -q["intensity"])
        for q in ranked[cap:]:
            q["flags"].append("over_thread_cap")

    schema = load_schema("quotes")
    errs = validate(quotes, schema)
    return quotes, errs


def summary(quotes):
    flags = Counter(f for q in quotes for f in q["flags"])
    clean = [q for q in quotes if not set(q["flags"]) & {"duplicate", "over_thread_cap", "stale"}]
    lines = [
        f"quotes: {len(quotes)} total, {len(clean)} clean (not duplicate/over cap/stale)",
        "flags: " + (", ".join(f"{k}={v}" for k, v in sorted(flags.items())) or "none"),
        "by ingredient (clean): " + ", ".join(f"{k}={v}" for k, v in sorted(Counter(i for q in clean for i in q['ingredients']).items())),
        f"unique users (clean, where known): {len({q['author_hash'] for q in clean if q['author_hash']})}",
        "by platform (clean): " + ", ".join(f"{k}={v}" for k, v in sorted(Counter(q['platform'] for q in clean).items())),
        "age bands: " + ", ".join(f"{k}={v}" for k, v in sorted(Counter(q['age_band'] for q in quotes).items())),
    ]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--out", default=None)
    ap.add_argument("--today", help="reference date YYYY-MM-DD (default: today)")
    ap.add_argument("--project")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(project=a.project)
        a.out = a.out or str(cfg["_state_dir"] / "quotes.json")
        today = date.fromisoformat(a.today) if a.today else date.today()
        idx = Path(cfg["_raw_dir"]) / "sources" / "index.csv"
        if idx.exists():
            KNOWN_URLS[:] = [r["url"].strip() for r in read_csv(str(idx))]
        quotes, errs = build(read_csv(a.csv), cfg, today)
    except WorkflowError as e:
        print(f"FAIL: {e}")
        return 1
    if errs:
        print(f"FAIL: {len(errs)} bad row(s); nothing written")
        for e in errs[:20]:
            print(f"  - {e}")
        return 1
    write_json(a.out, quotes)
    print(f"wrote {Path(a.out).name}")
    print(summary(quotes))
    return 0


if __name__ == "__main__":
    sys.exit(main())
