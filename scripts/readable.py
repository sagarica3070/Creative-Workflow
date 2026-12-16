"""Write the plain-language page for a step, in the style of insights_readable.md.

Every page explains what the step produced, shows customers' exact words, says what each
decision means and what to do next by hand, and ends with "How this page was checked":
which scripts counted and checked the data, the independent checker's verdict and the
reviewer's approvals. Built only from state files, so quotes stay exact and numbers counted.

  readable.py --project P --step N [--out FILE]

Pages: step 0 product_readable.md, 1 research_readable.md, 2 insights_readable.md,
3 concepts_readable.md, 4 ads_readable.md, 5 briefs_readable.md (all in state/P/).
"""
import argparse
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

from lib import ROOT, WorkflowError, load_config, load_json

PAGES = {0: "product_readable.md", 1: "research_readable.md", 2: "insights_readable.md",
         3: "concepts_readable.md", 4: "ads_readable.md", 5: "briefs_readable.md"}
STEP_FILES = {0: ["truth_sheet", "allowed_claims", "proof_inventory", "landing_page_snapshot"],
              1: ["source_plan", "quotes", "competitors"], 2: ["insights"], 3: ["concepts"],
              4: ["ad_variants"], 5: ["briefs", "scripts"]}
CHECKPOINT = {1: ["sources", "spot_check"], 2: ["insights"], 3: ["concepts"], 5: ["briefs"]}
SCRIPTS = {
    0: ["validate_state.py: every fact, claim and proof record has the required fields",
        "check_tags.py: every line of the step report carries a source tag (fact, claim or assumption)"],
    1: ["collect.py: pages fetched from the approved sources only; credits logged",
        "merge_tags.py: each quote's words are copied from the source by script (the AI never types them)",
        "verify_quotes.py: every quote must match its source character for character",
        "ingest_quotes.py: dates, age bands, duplicates and the 3-per-discussion limit",
        "evidence_check.py: enough recent quotes from enough people and kinds of source",
        "merge_ads.py: competitor claims must appear word for word in the ad",
        "step1_stats.py / count_terms.py: every number in the report"],
    2: ["score_insights.py: totals, frequency and intensity scores and the decision are computed, not judged",
        "score_insights.py: refuses an insight without its evidence against (opposing quotes or what was searched, "
        "other explanations, what would confirm it); counts people for and against to set confidence; parks "
        "contested insights",
        "precheck.py: re-runs the scoring on a copy and requires an identical result"],
    3: ["check_concepts.py: each concept has a persona backed by enough quotes, one insight, one angle, one proof",
        "check_claims.py: only approved claims, matched by script"],
    4: ["check_claims.py: hooks shown as customer quotes must match the quote exactly; claims matched by script",
        "name_ads.py: ad names built by script"],
    5: ["check_claims.py: every brief line against the approved claims and the landing page",
        "name_ads.py: ad names and minimum spend built by script",
        "precheck.py: each brief's message holds exactly one claim; each script's hooks are real ad versions, its body "
        "shows the concept's proof, says its claims word for word, shows customer words exactly and fits the length limit"],
}
AWARENESS = {"UN": "unaware of the problem", "PA": "aware of the problem", "SA": "aware solutions exist",
             "PRA": "aware of our product", "MA": "ready to buy"}
FORMATS = {"STAT": "static image", "DEMO": "product demo video", "UGC": "creator-style video",
           "SBS": "side-by-side comparison", "TEX": "texture close-up", "OTHER": "other"}
INGREDIENTS = {"failed_attempt": "What they tried that failed", "objection": "What puts them off",
               "desire": "What they want", "moment": "When it happens", "belief": "What they believe",
               "words": "Words they use"}


def oneline(t, n=200):
    t = " ".join(str(t or "").split())
    return t if len(t) <= n else t[:n - 3] + "..."


