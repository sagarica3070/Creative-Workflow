"""Step 2 script ("insight evidence"): compute evidence, score insights, set decision.

The model writes per insight: statement ("We believe [who] wants [desire], but [obstacle],
because [reason]."), tension, quote_ids, and score_breakdown holding ONLY the judged components
in settings.insight_rubric.judged (integers 1-5), plus score_citations {component: [IDs]}.
This script does the counting (5 criteria, max 25):
  - every quote_id must exist in state/quotes.json (fail fast); statement must follow the template
  - usable quotes: verified, not duplicate / over_thread_cap / unverified
  - data age: at least one usable quote under 24 months (hooks_ok / insights_only) is required;
    without one the insight is parked "needs fresh evidence" and older quotes count for nothing
  - frequency  unique users (author_hash, else the quote) scored by settings frequency_bands
               (1-2 -> 1, 3-5 -> 2, 6-10 -> 3, 11-14 -> 4, 15+ -> 5)
  - intensity  average of the 1-3 tags scored by intensity_bands (<1.4 -> 1 ... >=2.6 -> 5)
  - decision: product_fit == 1 -> park (rejected); no recent quote -> park; fewer than
              min_source_types_per_insight source types -> park; else make_ads / test_one_concept / park
  - evidence against (the model writes, the script checks and counts): counter_quote_ids (quotes that
    point the other way; may be empty), counter_note (what they show, or what was searched and not
    found), alternative_explanations (other readings of the same quotes, each ending in a tag),
    to_confirm (what further research would confirm or disprove it).
    confidence high / medium / low is computed from settings.insight_confidence; when at least
    contested_counter_share of the people disagree the insight is parked as contested.

Usage: python scripts/score_insights.py [--insights state/insights.json] [--quotes state/quotes.json]
"""
import argparse
import re
import sys
from collections import Counter

from lib import ROOT, TAG_RE, WorkflowError, load_config, load_json, write_json

EXCLUDE = {"duplicate", "over_thread_cap", "unverified"}
RECENT = {"hooks_ok", "insights_only"}
TEMPLATE = re.compile(r"(?is)^\s*we believe .+?\bwants?\b.+?,\s*but\b.+?,\s*because\b.+")


def usable(q):
    return bool(q.get("verified")) and not (set(q.get("flags", [])) & EXCLUDE)


def band(value, bands, lo, hi):
    return max(lo, min(hi, lo + sum(1 for b in bands if value >= b)))


def computed_components(counted, rubric):
    lo, hi = rubric["component_range"]
    users = {q.get("author_hash") or q["quote_id"] for q in counted}
    avg = sum(q["intensity"] for q in counted) / len(counted) if counted else 0
    types = {q.get("source_type", q["platform"]) for q in counted}
    return {
        "frequency": band(len(users), rubric["frequency_bands"], lo, hi),
        "intensity": band(avg, rubric["intensity_bands"], lo, hi) if counted else lo,
    }, avg, sorted(types), len(users)


