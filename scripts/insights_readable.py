"""Write a plain-language insights page a person can act on without any AI help.

Built only from state files (insights, quotes, truth sheet, allowed claims, competitors) and
settings, so every quote is the customer's exact words and every number is a script count.

Usage: insights_readable.py --project P [--out state/P/insights_readable.md]
"""
import argparse
import re
import sys
from pathlib import Path

from lib import WorkflowError, load_config, load_json

STATEMENT = re.compile(r"^We believe (?P<who>.+?) want (?P<want>.+?), but (?P<wrong>.+?)(?:,? because (?P<why>.+?))?\.?$", re.S)
SOURCE_NAMES = {"brand_reviews": "reviews of our own product", "marketplace_reviews": "marketplace reviews of competitors",
                "reddit": "Reddit discussions", "forum": "forums", "youtube": "YouTube comments"}
COMPONENTS = [
    ("frequency", "How many people say it", "counted by script"),
    ("intensity", "How strongly they feel it", "counted by script from the 1-3 scores"),
    ("purchase_relevance", "Does it affect what they buy", "judged by AI, quotes cited"),
    ("product_fit", "Can our product honestly solve it", "judged by AI, product facts cited"),
    ("differentiation", "How few competitors already say it (5 = almost none)", "judged by AI, competitor ads cited"),
]
DECISION = {
    "make_ads": ("MAKE ADS", "Strong evidence. Build full ad ideas on it in Step 3."),
    "test_one_concept": ("TEST WITH ONE AD", "Promising but thinner evidence. Build one small test ad only."),
    "park": ("PARKED (not used now)", "Not used for ads now; the reason is given below."),
}
NEXT = {
    "make_ads": ["Decide who exactly the ad is for (the 'Who' line above).",
                 "Write the ad's argument: the product solves 'What goes wrong', backed by a product fact listed below.",
                 "Write 10+ opening lines (hooks) using the customers' own words above; never invent customer words.",
                 "Use only the approved claims at the end of this page, word for word.",
                 "Pick a proof you can film (texture, application, wear over time); no before/after implying medical effect."],
    "test_one_concept": ["Do the same as for MAKE ADS, but make one ad idea only and give it a small test budget.",
                         "Keep it if it beats the target cost per purchase; drop it if not."],
    "park": ["Do not make ads on it now.", "Revisit only if the reason below is fixed (for example new evidence)."],
}


def short_source(q):
    return {"reddit": "Reddit", "flipkart": "Flipkart", "nykaa": "Nykaa"}.get(q.get("platform"), q.get("platform", "source"))


def pick_quotes(qids, quotes, n=3):
    rows = [quotes[i] for i in qids if i in quotes]
    problem = lambda q: bool({"failed_attempt", "objection"} & set(q.get("ingredients") or []))
    # the problem in their words first: frustration tags, recent enough for ads, strongest feeling
    rows.sort(key=lambda q: (not problem(q), q.get("age_band") != "hooks_ok", -(q.get("intensity") or 0), q.get("date") or ""))
    return rows[:n]


def park_reason(ins, cfg):
    rub = cfg["insight_rubric"]
    if ins["score_breakdown"].get("product_fit", 5) <= rub["reject_product_fit_at"]:
        return "Our product cannot honestly solve this yet (product fit scored the lowest possible)."
    if "contested" in (ins.get("evidence") or {}).get("park_reason", ""):
        return (f"Too many customers say the opposite ({ins['evidence']['park_reason'].split(': ', 1)[1]}); "
                "the pattern is not clear enough to build ads on.")
    if len(ins.get("source_types") or []) < cfg["min_source_types_per_insight"]:
        return (f"All its quotes come from one kind of source; the workflow needs at least "
                f"{cfg['min_source_types_per_insight']} kinds before trusting a pattern.")
    return f"Score is below the {cfg['insight_thresholds']['test_one_concept']}-point bar for a test."


