"""Tests for scripts/. Run from the repo root: python -m unittest discover -s tests -v

Fixtures are synthetic (tests/fixtures/). The quote CSV plants one of each edge case:
Q003/Q005 over the thread cap, Q008 exact duplicate, Q018 near duplicate, Q009 insights-only age,
Q013 stale, Q015 off region, Q016 misquote, Q017 no saved source, Q004/Q011/Q013 no location.
"""
import contextlib
import os
import copy
import io
import json
import shutil
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
os.environ["CREATIVE_PROJECT"] = "demo-serum"  # test project; never the live one

import check_claims  # noqa: E402
import check_concepts  # noqa: E402
import budget_gate  # noqa: E402
import check_report  # noqa: E402
import check_tags  # noqa: E402
import competitor_winners  # noqa: E402
import ingest_quotes  # noqa: E402
import lib  # noqa: E402
import name_ads  # noqa: E402
import record_approval  # noqa: E402
import report_section  # noqa: E402
import score_insights  # noqa: E402
import spot_check  # noqa: E402
import validate_state  # noqa: E402
import verify_quotes  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
CSV = FIX / "face_serum_quotes_test.csv"
TODAY = date(2026, 12, 11)
CFG = lib.load_config(ROOT)


def quiet(fn, *args):
    """Run a script main() without printing; return (exit_code, output)."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = fn(*args)
    return code, buf.getvalue()


def build_quotes():
    quotes, errs = ingest_quotes.build(lib.read_csv(CSV), CFG, TODAY)
    assert not errs, errs
    return quotes


def verified_quotes():
    quotes = build_quotes()
    verify_quotes.verify(quotes, lib.read_csv(FIX / "sources" / "index.csv"), FIX / "sources")
    return quotes


def by_id(records, key="quote_id"):
    return {r[key]: r for r in records}


class TestLib(unittest.TestCase):
    def test_per_project_dirs(self):
        self.assertEqual(CFG["_state_dir"], ROOT / "state" / "demo-serum")
        self.assertEqual(CFG["_raw_dir"], ROOT / "raw" / "demo-serum")
        self.assertEqual(lib.project_dirs(root=ROOT)[0], "demo-serum")

    def test_config_merges_project_over_settings(self):
        self.assertEqual(CFG["brand"], "Demo Serum Co")
        self.assertEqual(CFG["insight_thresholds"]["make_ads"], 18)
        self.assertEqual(lib.brand_code(CFG), "DSC")

    def test_age_band_boundaries(self):
        self.assertEqual(lib.age_band(date(2025, 12, 12), TODAY, CFG), "hooks_ok")      # 11 months
        self.assertEqual(lib.age_band(date(2025, 12, 11), TODAY, CFG), "insights_only")  # 12 months
        self.assertEqual(lib.age_band(date(2024, 12, 12), TODAY, CFG), "insights_only")  # 23 months
        self.assertEqual(lib.age_band(date(2024, 12, 11), TODAY, CFG), "stale")          # 24 months
        self.assertEqual(lib.age_band(None, TODAY, CFG), "unknown")
        with self.assertRaises(lib.WorkflowError):
            lib.age_band(date(2027, 1, 1), TODAY, CFG)

    def test_normalize_text_ignores_case_punctuation_and_curly_quotes(self):
        self.assertEqual(lib.normalize_text("I’m  NOT sure!!"), lib.normalize_text("i'm not sure"))

    def test_validate_reports_pattern_enum_and_required(self):
        schema = lib.load_schema("quotes", ROOT)
        q = build_quotes()[0]
        self.assertEqual(lib.validate([q], schema), [])
        bad = dict(q, quote_id="Q1", ingredients=["feeling"])
        del bad["flags"]
        errs = " ".join(lib.validate([bad], schema))
        self.assertIn("does not match", errs)
        self.assertIn("not in", errs)
        self.assertIn("missing required field 'flags'", errs)

    def test_step_outputs_match_agents(self):
        self.assertEqual(lib.STEP_OUTPUTS[1], ["source_plan", "quotes", "competitors"])
        self.assertEqual(lib.STEP_OUTPUTS[4], ["ad_variants"])

    def test_tags(self):
        self.assertEqual(lib.tags_in("a [Q001] b [T01] [C123] [S02] [ASSUMPTION] [X1]"),
                         ["Q001", "T01", "C123", "S02", "ASSUMPTION"])


class TestIngestQuotes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.q = by_id(build_quotes())

    def test_ids_and_count(self):
        self.assertEqual(len(self.q), 18)
        self.assertEqual(list(self.q)[:3], ["Q001", "Q002", "Q003"])

    def test_schema_valid(self):
        self.assertEqual(lib.validate(list(self.q.values()), lib.load_schema("quotes", ROOT)), [])

    def test_age_bands(self):
        self.assertEqual(self.q["Q001"]["age_band"], "hooks_ok")
        self.assertEqual(self.q["Q009"]["age_band"], "insights_only")
        self.assertEqual(self.q["Q013"]["age_band"], "stale")
        self.assertIn("stale", self.q["Q013"]["flags"])

    def test_duplicates_exact_and_near(self):
        self.assertIn("duplicate", self.q["Q008"]["flags"])  # same as Q006 after normalization
        self.assertIn("duplicate", self.q["Q018"]["flags"])  # "looks" vs "looked"
        self.assertNotIn("duplicate", self.q["Q006"]["flags"])
        self.assertNotIn("duplicate", self.q["Q001"]["flags"])

    def test_thread_cap_keeps_highest_intensity(self):
        capped = sorted(k for k, v in self.q.items() if "over_thread_cap" in v["flags"])
        # amazon thread has 5 non-duplicate quotes, cap 3: Q002(3), Q001(2), Q004(2) kept
        # reddit thread test01 has 4 quotes: Q013(1) loses the tie to Q011(1) on ID order
        self.assertEqual(capped, ["Q003", "Q005", "Q013"])

    def test_multi_ingredient_and_author_hash(self):
        self.assertEqual(self.q["Q004"]["ingredients"], ["objection", "belief"])
        self.assertEqual(self.q["Q006"]["author_hash"], self.q["Q007"]["author_hash"])
        self.assertIsNone(self.q["Q001"]["author_hash"])
        self.assertNotIn("nykaa_user_1", json.dumps(list(self.q.values())))

    def test_region(self):
        self.assertIn("off_region", self.q["Q015"]["flags"])
        self.assertEqual(self.q["Q004"]["region_confidence"], "unknown")
        self.assertIsNone(self.q["Q004"]["city"])
        self.assertEqual(self.q["Q003"]["region_confidence"], "inferred")

    def test_bad_rows_fail_fast_and_write_nothing(self):
        rows = lib.read_csv(FIX / "face_serum_bad_rows.csv")
        quotes, errs = ingest_quotes.build(rows, CFG, TODAY)
        self.assertIsNone(quotes)
        joined = " ".join(errs)
        for expected in ["row 2: missing platform", "row 3: ingredient", "row 4:", "row 5: intensity 9",
                         "row 6: region_confidence confirmed but no city/state"]:
            self.assertIn(expected, joined)
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "quotes.json"
            code, _ = quiet(ingest_quotes.main, [str(FIX / "face_serum_bad_rows.csv"), "--out", str(out),
                                                 "--today", TODAY.isoformat()])
            self.assertEqual(code, 1)
            self.assertFalse(out.exists())

    def test_language_and_gloss(self):
        rows = lib.read_csv(CSV)[:2]
        rows[0] = dict(rows[0], language="hi", gloss_en="My skin looked dull by 4pm.")
        rows[1] = dict(rows[1], language="ta")
        quotes, errs = ingest_quotes.build(rows, CFG, TODAY)
        self.assertEqual(errs, ["row 3: non-English quote needs gloss_en"])
        quotes, errs = ingest_quotes.build(rows[:1], CFG, TODAY)
        self.assertEqual((quotes[0]["language"], quotes[0]["gloss_en"]), ("hi", "My skin looked dull by 4pm."))

    def test_main_writes_file_and_prints_summary_only(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "quotes.json"
            code, text = quiet(ingest_quotes.main, [str(CSV), "--out", str(out), "--today", TODAY.isoformat()])
            self.assertEqual(code, 0)
            self.assertEqual(len(json.loads(out.read_text(encoding="utf-8"))), 18)
            self.assertIn("18 total", text)
            self.assertNotIn("Pigmentation on my cheeks", text)  # summaries, never whole files


class TestVerifyQuotes(unittest.TestCase):
    def test_verify_flags_misquote_missing_source_and_near_duplicate(self):
        q = by_id(verified_quotes())
        unverified = sorted(k for k, v in q.items() if not v["verified"])
        self.assertEqual(unverified, ["Q016", "Q017", "Q018"])
        self.assertIn("unverified", q["Q016"]["flags"])
        self.assertTrue(q["Q009"]["verified"])  # stored with the source's own curly apostrophe

    def test_main_passes_under_limit_and_fails_over_it(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            qpath = d / "quotes.json"
            lib.write_json(qpath, build_quotes())
            code, text = quiet(verify_quotes.main, ["--quotes", str(qpath), "--index", str(FIX / "sources" / "index.csv")])
            self.assertEqual(code, 0, text)  # 3/18 = 17% <= 20%
            src = d / "sources"
            shutil.copytree(FIX / "sources", src)
            (src / "index.csv").write_text("url,file\nhttps://www.youtube.com/watch?v=TESTVIDEO01,youtube_1.txt\n",
                                           encoding="utf-8")
            lib.write_json(qpath, build_quotes())
            code, text = quiet(verify_quotes.main, ["--quotes", str(qpath), "--index", str(src / "index.csv")])
            self.assertEqual(code, 1)
            self.assertIn("above limit", text)


class TestSpotCheck(unittest.TestCase):
    def test_sample_size_and_repeatable(self):
        quotes = build_quotes()
        s1 = spot_check.sample(quotes, CFG["spot_check_sample_rate"], 7)
        self.assertEqual(len(s1), 2)  # ceil(16 non-duplicates * 0.10)
        self.assertEqual(s1, spot_check.sample(quotes, CFG["spot_check_sample_rate"], 7))
        self.assertNotIn("Q008", s1)

    def test_score(self):
        ids = ["Q001", "Q002", "Q003", "Q004", "Q005"]
        self.assertEqual(spot_check.score(ids, ["Q001"], 0.20), (0.2, True))
        self.assertFalse(spot_check.score(ids, ["Q001", "Q002"], 0.20)[1])
        with self.assertRaises(lib.WorkflowError):
            spot_check.score(ids, ["Q999"], 0.20)


CITES = {"purchase_relevance": ["Q001"], "product_fit": ["T01"], "differentiation": ["C001"]}


STATEMENT = "We believe busy women want even skin, but serums fail them, because results take months."


def insight(iid, quote_ids, judged=(3, 3, 3), cites=CITES, counter=()):
    pr, pf, df = judged
    return {"insight_id": iid, "statement": STATEMENT, "tension": "desire_vs_failed_attempt", "quote_ids": quote_ids, "source_types": [],
            "score": 0, "score_breakdown": {"purchase_relevance": pr, "product_fit": pf, "differentiation": df},
            "score_citations": cites, "decision": "park", "status": "untested",
            "source_tags": [f"[{quote_ids[0]}]"], "counter_quote_ids": list(counter),
            "counter_note": "Searched objection and belief quotes for the opposite view.",
            "alternative_explanations": [f"They may be describing price, not the result. [{quote_ids[0]}]"],
            "to_confirm": "A poll of buyers who switched products."}


class TestScoreInsights(unittest.TestCase):
    def setUp(self):
        self.quotes = verified_quotes()

    def test_rubric_thresholds_and_source_types(self):
        ins = [insight("I01", ["Q001", "Q006", "Q010"], (4, 4, 4)),  # 3 users -> freq 2; avg 2.33 -> int 4; 18
               insight("I02", ["Q001", "Q006"], (3, 3, 2)),          # freq 1; avg 2.5 -> int 4; 13
               insight("I03", ["Q001", "Q006"], (3, 3, 1)),          # 12
               insight("I04", ["Q001", "Q002", "Q004"], (5, 5, 5)),  # amazon only
               insight("I05", ["Q001", "Q006", "Q010"], (5, 1, 5))]  # product fit 1
        self.assertEqual(score_insights.score(ins, self.quotes, CFG), [])
        d = by_id(ins, "insight_id")
        self.assertEqual(d["I01"]["score_breakdown"]["frequency"], 2)
        self.assertEqual(d["I01"]["score_breakdown"]["intensity"], 4)
        self.assertEqual(set(d["I01"]["score_breakdown"]), {"frequency", "intensity", "purchase_relevance",
                                                            "product_fit", "differentiation"})
        self.assertEqual((d["I01"]["score"], d["I01"]["decision"]), (18, "make_ads"))
        self.assertEqual(d["I01"]["source_types"], ["amazon", "nykaa", "reddit"])
        self.assertEqual((d["I02"]["score"], d["I02"]["decision"]), (13, "test_one_concept"))
        self.assertEqual((d["I03"]["score"], d["I03"]["decision"]), (12, "park"))
        self.assertIn("need 2", d["I04"]["evidence"]["park_reason"])
        self.assertEqual(d["I05"]["decision"], "park")
        self.assertIn("product fit", d["I05"]["evidence"]["park_reason"])
        self.assertEqual(lib.validate(ins, lib.load_schema("insights", ROOT)), [])

    def test_excluded_quotes_do_not_count(self):
        ins = [insight("I01", ["Q001", "Q008", "Q016", "Q013"], (5, 5, 5))]
        score_insights.score(ins, self.quotes, CFG)
        ev = ins[0]["evidence"]
        self.assertEqual(ev["usable_quotes"], 1)
        self.assertEqual(ev["excluded_quote_ids"], ["Q008", "Q016", "Q013"])
        self.assertEqual(ev["age_bands"], {"hooks_ok": 1})
        self.assertEqual(ins[0]["decision"], "park")  # one source type left

    def test_same_user_counts_once(self):
        ins = [insight("I01", ["Q006", "Q007", "Q001"])]
        score_insights.score(ins, self.quotes, CFG)
        self.assertEqual(ins[0]["evidence"]["unique_users"], 2)
        self.assertEqual(ins[0]["evidence"]["usable_quotes"], 3)

    def test_old_quotes_need_a_recent_one(self):
        quotes = [dict(q) for q in self.quotes]
        for q in quotes:
            if q["quote_id"] in ("Q001", "Q006"):
                q["age_band"] = "stale"
        only_old = [insight("I01", ["Q001", "Q006"], (5, 5, 5))]
        score_insights.score(only_old, quotes, CFG)
        self.assertEqual(only_old[0]["decision"], "park")
        self.assertIn("needs fresh evidence", only_old[0]["evidence"]["park_reason"])
        with_recent = [insight("I02", ["Q001", "Q006", "Q010"], (5, 5, 5))]
        score_insights.score(with_recent, quotes, CFG)
        self.assertEqual(with_recent[0]["evidence"]["usable_quotes"], 3)  # old ones count alongside a recent one

    def test_statement_template_enforced(self):
        bad = insight("I01", ["Q001"])
        bad["statement"] = "People hate dull skin."
        errs = score_insights.score([bad], self.quotes, CFG)
        self.assertIn("We believe", errs[0])

    def test_unknown_quote_bad_score_and_uncited_fail(self):
        bad = insight("I02", ["Q001"])
        bad["score_breakdown"]["purchase_relevance"] = "high"
        uncited = insight("I03", ["Q001"], cites={"purchase_relevance": ["Q001"], "product_fit": ["T01"]})
        extra = insight("I04", ["Q001"])
        extra["score_breakdown"]["vibes"] = 5
        errs = score_insights.score([insight("I01", ["Q999"]), bad, uncited, extra], self.quotes, CFG)
        self.assertEqual(len(errs), 4)
        self.assertIn("uncited ['differentiation']", errs[2])


class TestCompetitorWinners(unittest.TestCase):
    def test_winner_boundary(self):
        recs = [{"competitor_id": "C001", "first_seen": "2026-01-01", "last_seen": "2026-03-02"},  # 60 days
                {"competitor_id": "C002", "first_seen": "2026-01-01", "last_seen": "2026-03-01"},  # 59 days
                {"competitor_id": "C003", "first_seen": "2026-03-01", "last_seen": "2026-01-01"}]
        errs = competitor_winners.compute(recs, CFG["competitor_winner_min_days"])
        self.assertEqual((recs[0]["days_live"], recs[0]["is_winner"]), (60, True))
        self.assertEqual((recs[1]["days_live"], recs[1]["is_winner"]), (59, False))
        self.assertEqual(len(errs), 1)


PERSONA_QUOTES = ["Q001", "Q002", "Q004", "Q006", "Q007"]


def concept(cid, persona="P01", insight_id="I01", proof="PR01", quotes=PERSONA_QUOTES):
    return {"concept_id": cid, "persona_id": persona, "persona_name": "n", "concept_name": {"persona": "n", "angle": "a", "visual_proof": "demo video"}, "persona_quote_ids": quotes,
            "insight_id": insight_id, "angle": "a", "proof_id": proof, "claim_ids": [], "awareness": "PA",
            "asci_check": "pass", "status": "untested", "source_tags": ["[Q001]"]}


class TestCheckConcepts(unittest.TestCase):
    def setUp(self):
        self.quotes = verified_quotes()
        self.insights = [{"insight_id": "I01", "decision": "make_ads"}, {"insight_id": "I02", "decision": "park"}]
        self.proofs = [{"proof_id": "PR01", "proof_type": "demo", "available": True, "cold_start_allowed": True},
                       {"proof_id": "PR02", "proof_type": "review", "available": True, "cold_start_allowed": False}]

    def run_check(self, concepts, cfg=CFG):
        return check_concepts.check(concepts, self.quotes, self.insights, self.proofs, cfg)

    def test_clean_set_passes(self):
        errs, warns = self.run_check([concept("CN01"), concept("CN02"), concept("CN03", persona="P02")])
        self.assertEqual(errs, [])
        self.assertEqual(warns, [])

    def test_persona_needs_enough_usable_quotes(self):
        errs, _ = self.run_check([concept("CN01", quotes=["Q001", "Q002", "Q003", "Q008", "Q016"])])
        self.assertTrue(any("has 2 usable quotes, needs 5" in e for e in errs), errs)

    def test_concepts_per_persona_cap_and_range_warning(self):
        errs, warns = self.run_check([concept("CN01"), concept("CN02"), concept("CN03")])
        self.assertTrue(any("3 concepts, max 2" in e for e in errs))
        _, warns = self.run_check([concept("CN01")])
        self.assertTrue(warns)

    def test_cold_start_blocks_review_proof_and_parked_insight(self):
        errs, _ = self.run_check([concept("CN01", proof="PR02", insight_id="I02")])
        self.assertTrue(any("cold start blocks review" in e for e in errs))
        self.assertTrue(any("is parked" in e for e in errs))
        warm = dict(CFG, cold_start=False)
        errs, _ = self.run_check([concept("CN01", proof="PR02")], warm)
        self.assertEqual(errs, [])


CLAIMS = [{"claim_id": "AC01", "claim_text": "Helps skin look brighter", "claim_type": "cosmetic",
           "substantiation_fact_ids": ["T01"], "asci_status": "pass",
           "banned_variants": ["removes dark spots", "erases pigmentation"]},
          {"claim_id": "AC02", "claim_text": "Reduces pigmentation", "claim_type": "cosmetic",
           "substantiation_fact_ids": ["T02"], "asci_status": "blocked"}]


def variant(vid="V001", hook="Dull by 4pm? See the texture sink in.", claims=("AC01",), aw="PA", fmt="DEMO"):
    return {"variant_id": vid, "concept_id": "CN01", "ad_name": "", "awareness": aw, "format": fmt,
            "hook": hook, "hook_quote_ids": ["Q001"], "changed_element": "none", "claim_ids": list(claims),
            "claim_check": "pass", "status": "untested", "source_tags": ["[Q001]"]}


def brief(bid="B001", vid="V001", script="Apply 2 drops. Skin looks brighter.", hook="Dull by 4pm?"):
    return {"brief_id": bid, "ad_name": "", "variant_id": vid, "concept_id": "CN01", "hypothesis": "h",
            "success_metric": {"metric": "CPA", "target": 500, "currency": "INR"}, "min_spend": 0,
            "hook": hook, "script_or_layout": script, "proof_shown": "PR01", "claim_ids": ["AC01"],
            "cta": "Shop now", "single_minded_message": "A lightweight liquid blush for every day.", "landing_page_section_ids": ["LP01"], "asci_check": "pass",
            "status": "untested", "source_tags": ["[Q001]"]}


class TestCheckClaims(unittest.TestCase):
    def setUp(self):
        self.block, self.review = check_claims.load_checklist()

    def run_check(self, variants, briefs=()):
        briefs = list(briefs)
        check_claims.run(variants, briefs, CLAIMS, self.block, self.review)
        return variants, briefs

    def test_clean_passes(self):
        v, b = self.run_check([variant()], [brief()])
        self.assertEqual(v[0]["claim_check"], "pass")
        self.assertEqual((b[0]["claim_check"], b[0]["asci_check"]), ("pass", "pass"))

    def test_block_terms_banned_wording_and_blocked_claim(self):
        v, _ = self.run_check([variant("V001", hook="This serum will cure your pigmentation"),
                               variant("V002", hook="It removes dark spots"),
                               variant("V003", claims=("AC02",)),
                               variant("V004", claims=("AC99",))])
        self.assertEqual([x["claim_check"] for x in v], ["fail"] * 4)

    def test_word_boundaries(self):
        b, r, _ = check_claims.screen_text("Healthy-looking skin, retreat from dullness", CLAIMS, self.block, self.review)
        self.assertEqual((b, r), ([], []))
        b, _, _ = check_claims.screen_text("100% results", CLAIMS, self.block, self.review)
        self.assertEqual(b, ["100%"])

    def test_review_terms_mark_brief_needs_review(self):
        _, b = self.run_check([], [brief(script="Dermatologist approved texture.")])
        self.assertEqual(b[0]["asci_check"], "needs_review")
        v, _ = self.run_check([variant(hook="Clinically proven glow")])
        self.assertEqual(v[0]["claim_check"], "fail")


class TestHookRules(unittest.TestCase):
    def setUp(self):
        self.quotes = verified_quotes()
        self.block, self.review = check_claims.load_checklist()

    def run_check(self, variants):
        check_claims.run(variants, [], CLAIMS, self.block, self.review, self.quotes, CFG["real_quote_formats"])
        return variants

    def test_hooks_need_usable_cited_quotes(self):
        v = variant()
        v2 = variant("V002")
        v2["hook_quote_ids"] = []
        v3 = variant("V003")
        v3["hook_quote_ids"] = ["Q016"]  # unverified misquote
        out = self.run_check([v, v2, v3])
        self.assertEqual([x["claim_check"] for x in out], ["pass", "fail", "fail"])

    def test_wording_check_for_older_quotes(self):
        v = variant()
        v["hook_quote_ids"] = ["Q009"]  # 16 months old
        self.assertTrue(self.run_check([v])[0]["wording_check"])

    def test_real_quote_formats_need_verbatim_hook(self):
        fake = variant(fmt="UGC", hook="I glow every day now")
        real = variant("V002", fmt="UGC", hook="every single day, no matter what I used")
        out = self.run_check([fake, real])
        self.assertEqual([x["claim_check"] for x in out], ["fail", "pass"])


class TestBudgetGate(unittest.TestCase):
    def test_budget(self):
        self.assertEqual(budget_gate.budget(CFG), (1000, 1500, 5, 3))
        self.assertEqual(quiet(budget_gate.main, ["--count", "5"])[0], 0)
        self.assertEqual(quiet(budget_gate.main, ["--count", "6"])[0], 1)


class TestNameAds(unittest.TestCase):
    def test_names_budget_and_briefs(self):
        vs = [variant("V001"), variant("V002", fmt="UGC", aw="SA")]
        self.assertEqual(name_ads.name_variants(vs, CFG), [])
        self.assertEqual([v["ad_name"] for v in vs], ["DSC_PA_DEMO_CN01_V001", "DSC_SA_UGC_CN01_V002"])
        self.assertEqual(name_ads.budget(CFG), (1000, 1500, 5))
        bs = [brief()]
        self.assertEqual(name_ads.apply_briefs(bs, vs, CFG), [])
        self.assertEqual((bs[0]["ad_name"], bs[0]["min_spend"]), ("DSC_PA_DEMO_CN01_V001", 1500))  # budget covers every brief at the top of the range (report_rules 22)
        self.assertEqual(lib.validate(vs, lib.load_schema("ad_variants", ROOT)), [])
        self.assertEqual(lib.validate(bs, lib.load_schema("briefs", ROOT)), [])

    def test_bad_codes_and_duplicates(self):
        errs = name_ads.name_variants([variant("V001", aw="XX"), variant("V002", fmt="GIF"),
                                       variant("V003"), variant("V003")], CFG)
        self.assertEqual(len(errs), 3)

    def test_brand_code_override(self):
        cfg = dict(CFG, brand_code="nax")
        vs = [variant()]
        name_ads.name_variants(vs, cfg)
        self.assertTrue(vs[0]["ad_name"].startswith("NAX_"))


GOOD_REPORT = """# Step 1 report
## What I did
- Ingested 18 quotes from 5 platforms [Q001]
## Key results
| id | note |
|----|------|
| Q006 | strongest pain [Q006] |
## Assumptions
- Nykaa reviewers are Indian buyers [ASSUMPTION]
## Gaps and risks
- Instagram source not saved, Q017 unverified [Q017]
## Decisions needed
None
## Notes for the next agent
- Use Q002 for outcome hooks [Q002]
"""


class TestCheckReport(unittest.TestCase):
    def test_good_report(self):
        self.assertEqual(check_report.check(GOOD_REPORT), [])

    def test_untagged_line_fails(self):
        errs = check_report.check(GOOD_REPORT.replace("strongest pain [Q006]", "strongest pain"))
        self.assertTrue(any("untagged" in e for e in errs))

    def test_sections_order_and_missing(self):
        self.assertTrue(check_report.check(GOOD_REPORT.replace("## Decisions needed\nNone\n", "")))
        swapped = GOOD_REPORT.replace("## What I did", "## TEMP").replace("## Key results", "## What I did") \
                             .replace("## TEMP", "## Key results")
        self.assertTrue(check_report.check(swapped))

    def test_process_tag_only_under_what_i_did(self):
        ok = GOOD_REPORT.replace("- Ingested 18 quotes from 5 platforms [Q001]",
                                 "- Split the page into 14 sections [PROCESS]")
        self.assertEqual(check_report.check(ok), [])
        bad = GOOD_REPORT.replace("strongest pain [Q006]", "strongest pain [PROCESS]")
        self.assertTrue(any("only allowed under What I did" in e for e in check_report.check(bad)))

    def test_assumption_must_be_listed(self):
        text = GOOD_REPORT.replace("- Nykaa reviewers are Indian buyers [ASSUMPTION]", "None") \
                          .replace("strongest pain [Q006]", "strongest pain [ASSUMPTION]")
        self.assertTrue(any("none listed under Assumptions" in e for e in check_report.check(text)))


class TestReportSection(unittest.TestCase):
    def test_section_and_verify_summary(self):
        self.assertEqual(report_section.section(GOOD_REPORT, "Decisions needed"), "None")
        self.assertIn("Q017", report_section.section(GOOD_REPORT, "gaps and risks"))
        self.assertIsNone(report_section.section(GOOD_REPORT, "Nope"))
        ok = "| schemas | PASS | - |\n| tags | PASS | - |\nOverall: PASS\n"
        bad = "| schemas | PASS | - |\n| tags | FAIL | I02 |\nOverall: FAIL\n"
        self.assertTrue(report_section.verify_summary(ok)[1])
        lines, passed = report_section.verify_summary(bad)
        self.assertFalse(passed)
        self.assertIn("| tags | FAIL | I02 |", lines)


class TestCheckTags(unittest.TestCase):
    def test_md_and_json(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "step1_report.md").write_text(GOOD_REPORT, encoding="utf-8")
            (d / "notes.md").write_text("- fine [T01]\n- not tagged\n", encoding="utf-8")
            lib.write_json(d / "insights.json", [{"source_tags": ["[Q001]"]}, {"source_tags": []},
                                                 {"source_tags": ["Q001"]}])
            lib.write_json(d / "quotes.json", [{"quote_id": "Q001"}])
            self.assertEqual(check_tags.check_file(d / "step1_report.md"), [])
            self.assertEqual(len(check_tags.check_file(d / "notes.md")), 1)
            self.assertEqual(len(check_tags.check_file(d / "insights.json")), 2)
            self.assertEqual(check_tags.check_file(d / "quotes.json"), [])
            self.assertEqual(quiet(check_tags.main, [str(d / "notes.md")])[0], 1)


class TestValidateState(unittest.TestCase):
    def make_root(self, files):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d)
        shutil.copytree(ROOT / "schemas", d / "schemas")
        for name, data in files.items():
            lib.write_json(d / "state" / "p1" / f"{name}.json", data)
        return d

    def test_valid_files_and_reference_check(self):
        quotes = verified_quotes()
        ins = [insight("I01", ["Q001", "Q006"])]
        score_insights.score(ins, quotes, CFG)
        root = self.make_root({"quotes": quotes, "insights": ins})
        loaded, errs = validate_state.run(["quotes", "insights"], root / "state" / "p1", root)
        self.assertEqual(errs, [])
        bad = copy.deepcopy(ins)
        bad[0]["quote_ids"].append("Q777")
        root = self.make_root({"quotes": quotes, "insights": bad})
        _, errs = validate_state.run(["quotes", "insights"], root / "state" / "p1", root)
        self.assertTrue(any("unknown id Q777" in e for e in errs), errs)

    def test_missing_file_and_duplicate_ids(self):
        quotes = build_quotes()
        quotes[1]["quote_id"] = "Q001"
        root = self.make_root({"quotes": quotes})
        _, errs = validate_state.run(["quotes", "insights"], root / "state" / "p1", root)
        self.assertTrue(any("duplicate id Q001" in e for e in errs))
        self.assertTrue(any("insights.json is missing" in e for e in errs))

    def test_step_gate_fails_on_empty_state(self):
        code, text = quiet(validate_state.main, ["--step", "1"])
        if not (ROOT / "state" / "demo-serum" / "truth_sheet.json").exists():
            self.assertEqual(code, 1)
            self.assertIn("truth_sheet.json is missing", text)


class TestRecordApproval(unittest.TestCase):
    def setUp(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d)
        self.dir = d / "state"
        self.t = record_approval.Tracker(dict(CFG, _state_dir=self.dir, _raw_dir=d / "raw"))
        self.t.init()

    def test_init_and_no_double_init(self):
        st = self.t.load_status()
        self.assertEqual(st["current_step"], "step0")
        self.assertEqual(set(st["steps"].values()), {"not_started"})
        self.assertTrue((self.dir.parent / "raw").exists())
        with self.assertRaises(lib.WorkflowError):
            self.t.init()

    def test_approve_moves_to_next_step_and_show_reads_file(self):
        lib.write_json(self.dir / "insights.json", [{"insight_id": "I01", "decision": "make_ads"},
                                                    {"insight_id": "I02", "decision": "test_one_concept"},
                                                    {"insight_id": "I03", "decision": "park"}])
        with self.assertRaises(lib.WorkflowError):  # step2 not awaiting approval yet
            self.t.approve("insights", ["I01"])
        self.t.set("step2", "awaiting_approval")
        with self.assertRaises(lib.WorkflowError):  # parked insight is not a candidate
            self.t.approve("insights", ["I03"])
        rec = self.t.approve("insights", ["I01"], "go")
        self.assertEqual((rec["approved_ids"], rec["rejected_ids"]), (["I01"], ["I02"]))
        st = self.t.load_status()
        self.assertEqual((st["steps"]["step2"], st["current_step"]), ("done", "step3"))
        self.assertEqual(self.t.show("insights"), ["I01"])
        self.assertIsNone(self.t.show("concepts"))
        self.assertEqual(lib.validate(self.t.approvals(), lib.load_schema("approvals", ROOT)), [])

    def test_all_and_spot_check(self):
        lib.write_json(self.dir / "spot_check.json", {"sample": ["Q001", "Q002", "Q003", "Q004", "Q005"],
                                                      "seed": 7, "errors": None, "passed": None})
        self.t.set("step1b", "awaiting_approval")
        rec = self.t.approve("spot_check", ["Q001", "Q002", "Q003"])  # 2 of 5 wrong = 40%
        self.assertEqual(rec["result"], "failed")
        self.assertIsNone(self.t.show("spot_check"))
        self.assertEqual(self.t.load_status()["steps"]["step1b"], "awaiting_approval")
        rec = self.t.approve("spot_check", ["all"])
        self.assertEqual(rec["result"], "approved")
        self.assertTrue(lib.load_json(self.dir / "spot_check.json")["passed"])
        self.assertEqual(self.t.load_status()["current_step"], "step2")

    def test_retries_up_to_setting_then_failed(self):
        limit = self.t.cfg.get("verifier_max_retries", 1)
        for _ in range(limit):
            self.assertTrue(self.t.retry("step2"))
        self.assertFalse(self.t.retry("step2"))
        st = self.t.load_status()
        self.assertEqual((st["steps"]["step2"], st["current_step"]), ("verifier_failed", "step2"))

    def test_set_done_advances(self):
        self.t.set("step0", "running")
        st = self.t.set("step0", "done")
        self.assertEqual(st["current_step"], "step1a")
        with self.assertRaises(lib.WorkflowError):
            self.t.set("step9", "done")


if __name__ == "__main__":
    unittest.main()


class TestConceptNames(unittest.TestCase):
    def run_names(self, name, proof_type="demo"):
        import precheck
        with tempfile.TemporaryDirectory() as d:
            st = Path(d)
            (st / "concepts.json").write_text(json.dumps([{"concept_id": "CN01", "persona_name": "Oily-skin commuter",
                "angle": "Blush melts by noon; a lightweight liquid blush", "insight_id": "I01", "proof_id": "PR04",
                "concept_name": name}]), encoding="utf-8")
            (st / "proof_inventory.json").write_text(json.dumps([{"proof_id": "PR04", "proof_type": proof_type,
                "description": "Film texture close-up: dots on the back of the hand, then blending."}]), encoding="utf-8")
            return precheck.concept_names({"_state_dir": st, "concept_name_max_words": 6}, 3)

    def test_good_name_passes(self):
        self.assertEqual(self.run_names({"persona": "Oily-skin commuter", "angle": "Melts by noon angle",
                                         "visual_proof": "Texture close-up demo video"}), [])

    def test_unrelated_long_or_formatless_labels_fail(self):
        probs = self.run_names({"persona": "Busy mum", "angle": "Melts by noon angle",
                                "visual_proof": "Texture close-up of the product on the hand"})
        self.assertTrue(any("persona" in p and "shares no word" in p for p in probs))
        self.assertTrue(any("over 6 words" in p for p in probs))
        self.assertTrue(any("name its format" in p for p in probs))


class TestApprovalInForce(unittest.TestCase):
    def test_superseded_approval_is_not_shown_as_approved(self):
        import readable
        with tempfile.TemporaryDirectory() as d:
            st = Path(d)
            (st / "approvals.json").write_text(json.dumps([
                {"checkpoint": "concepts", "approved_ids": ["CN01"], "result": "approved"},
                {"checkpoint": "concepts", "approved_ids": [], "result": "superseded"}]), encoding="utf-8")
            self.assertEqual(readable.in_force(st, "concepts"), [])


class TestQualifiersInOpenings(unittest.TestCase):
    def test_opening_line_must_keep_quote_qualifier(self):
        import precheck
        with tempfile.TemporaryDirectory() as d:
            st = Path(d)
            w = lambda n, rows: (st / f"{n}.json").write_text(json.dumps(rows), encoding="utf-8")
            w("quotes", [{"quote_id": "Q110", "quote_verbatim": "sometimes applied it haphazardly and unevenly"}])
            w("concepts", [{"concept_id": "CN02", "awareness": "PA", "opening_quote_ids": ["Q110"]}])
            w("ad_variants", [{"variant_id": "V013", "concept_id": "CN02", "awareness": "PA", "hook_quote_ids": ["Q110"],
                               "hook": "Goes on haphazardly and unevenly?"}])
            cfg = {"_state_dir": st, "hedge_words": ["sometimes"]}
            self.assertTrue(any("drops its qualifier" in p for p in precheck.opening_rules(cfg, 4)))
            w("ad_variants", [{"variant_id": "V013", "concept_id": "CN02", "awareness": "PA", "hook_quote_ids": ["Q110"],
                               "hook": "Sometimes it goes on haphazardly and unevenly?"}])
            self.assertEqual(precheck.opening_rules(cfg, 4), [])


class TestQualifierOnlyInItsSentence(unittest.TestCase):
    def test_qualifier_in_another_sentence_is_ignored(self):
        import precheck
        q = "I hate wearing foundation so most days I go without it. Sometimes I mix two shades."
        self.assertEqual(precheck.dropped_qualifiers(["sometimes"], "Hate wearing foundation, so most days you go without it?", q), [])
        self.assertEqual(precheck.dropped_qualifiers(["sometimes"], "You mix two shades?", q),
                         ['sometimes (customer wrote: "sometimes i mix two shades.")'])


class TestNextStep(unittest.TestCase):
    """next_step.py lets agents without subagents run the workflow; it must match SKILL.md's run order."""

    def test_run_order_covers_every_step_and_agent_files_exist(self):
        import next_step
        rows = next_step.run_order()
        self.assertEqual(sorted(rows), sorted(next_step.STEPS))
        for step, (agents, prompts, after) in rows.items():
            named = [a.split()[0] for a in agents if not a.startswith("COLLECT")]
            self.assertTrue(named, step)
            self.assertGreaterEqual(len(prompts), len(named), step)
            for a in named:
                self.assertTrue((ROOT / ".claude" / "agents" / f"{a}.md").exists(), a)

    def test_checkpoint_plan_never_approves_for_the_reviewer(self):
        import next_step
        st = {"current_step": "step3", "steps": {s: "done" for s in next_step.STEPS}}
        st["steps"]["step3"] = "awaiting_approval"
        text = "\n".join(next_step.plan("demo-serum", st, next_step.run_order()))
        self.assertIn("approve concepts", text)
        self.assertIn("Never approve for them", text)

    def test_verifier_runs_in_a_new_chat(self):
        import next_step
        st = {"current_step": "step2", "steps": {s: "not_started" for s in next_step.STEPS}}
        text = "\n".join(next_step.plan("demo-serum", st, next_step.run_order()))
        self.assertIn(".claude/agents/verifier.md", text)
        self.assertIn("NEW chat", text)


