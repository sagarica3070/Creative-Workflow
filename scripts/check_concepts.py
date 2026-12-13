"""Step 3 script: count-based checks on concepts.

  - persona exists only with >= settings.min_quotes_per_persona usable quotes
  - at most settings.max_concepts_per_persona concepts per persona
  - final concept count within settings.default_final_concepts [min, max]
  - insight must exist and not be parked
  - cold start (project.cold_start, default true): proof must have cold_start_allowed=true
    (blocks review/statistic proof, allows filmable demo proof)
  - proof_id is the visual proof the idea is built around: available, or a filmable demo that is
    planned (cold_start_allowed demo; warned "film it before production"); support_proof_ids must be available

Usage: python scripts/check_concepts.py [--concepts ...] [--quotes ...] [--insights ...] [--proof ...]
"""
import argparse
import sys
from collections import Counter

from lib import ROOT, WorkflowError, load_config, load_json
from score_insights import usable


def check(concepts, quotes, insights, proofs, cfg):
    errs, warns = [], []
    qs = {q["quote_id"]: q for q in quotes}
    ins = {i["insight_id"]: i for i in insights}
    pr = {p["proof_id"]: p for p in proofs}
    cold = cfg.get("cold_start", True)
    min_q = cfg["min_quotes_per_persona"]
    for c in concepts:
        cid = c.get("concept_id")
        ids = c.get("persona_quote_ids", [])
        unknown = [x for x in ids if x not in qs]
        if unknown:
            errs.append(f"{cid}: unknown persona_quote_ids {unknown}")
        n = sum(1 for x in ids if x in qs and usable(qs[x]))
        if n < min_q:
            errs.append(f"{cid}: persona {c.get('persona_id')} has {n} usable quotes, needs {min_q}")
        i = ins.get(c.get("insight_id"))
        if i is None:
            errs.append(f"{cid}: unknown insight {c.get('insight_id')}")
        elif i.get("decision") == "park":
            errs.append(f"{cid}: insight {i['insight_id']} is parked")
        p = pr.get(c.get("proof_id"))
        if p is None:
            errs.append(f"{cid}: unknown proof {c.get('proof_id')}")
        else:
            planned = p.get("proof_type") == "demo" and p.get("cold_start_allowed")
            if not p.get("available") and not planned:
                errs.append(f"{cid}: proof {p['proof_id']} is not available and is not a filmable demo")
            elif not p.get("available"):
                warns.append(f"{cid}: visual proof {p['proof_id']} is planned; film it before production")
            if p.get("proof_type") != "demo":
                warns.append(f"{cid}: visual proof {p['proof_id']} is {p['proof_type']}, not something filmed; a demo usually carries the idea better")
            if cold and not p.get("cold_start_allowed"):
                errs.append(f"{cid}: cold start blocks {p['proof_type']} proof {p['proof_id']}")
        for sp in c.get("support_proof_ids") or []:
            q = pr.get(sp)
            if q is None or not q.get("available"):
                errs.append(f"{cid}: support proof {sp} is unknown or not available")
            elif cold and not q.get("cold_start_allowed"):
                errs.append(f"{cid}: cold start blocks {q['proof_type']} support proof {sp}")
    per = Counter(c.get("persona_id") for c in concepts)
    cap = cfg["max_concepts_per_persona"]
    for persona, n in per.items():
        if n > cap:
            errs.append(f"persona {persona}: {n} concepts, max {cap}")
    lo, hi = cfg["default_final_concepts"]
    if not lo <= len(concepts) <= hi:
        warns.append(f"{len(concepts)} concepts; default final range is {lo}-{hi}")
    return errs, warns


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--concepts", default=None)
    ap.add_argument("--quotes", default=None)
    ap.add_argument("--insights", default=None)
    ap.add_argument("--proof", default=None)
    ap.add_argument("--project")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(project=a.project)
        a.concepts = a.concepts or str(cfg["_state_dir"] / "concepts.json")
        a.quotes = a.quotes or str(cfg["_state_dir"] / "quotes.json")
        a.insights = a.insights or str(cfg["_state_dir"] / "insights.json")
        a.proof = a.proof or str(cfg["_state_dir"] / "proof_inventory.json")
        errs, warns = check(load_json(a.concepts), load_json(a.quotes), load_json(a.insights),
                            load_json(a.proof), cfg)
    except WorkflowError as e:
        print(f"FAIL: {e}")
        return 1
    for w in warns:
        print(f"WARN: {w}")
    if errs:
        print(f"FAIL: {len(errs)} concept problem(s)")
        for e in errs[:20]:
            print(f"  - {e}")
        return 1
    print("OK: concepts pass persona, cap, insight and cold-start checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