def quote_md(q, n=260):
    src = {"reddit": "Reddit", "flipkart": "Flipkart", "nykaa": "Nykaa"}.get(q.get("platform"), q.get("platform", ""))
    out = [f"> \"{oneline(q['quote_verbatim'], n)}\"  ",
           f"> - {src}, {q.get('date') or 'date unknown'} ({q['quote_id']}, [link]({q['source_url']}))"]
    if q.get("context"):  # the quote is part of a longer comment; show the whole thing so nothing is read out of context
        out += [">", f"> Full comment: \"{oneline(q['context'], 2 * n)}\""]
    return out + [""]


def load(st, name):
    return load_json(st / f"{name}.json") if (st / f"{name}.json").exists() else []


def run(script, *args):
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / script), *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout + r.stderr).strip()


def checked_section(cfg, step):
    st, proj = cfg["_state_dir"], ["--project", cfg["_project_name"]]
    out = ["", "## How this page was checked", "",
           "Nothing on this page was typed by hand. It is generated by `scripts/readable.py` from the step's data files;",
           "the pre-check fails the step if this page is missing or differs from a fresh run.", "",
           "**Counted and checked by scripts (no AI)**"]
    code, txt = run("validate_state.py", *proj, *[n for s in range(step + 1) for n in STEP_FILES[s]])
    out.append(f"- Data structure check (validate_state.py): {'PASS' if code == 0 else 'FAIL'}")
    out += [f"- {s}" for s in SCRIPTS[step]]
    quotes = load(st, "quotes")
    if step >= 1 and quotes:
        ok = sum(1 for q in quotes if q.get("verified"))
        out.append(f"- Customer quotes matching their source page exactly: {ok} of {len(quotes)}")
    if step == 1:
        code, txt = run("evidence_check.py", *proj)
        last = next((l for l in reversed(txt.splitlines()) if l.startswith(("PASS", "FAIL"))), "")
        out.append(f"- Evidence gate: {oneline(last.replace('[COUNT]', ''), 160) or ('PASS' if code == 0 else 'FAIL')}")
    vf = st / f"verify_step{step}.md"
    out += ["", "**Checked by an independent AI checker**"]
    if vf.exists():
        rows = [l for l in vf.read_text(encoding="utf-8").splitlines() if re.match(r"^\|\s*\d+\w?\.?\s", l)]
        for r in rows:
            c = [x.strip() for x in r.strip("|").split("|")]
            if re.fullmatch(r"\d+\w?", c[0]) and len(c) >= 3:
                out.append(f"- {c[1]}: {c[2]}")
            elif len(c) >= 2:
                label = re.sub(r"^\d+\w?\.\s*", "", c[0])  # outside the f-string: Python 3.10 and 3.11
                out.append(f"- {label}: {c[1]}")
        if not rows:
            out.append("- See " + vf.name)
    else:
        out.append("- Not run for this step (the workflow runs it before Steps 2, 3 and 5 are approved).")
    out += ["", "**Approved by the reviewer**"]
    apps = [a for a in load(st, "approvals") if a.get("checkpoint") in CHECKPOINT.get(step, [])]
    if apps:
        out += [f"- {a['checkpoint']}: {a['result']} on {a['timestamp'][:10]}: {oneline(a.get('notes'), 160)}" for a in apps]
    else:
        out.append("- Not approved yet." if step in CHECKPOINT else "- This step has no approval checkpoint.")
    out += ["", "**Judged by AI (opinions, with the evidence cited next to them)**"]
    out.append({0: "- Which facts become ad claims, and their wording (every claim cites the facts behind it).",
                1: "- Which posts are relevant, the building blocks (Ingredients) and the 1-3 intensity of each quote.",
                2: "- Grouping quotes into insights, their wording, 3 of the 5 scores (marked above), which quotes point "
                   "the other way, and the other possible explanations. The checker searches for opposing quotes the AI left out.",
                3: "- Personas, angles and the proof chosen for each concept.",
                4: "- Hook wording (from quotes) and the format of each ad.",
                5: "- The wording of each message, voiceover and shot."}[step])
    return out


