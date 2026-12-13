"""Pre-check for any step: every mechanical check the verifier runs, before the verifier runs.

Each step's agent runs this and fixes everything it prints before returning; the orchestrator runs
it again and sends the step back automatically on FAIL. The verifier then only has to judge
meaning (overstatement, spot checks), not catch mechanical slips.

Checks, for step N:
  1. Schemas and references of the step's outputs plus all upstream files.
  2. Source tags in the outputs and the report; the report's 6 sections.
  3. The step's own scripts, re-run on a copy; any difference from the saved file fails:
       1: verify_quotes (exact characters), merge_ads (claims about the category, word for word),
          evidence_check (gate)
       2: score_insights       3: check_concepts       4/5: check_claims, name_ads
  4. Report wording (all steps):
       a. [COUNT] only on counts: a line with a judgment word (strongest, best, main, key, top,
          recommend, likely) must not carry [COUNT]; tag it with the IDs it rests on.
       b. Text in quotation marks on a line tagged with Q/C/T IDs must appear in one of those
          items (quote text, ad text, fact statement).
       c. Absolute statements ("no competitor", "none of", "all ads", "every ad", "never") need a
          count: the line must carry [COUNT] (from count_terms.py or another script).

usage: python scripts/precheck.py --project P --step N      exit 0 = PASS, 1 = FAIL
"""
import argparse
import csv
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from lib import squash, TAG_RE, ROOT, STEP_OUTPUTS, WorkflowError, category, load_config, load_json, normalize_text, tags_in

PY = sys.executable
JUDGMENT = re.compile(r"(?<![\w-])(strongest|best|main|key|top|recommend\w*|likely|most important|weakest)(?![\w-])", re.I)
ABSOLUTE = re.compile(r"\b(only (one|two|three|\d+) (ad|competitor|brand|quote|customer|review)s?\b|none (shown|is|are|of them|says?|mentions?)\b|no (competitor|ad|brand|customer|reviewer)s?\b(?! id)|none of the (ads|competitors|quotes|brands|customers)|not one (ad|competitor|quote|brand)|all (ads|competitors|quotes|brands)|every (ad|competitor|quote|brand))", re.I)
QUOTED = re.compile(r"[\"“]([^\"“”]+)[\"”]")  # paired left to right; only spans of 2+ words are checked
ANY_ID = re.compile(r"\b(Q\d{3,}|C\d{3,}|T\d{2,}|AC\d{2,}|LP\d{2,}|PR\d{2,})\b")