def render(cfg, insights, quotes, facts, claims, ads):
    brand, product = cfg.get("brand", ""), cfg.get("product", "")
    th, rub = cfg["insight_thresholds"], cfg["insight_rubric"]
    out = [f"# Customer insights: {brand} {product}", "",
           "## What this page is",
           "An **insight** is a problem many real customers describe in their own words, found in reviews and",
           "Reddit posts. Each one says **who** has the problem, **what they want**, **what goes wrong**, and **why**.",
           "It is not an ad yet. The next step turns the insights you approve into ad ideas.", "",
           "Every quote below is copied word for word from a public post (link given). Every number is counted",
           "by a script. The parts marked *judged by AI* are opinions, with the evidence they rest on listed.", "",
           "## How the decision is made",
           f"Each insight gets 5 scores of 1-5 (total out of {rub['max_score']}). "
           f"{th['make_ads']}+ = MAKE ADS; {th['test_one_concept']}-{th['make_ads'] - 1} = TEST WITH ONE AD; "
           f"below {th['test_one_concept']}, or a problem our product cannot solve, = PARKED.", "",
           "**Confidence** (counted by a script): how many people back the insight, from how many kinds of source,",
           "and how many say the opposite. High = many people, several kinds of source, almost nobody disagreeing.", "",
           "", "**Evidence against** (shown under each insight): the AI must also look for customers who say the",
           "opposite, and list other ways the same quotes could be read. This guards against seeing a pattern that",
           "is not there. An insight that as many people contradict as support is **contested** and parked.",
           "**Other explanations** are other causes or wants that could explain the same words; if one seems more",
           "likely to you, do not approve the insight, or ask for the research listed under 'What would confirm it'.", "",
           "| Insight | Decision | Score | Confidence | In one line |", "|---|---|---|---|---|"]
    order = sorted(insights, key=lambda i: (["make_ads", "test_one_concept", "park"].index(i["decision"]), -i["score"]))
    for ins in order:
        m = STATEMENT.match(ins["statement"].strip())
        line = f"{m['who']} - {m['wrong']}" if m else ins["statement"]
        out.append(f"| {ins['insight_id']} | {DECISION[ins['decision']][0]} | {ins['score']}/{rub['max_score']} | "
                   f"{ins.get('confidence', 'not recorded')} | {line[:110]} |")
    for ins in order:
        label, meaning = DECISION[ins["decision"]]
        m = STATEMENT.match(ins["statement"].strip())
        ev = ins.get("evidence") or {}
        out += ["", f"## {ins['insight_id']}: {label} (score {ins['score']} of {rub['max_score']})", "", f"*{meaning}*", ""]
        if m:
            out += [f"- **Who:** {m['who']}", f"- **What they want:** {m['want']}", f"- **What goes wrong:** {m['wrong']}"]
            if m["why"]:
                out.append(f"- **Why (AI's reading of the quotes):** {m['why']}")
        else:
            out.append(f"- **Insight:** {ins['statement']}")
        kinds = ", ".join(SOURCE_NAMES.get(s, s) for s in ins.get("source_types") or [])
        ages = ev.get("age_bands") or {}
        out += ["", "**How strong the evidence is**",
                f"- {ev.get('usable_quotes', len(ins['quote_ids']))} quotes from {ev.get('unique_users', '?')} different people, "
                f"from {len(ins.get('source_types') or [])} kinds of source ({kinds}).",
                f"- {ages.get('hooks_ok', 0)} are recent enough to reuse as ad wording; {ages.get('insights_only', 0)} are "
                f"12-24 months old and {ages.get('stale', 0)} older (background only, not ad wording).",
                "", "**In their own words** (exact, unedited)"]
        for q in pick_quotes(ins["quote_ids"], quotes):
            txt = " ".join(q["quote_verbatim"].split())
            out.append(f"> \"{txt[:280]}{'...' if len(txt) > 280 else ''}\"  ")
            out.append(f"> - {short_source(q)}, {q.get('date') or 'date unknown'} ({q['quote_id']}, [link]({q['source_url']}))")
            if q.get("context"):  # part of a longer comment: show it whole so nothing is read out of context
                ctx = " ".join(q["context"].split())
                out += [">", f"> Full comment: \"{ctx[:560]}{'...' if len(ctx) > 560 else ''}\""]
            out.append("")
        out += ["**Score breakdown**", "", "| Question | Score (1-5) | How it was decided | Based on |", "|---|---|---|---|"]
        cites = ins.get("score_citations") or {}
        for key, name, how in COMPONENTS:
            out.append(f"| {name} | {ins['score_breakdown'].get(key, '-')} | {how} | {', '.join(cites.get(key, [])) or '-'} |")
        if "counter_quote_ids" in ins:  # runs before this rule existed have no evidence-against section
            out += ["", f"**Evidence against** (confidence: {ins.get('confidence', '-')}; "
                    f"{ev.get('counter_users', 0)} people point the other way)"]
            out.append(f"- {ins.get('counter_note', '')}")
            for q in pick_quotes(ins["counter_quote_ids"], quotes):
                txt = " ".join(q["quote_verbatim"].split())
                out.append(f"> \"{txt[:280]}{'...' if len(txt) > 280 else ''}\" ({q['quote_id']}, [link]({q['source_url']}))")
            out += ["", "**Other ways to read the same quotes** (judged by AI)"] + [f"- {x}" for x in ins.get("alternative_explanations") or []]
            out += ["", f"**What would confirm or disprove it:** {ins.get('to_confirm', '')}"]
        fids = [c for c in cites.get("product_fit", []) if c in facts]
        if fids:
            out += ["", "**Product facts it rests on**"] + [f"- {f}: {facts[f]['statement']}" for f in fids]
        cids = [c for c in ins.get("competitor_coverage") or [] if c in ads]
        if cids:
            out += ["", "**Competitor ads compared** (to judge how crowded this message is; what each ad argues)"] + [
                f"- {c} {ads[c]['brand'].strip()}: argues \"{ads[c].get('angle', '').strip()}\""
                + (f"; claims: {'; '.join(ads[c].get('claims_made') or [])}" if ads[c].get("claims_made") else "")
                + (" (running 60+ days, likely working)" if ads[c].get("is_winner") else "") for c in cids]
        if ins["decision"] == "park":
            out += ["", f"**Why parked:** {park_reason(ins, cfg)}"]
        out += ["", "**What to do next (by hand, if no AI is available)**"] + [f"{n}. {s}" for n, s in enumerate(NEXT[ins["decision"]], 1)]
    ok = [c for c in claims if c.get("asci_status") == "pass"]
    out += ["", "## Claims you may use in ads (approved, word for word)", "",
            "Only these may appear in an ad. Anything else about the product needs new proof first.", "",
            "| Claim | Exact wording |", "|---|---|"] + [f"| {c['claim_id']} | {c['claim_text']} |" for c in ok]
    blocked = [c for c in claims if c.get("asci_status") != "pass"]
    if blocked:
        out += ["", "Not allowed: " + "; ".join(f"{c['claim_id']} \"{c['claim_text']}\"" for c in blocked) + "."]
    out += ["", "## Your decision",
            "Choose which MAKE ADS and TEST WITH ONE AD insights go forward to ad ideas (Step 3).",
            "With the AI workflow: `/creative-run approve <project> insights I01,I02,...`.",
            "Without it: take each chosen insight and follow its 'What to do next' list above."]
    return "\n".join(out) + "\n"


def main(argv=None):
    """Same page as `readable.py --step 2` (insights plus the 'How this page was checked' section)."""
    import readable
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--project", required=True)
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    return readable.main(["--project", a.project, "--step", "2"] + (["--out", a.out] if a.out else []))


if __name__ == "__main__":
    sys.exit(main())