def score(insights, quotes, cfg):
    by_id = {q["quote_id"]: q for q in quotes}
    t, rubric = cfg["insight_thresholds"], cfg["insight_rubric"]
    lo, hi = rubric["component_range"]
    min_types = cfg["min_source_types_per_insight"]
    errs = []
    for ins in insights:
        iid = ins.get("insight_id")
        missing = [x for x in ins.get("quote_ids", []) if x not in by_id]
        if missing:
            errs.append(f"{iid}: unknown quote_ids {missing}")
            continue
        bd = {k: v for k, v in (ins.get("score_breakdown") or {}).items() if k not in rubric["computed"]}
        extra = sorted(set(bd) - set(rubric["judged"]))
        absent = sorted(set(rubric["judged"]) - set(bd))
        bad = [k for k, v in bd.items() if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi]
        cites = ins.get("score_citations") or {}
        uncited = [k for k in rubric["judged"] if not any(TAG_RE.fullmatch(f"[{c}]") for c in cites.get(k, []))]
        if not TEMPLATE.match(ins.get("statement", "")):
            errs.append(f"{iid}: statement must read 'We believe [who] wants [desire], but [obstacle], because [reason]'")
            continue
        if extra or absent or bad or uncited:
            errs.append(f"{iid}: judged scores need {rubric['judged']} as integers {lo}-{hi} with cited IDs "
                        f"(extra {extra}, missing {absent}, bad {bad}, uncited {uncited})")
            continue
        counter = ins.get("counter_quote_ids")
        alts = ins.get("alternative_explanations")
        if counter is None or not str(ins.get("counter_note", "")).strip() or not str(ins.get("to_confirm", "")).strip() \
                or not alts or not all(isinstance(x, str) and TAG_RE.search(x) for x in alts):
            errs.append(f"{iid}: needs counter_quote_ids (a list, may be empty), counter_note, to_confirm and "
                        "alternative_explanations (at least one, each ending in a source tag)")
            continue
        bad_counter = [x for x in counter if x not in by_id or x in ins["quote_ids"]]
        if bad_counter:
            errs.append(f"{iid}: counter_quote_ids must be known quotes not also used as support: {bad_counter}")
            continue
        good = [by_id[x] for x in ins["quote_ids"] if usable(by_id[x])]
        recent = [q for q in good if q["age_band"] in RECENT]
        counted = good if (recent or not rubric.get("require_recent_quote", True)) else []
        comp, avg, types, users = computed_components(counted, rubric)
        ins["score_breakdown"] = {**comp, **bd}
        ins["source_types"] = types
        ins["score"] = sum(ins["score_breakdown"].values())
        against = [by_id[x] for x in counter if usable(by_id[x])]
        against_users = len({q.get("author_hash") or q["quote_id"] for q in against})
        share = against_users / (users + against_users) if users + against_users else 0
        conf = cfg["insight_confidence"]
        ins["confidence"] = next((lvl for lvl in ("high", "medium") if users >= conf[lvl]["min_users"]
                                  and len(types) >= conf[lvl]["min_source_types"]
                                  and share <= conf[lvl]["max_counter_share"]), "low")
        ins["evidence"] = {
            "counter_users": against_users,
            "counter_share": round(share, 2),
            "usable_quotes": len(counted),
            "unique_users": users,
            "avg_intensity": round(avg, 2),
            "age_bands": dict(Counter(q["age_band"] for q in counted)),
            "excluded_quote_ids": [x for x in ins["quote_ids"] if by_id[x] not in counted],
        }
        if bd["product_fit"] == rubric["reject_product_fit_at"]:
            ins["decision"] = "park"
            ins["evidence"]["park_reason"] = "rejected: product fit 1"
        elif not counted:
            ins["decision"] = "park"
            ins["evidence"]["park_reason"] = "needs fresh evidence: no usable quote under 24 months"
        elif counter and share >= conf["contested_counter_share"]:
            ins["decision"] = "park"
            ins["evidence"]["park_reason"] = f"contested: {against_users} of {users + against_users} people point the other way"
        elif len(types) < min_types:
            ins["decision"] = "park"
            ins["evidence"]["park_reason"] = f"{len(types)} source type(s), need {min_types}"
        elif ins["score"] >= t["make_ads"]:
            ins["decision"] = "make_ads"
        elif ins["score"] >= t["test_one_concept"]:
            ins["decision"] = "test_one_concept"
        else:
            ins["decision"] = "park"
            ins["evidence"]["park_reason"] = f"score {ins['score']} below {t['test_one_concept']}"
        ins.setdefault("status", "untested")
    return errs


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--insights", default=None)
    ap.add_argument("--quotes", default=None)
    ap.add_argument("--project")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(project=a.project)
        a.insights = a.insights or str(cfg["_state_dir"] / "insights.json")
        a.quotes = a.quotes or str(cfg["_state_dir"] / "quotes.json")
        insights, quotes = load_json(a.insights), load_json(a.quotes)
    except WorkflowError as e:
        print(f"FAIL: {e}")
        return 1
    errs = score(insights, quotes, cfg)
    if errs:
        print(f"FAIL: {len(errs)} insight(s) invalid; nothing written")
        for e in errs[:20]:
            print(f"  - {e}")
        return 1
    write_json(a.insights, insights)
    t = cfg["insight_thresholds"]
    print(f"{len(insights)} insights scored (make_ads >= {t['make_ads']}, test_one_concept >= {t['test_one_concept']})")
    for ins in sorted(insights, key=lambda i: -i["score"])[:10]:
        ev = ins["evidence"]
        print(f"  {ins['insight_id']}: {ins['score']} -> {ins['decision']} ({ev['usable_quotes']} quotes, "
              f"{len(ins['source_types'])} source types, confidence {ins['confidence']}){' - ' + ev['park_reason'] if 'park_reason' in ev else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