class TestEvidenceAgainst(unittest.TestCase):
    """Insights carry the evidence against them; confidence is counted (report_rules 35)."""
    def setUp(self):
        self.quotes = verified_quotes()
        self.support = [q["quote_id"] for q in self.quotes][:6]
        self.rest = [q["quote_id"] for q in self.quotes][6:]

    def test_missing_evidence_against_is_refused(self):
        ins = insight("I01", self.support)
        del ins["alternative_explanations"]
        self.assertIn("alternative_explanations", score_insights.score([ins], self.quotes, CFG)[0])
        ins = insight("I01", self.support)
        ins["alternative_explanations"] = ["untagged guess"]
        self.assertTrue(score_insights.score([ins], self.quotes, CFG))

    def test_counter_quote_cannot_also_support(self):
        ins = insight("I01", self.support, counter=[self.support[0]])
        self.assertIn("not also used as support", score_insights.score([ins], self.quotes, CFG)[0])

    def test_confidence_is_computed_and_contested_is_parked(self):
        ins = insight("I01", self.support, judged=(5, 5, 5))
        self.assertEqual(score_insights.score([ins], self.quotes, CFG), [])
        self.assertIn(ins["confidence"], ("high", "medium", "low"))
        self.assertEqual(ins["evidence"]["counter_users"], 0)
        if self.rest:
            many = insight("I02", self.support[:2], judged=(5, 5, 5), counter=self.rest)
            self.assertEqual(score_insights.score([many], self.quotes, CFG), [])
            if many["evidence"]["counter_share"] >= CFG["insight_confidence"]["contested_counter_share"]:
                self.assertEqual(many["decision"], "park")
                self.assertIn("contested", many["evidence"]["park_reason"])
                self.assertEqual(many["confidence"], "low")