def pattern_words(p):
    """A regex filter as plain words: '\\b(widgets?|gadget)\\b' -> 'widgets, gadget'."""
    p = re.sub(r"\\b|\\w\*|\\w\+|\(\?:|[()?^$]", "", p or "")
    p = re.sub(r"\[([^\]])[^\]]*\]", r"\1", p)  # [sz] -> s
    return ", ".join(dict.fromkeys(w.strip() for w in p.split("|") if w.strip())) or "-"


def category_section(cfg):
    c = cfg.get("category") or {}
    if not c:
        return ["", "## Product category", "Not set yet: research cannot start until it is (see the start step)."]
    return ["", f"## Product category: {c.get('name', '-')}",
            "These words tell the research what counts as your category. They were proposed by the AI from the",
            "product page and can be changed in `projects/<project>/project.json` (\"category\"). If they are too",
            "narrow, competitor ads and quotes are missed; too wide, and unrelated products creep in.", "",
            "| Setting | What it does | Current words |", "|---|---|---|",
            f"| Category name | Used in page headings and searches | {c.get('name', '-')} |",
            f"| Ads about the category | A competitor ad is kept only if it mentions one of these | {pattern_words(c.get('ads_keep_pattern'))} |",
            f"| Other products in ads | A claim about one of these (in a mixed ad) is not counted as a category claim | {pattern_words(c.get('ads_other_products_pattern'))} |",
            f"| Product names | A quote may only be described with a product name it actually uses | {', '.join(c.get('product_type_terms') or []) or '-'} |",
            f"| Competitor price range | Research compares you with brands priced in this range ({cfg.get('currency', '')}) | {' to '.join(str(x) for x in c.get('competitor_price_band') or []) or '-'} |"]


def page_step0(cfg, st):
    facts, claims, proof, lp = (load(st, n) for n in STEP_FILES[0])
    out = ["## What this page is",
           "Everything we may truthfully say about the product, and the proof we have. Ads may use **only** the",
           "approved claims below, word for word. Facts come from the brand's own documents and product page.", "",
           f"## Product facts ({len(facts)})", "", "| ID | Type | Fact | Checked against source |", "|---|---|---|---|"]
    out += [f"| {f['fact_id']} | {f.get('category', '')} | {oneline(f['statement'], 160)} | {'yes' if f.get('verified') else 'no'} |" for f in facts]
    ok = [c for c in claims if c.get("asci_status") == "pass"]
    out += ["", f"## Claims you may use in ads ({len(ok)})", "", "| ID | Exact wording | Backed by facts | Never say instead |", "|---|---|---|---|"]
    out += [f"| {c['claim_id']} | {c['claim_text']} | {', '.join(c.get('substantiation_fact_ids', []))} | {'; '.join(c.get('banned_variants', [])) or '-'} |" for c in ok]
    bad = [c for c in claims if c.get("asci_status") != "pass"]
    if bad:
        out += ["", "**Not allowed in ads** (fails the advertising-standards check or has no proof):"]
        out += [f"- {c['claim_id']} \"{c['claim_text']}\" ({c.get('asci_status')})" for c in bad]
    out += ["", "## Proof we can show", "", "| ID | Kind | What it is | Have it now | Allowed before we have reviews/stats |", "|---|---|---|---|---|"]
    out += [f"| {p['proof_id']} | {p['proof_type']} | {oneline(p['description'], 120)} | {'yes' if p.get('available') else 'no'} | {'yes' if p.get('cold_start_allowed') else 'no'} |" for p in proof]
    out += category_section(cfg)
    sec = Counter(s["section"] for s in lp)
    out += ["", f"## Product page saved ({len(lp)} sections, captured {lp[0]['captured_date'] if lp else '-'})",
            "Sections: " + ", ".join(f"{k} {v}" for k, v in sec.items()) + ".",
            "", "## What to do next (by hand, if no AI is available)",
            "1. Keep this page open while writing anything: every product statement must be one of the approved claims.",
            "2. Need a claim that is not here? Get the proof from the brand first (a test report, a figure), then add it.",
            "3. Plan proof you can film from the 'Proof we can show' table, starting with items you have now."]
    return out


