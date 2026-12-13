"""Steps 4-5 script: claim matching and ASCI word screen for ad variants and briefs.

For every record:
  - each claim_id must exist in state/allowed_claims.json with asci_status "pass"
  - ad text (hook, script_or_layout, cta) must not contain any claim's banned_variants
  - ad text is screened with scripts/asci_checklist.json:
      block term  -> fail
      review term -> needs_review (briefs) / fail (variants have only pass/fail)
Hook rules for variants (needs state/quotes.json):
  - every variant cites hook_quote_ids; each must be a usable quote (verified, not stale/duplicate)
  - a cited quote in age_band "insights_only" sets wording_check=true (hooks want hooks_ok wording)
  - formats in settings.real_quote_formats: the hook must appear character for character in a cited quote
Writes claim_check (variants and briefs) and asci_check (briefs) back to the files.

Usage: python scripts/check_claims.py [--variants ...] [--briefs ...] [--claims ...]
       python scripts/check_claims.py --text "some ad copy"     # quick screen of one line
"""
import argparse
import re
import sys
from pathlib import Path

from lib import ROOT, WorkflowError, load_config, load_json, normalize_text, squash, write_json
from score_insights import usable

TEXT_FIELDS = ["hook", "script_or_layout", "cta"]


def load_checklist(path=Path(__file__).parent / "asci_checklist.json"):
    data = load_json(path)
    return data["block"], data["review"]


def find_terms(text, terms):
    low = (text or "").lower()
    hits = []
    for t in terms:
        pat = re.escape(t.lower())
        if re.match(r"\w", t):
            pat = r"\b" + pat
        if re.search(r"\w$", t):
            pat = pat + r"\b"
        if re.search(pat, low):
            hits.append(t)
    return hits


def screen_text(text, claims, block, review):
    """Return (block_hits, review_hits, banned_hits)."""
    banned = [v for c in claims for v in c.get("banned_variants", [])]
    return find_terms(text, block), find_terms(text, review), find_terms(text, banned)


def check_record(rec, claims_by_id, block, review):
    problems = []
    for cid in rec.get("claim_ids", []):
        c = claims_by_id.get(cid)
        if c is None:
            problems.append(f"claim {cid} not in allowed_claims")
        elif c["asci_status"] != "pass":
            problems.append(f"claim {cid} asci_status is {c['asci_status']}")
    text = " ".join(str(rec.get(f, "")) for f in TEXT_FIELDS)
    b, r, banned = screen_text(text, list(claims_by_id.values()), block, review)
    if banned:
        problems.append(f"banned claim wording: {banned}")
    if b:
        problems.append(f"ASCI block terms: {b}")
    claim_ok = not problems
    asci = "fail" if b or banned else ("needs_review" if r else "pass")
    return claim_ok, asci, problems, r


def hook_problems(rec, quotes_by_id, real_quote_formats):
    ids = rec.get("hook_quote_ids") or []
    if not ids:
        return ["hook cites no quote IDs"], False
    probs = []
    unknown = [x for x in ids if x not in quotes_by_id]
    unusable = [x for x in ids if x in quotes_by_id and not usable(quotes_by_id[x])]
    if unknown:
        probs.append(f"unknown hook quotes {unknown}")
    if unusable:
        probs.append(f"unusable hook quotes {unusable}")
    cited = [quotes_by_id[x] for x in ids if x in quotes_by_id]
    wording = any(q["age_band"] == "insights_only" for q in cited)
    if rec.get("format") in real_quote_formats:
        hook = squash(rec.get("hook"))  # shown as a real customer quote: exact characters
        if not hook or not any(hook in squash(q["quote_verbatim"]) for q in cited):
            probs.append(f"{rec.get('format')} hook is not a real quote from {ids}")
    return probs, wording


def run(variants, briefs, claims, block, review, quotes=None, real_quote_formats=()):
    by_id = {c["claim_id"]: c for c in claims}
    quotes_by_id = {q["quote_id"]: q for q in (quotes or [])}
    report = []
    for rec in variants:
        ok, asci, probs, r = check_record(rec, by_id, block, review)
        if r:
            probs.append(f"ASCI review terms: {r}")
            ok = False
        if quotes is not None:
            hp, wording = hook_problems(rec, quotes_by_id, real_quote_formats)
            probs += hp
            ok = ok and not hp
            rec["wording_check"] = wording
        rec["claim_check"] = "pass" if ok else "fail"
        if probs:
            report.append((rec["variant_id"], probs))
    for rec in briefs:
        ok, asci, probs, r = check_record(rec, by_id, block, review)
        rec["claim_check"] = "pass" if ok else "fail"
        rec["asci_check"] = asci
        if r:
            probs.append(f"ASCI review terms (needs_review): {r}")
        if probs:
            report.append((rec.get("brief_id"), probs))
    return report


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--variants", default=None)
    ap.add_argument("--briefs", default=None)
    ap.add_argument("--claims", default=None)
    ap.add_argument("--quotes", default=None)
    ap.add_argument("--text")
    ap.add_argument("--project")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(project=a.project)
        a.variants = a.variants or str(cfg["_state_dir"] / "ad_variants.json")
        a.briefs = a.briefs or str(cfg["_state_dir"] / "briefs.json")
        a.claims = a.claims or str(cfg["_state_dir"] / "allowed_claims.json")
        a.quotes = a.quotes or str(cfg["_state_dir"] / "quotes.json")
        block, review = load_checklist()
        claims = load_json(a.claims)
        if a.text is not None:
            b, r, banned = screen_text(a.text, claims, block, review)
            print(f"block={b} review={r} banned={banned}")
            return 1 if b or banned else 0
        variants = load_json(a.variants) if Path(a.variants).exists() else []
        briefs = load_json(a.briefs) if Path(a.briefs).exists() else []
        if not variants and not briefs:
            raise WorkflowError("no ad_variants.json or briefs.json to check")
        quotes = load_json(a.quotes) if variants else None
    except WorkflowError as e:
        print(f"FAIL: {e}")
        return 1
    report = run(variants, briefs, claims, block, review, quotes, cfg["real_quote_formats"])
    if variants:
        write_json(a.variants, variants)
    if briefs:
        write_json(a.briefs, briefs)
    fails = sum(1 for r in variants + briefs if r.get("claim_check") == "fail")
    wording = [v["variant_id"] for v in variants if v.get("wording_check")]
    print(f"checked {len(variants)} variants, {len(briefs)} briefs; {fails} claim_check fail(s)")
    if wording:
        print("wording check (hook quote 12-24 months old): " + ", ".join(wording))
    for rid, probs in report[:15]:
        print(f"  {rid}: " + "; ".join(probs))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
