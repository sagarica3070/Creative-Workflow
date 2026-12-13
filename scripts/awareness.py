"""Step 3: set each concept's buyer stage (awareness) from its persona's quotes, by count.

Each persona quote shows how far that customer already is (first match wins):
  PRA  aware of our product: names our brand, or is a review of our product (source_type brand_reviews)
  SA   aware solutions exist: tried something that failed (failed_attempt), or reviews a competing product
  PA   aware of the problem: states the problem, a moment it happens, or a want (objection/moment/desire)
  UN   unaware: none of the above (only words or beliefs)
The concept's stage is the largest group if it holds at least settings.awareness_min_share of the
quotes. Otherwise the persona is mixed: the stage is the least aware of the largest groups (an ad
that explains more still works for buyers who know more, not the other way round), and Step 4
should test the other stage as an awareness iteration.
Writes into concepts.json: awareness, awareness_basis (the counts, in plain words),
opening_quote_ids (the quotes Step 4 writes the opening lines from), and, when the count is
close, awareness_test (the other stage) with test_opening_quote_ids for one extra ad.

  python scripts/awareness.py --project P [--concepts FILE]
"""
import argparse
import sys
from collections import Counter
from pathlib import Path

from lib import WorkflowError, load_config, load_json, write_json

ORDER = ["UN", "PA", "SA", "PRA", "MA"]
NAMES = {"UN": "unaware", "PA": "know the problem", "SA": "know solutions exist", "PRA": "know our product", "MA": "are ready to buy"}


# What each stage means for the ad: how it opens, and which customer words the opening is written from.
OPENING = {
    "UN": ("They live with it and do not see a problem yet",
           "Open on the everyday moment, in their words; name the problem only after that",
           "quotes about the moment it happens"),
    "PA": ("They know they have the problem, but have not hunted for a fix",
           "Show the problem in their words first, then the product",
           "quotes describing the problem"),
    "SA": ("They have already tried fixes",
           "Start with what they tried and why it failed, then why this is different",
           "failed-attempt quotes"),
    "PRA": ("They have seen our product",
            "Skip the explaining: proof, price, offer",
            "reviews of our product and the price"),
    "MA": ("They want it but have not bought",
           "Lead with the offer and a reason to buy now",
           "the price and offer"),
}


def stage_of(q, brand):
    text = f"{q.get('quote_verbatim', '')} {q.get('context', '')}".lower()
    ing = set(q.get("ingredients") or [])
    if (brand and brand.lower() in text) or q.get("source_type") == "brand_reviews":
        return "PRA"
    if "failed_attempt" in ing or q.get("source_type") == "marketplace_reviews":
        return "SA"
    if ing & {"objection", "moment", "desire"}:
        return "PA"
    return "UN"


def decide(stages, min_share):
    c = Counter(stages)
    total = sum(c.values())
    top = max(c.values())
    leaders = [s for s in ORDER if c.get(s) == top]
    split = ", ".join(f"{c[s]} {NAMES[s]}" for s in ORDER if c.get(s))
    if top / total >= min_share and len(leaders) == 1:
        return leaders[0], f"{c[leaders[0]]} of {total} buyer quotes show people who {NAMES[leaders[0]]}; all {total}: {split}"
    second = sorted(c, key=lambda s: (-c[s], ORDER.index(s)))[:2]
    pick = min(leaders + second[:2] if len(leaders) == 1 else leaders, key=ORDER.index)
    return pick, (f"mixed: {split} of {total}; no stage reaches {min_share:.0%}, so the less aware stage is used "
                  f"and the other is worth testing as an awareness version in Step 4")


def usable_for_hooks(q):
    return q.get("verified") is not False and not {"duplicate", "over_thread_cap", "stale"} & set(q.get("flags") or []) \
        and q.get("age_band") == "hooks_ok"  # ad wording only from recent quotes (settings.data_age_months)


def opening_quotes(concept, stage, quotes_by_id, insight_quote_ids, brand):
    """Quotes an opening line for this stage may be written from: the persona's and the insight's quotes
    that show that stage, usable for hooks, recent first then strongest."""
    ids = list(dict.fromkeys(list(concept.get("persona_quote_ids") or []) + list(insight_quote_ids or [])))
    rows = [quotes_by_id[i] for i in ids if i in quotes_by_id and usable_for_hooks(quotes_by_id[i])
            and stage_of(quotes_by_id[i], brand) == stage]
    rows.sort(key=lambda q: (q.get("age_band") != "hooks_ok", -(q.get("intensity") or 0), q["quote_id"]))
    return [q["quote_id"] for q in rows]


def apply(concepts, quotes, brand, min_share, insights=None):
    q = {x["quote_id"]: x for x in quotes}
    ins = {i["insight_id"]: i.get("quote_ids") or [] for i in insights or []}
    for c in concepts:
        stages = [stage_of(q[i], brand) for i in c.get("persona_quote_ids") or [] if i in q]
        if not stages:
            raise WorkflowError(f"{c['concept_id']}: no persona quotes to judge the buyer stage from")
        c["awareness"], c["awareness_basis"] = decide(stages, min_share)
        cnt = Counter(stages)
        runner = sorted((s for s in cnt if s != c["awareness"]), key=lambda s: (-cnt[s], ORDER.index(s)))
        # close call (a gap of one quote, or mixed): one extra ad with the other opening settles it with data
        close = bool(runner) and (cnt[c["awareness"]] - cnt[runner[0]] <= 1 or "mixed" in c["awareness_basis"])
        c["awareness_test"] = runner[0] if close else None
        c["opening_quote_ids"] = opening_quotes(c, c["awareness"], q, ins.get(c.get("insight_id")), brand)
        if c["awareness_test"]:
            c["test_opening_quote_ids"] = opening_quotes(c, c["awareness_test"], q, ins.get(c.get("insight_id")), brand)
        else:
            c.pop("test_opening_quote_ids", None)
        if not c["opening_quote_ids"]:
            raise WorkflowError(f"{c['concept_id']}: no recent usable quotes show the {c['awareness']} stage, so there are "
                                "no customer words to open the ad with; revisit the persona or top up research")
    return concepts


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--project", required=True)
    ap.add_argument("--concepts")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(project=a.project)
        path = Path(a.concepts) if a.concepts else cfg["_state_dir"] / "concepts.json"
        concepts = apply(load_json(path), load_json(cfg["_state_dir"] / "quotes.json"), cfg.get("brand", ""),
                         cfg.get("awareness_min_share", 0.5), load_json(cfg["_state_dir"] / "insights.json"))
    except (WorkflowError, OSError, KeyError) as e:
        print(f"FAIL: {e}")
        return 1
    write_json(path, concepts)
    for c in concepts:
        test = f"; close call, test a {c['awareness_test']} opening too" if c.get("awareness_test") else ""
        print(f"{c['concept_id']}: {c['awareness']} - {c['awareness_basis']}; {len(c['opening_quote_ids'])} quotes "
              f"to open with{test} [COUNT]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