def page_step1(cfg, st):
    plan, quotes, ads = (load(st, n) for n in STEP_FILES[1])
    excl = {"duplicate", "over_thread_cap", "unverified"}
    usable = [q for q in quotes if q.get("verified") and not excl & set(q.get("flags") or [])]
    by_src = Counter(q.get("source_id") for q in quotes)
    use_src = Counter(q.get("source_id") for q in usable)
    out = ["## What this page is",
           f"What real customers say about {(cfg.get('category') or {}).get('name', 'the category')}, in their own words, and what competitors' ads say. This is the",
           "raw material for insights. Every quote is copied word for word from a public post, with a link.", "",
           "**How quotes were chosen:** only posts from the sources you approved; the AI picks relevant posts and",
           "tags them, but a script copies the words. A quote counts only if it is recent enough, not a duplicate, and",
           f"not beyond {cfg.get('max_quotes_per_thread', 3)} per discussion (so one long thread cannot look like a trend).", "",
           f"## Where we looked ({len(plan)} sources)", "", "| Source | Where | Why | Quotes kept | Usable |", "|---|---|---|---|---|"]
    out += [f"| {p['source_id']} | {oneline(p['target'], 70)} | {oneline(p['reason'], 70)} | {by_src.get(p['source_id'], 0)} | {use_src.get(p['source_id'], 0)} |" for p in plan]
    recent = [q for q in usable if q.get("age_band") in ("hooks_ok", "insights_only")]
    out += ["", f"**Totals:** {len(quotes)} quotes kept; {len(usable)} usable, of which {len(recent)} are recent "
            "(under 24 months, the ones that can carry an insight). Older usable quotes are background only.", "",
            "## What customers say, by building block", "",
            "Each quote is tagged with what it shows (one or more). Strongest usable examples, exact words:"]
    for key, name in INGREDIENTS.items():
        rows = [q for q in usable if key in (q.get("ingredients") or [])]
        if not rows:
            continue
        rows.sort(key=lambda q: (q.get("age_band") != "hooks_ok", -(q.get("intensity") or 0), q["quote_id"]))
        out += ["", f"### {name} ({len(rows)} usable quotes)", ""]
        for q in rows[:2]:
            out += quote_md(q, 220)
    win = [c for c in ads if c.get("is_winner")]
    out += ["", f"## Competitor ads ({len(ads)} about {(cfg.get('category') or {}).get('name', 'the category')}, {len(win)} running 60+ days)", "",
            "Ads running 60+ days are probably working for that brand. Only ads mentioning the category words "
            f"({pattern_words((cfg.get('category') or {}).get('ads_keep_pattern'))}) were kept; if some seem missing, "
            "widen those words (see the product page, 'Product category').", "",
            "| ID | Brand | What it argues | Claims (exact) | Days running |", "|---|---|---|---|---|"]
    out += [f"| {c['competitor_id']} | {c['brand'].strip()} | {oneline(c.get('angle'), 60)} | {oneline('; '.join(c.get('claims_made') or []), 80) or '-'} | {c.get('days_live')}{' (likely working)' if c.get('is_winner') else ''} |" for c in ads]
    out += ["", "## What to do next (by hand, if no AI is available)",
            "1. Read the quotes above and group ones that describe the same problem; a pattern needs quotes from at least",
            f"   {cfg.get('min_source_types_per_insight', 2)} kinds of source and several different people.",
            "2. For each pattern write: who has it, what they want, what goes wrong, why.",
            "3. Check the competitor table: a problem few ads talk about is a chance to stand out."]
    return out


STAGE_NAME = {"UN": "Unaware", "PA": "Knows the problem", "SA": "Knows solutions exist", "PRA": "Knows our product",
              "MA": "Ready to buy"}


def in_force(st, checkpoint):
    """IDs approved by the latest record of a checkpoint; a superseded or failed latest record means none."""
    recs = [a for a in load(st, "approvals") if a.get("checkpoint") == checkpoint]
    return (recs[-1].get("approved_ids") or []) if recs and recs[-1].get("result", "approved") == "approved" else []


