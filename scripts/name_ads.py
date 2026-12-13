"""Steps 4-5 script: build ad names and minimum spend.

ad_name = BRANDCODE_AWARENESS_FORMAT_CONCEPT_VARIANT, e.g. NA_PA_DEMO_CN01_V001.
  - brand code: project.brand_code, else initials of project.brand
  - awareness and format codes must be in settings.naming
  - names must be unique
Briefs get ad_name copied from their variant and min_spend = target_cpa x the HIGHER
settings.min_spend_cpa_multiplier when test_budget covers every brief at that spend (each ad gets
enough spend to be judged; report_rules 22), else the lower one. The summary shows how many ads
test_budget can fund.

Usage: python scripts/name_ads.py [--variants ...] [--briefs ...]
"""
import argparse
import sys
from pathlib import Path

from budget_gate import budget as _budget
from lib import ROOT, WorkflowError, brand_code, load_config, load_json, write_json


def name_variants(variants, cfg):
    aw, fm = cfg["naming"]["awareness"], cfg["naming"]["formats"]
    code = brand_code(cfg)
    errs, seen = [], {}
    for v in variants:
        vid = v.get("variant_id")
        if v.get("awareness") not in aw:
            errs.append(f"{vid}: awareness {v.get('awareness')!r} not in {aw}")
            continue
        if v.get("format") not in fm:
            errs.append(f"{vid}: format {v.get('format')!r} not in {fm}")
            continue
        name = f"{code}_{v['awareness']}_{v['format']}_{v['concept_id']}_{vid}"
        if name in seen:
            errs.append(f"{vid}: ad_name {name} duplicates {seen[name]}")
            continue
        seen[name] = vid
        v["ad_name"] = name
    return errs


def budget(cfg):
    lo, hi, fundable, _ = _budget(cfg)
    return lo, hi, fundable


def apply_briefs(briefs, variants, cfg):
    by_vid = {v["variant_id"]: v for v in variants}
    min_lo, min_hi, _ = budget(cfg)
    spend = min_hi if min_hi * len(briefs) <= float(cfg.get("test_budget") or 0) else min_lo
    errs = []
    for b in briefs:
        v = by_vid.get(b.get("variant_id"))
        if v is None or "ad_name" not in v:
            errs.append(f"{b.get('brief_id')}: no named variant {b.get('variant_id')}")
            continue
        b["ad_name"] = v["ad_name"]
        b["min_spend"] = spend
    return errs


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--variants", default=None)
    ap.add_argument("--briefs", default=None)
    ap.add_argument("--project")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(project=a.project)
        a.variants = a.variants or str(cfg["_state_dir"] / "ad_variants.json")
        a.briefs = a.briefs or str(cfg["_state_dir"] / "briefs.json")
        variants = load_json(a.variants)
        briefs = load_json(a.briefs) if Path(a.briefs).exists() else []
    except WorkflowError as e:
        print(f"FAIL: {e}")
        return 1
    errs = name_variants(variants, cfg)
    if not errs and briefs:
        errs = apply_briefs(briefs, variants, cfg)
    if errs:
        print(f"FAIL: {len(errs)} naming problem(s); nothing written")
        for e in errs[:20]:
            print(f"  - {e}")
        return 1
    write_json(a.variants, variants)
    if briefs:
        write_json(a.briefs, briefs)
    lo, hi, fundable = budget(cfg)
    cur = cfg.get("currency", "")
    print(f"named {len(variants)} variants; {len(briefs)} briefs updated")
    print(f"min spend per ad {cur} {lo:g}-{hi:g}; test budget {cur} {cfg['test_budget']:g} funds {fundable} ad(s) at the lower bound")
    if len(variants) > fundable:
        print(f"WARN: {len(variants)} variants but budget funds {fundable}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