def script(name, *args):
    r = subprocess.run([PY, str(ROOT / "scripts" / name), *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", cwd=ROOT)
    return r.returncode, (r.stdout + r.stderr).strip()


def item_texts(cfg):
    st, raw = cfg["_state_dir"], cfg["_raw_dir"]
    texts = {}
    if (st / "quotes.json").exists():
        texts.update({q["quote_id"]: q["quote_verbatim"] for q in load_json(st / "quotes.json")})
    if (st / "truth_sheet.json").exists():
        texts.update({t["fact_id"]: t["statement"] + " " + t.get("source", "") for t in load_json(st / "truth_sheet.json")})
    if (st / "competitors.json").exists():
        ads = {}
        if (raw / "ads_candidates.csv").exists():
            with open(raw / "ads_candidates.csv", encoding="utf-8", newline="") as f:
                ads = {r["ad_url"]: r["ad_text"] + " " + r["title"] for r in csv.DictReader(f)}
        texts.update({c["competitor_id"]: ads.get(c["ad_url"], "") + " " + c["hook_text"] + " " + " ".join(c["claims_made"])
                      for c in load_json(st / "competitors.json")})
    for name, idf in (("allowed_claims", "claim_id"), ("landing_page_snapshot", None), ("proof_inventory", None)):
        if (st / f"{name}.json").exists():
            for rec in load_json(st / f"{name}.json"):
                rid = rec.get(idf) if idf else next((v for k, v in rec.items() if k.endswith("_id")), None)
                if rid:
                    texts[rid] = " ".join(str(v) for v in rec.values() if isinstance(v, str))
    return texts


ID_OR_DATE = re.compile(r"\b([A-Z]{1,2}\d{2,}|step ?\d+\w?|part [ab]|\d{4}-\d{2}(-\d{2})?|\d+ months?|(decision|round|check|line|rule|part|intensity|to) \d+)\b", re.I)
WORDS = re.compile(r"[a-z]{4,}")


def report_wording(text, texts):
    errs = []
    section, assumed = "", []
    lines = text.splitlines()
    for line in lines:
        if line.startswith("#"):
            section = line.lstrip("# ").strip()
        elif "Assumptions" in section and line.strip():
            assumed.append(set(WORDS.findall(line.lower())))
    section = ""
    for n, line in enumerate(lines, 1):
        if line.startswith("#"):
            if RERUN.search(line) or ROUND_TALK.search(line) or HISTORY.search(line):
                errs.append(f"report line {n}: a section about an earlier fix round; remove it (the reviewer compares "
                            "only with what they approved)")
            if line.startswith("## "):
                section = line.lstrip("# ").strip()
            continue
        tags = tags_in(line)
        bare = re.sub(r"\[[^\]]*\]", "", line)
        if section == "What I did" and (HISTORY.search(line) or RERUN.search(line) or (CHANGE_VERB.search(line) and re.search(r"\bQ\d{3,}\b", line))):
            errs.append(f"report line {n}: refers to an earlier fix round or lists what a fix round changed; the reviewer "
                        "only knows what they approved (approval_drift.py prints that); describe the step's work as if first run")
        elif section != "What I did" and (ROUND_TALK.search(line) or RERUN.search(line)):
            errs.append(f"report line {n}: compares with an earlier fix round; compare with what the reviewer approved "
                        "(approval_drift.py) or drop the line")
        is_output = (bare.strip().rstrip("|").strip().endswith(":") or re.match(r"^\W*(PASS|FAIL)\b", bare)
                     or re.match(r"^\W*Q\d{3,}: (\w+ ){0,2}(changed|corrected|removed)\b", bare))
        if "[COUNT]" in line and not is_output and not re.search(r"\d", ID_OR_DATE.sub("", bare)):
            errs.append(f"report line {n}: tagged [COUNT] but has no script number; tag a judgment with the IDs it rests on")
        if "[PROCESS]" in line and re.search(r"\b(\d+|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|dozens?|several)\b", ID_OR_DATE.sub("", bare), re.I):
            errs.append(f"report line {n}: a number on a [PROCESS] line; take it from a script's output and tag [COUNT]")
        if "[ASSUMPTION]" in line and "Assumptions" not in section:
            w = set(WORDS.findall(bare.lower()))
            if w and not any(len(w & a) >= max(2, len(w) // 2) for a in assumed):
                errs.append(f"report line {n}: [ASSUMPTION] not listed under Assumptions; add it there in the same words")
        if "[COUNT]" in line and JUDGMENT.search(line):
            errs.append(f"report line {n}: a judgment ({JUDGMENT.search(line).group(0)!r}) is tagged [COUNT]; "
                        "tag it with the IDs it rests on")
        ids = sorted({t for t in tags if re.match(r"^(Q|C|T)\d", t)} | set(ANY_ID.findall(line)))
        quoted = [] if "[COUNT]" in line else [q for q in QUOTED.findall(line) if len(re.findall(r"\w+", q)) >= 2]
        for q in quoted:
            if ids and not any(normalize_text(q) in normalize_text(texts.get(i, "")) for i in ids):
                errs.append(f"report line {n}: quoted words {q[:50]!r} are not in {', '.join(ids)}")
        if ABSOLUTE.search(line) and "[COUNT]" not in line and "[PROCESS]" not in line and not line.lstrip().startswith("#"):
            errs.append(f"report line {n}: absolute statement ({ABSOLUTE.search(line).group(0)!r}) needs a script "
                        "count on the line (count_terms.py) and [COUNT]")
    return errs


NEGATION = re.compile(r"(n't|n’t|\bnot|\bnever)\W*$", re.I)


def changed_behaviour_below_3(quotes, pattern):
    """Quotes whose words state a past behaviour change but are scored below 3."""
    if not pattern:
        return []
    pat, out = re.compile(pattern, re.I), []
    for q in quotes:
        text = q.get("quote_verbatim") or ""
        for m in pat.finditer(text):
            if not NEGATION.search(text[max(0, m.start() - 12):m.start()]) and (q.get("intensity") or 0) < 3:
                out.append(q["quote_id"])
                break
    return out


HISTORY = re.compile(r"\b(earlier|previous|prior|last) (fix )?(round|run|version|pass)\b|\b(fixed|changed) \w+ earlier\b", re.I)
CHANGE_VERB = re.compile(r"\b(changed|fixed|raised|lowered|re-?tagged|re-?scored|corrected|moved)\b", re.I)
SELECTIVE = re.compile(r"\b(strongest|best|top|hooks?|lead(ing)?|standout|key quotes?)\b", re.I)
RERUN = re.compile(r"\b(since the last run|since last time|re-?ran this step|fix(ed)? the (verifier|verify)|verifier file|what changed since)\b", re.I)
ROUND_TALK = re.compile(r"\b((previous|last|earlier|prior) (fix )?(round|run|version)|round \d+)\b", re.I)


def key_of(line):
    """Prefix that identifies a script output line: a table row's first cell, or the text before ':'."""
    s = line.strip()
    if s.startswith("|"):
        cells = [c.strip() for c in s.strip("|").split("|")]
        return "|" + cells[0] if cells and cells[0] else None
    return s.split(":", 1)[0].strip() if ":" in s else None


def stale_output(report, outputs):
    """Report lines that start like a script output line but whose numbers differ from what the script prints now
    (labels may be shortened for reading; numbers may not)."""
    fresh = {}
    for out in outputs:
        for l in out.splitlines():
            k = key_of(l)
            if k and "[COUNT]" in l:
                fresh.setdefault(k, []).append(l.strip())
    errs = []
    for n, l in enumerate(report.splitlines(), 1):
        k = key_of(l)
        def nums(x):
            if x.strip().startswith("|"):  # table: only cells that are counts, not labels
                cells = [c.strip() for c in x.strip().strip("|").split("|")]
                return [c for c in cells if re.fullmatch(r"\d+(\.\d+)?%?( \(\w+\))?", c)]
            return re.findall(r"\d+(?:\.\d+)?%?", re.sub(r"\bS\d{2,}\b", "", x))
        if k in fresh and "[COUNT]" in l and nums(l) not in [nums(f) for f in fresh[k]]:
            errs.append(f"report line {n}: out of date; paste the script's current line: {fresh[k][0][:90]}")
    return errs


def same_after(cfg, files, run):
    """Copy state to a temp dir, run `run(tmp_state)`, compare the listed files; return problems."""
    st = cfg["_state_dir"]
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d) / "state"
        shutil.copytree(st, tmp)
        out = run(tmp)
        probs = [] if out is None else [out]
        for f in files:
            a, b = load_json(st / f), load_json(tmp / f)
            if a != b:
                probs.append(f"{f}: re-running the step's script changes it; rerun the script, never edit by hand")
        return probs


def readable_page(cfg, proj, step):
    """The step's plain-language page must exist and equal what readable.py writes from the current data."""
    from readable import PAGES
    name = PAGES[step]
    page = cfg["_state_dir"] / name
    fix = f"run python scripts/readable.py --project {cfg['_project_name']} --step {step}"
    if not page.exists():
        return [f"missing {name} (the reviewer's plain-language page): {fix}"]
    with tempfile.TemporaryDirectory() as d:
        code, out = script("readable.py", *proj, "--step", str(step), "--out", str(Path(d) / name))
        if code != 0:
            return [f"readable.py: {out.splitlines()[0] if out else 'failed'}"]
        if (Path(d) / name).read_text(encoding="utf-8") != page.read_text(encoding="utf-8"):
            return [f"{name} is out of date or was edited by hand: {fix}"]
    return []


def step_scripts(cfg, step, proj):
    st, raw = cfg["_state_dir"], cfg["_raw_dir"]
    probs = []
    if step == 1:
        spot = st / "spot_check.json"
        status = load_json(st / "run_status.json") if (st / "run_status.json").exists() else {}
        approved = status.get("steps", {}).get("step1b") == "done"  # report is the record of what was approved
        if spot.exists() and load_json(spot).get("approved_snapshot") and not approved:
            from approval_drift import drift
            lines, words = drift(load_json(spot)["approved_snapshot"], load_json(st / "quotes.json"))
            if words:
                probs.append("customer words changed after approval (quote text is copied from the source by script, "
                             f"never edited): {', '.join(words)}")
            rep = (st / "step1_report.md").read_text(encoding="utf-8") if (st / "step1_report.md").exists() else ""
            dec = rep.split("## Decisions needed", 1)[-1].split("\n## ", 1)[0]
            missing = [l for l in lines if l[2:] not in dec]
            if missing:
                probs.append("paste every line approval_drift.py prints under Decisions needed, as printed; missing: "
                             + "; ".join(l[2:60] for l in missing))
            printed = {l[2:].strip() for l in lines}
            for l in dec.splitlines():
                b = l.strip()[2:].strip() if l.strip().startswith("- ") else ""
                if re.match(r"^Q\d{3,}: .*\b(changed|corrected|removed)\b.*\[COUNT\]$", b) and b not in printed:
                    probs.append(f"Decisions has a change line approval_drift.py no longer prints (out of date): {b[:70]}")
            real = {l[2:].split(":", 1)[0] for l in lines}
            for l in dec.splitlines():
                if re.search(r"after (the )?approv|since (the )?approv|changed", l, re.I) and "approval_drift" not in l:
                    extra = sorted(set(re.findall(r"\bQ\d{3,}\b", l)) - real)
                    if extra:
                        probs.append(f"Decisions says {', '.join(extra)} changed, but approval_drift.py does not list them")
        rep_text = (st / "step1_report.md").read_text(encoding="utf-8") if (st / "step1_report.md").exists() else ""
        outs = [script("step1_stats.py", *proj)[1], script("evidence_check.py", *proj)[1]]
        probs += stale_output(rep_text, outs)
        low = changed_behaviour_below_3(load_json(st / "quotes.json"), cfg.get("changed_behaviour_pattern"))
        if low:
            probs.append("these quotes say the customer changed what they do (switched, stopped, repurposed), which is "
                         "intensity 3 by definition; re-read each and score 3 unless the words are not about the "
                         "customer's own past action: " + ", ".join(low))
        media = [q["quote_id"] for q in load_json(st / "quotes.json") if any(h in q["source_url"] for h in ("i.redd.it", "v.redd.it", "preview.redd.it"))]
        if media:
            probs.append(f"source link is an image file, not the discussion page; rerun ingest_quotes: {', '.join(media)}")
        bad = [q["quote_id"] for q in load_json(st / "quotes.json")
               if (q.get("intensity") or 0) >= 2 and not set(q.get("ingredients") or []) & {"failed_attempt", "objection"}
               and not ((q.get("intensity") or 0) == 3 and cfg.get("changed_behaviour_pattern")
                        and re.search(cfg["changed_behaviour_pattern"], q.get("quote_verbatim") or "", re.I))]
        if bad:
            probs.append("intensity 2-3 means clear frustration or changed behaviour, so the quote needs a failed attempt or "
                         "objection tag. Re-read each: a workaround, switch or giving up is a failed attempt (keep or raise "
                         "the score and add the tag); only pure praise, a wish or a belief drops to 1: " + ", ".join(bad))
        def vq(tmp):
            code, out = script("verify_quotes.py", *proj, "--quotes", str(tmp / "quotes.json"),
                               "--index", str(raw / "sources" / "index.csv"))
            return None if code == 0 else f"verify_quotes: {out.splitlines()[0] if out else code}"
        probs += same_after(cfg, ["quotes.json"], vq)
        probs += same_after(cfg, ["quotes.json"], lambda tmp: (lambda r: None if r[0] == 0 else "quote_context: " + r[1])(
            script("quote_context.py", *proj, "--quotes", str(tmp / "quotes.json"))))
        bad = [q["quote_id"] for q in load_json(st / "quotes.json") if not q.get("verified")]
        if bad:
            probs.append(f"quotes not found character for character in their source: {bad[:10]}")
        if (st / "tagging" / "ads_tags.csv").exists():
            import merge_ads
            with open(raw / "ads_candidates.csv", encoding="utf-8", newline="") as f:
                cands = list(csv.DictReader(f))
            with open(st / "tagging" / "ads_tags.csv", encoding="utf-8", newline="") as f:
                tags = list(csv.DictReader(f))
            cat = category(cfg)
            recs, errs = merge_ads.build(cands, tags, cfg["competitor_winner_min_days"],
                                         cat["ads_keep_pattern"], cat.get("ads_other_products_pattern"))
            probs += [f"merge_ads: {e}" for e in errs]
            if not errs and (st / "competitors.json").exists() and recs != load_json(st / "competitors.json"):
                probs.append("competitors.json differs from merge_ads.py output; rerun merge_ads.py")
        code, out = script("evidence_check.py", *proj)
        if code != 0:
            probs.append("evidence_check: " + out.splitlines()[-1])
    elif step == 2:
        probs += same_after(cfg, ["insights.json"], lambda tmp: (
            lambda r: None if r[0] == 0 else "score_insights: " + r[1].splitlines()[0])(
            script("score_insights.py", *proj, "--insights", str(tmp / "insights.json"), "--quotes", str(tmp / "quotes.json"))))
    elif step == 3:
        probs += same_after(cfg, ["concepts.json"], lambda tmp: (lambda r: None if r[0] == 0 else "awareness: " + r[1])(
            script("awareness.py", *proj, "--concepts", str(tmp / "concepts.json"))))
        code, out = script("check_concepts.py", *proj)
        if code != 0:
            probs.append("check_concepts: " + out.splitlines()[0])
    elif step in (4, 5):
        # precheck never writes state: both scripts run on a copy, and their results must already be in the files
        files = ["ad_variants.json"] + (["briefs.json"] if step == 5 else [])

        def rerun(tmp):
            paths = ["--variants", str(tmp / "ad_variants.json"), "--briefs", str(tmp / "briefs.json")]
            for name in ("check_claims.py", "name_ads.py"):
                code, out = script(name, *proj, *paths)
                if code != 0:
                    return f"{name[:-3]}: " + (out.splitlines() or [""])[0]
            return None
        probs += same_after(cfg, files, rerun)
    return probs


def report_picks(cfg, text):
    """Every step: quotes picked as strong or hook material must be usable; rules are named, not restated."""
    st, probs, sec = cfg["_state_dir"], [], ""
    qflags = ({q["quote_id"]: set(q.get("flags") or []) for q in load_json(st / "quotes.json")}
              if (st / "quotes.json").exists() else {})
    for n, l in enumerate(text.splitlines(), 1):
        if l.startswith("## "):
            sec = l[3:].strip()
            continue
        if sec != "What I did" and SELECTIVE.search(l):
            weak = [i for i in re.findall(r"\bQ\d{3,}\b", l) if qflags.get(i, set()) & {"over_thread_cap", "stale", "duplicate"}]
            if weak:
                probs.append(f"report line {n}: picks {', '.join(weak)} as strong or hook material, but they are not "
                             "usable (over the thread cap, stale or duplicate); pick usable quotes")
        if sec == "What I did" and re.search(r"\bintensity\b", l, re.I) and len(l.split()) > 30:
            probs.append(f"report line {n}: restates the intensity rules; name the Tag step definitions in "
                         "docs/workflow.md instead (a paraphrase drifts from the rule)")
    return probs


WORD = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
STOP = set("this that with from have they their them were what when your only also into than then more most just very will would could should about which there these those does".split())
TAGLIKE = re.compile(r"\[([A-Z]{1,3}\d{2,}|[A-Z]{4,})\]")


CURRENCY = {"inr", "rs", "usd", "eur", "price", "prices"}


def content_words(text):
    """Numbers and distinctive words (4+ letters, not stop or currency words) - what two statements must share."""
    words = set(re.findall(r"\d+(?:\.\d+)?|[a-z]{4,}", (text or "").lower()))
    return {w.rstrip("0").rstrip(".") if re.fullmatch(r"\d+\.\d+", w) else w for w in words} - STOP - CURRENCY


def grams(text, n):
    w = WORD.findall((text or "").lower())
    return {" ".join(w[i:i + n]) for i in range(len(w) - n + 1)}


def faithful_wording(cfg, step, report_text):
    """Every step: words must say only what their source says.
    - tags: only the tag kinds in CLAUDE.md ([AC05] is not one; cite the fact [T07] instead)
    - a line citing only competitor ads must be about those ads (no borrowed IDs)
    - a product type named next to a quote (project.json category.product_type_terms) must be in that quote
    - product wording taken from a fact must be an allowed claim, word for word"""
    st, probs = cfg["_state_dir"], []
    rd = lambda n: load_json(st / f"{n}.json") if (st / f"{n}.json").exists() else []
    # a quote may be an excerpt: what it means includes the full comment it came from
    quotes = {q["quote_id"]: f"{q.get('quote_verbatim', '')} {q.get('context', '')}" for q in rd("quotes")}
    ads = {c["competitor_id"]: " ".join(str(v) for v in c.values() if isinstance(v, (str, list))) for c in rd("competitors")}
    name = f"{cfg.get('brand', '')} {cfg.get('product', '')}".lower()
    facts = {f["fact_id"]: f["statement"] for f in rd("truth_sheet")}
    text_of = lambda r: " ".join(str(v) for k, v in r.items() if isinstance(v, (str, list)) and k != "source_tags")
    records = {**facts, **{c["competitor_id"]: text_of(c) for c in rd("competitors")},
               **{c["claim_id"]: c["claim_text"] for c in rd("allowed_claims")},
               **{p["proof_id"]: p.get("description", "") for p in rd("proof_inventory")},
               **{x["section_id"]: x.get("content", "") for x in rd("landing_page_snapshot")},
               **{x["source_id"]: text_of(x) for x in rd("source_plan")}}
    structural = {r[k] for n_, k in (("insights", "insight_id"), ("concepts", "concept_id"), ("ad_variants", "variant_id"),
                                     ("briefs", "brief_id"), ("scripts", "script_id")) for r in rd(n_)}
    qids_all = set(quotes)
    record_of = lambda i: records.get(i) if i in records else ("" if i in structural or i in qids_all else None)
    settings_words = {str(v).lower().rstrip("0").rstrip(".") if isinstance(v, float) else str(v).lower()
                      for v in cfg.values() if isinstance(v, (int, float, str)) and not isinstance(v, bool)} - {""}
    settings_words = {w for w in settings_words if len(w) >= 2 and not w.startswith(("c:", "d:", "/"))}
    terms = [t for t in category(cfg)["product_type_terms"] if t.lower() not in name]  # our own product is not a quote's
    tpat = re.compile(r"\b(" + "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True)) + r")(?:e?s)?\b", re.I) if terms else None
    ok_text = " ".join([name] + [c["claim_text"] for c in rd("allowed_claims") if c.get("asci_status") == "pass"])
    ok_words = set(WORD.findall(ok_text.lower()))
    claim4 = grams(ok_text, 4)
    # a fact phrase counts only if it carries a word no allowed claim or the product name has ("sticky", "heavy")
    fact4 = {f["fact_id"]: {g for g in grams(f["statement"], 4) - claim4
                            if any(len(w) >= 4 and w not in STOP and w not in ok_words for w in g.split())}
             for f in rd("truth_sheet")}

    def product_terms(text, qids):
        if not tpat or not qids:
            return []
        cited = [quotes[i] for i in qids if i in quotes]
        borrowed = [q for q in cited if grams(q, 3) & grams(text, 3)]  # the quote whose words the line uses
        pool = " ".join(borrowed or cited).lower()
        return sorted({m.group(1).lower() for m in tpat.finditer(text)
                       if not re.search(r"\b" + re.escape(m.group(1).lower()) + r"(?:e?s)?\b", pool)})

    old4 = {q["quote_id"]: grams(q.get("quote_verbatim", ""), 4) for q in rd("quotes")
            if q.get("age_band") not in ("hooks_ok", None)}

    def old_wording(text):
        g = grams(text, 4)
        return sorted(i for i, qg in old4.items() if qg & g)

    def fact_words(text):
        g = grams(text, 4)
        return sorted({f for f, fg in fact4.items() if fg & g})

    for n, l in enumerate(report_text.splitlines(), 1):
        bad = [t for t in TAGLIKE.findall(l) if not TAG_RE.fullmatch(f"[{t}]") and t not in ("COUNT", "PROCESS", "SETTING")]
        if bad:
            probs.append(f"report line {n}: {', '.join('[' + b + ']' for b in bad)} is not a tag kind (CLAUDE.md); cite the "
                         "record the line rests on, a setting as [SETTING], or [ASSUMPTION]")
        ids = TAG_RE.findall(l)
        body = TAGLIKE.sub("", l)
        lw = content_words(body)
        unknown = [i for i in ids if i != "ASSUMPTION" and record_of(i) is None]
        if unknown:
            probs.append(f"report line {n}: cites {', '.join(unknown)}, which do not exist")
        # content records must be about the line (a borrowed ID is worse than [ASSUMPTION])
        unrelated = [i for i in ids if i[:2] in ("AC", "PR", "LP") or i[0] in "TC" and i[:2] != "CN"]
        unrelated = [i for i in unrelated if record_of(i) and not lw & content_words(record_of(i))]
        if unrelated:
            probs.append(f"report line {n}: cites {', '.join(unrelated)} but says nothing from that record; cite what the "
                         "line rests on (a script result takes [COUNT], a project setting [SETTING])")
        if "[SETTING]" in l and not lw & settings_words:
            probs.append(f"report line {n}: [SETTING] but no value from settings.json or project.json is on the line")
        miss = product_terms(body, [i for i in ids if i.startswith("Q")])
        if miss:
            probs.append(f"report line {n}: says {', '.join(miss)} but the quote it cites does not; describe a quote only "
                         "with what it says (read the source if unsure)")
        if step >= 3 and not any(i.startswith("T") for i in ids):
            fw = fact_words(body)
            if fw:
                probs.append(f"report line {n}: uses product wording from {', '.join(fw)} that is not an allowed claim; "
                             "use the claim's exact words, or cite the fact as a fact [T##]")
    proofs = {p["proof_id"]: p.get("description", "") for p in rd("proof_inventory")}
    concept_proof = {c["concept_id"]: c.get("proof_id") for c in rd("concepts")}
    for s in range(3, step + 1):
        for name in STEP_OUTPUTS[s]:
            for rec in rd(name):
                rid = next((v for k, v in rec.items() if k.endswith("_id")), "?")
                qids = list(rec.get("persona_quote_ids") or []) + list(rec.get("hook_quote_ids") or []) + \
                    [t.strip("[]") for t in rec.get("source_tags") or [] if t.startswith("[Q")]
                if name == "briefs":
                    pids = re.findall(r"\bPR\d+\b", rec.get("proof_shown") or "")
                    want = concept_proof.get(rec.get("concept_id"))
                    if want and want not in pids:  # the reviewer approved the concept with this proof
                        probs.append(f"briefs {rid}: concept {rec.get('concept_id')} was approved with proof {want}, but the "
                                     f"brief shows {', '.join(pids) or 'no proof ID'}; carry {want} forward (extra proof may be added)")
                    for pid in pids:
                        desc = re.sub(r"\d{1,2}/\d{1,2}/\d{2,4}|\(.*?\)", "", proofs.get(pid, ""))  # dates and asides are not shown
                        # what is shown: its figures, or the words of its first phrase ("40 on-site reviews" -> 40, review)
                        need = set(re.findall(r"\d+\.\d+|\b\d{2,}\b", desc)) | {w.rstrip("s") for w in content_words(desc.split(",")[0])}
                        script_text = re.sub(r"\[[A-Z]+\d+\]|\b\d+\s*-\s*\d+\s*s\b|\b\d+s\b", "", rec.get("script_or_layout") or "")
                        if pid in proofs and not need & {w.rstrip("s") for w in content_words(script_text)}:  # tags and timings are not proof
                            probs.append(f"briefs {rid}: proof_shown {pid} but the script never shows it; add a beat that "
                                         "shows it, or name the proof the script really shows")
                if isinstance(rec.get("concept_name"), dict):  # the concept's one-line name is ad-facing too
                    rec = dict(rec, concept_name=" ".join(rec["concept_name"].values()))
                texts = {f: rec.get(f) for f in ("angle", "concept_name", "hook", "script_or_layout", "proof_shown", "cta", "hypothesis",
                                                 "single_minded_message")}
                for k, sh in enumerate(rec.get("body") or [], 1):  # scripts: what is said and shown
                    texts[f"shot {k}"] = f"{sh.get('voiceover', '')} {sh.get('on_screen_text', '')}"
                    qids = qids + list(sh.get("quote_ids") or [])
                for field, text in texts.items():
                    if not isinstance(text, str):
                        continue
                    bad = [t for t in TAGLIKE.findall(text) if not TAG_RE.fullmatch(f"[{t}]") or record_of(t) is None]
                    if bad:
                        probs.append(f"{name} {rid} {field}: {', '.join('[' + b + ']' for b in bad)} is not a tag kind or "
                                     "does not exist")
                    miss = product_terms(text, qids)
                    if miss:
                        probs.append(f"{name} {rid} {field}: says {', '.join(miss)} but the customer quotes it uses do not")
                    ow = old_wording(text) if field != "hypothesis" else []
                    if ow:
                        probs.append(f"{name} {rid} {field}: uses the words of {', '.join(ow)}, which are too old for ad "
                                     "wording (report_rules 28); use a recent quote's words or plain wording")
                    fw = fact_words(text) if field != "hypothesis" else []
                    if fw:
                        probs.append(f"{name} {rid} {field}: product wording from {', '.join(fw)} is not an allowed claim; "
                                     "drop it or use an allowed claim word for word")
    return probs


def dropped_qualifiers(hedges, line, quote_text):
    """Qualifiers of a quote ("sometimes", "a bit") missing from a line built on it (report_rules 31)."""
    line = line.lower()
    lw, lc = set(WORD.findall(line)), content_words(line)
    has = lambda h, words, text: h in text if " " in h else h in words
    gone = {}
    # only the sentence the line is built on counts: a "sometimes" elsewhere in the comment is about something else
    for sent in re.split(r"(?<=[.!?])\s+|\n+", quote_text.lower()):
        if lc & content_words(sent):
            for h in hedges:
                if has(h, set(WORD.findall(sent)), sent) and not has(h, lw, line):
                    gone.setdefault(h, sent.strip()[:120])
    # each finding shows the customer's own sentence, so a reader can see whether the qualifier is about this line
    return [f"{h} (customer wrote: \"{s}\")" for h, s in sorted(gone.items())]


def opening_rules(cfg, step):
    """Steps 4-5: every ad opens the way its concept's counted stage says, with words from that stage's quotes;
    a close call gets one extra ad that opens the other way."""
    st = cfg["_state_dir"]
    if step < 4 or not (st / "ad_variants.json").exists() or not (st / "concepts.json").exists():
        return []
    concepts = {c["concept_id"]: c for c in load_json(st / "concepts.json")}
    variants, probs = load_json(st / "ad_variants.json"), []
    quotes = {q["quote_id"]: f"{q.get('quote_verbatim', '')} {q.get('context', '')}"
              for q in load_json(st / "quotes.json")} if (st / "quotes.json").exists() else {}
    for v in variants:
        for q in v.get("hook_quote_ids") or []:
            gone = dropped_qualifiers(cfg.get("hedge_words", []), v.get("hook", ""), quotes.get(q, ""))
            if gone:
                probs.append(f"ad_variants {v['variant_id']}: opening line built on {q} drops its qualifier "
                             f"{', '.join(gone)}; keep it, or say less (report_rules 31)")
        c = concepts.get(v.get("concept_id"))
        if not c or "opening_quote_ids" not in c:
            continue
        test = v.get("changed_element") == "awareness"
        stage = c.get("awareness_test") if test else c.get("awareness")
        pool = set(c.get("test_opening_quote_ids") if test else c.get("opening_quote_ids") or [])
        if v.get("awareness") != stage:
            probs.append(f"ad_variants {v['variant_id']}: stage {v.get('awareness')} but concept {c['concept_id']} "
                         f"{'tests' if test else 'opens at'} {stage}")
        off = [q for q in v.get("hook_quote_ids") or [] if q not in pool]
        if off:
            probs.append(f"ad_variants {v['variant_id']}: opening words from {', '.join(off)}, which do not show the "
                         f"{stage} stage; use the concept's {'test_' if test else ''}opening_quote_ids")
    for c in concepts.values():
        if c.get("awareness_test") and c["concept_id"] in {v.get("concept_id") for v in variants} and not any(
                v.get("concept_id") == c["concept_id"] and v.get("changed_element") == "awareness" for v in variants):
            probs.append(f"concept {c['concept_id']} is a close call: add one ad with changed_element awareness "
                         f"opening at {c['awareness_test']}")
    return probs


def money_figures(cfg, step, report_text):
    """Steps 4-5: every money figure in the report must be one the data or settings actually hold
    (stops a report keeping old spend figures after a script changed them)."""
    st, cur = cfg["_state_dir"], re.escape(cfg.get("currency") or "INR")
    if step < 4:
        return []
    lo, hi = cfg.get("min_spend_cpa_multiplier", [0, 0])
    cpa, budget = float(cfg.get("target_cpa") or 0), float(cfg.get("test_budget") or 0)
    spends = [b.get("min_spend") or 0 for b in load_json(st / "briefs.json")] if (st / "briefs.json").exists() else []
    n_sel = sum(1 for v in load_json(st / "ad_variants.json") if v.get("selected")) if (st / "ad_variants.json").exists() else 0
    ok = {cpa, budget, cpa * lo, cpa * hi, sum(spends), *spends, cpa * hi * n_sel, budget - sum(spends)}
    ok |= {float(x) for x in re.findall(r"\d+(?:\.\d+)?", " ".join(c["claim_text"] for c in load_json(st / "allowed_claims.json")))} \
        if (st / "allowed_claims.json").exists() else set()
    probs = []
    for n, l in enumerate(report_text.splitlines(), 1):
        for m in re.finditer(rf"(?:{cur}|Rs\.?)\s?([\d,]+(?:\.\d+)?)", l):
            val = float(m.group(1).replace(",", ""))
            if val not in ok:
                probs.append(f"report line {n}: {m.group(0)} matches no current figure (spend per ad, total, budget, "
                             "target cost per sale, price); take it from the script output")
    return probs


def carry_forward(cfg, step):
    """Steps 4-5: what the reviewer approved upstream reaches the ads and briefs unchanged:
    claims stay within the concept's, a brief keeps its ad's opening line and its concept's proof,
    and the selected ads fit the budget at the top of the minimum-spend range (report_rules 22)."""
    st = cfg["_state_dir"]
    rd = lambda n: load_json(st / f"{n}.json") if (st / f"{n}.json").exists() else []
    concepts = {c["concept_id"]: c for c in rd("concepts")}
    variants = {v["variant_id"]: v for v in rd("ad_variants")}
    probs = []
    if step >= 4:
        for v in variants.values():
            extra = set(v.get("claim_ids") or []) - set(concepts.get(v.get("concept_id"), {}).get("claim_ids") or [])
            if v.get("concept_id") in concepts and extra:
                probs.append(f"ad_variants {v['variant_id']}: claims {', '.join(sorted(extra))} are not in concept {v['concept_id']}")
        hi = max(cfg.get("min_spend_cpa_multiplier") or [0]) * float(cfg.get("target_cpa") or 0)
        n_sel = sum(1 for v in variants.values() if v.get("selected"))
        if hi and n_sel * hi > float(cfg.get("test_budget") or 0):
            probs.append(f"{n_sel} ads selected but the budget funds {int(float(cfg.get('test_budget') or 0) // hi)} at the "
                         f"top of the spend range ({hi:g} each); select fewer (report_rules 22)")
    if step >= 5:
        for b in rd("briefs"):
            c, v = concepts.get(b.get("concept_id"), {}), variants.get(b.get("variant_id"), {})
            extra = set(b.get("claim_ids") or []) - set(c.get("claim_ids") or [])
            if c and extra:
                probs.append(f"briefs {b['brief_id']}: claims {', '.join(sorted(extra))} are not in concept {b['concept_id']}")
            if v and squash(b.get("hook")) != squash(v.get("hook")):
                probs.append(f"briefs {b['brief_id']}: opening line differs from ad {v['variant_id']}'s; copy it unchanged")
            if v and not v.get("selected"):
                probs.append(f"briefs {b['brief_id']}: ad {v['variant_id']} is not selected")
    return probs


def concept_names(cfg, step):
    """Each concept is named Persona + Angle + Visual proof (report_rules 30): short labels, each about the
    concept's own persona, angle and visual proof, the proof label naming its format."""
    if step != 3:
        return []
    st = cfg["_state_dir"]
    concepts = load_json(st / "concepts.json")
    proofs = {p["proof_id"]: p for p in load_json(st / "proof_inventory.json")}
    insights = {i["insight_id"]: i for i in load_json(st / "insights.json")} if (st / "insights.json").exists() else {}
    most = cfg.get("concept_name_max_words", 6)
    formats = {"demo": ("demo", "video", "film"), "review": ("review", "rating"), "statistic": ("stat", "test", "figure"),
               "before_after": ("before", "after"), "certification": ("certif", "test", "report")}
    stem = lambda t: {w.rstrip("s") for w in content_words(t)}
    probs = []
    for c in concepts:
        cid, n = c["concept_id"], c.get("concept_name") or {}
        pr = proofs.get(c.get("proof_id"), {})
        about = {"persona": c.get("persona_name", ""),
                 "angle": f"{c.get('angle', '')} {insights.get(c.get('insight_id'), {}).get('statement', '')}",
                 "visual_proof": pr.get("description", "")}
        for part, src in about.items():
            label = n.get(part, "")
            if len(label.split()) > most:
                probs.append(f"concepts {cid} concept_name.{part}: '{label}' is over {most} words (settings "
                             "concept_name_max_words); keep the label short")
            if label and not stem(label) & stem(src):
                probs.append(f"concepts {cid} concept_name.{part}: '{label}' shares no word with the concept's own "
                             f"{part.replace('_', ' ')}; name what the concept really uses")
        fmt = formats.get(pr.get("proof_type"), ())
        if fmt and not any(f in n.get("visual_proof", "").lower() for f in fmt):
            probs.append(f"concepts {cid} concept_name.visual_proof: name its format ({pr.get('proof_type')}: use one of "
                         f"{', '.join(fmt)})")
    return probs


def message_and_scripts(cfg, step):
    """Step 5: each brief says one thing (single-minded message holding exactly one of its claims), and each
    script is shootable word for word: 2-3 hooks that are real ad versions, a body that shows the concept's
    visual proof, says its claims word for word, puts customer words on screen only as they were written,
    stays within the length limit and ends on the brief's call to action."""
    st = cfg["_state_dir"]
    if step < 5:
        return []
    rd = lambda n: load_json(st / f"{n}.json") if (st / f"{n}.json").exists() else []
    claims = {c["claim_id"]: c for c in rd("allowed_claims")}
    briefs = {b["brief_id"]: b for b in rd("briefs")}
    variants = {v["variant_id"]: v for v in rd("ad_variants")}
    concepts = {c["concept_id"]: c for c in rd("concepts")}
    quotes = {q["quote_id"]: f"{q.get('quote_verbatim', '')} {q.get('context', '')}" for q in rd("quotes")}
    hedges = cfg.get("hedge_words", [])
    probs, max_words = [], cfg.get("single_minded_max_words", 15)
    for b in briefs.values():
        msg = b.get("single_minded_message") or ""
        held = [i for i in b.get("claim_ids") or [] if i in claims and squash(claims[i]["claim_text"]).lower() in squash(msg).lower()]
        if len(held) != 1:
            probs.append(f"briefs {b['brief_id']}: the single-minded message must hold exactly one of its claims word for word "
                         f"(it holds {len(held)}: {', '.join(held) or 'none'})")
        if len(msg.split()) > max_words or len(re.findall(r"[.!?](?=\s+\S)", msg)) > 0:
            probs.append(f"briefs {b['brief_id']}: the single-minded message must be one sentence of at most {max_words} words")
    scripts = rd("scripts")
    if not scripts:
        return probs + ["missing scripts.json: write one script per film (docs/workflow.md Step 5)"]
    lo, hi = cfg.get("hooks_per_script", [2, 3])
    hook_s, max_s = cfg.get("hook_seconds", 3), cfg.get("script_max_seconds", 30)
    try:
        from check_claims import load_checklist, screen_text
        block, review = load_checklist()
    except Exception:  # noqa: BLE001 - screen is optional if the checklist is missing
        block, review, screen_text = [], [], None
    covered = {}
    for s in scripts:
        sid, c = s["script_id"], concepts.get(s.get("concept_id"), {})
        hooks, body = s.get("hooks") or [], s.get("body") or []
        if not lo <= len(hooks) <= hi:
            probs.append(f"scripts {sid}: {len(hooks)} hooks; write {lo}-{hi} openings for one film body")
        for h in hooks:
            v = variants.get(h.get("variant_id"))
            if not v or v.get("concept_id") != s.get("concept_id"):
                probs.append(f"scripts {sid} {h.get('hook_id')}: must be an ad version of concept {s.get('concept_id')}")
            elif squash(h.get("text")) != squash(v.get("hook")):
                probs.append(f"scripts {sid} {h.get('hook_id')}: text differs from ad version {v['variant_id']}'s opening line")
            if h.get("brief_id"):
                covered.setdefault(h["brief_id"], []).append(sid)
                if briefs.get(h["brief_id"], {}).get("variant_id") != h.get("variant_id"):
                    probs.append(f"scripts {sid} {h.get('hook_id')}: brief {h['brief_id']} is for another ad version")
        t = hook_s
        for sh in body:
            if abs(sh.get("start", 0) - t) > 0.01 or sh.get("end", 0) <= sh.get("start", 0):
                probs.append(f"scripts {sid} shot {sh.get('shot')}: times must run on from {t:g}s without gaps or overlaps")
            t = sh.get("end", t)
            if sh.get("quote_ids"):
                said = squash(sh.get("on_screen_text"))
                if said and not any(said.lower().strip('"') in squash(quotes.get(q, "")).lower() for q in sh["quote_ids"]):
                    probs.append(f"scripts {sid} shot {sh.get('shot')}: on-screen customer words are not exactly in "
                                 f"{', '.join(sh['quote_ids'])}")
                # a line built on a quote keeps its qualifiers ("sometimes uneven" must not become "uneven")
                line = f"{sh.get('voiceover', '')} {sh.get('on_screen_text', '')}"
                for q in sh["quote_ids"]:
                    dropped = dropped_qualifiers(hedges, line, quotes.get(q, ""))
                    if dropped:
                        probs.append(f"scripts {sid} shot {sh.get('shot')}: built on {q} but drops its qualifier "
                                     f"{', '.join(dropped)}; keep it, or say less")
        if t > max_s:
            probs.append(f"scripts {sid}: runs {t:g}s; keep it to {max_s}s")
        if s.get("proof_id") != c.get("proof_id"):
            probs.append(f"scripts {sid}: proof {s.get('proof_id')} but concept {s.get('concept_id')} was approved with {c.get('proof_id')}")
        if not any(sh.get("shows_proof_id") == c.get("proof_id") for sh in body):
            probs.append(f"scripts {sid}: no shot shows the visual proof {c.get('proof_id')}")
        allowed = {i for bid in s.get("brief_ids") or [] for i in briefs.get(bid, {}).get("claim_ids") or []}
        extra = set(s.get("claim_ids") or []) - allowed
        if extra:
            probs.append(f"scripts {sid}: claims {', '.join(sorted(extra))} are not in its briefs")
        spoken = squash(" ".join(f"{sh.get('voiceover', '')} {sh.get('on_screen_text', '')}" for sh in body)).lower()
        unsaid = [i for i in s.get("claim_ids") or [] if i in claims and squash(claims[i]["claim_text"]).lower() not in spoken]
        if unsaid:
            probs.append(f"scripts {sid}: claims {', '.join(unsaid)} are listed but not said word for word")
        for bid in s.get("brief_ids") or []:
            if bid in briefs and squash(briefs[bid].get("cta")).lower() not in squash(
                    f"{body[-1].get('voiceover', '')} {body[-1].get('on_screen_text', '')}" if body else "").lower():
                probs.append(f"scripts {sid}: the last shot must carry brief {bid}'s call to action word for word")
        if screen_text:
            text = " ".join(f"{sh.get('voiceover', '')} {sh.get('on_screen_text', '')}" for sh in body)
            b_hits, r_hits, banned = screen_text(text, list(claims.values()), block, review)
            if b_hits or banned:
                probs.append(f"scripts {sid}: blocked or banned words {', '.join(b_hits + banned)}")
            if r_hits:
                probs.append(f"scripts {sid}: words that need review {', '.join(r_hits)}; rephrase within the claims")
    for bid in briefs:
        if len(covered.get(bid, [])) != 1:
            probs.append(f"briefs {bid}: must be the opening (hook with its brief_id) of exactly one script")
    return probs


def region_claims(cfg, step):
    """Records whose text names the project region while too few of their quotes have a known region."""
    st, region = cfg["_state_dir"], (cfg.get("region") or "").strip()
    if not region or step < 2 or not (st / "quotes.json").exists():
        return []
    terms = cfg.get("region_terms") or [region]
    pat = re.compile(r"\b(" + "|".join(re.escape(t[:max(4, len(t) - 1)]) for t in terms) + r")\w*\b", re.I)
    known = {q["quote_id"]: q.get("region_confidence") in ("confirmed", "inferred") for q in load_json(st / "quotes.json")}
    need, probs = cfg.get("region_claim_min_share", 0.5), []
    for s in range(2, step + 1):
        for name in STEP_OUTPUTS[s]:
            if not (st / f"{name}.json").exists():
                continue
            for rec in load_json(st / f"{name}.json"):
                qids = rec.get("quote_ids") or []
                text = " ".join(v for k, v in rec.items() if isinstance(v, str) and not k.endswith("_id"))
                m = pat.search(text)
                if m and qids:
                    share = sum(known.get(q, False) for q in qids) / len(qids)
                    if share < need:
                        rid = next((v for k, v in rec.items() if k.endswith("_id")), "?")
                        probs.append(f"{name} {rid}: says {m.group(0)!r} but only {share:.0%} of its quotes have a known "
                                     f"region (needs {need:.0%}); drop the region word or cite region-known quotes")
    return probs


def precheck(project, step):
    cfg = load_config(project=project)
    proj = ["--project", cfg["_project_name"]]
    st = cfg["_state_dir"]
    probs = []
    names = [n for s, outs in STEP_OUTPUTS.items() if s <= step for n in outs]
    code, out = script("validate_state.py", *proj, *names)
    if code != 0:
        probs += ["schema: " + l.strip() for l in out.splitlines()[1:11]] or ["schema: " + out]
    outs = [str(st / f"{n}.json") for n in STEP_OUTPUTS[step] if (st / f"{n}.json").exists()]
    report = st / f"step{step}_report.md"
    code, out = script("check_tags.py", *proj, *outs, *([str(report)] if report.exists() else []))
    if code != 0:
        probs += ["tags: " + l.strip() for l in out.splitlines() if l.strip().startswith("-")][:15] or ["tags: " + out]
    key = {1: "step1b"}.get(step, f"step{step}")
    status = load_json(st / "run_status.json").get("steps", {}) if (st / "run_status.json").exists() else {}
    if not report.exists():
        probs.append(f"missing {report.name}")
    elif status.get(key) == "done":
        print(f"note: {key} is approved; its report is the record of what was approved and is not re-checked for wording")
    else:
        probs += report_wording(report.read_text(encoding="utf-8"), item_texts(cfg))
        probs += report_picks(cfg, report.read_text(encoding="utf-8"))
        probs += faithful_wording(cfg, step, report.read_text(encoding="utf-8"))
        probs += money_figures(cfg, step, report.read_text(encoding="utf-8"))
    if not any(p.startswith("schema:") for p in probs):
        probs += region_claims(cfg, step)
        probs += opening_rules(cfg, step)
        probs += carry_forward(cfg, step)
        probs += concept_names(cfg, step)
        probs += message_and_scripts(cfg, step)
    if not probs:  # script re-runs only make sense on schema-valid files
        probs += step_scripts(cfg, step, proj)
    if not probs and status.get(key) != "done":  # approved steps keep the page the reviewer approved
        probs += readable_page(cfg, proj, step)
    return probs


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--project")
    ap.add_argument("--step", type=int, required=True, choices=sorted(STEP_OUTPUTS))
    a = ap.parse_args(argv)
    try:
        probs = precheck(a.project, a.step)
    except (WorkflowError, FileNotFoundError, json.JSONDecodeError) as e:
        print(f"FAIL: {e}")
        return 1
    if probs:
        print(f"FAIL: {len(probs)} problem(s) in step {a.step}; fix all, then run precheck again")
        for p in probs:
            print(f"  - {p}")
        return 1
    print(f"PASS: step {a.step} precheck")
    return 0


if __name__ == "__main__":
    sys.exit(main())