def concept_label(c):
    """A concept in one line: Persona + Angle + Visual proof (report_rules 30)."""
    n = c.get("concept_name") or {}
    if not n:
        return c.get("persona_name", c.get("concept_id", ""))
    return f"{n['persona']} + {n['angle']} + {n['visual_proof']}"


def page_step3(cfg, st):
    from awareness import OPENING
    concepts = load(st, "concepts")
    quotes = {q["quote_id"]: q for q in load(st, "quotes")}
    insights = {i["insight_id"]: i for i in load(st, "insights")}
    proofs = {p["proof_id"]: p for p in load(st, "proof_inventory")}
    claims = {c["claim_id"]: c for c in load(st, "allowed_claims")}
    ok = set(in_force(st, "concepts"))
    used = [s for s in OPENING if any(c.get("awareness") == s or c.get("awareness_test") == s for c in concepts)]
    out = ["## What this page is",
           "A **concept** is one ad idea to test: **Persona + Angle + Visual proof** (the person, the argument, and what",
           "the viewer sees, with its format). For example: Mumbai commuter + Sticky humidity angle + Tissue-test demo video.",
           "Each concept below is a complete starting point for its ads, scripts and briefs (Steps 4-5).", "",
           "## How each ad opens (decided by counting the buyers' quotes)", "",
           "What the viewer already believes decides the first line. Open wrong and they scroll past.", "",
           "| Stage | Means | How the ad opens | Where the opening words come from |", "|---|---|---|---|"]
    out += [f"| {STAGE_NAME[s]} | {OPENING[s][0]} | {OPENING[s][1]} | {OPENING[s][2]} |" for s in used]
    out += ["", "## The concepts", "",
            "| Rank | ID | Concept (Persona + Angle + Visual proof) | Stage | Opens with | Extra test ad | Your decision |",
            "|---|---|---|---|---|---|---|"]
    for n, c in enumerate(concepts, 1):
        test = f"yes: also try '{STAGE_NAME[c['awareness_test']].lower()}'" if c.get("awareness_test") else "no"
        out.append(f"| {n} | {c['concept_id']} | {concept_label(c)} | {STAGE_NAME.get(c['awareness'], c['awareness'])} | "
                   f"{OPENING.get(c['awareness'], ('', '-'))[1]} | {test} | "
                   f"{'approved for ad versions' if c['concept_id'] in ok else 'waiting for you'} |")
    for c in concepts:
        ins, pr = insights.get(c["insight_id"], {}), proofs.get(c["proof_id"], {})
        stage = c.get("awareness")
        n = c.get("concept_name") or {}
        out += ["", f"## {c['concept_id']}: {concept_label(c)}", "",
                "| | |", "|---|---|"]
        if n:
            out += [f"| **Concept** | **Persona:** {n['persona']} + **Angle:** {n['angle']} + **Visual proof:** {n['visual_proof']} |"]
        out += [f"| **Who** | {c['persona_name']} |",
                f"| **Their problem ({c['insight_id']})** | {oneline(ins.get('statement'), 600)} |",
                f"| **What the ad argues** | {oneline(c['angle'], 400)} |",
                f"| **Stage** | {STAGE_NAME.get(stage, stage)}: {OPENING.get(stage, ('-',))[0].lower()} |",
                f"| **Why this stage** | Counted by script: {c.get('awareness_basis', '-')} |",
                f"| **How the ad opens** | {OPENING.get(stage, ('', '-'))[1]} |",
                f"| **Proof to show now** | {oneline(pr.get('description', c['proof_id']), 300)} ({c['proof_id']}) |"]
        demos = [proofs[d] for d in c.get("demo_proof_ids") or [] if d in proofs]
        if demos:
            out.append("| **Film these to make it stronger** | " + "; ".join(f"{d['proof_id']}: {oneline(d['description'], 120)}" for d in demos) + " |")
        out.append("| **Claims allowed (exact words)** | " + "; ".join(f"\"{claims[i]['claim_text']}\"" for i in c.get("claim_ids", []) if i in claims) + " |")
        out.append(f"| **Advertising-standards check** | {c['asci_check']} |")
        oq = [quotes[i] for i in c.get("opening_quote_ids") or [] if i in quotes]
        out += ["", f"**Write the opening lines from these** ({len(oq)} quotes that show this stage; use their words, never invent)", ""]
        for q in oq[:4]:
            out += quote_md(q, 220)
        if len(oq) > 4:
            out += [f"Also usable: {', '.join(q['quote_id'] for q in oq[4:])}.", ""]
        if c.get("awareness_test"):
            t = c["awareness_test"]
            tq = [quotes[i] for i in c.get("test_opening_quote_ids") or [] if i in quotes]
            out += [f"**Extra test ad: {STAGE_NAME[t].lower()} opening.** The count was close, so one extra ad opens this way "
                    f"instead ({OPENING[t][1].lower()}); the test result shows which first line sells. Opening words from:", ""]
            for q in tq[:2]:
                out += quote_md(q, 220)
    out += ["## What to do next (by hand, if no AI is available)",
            "1. For each approved concept, write 10-20 opening lines from its 'Write the opening lines from these' quotes,",
            "   opening the way its stage says. Keep the customers' words; do not invent.",
            "2. After the opening, make the argument in 'What the ad argues', using only the claims listed, word for word.",
            "3. Show the proof listed; plan to film the items under 'Film these' first.",
            "4. Where 'Extra test ad' says yes, make one more ad that opens the other way, and compare the two.",
            "5. Every brief (Step 5) copies the concept's who, problem, opening, argument, proof and claims from this page."]
    return out


CHANGE = {"none": "the base ad", "hook": "a different opening line", "format": "a different format",
          "awareness": "the other opening (close-call test)"}


def page_step4(cfg, st):
    from awareness import OPENING
    variants = load(st, "ad_variants")
    concepts = {c["concept_id"]: c for c in load(st, "concepts")}
    quotes = {q["quote_id"]: q for q in load(st, "quotes")}
    claims = {c["claim_id"]: c for c in load(st, "allowed_claims")}
    proofs = {p["proof_id"]: p for p in load(st, "proof_inventory")}
    chosen = [v for v in variants if v.get("selected")]
    out = ["## What this page is",
           "The ads to make. Each concept got many opening lines written from its customers' words; the ones",
           "selected below are the ads to produce and test. The rest are reserves, ready if an ad is swapped.",
           "Ads of one concept differ in **one** thing only, so a test shows which change made the difference.", "",
           "| ID | Concept (Persona + Angle + Visual proof) | Opening lines written | Selected | Reserves |", "|---|---|---|---|---|"]
    for cid, c in concepts.items():
        vs = [v for v in variants if v["concept_id"] == cid]
        if vs:
            sel = [v for v in vs if v.get("selected")]
            out.append(f"| {cid} | {concept_label(c)} | {len(vs)} | {len(sel)} | {len(vs) - len(sel)} |")
    out += ["", f"**Total:** {len(variants)} written, {len(chosen)} selected (counted by script).", "",
            "## The selected ads", ""]
    for v in chosen or variants:
        c = concepts.get(v["concept_id"], {})
        stage = v.get("awareness")
        pr = proofs.get(c.get("proof_id"), {})
        out += [f"### {v['ad_name']} ({v['concept_id']}: {concept_label(c)})", "",
                "| | |", "|---|---|",
                f"| **Opening line** | \"{v['hook']}\" |",
                f"| **What this ad tests** | {CHANGE.get(v['changed_element'], v['changed_element'])} |",
                f"| **How it opens** | {STAGE_NAME.get(stage, stage)}: {OPENING.get(stage, ('', '-'))[1].lower()} |",
                f"| **Then argues** | {oneline(c.get('angle'), 300)} |",
                f"| **Format** | {FORMATS.get(v['format'], v['format'])} |",
                f"| **Proof shown** | {oneline(pr.get('description', '-'), 200)} |"]
        demos = [proofs[d] for d in c.get("demo_proof_ids") or [] if d in proofs]
        if demos and v["format"] in ("DEMO", "TEX", "UGC"):
            out.append("| **Needs filming first** | " + "; ".join(f"{d['proof_id']}: {oneline(d['description'], 100)}" for d in demos) + " |")
        out.append("| **Claims (exact words)** | " + ("; ".join(f"\"{claims[i]['claim_text']}\"" for i in v.get("claim_ids", []) if i in claims) or "none") + " |")
        out.append(f"| **Claim check** | {v['claim_check']}" + (" (quote is 12-24 months old: check the wording still sounds current)" if v.get("wording_check") else "") + " |")
        src = [quotes[i] for i in v.get("hook_quote_ids", []) if i in quotes]
        if src:
            out += ["", "Opening words come from:", ""] + [l for q in src for l in quote_md(q, 200)]
        out.append("")
    out += ["## What to do next (by hand, if no AI is available)",
            "1. Film the items under 'Needs filming first'; without them the demo ads cannot be made.",
            "2. Make each selected ad exactly as listed: opening line first, then the argument, then the proof.",
            "   Keep claim wording exactly as written.",
            "3. Customer comments are wording, not testimonials: never show a username or a screenshot, and never",
            "   present a comment as a review of our product unless it is one.",
            "4. Name each file with its ad name so results can be traced."]
    return out


def page_step5(cfg, st):
    from awareness import OPENING
    briefs = load(st, "briefs")
    claims = {c["claim_id"]: c for c in load(st, "allowed_claims")}
    concepts = {c["concept_id"]: c for c in load(st, "concepts")}
    insights = {i["insight_id"]: i for i in load(st, "insights")}
    proofs = {p["proof_id"]: p for p in load(st, "proof_inventory")}
    cur = cfg.get("currency", "")
    total = sum(b.get("min_spend") or 0 for b in briefs)
    out = ["## What this page is",
           "One production brief per ad: everything a creator or editor needs to make it, and how we will judge it.",
           "Hand each brief over as it is; nothing in it needs AI to understand.", "",
           "| Ad name | Concept (Persona + Angle + Visual proof) | Opening line | Spend before judging |", "|---|---|---|---|"]
    out += [f"| {b['ad_name']} | {concept_label(concepts.get(b['concept_id'], {})) or b['concept_id']} | "
            f"\"{oneline(b['hook'], 80)}\" | {cur} {b['min_spend']} |" for b in briefs]
    out += ["", f"**Total test spend:** {cur} {total:g} of {cur} {cfg.get('test_budget', '-')} (counted by script).", ""]
    for b in briefs:
        c = concepts.get(b["concept_id"], {})
        ins = insights.get(c.get("insight_id"), {})
        stage = c.get("awareness")
        sm = b.get("success_metric") or {}
        out += [f"## {b['ad_name']}", "", "| | |", "|---|---|",
                f"| **Concept** | {concept_label(c) or '-'} |",
                f"| **Who it is for** | {c.get('persona_name', '-')} |",
                f"| **Their problem** | {oneline(ins.get('statement'), 400)} |",
                f"| **The one thing this ad says** | {b.get('single_minded_message', '-')} |",
                f"| **Opening line (first 3 seconds)** | \"{b['hook']}\" |",
                f"| **How it opens** | {STAGE_NAME.get(stage, stage)}: {OPENING.get(stage, ('', '-'))[1].lower()} |",
                f"| **What to film or design** | {oneline(b['script_or_layout'], 900)} |",
                "| **Proof shown** | " + (re.sub(r"\bPR\d+\b", lambda m: f"{m.group(0)} ({oneline(proofs[m.group(0)]['description'], 140)})"
                                                 if m.group(0) in proofs else m.group(0), oneline(b['proof_shown'], 300))) + " |",
                "| **Claims (exact words, no others)** | " + ("; ".join(f"\"{claims[i]['claim_text']}\"" for i in b.get("claim_ids", []) if i in claims) or "none") + " |",
                f"| **Call to action** | {b['cta']} |",
                f"| **Landing page sections it points to** | {', '.join(b.get('landing_page_section_ids', [])) or '-'} |",
                f"| **What we expect** | {oneline(b['hypothesis'], 300)} |",
                "| **Success means** | " + (", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in sm.items()) or "-") + " |",
                f"| **Spend before judging** | {cur} {b['min_spend']} |",
                f"| **Advertising-standards check** | {b['asci_check']} |", ""]
    scripts = load(st, "scripts")
    if scripts:
        out += ["# Scripts (shoot from these)", "",
                "One film per script. Film the body once, then each opening (H1, H2, H3) as its own first 3 seconds;",
                "each opening plus the body is one ad. Openings with an ad name are in this test; the rest are spares.", ""]
        for s in scripts:
            c = concepts.get(s["concept_id"], {})
            out += [f"## {s['script_id']}: {concept_label(c) or s['concept_id']}", "",
                    "| Opening | Words (first 3 seconds) | Ad |", "|---|---|---|"]
            for h in s.get("hooks") or []:
                b = next((x for x in briefs if x["brief_id"] == h.get("brief_id")), None)
                out.append(f"| {h['hook_id']} | \"{h['text']}\" | {b['ad_name'] if b else 'spare (not in this test)'} |")
            out += ["", "| Time | What we see | Voiceover (word for word) | On-screen text |", "|---|---|---|---|"]
            for sh in s.get("body") or []:
                proof = f" (shows {sh['shows_proof_id']})" if sh.get("shows_proof_id") else ""
                out.append(f"| {sh['start']:g}-{sh['end']:g}s | {oneline(sh['visual'], 200)}{proof} | "
                           f"{oneline(sh.get('voiceover'), 200) or '-'} | {oneline(sh.get('on_screen_text'), 160) or '-'} |")
            out.append("")
    out += ["## What to do next (by hand, if no AI is available)",
            "1. Give each brief and its script to whoever makes the ad; the opening lines, voiceover and claims stay exactly as written.",
            "2. Run each ad until it reaches its spend, then compare it with 'Success means'. Do not judge earlier.",
            "3. Keep the ad name on every file and in the ads account so results trace back to this page."]
    return out


def render(cfg, step):
    st = cfg["_state_dir"]
    if step == 2:
        from insights_readable import render as ins_render
        ads = {c["competitor_id"]: c for c in load(st, "competitors")}
        body = ins_render(cfg, load(st, "insights"), {q["quote_id"]: q for q in load(st, "quotes")},
                          {f["fact_id"]: f for f in load(st, "truth_sheet")}, load(st, "allowed_claims"), ads).rstrip("\n").split("\n")
    else:
        title = {0: "Product truth", 1: "Customer research", 3: "Ad concepts", 4: "Ad versions", 5: "Creative briefs and scripts"}[step]
        body = [f"# {title}: {cfg.get('brand', '')} {cfg.get('product', '')}", ""] + \
               {0: page_step0, 1: page_step1, 3: page_step3, 4: page_step4, 5: page_step5}[step](cfg, st)
    return "\n".join(body + checked_section(cfg, step)) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--project", required=True)
    ap.add_argument("--step", type=int, required=True, choices=sorted(PAGES))
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    try:
        cfg = load_config(project=a.project)
        for n in STEP_FILES[a.step]:
            if not (cfg["_state_dir"] / f"{n}.json").exists():
                raise WorkflowError(f"{n}.json is missing; run Step {a.step} first")
        text = render(cfg, a.step)
    except (WorkflowError, OSError, KeyError) as e:
        print(f"FAIL: {e}")
        return 1
    out = Path(a.out) if a.out else cfg["_state_dir"] / PAGES[a.step]
    out.write_text(text, encoding="utf-8")
    print(f"wrote {out.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
