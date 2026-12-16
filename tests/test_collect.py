"""Offline tests for collect.py parsers and merge_tags.py (synthetic data, no network)."""
import csv
import json
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
os.environ["CREATIVE_PROJECT"] = "demo-serum"
CAT = {"name": "liquid blush", "ads_keep_pattern": r"\bblush\b", "product_type_terms": ["blush"],
       "competitor_price_band": [200, 600]}

import collect  # noqa: E402
import ingest_quotes  # noqa: E402
import lib  # noqa: E402
import merge_tags  # noqa: E402
import verify_quotes  # noqa: E402

OBS_MS = 1797000000000  # 2026-12-11 (UTC)
FLIPKART = {"observed_at_ms": OBS_MS, "has_more": False, "reviews": [
    {"id": "r1", "author": "Test Buyer", "created": "2 days ago", "location": {"city": "Pune", "state": "Maharashtra"},
     "rating": 3, "title": "Okay", "text": "Too pigmented, I looked like a clown on the first try.", "url": "https://www.flipkart.com/reviews/X:1?reviewId=r1"},
    {"id": "r2", "author": "Flipkart Customer", "created": "Oct, 2025", "location": {},
     "rating": 5, "title": "Great", "text": "Love it", "url": "https://www.flipkart.com/reviews/X:2?reviewId=r2"},
    {"id": "r3", "author": "Other Buyer", "created": "a month ago", "location": {"city": "Delhi", "state": "Delhi"},
     "rating": 2, "title": "Fades", "text": "Gone by lunch on my oily skin.", "url": "https://www.flipkart.com/reviews/X:3?reviewId=r3"}]}
REDDIT = {"post": {"id": "abc123", "author": "op_user", "title": "Liquid blush on oily skin?", "created_utc": 1790000000,
                   "selftext": "Every liquid blush slides off my cheeks by noon.", "url": "https://www.reddit.com/r/test/comments/abc123/x/"},
          "comments": [{"author": "u1", "body": "Set it with powder, that fixed it for me.", "created_utc": 1790000500,
                        "url": "https://www.reddit.com/r/test/comments/abc123/comment/c1/",
                        "replies": {"items": [{"author": "u2", "body": "[deleted]", "created_utc": 1790000600}]}}]}
NYKAA_MD = ("Some header\n\nPriya_right icon_ Verified Buyers\n\n4 _star_\n\n10/12/2025\n\n\"Patchy on me\"\n\n"
            "It went patchy on my dry cheeks after an hour.\n\nNext block\n\n")


class TestParsers(unittest.TestCase):
    def test_relative_dates(self):
        obs = date(2026, 12, 11)
        self.assertEqual(collect.relative_date("2 days ago", obs), date(2026, 12, 9))
        self.assertEqual(collect.relative_date("a month ago", obs), date(2026, 11, 11))
        self.assertEqual(collect.relative_date("Oct, 2025", obs), date(2025, 10, 1))
        self.assertEqual(collect.relative_date("10/12/2025", obs), date(2025, 12, 10))
        self.assertIsNone(collect.relative_date("someday", obs))

    def test_flipkart(self):
        rows = collect.parse_flipkart(FLIPKART)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["city"], "Pune")
        self.assertEqual(rows[0]["thread_id"], "r1")
        self.assertNotIn("Test Buyer", json.dumps(rows))
        self.assertEqual(rows[1]["author"], "")  # generic name is not a person

    def test_star_filter(self):
        rows = collect.parse_flipkart(FLIPKART)
        self.assertEqual([r["rating"] for r in rows if collect.keep(r, False, [2, 4])], [3, 2])
        self.assertEqual(len([r for r in rows if collect.keep(r, True, [2, 4])]), 3)

    def test_reddit(self):
        rows = collect.parse_reddit(REDDIT)
        self.assertEqual([r["quote_verbatim"][:5] for r in rows], ["Every", "Set i"])
        self.assertTrue(all(r["thread_id"] == "abc123" for r in rows))

    def test_nykaa(self):
        rows = collect.parse_nykaa(NYKAA_MD, "https://www.nykaa.com/x/reviews/1")
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["rating"], rows[0]["date"]), (4, "2025-12-10"))
        self.assertIn("patchy on my dry cheeks", rows[0]["quote_verbatim"])


class TestEndToEndOffline(unittest.TestCase):
    """save -> candidates -> merge_tags -> ingest -> verify, all without network."""

    def test_pipeline(self):
        with tempfile.TemporaryDirectory() as d:
            raw = Path(d)
            cfg = {**lib.load_config(), "_raw_dir": raw, "collection": {"competitor_stars": [2, 4]}}
            src = {"source_id": "S02", "source_type": "marketplace_reviews"}
            rows = collect.parse_flipkart(FLIPKART)
            kept = collect.save(cfg, src, 101, FLIPKART, "https://www.flipkart.com/x/product-reviews", rows, 5, own=False)
            cand = collect.write_candidates(cfg, [{**r, "source_id": "S02", "source_type": "marketplace_reviews"} for r in kept])
            cands = lib.read_csv(cand)
            self.assertEqual(len(cands), 2)
            tags = [{"row_id": cands[0]["row_id"], "ingredients": "objection;words", "intensity": "2", "excerpt": "I looked like a clown"},
                    {"row_id": cands[1]["row_id"], "ingredients": "moment", "intensity": "2", "excerpt": ""}]
            merged, errs = merge_tags.merge(cands, tags)
            self.assertEqual(errs, [])
            bad, errs = merge_tags.merge(cands, [{"row_id": cands[0]["row_id"], "ingredients": "words", "intensity": "1",
                                                  "excerpt": "I looked like a doll"}])
            self.assertIn("not word for word", errs[0])
            quotes, errs = ingest_quotes.build(merged, cfg, date(2026, 12, 11))
            self.assertEqual(errs, [])
            self.assertEqual(quotes[0]["region_confidence"], "confirmed")
            self.assertEqual(quotes[0]["ingredients"], ["objection", "words"])
            self.assertEqual(quotes[0]["source_id"], "S02")
            no_src, missing = verify_quotes.verify(quotes, lib.read_csv(raw / "sources/index.csv"), raw / "sources")
            self.assertEqual((no_src, missing), ([], []))
            self.assertTrue(all(q["verified"] for q in quotes))
            log = collect.read_rows(raw / "sources/collect_log.csv")
            self.assertEqual((log[0]["records"], log[0]["kept"], log[0]["credits"]), ("3", "2", "5"))


if __name__ == "__main__":
    unittest.main()


class TestQuotesTable(unittest.TestCase):
    def test_plain_names_and_exclusions(self):
        import quotes_table
        qs = [{"quote_id": "Q001", "quote_verbatim": "Gone | by lunch", "platform": "flipkart", "source_type": "marketplace_reviews",
               "date": "2026-12-01", "age_band": "hooks_ok", "ingredients": ["failed_attempt", "moment"], "intensity": 2,
               "city": "Pune", "state": "Maharashtra", "flags": []},
              {"quote_id": "Q002", "quote_verbatim": "dup", "platform": "flipkart", "source_type": "marketplace_reviews",
               "date": "2026-12-01", "age_band": "hooks_ok", "ingredients": ["words"], "intensity": 1, "flags": ["duplicate"]}]
        md = quotes_table.render(qs, {"Q001"})
        self.assertIn("Failed attempt, Moment", md)
        self.assertIn("2 (clear frustration)", md)
        self.assertIn("Q001*", md)
        self.assertNotIn("| Q002", md)
        self.assertIn("Left out: 1", md)
        self.assertIn("Gone / by lunch", md)


class TestCountTag(unittest.TestCase):
    def test_count_tag_allowed_but_not_borrowed(self):
        import check_report
        body = "\n".join(f"## {h}\n- x [COUNT]" for h in check_report.SECTIONS)
        self.assertEqual(check_report.check(body), [])


class TestEvidenceGate(unittest.TestCase):
    def test_gate_counts_recent_distinct_usable(self):
        import evidence_check
        gate = {"min_recent_usable_quotes": 2, "min_unique_users": 2, "min_source_types": 2, "flag_source_below": 1}
        base = {"verified": True, "flags": [], "age_band": "hooks_ok"}
        quotes = [dict(base, quote_id="Q001", author_hash="a", source_type="reddit", source_id="S01"),
                  dict(base, quote_id="Q002", author_hash="a", source_type="reddit", source_id="S01"),
                  dict(base, quote_id="Q003", author_hash="b", source_type="reddit", source_id="S01", age_band="stale"),
                  dict(base, quote_id="Q004", author_hash="c", source_type="reddit", source_id="S01", flags=["over_thread_cap"])]
        plan = [{"source_id": "S01", "target": "x"}, {"source_id": "S02", "target": "y"}]
        r = evidence_check.check(quotes, plan, gate)
        self.assertEqual((r["usable"], r["users"]), (2, 1))
        self.assertEqual(len(r["fails"]), 2)  # one person, one source type
        self.assertTrue(r["rows"][1][3])  # S02 flagged thin
        quotes.append(dict(base, quote_id="Q005", author_hash="d", source_type="marketplace_reviews", source_id="S02"))
        self.assertEqual(evidence_check.check(quotes, plan, gate)["fails"], [])

    def test_useful_rows_need_length_and_recency(self):
        import collect
        from datetime import date
        cfg = {"collection": {"min_useful_chars": 10}, "data_age_months": {"insights": 24}}
        today = date.today().isoformat()
        rows = [{"quote_verbatim": "nice", "date": today},
                {"quote_verbatim": "blush faded by lunch on my oily skin", "date": today},
                {"quote_verbatim": "blush faded by lunch on my oily skin", "date": "2019-01-01"},
                {"quote_verbatim": "blush faded by lunch on my oily skin", "date": ""}]
        self.assertEqual(len(collect.useful(rows, cfg)), 1)


class TestMetaAds(unittest.TestCase):
    DATA = {"results": [[
        {"ad_archive_id": "1", "page_name": "MARS", "is_active": True, "start_date": 1767225600,
         "publisher_platform": ["FACEBOOK", "INSTAGRAM"], "url": "https://www.facebook.com/ads/library?id=1",
         "snapshot": {"body": {"text": "Blush that lasts 12 hours\nShop now"}, "display_format": "VIDEO", "title": ""}},
        {"ad_archive_id": "2", "page_name": "MARS", "is_active": True, "start_date": 1772323200,
         "publisher_platform": ["INSTAGRAM"], "url": "https://www.facebook.com/ads/library?id=2",
         "snapshot": {"body": {"text": "Blush that lasts 12 hours\nShop now"}, "display_format": "VIDEO"}},
        {"ad_archive_id": "3", "page_name": "MARS", "is_active": False, "start_date": 1767225600, "end_date": 1768435200,
         "publisher_platform": ["FACEBOOK"], "url": "https://www.facebook.com/ads/library?id=3",
         "snapshot": {"body": {"text": "{{product.brand}}"}, "cards": [{"body": "New kajal, smudge proof"}]}}]]}

    def test_parse_dedupe_and_merge(self):
        import collect, merge_ads
        from datetime import date
        rows = collect.parse_meta_ads(self.DATA, "MARS", "blush", today=date(2026, 3, 2))
        self.assertEqual([r["days_live"] for r in rows], [60, 1, 14])
        self.assertEqual(rows[2]["ad_text"], "New kajal, smudge proof")
        self.assertEqual([r["category_related"] for r in rows], [True, True, False])
        d = collect.dedupe_ads(rows)
        self.assertEqual(len(d), 2)
        self.assertEqual((d[0]["ad_archive_id"], d[0]["copies"]), ("1", 2))
        cands = [{k: str(v) for k, v in {**r, "row_id": f"A{i:04d}"}.items()} for i, r in enumerate(d, 1)]
        good = [{"row_id": "A0001", "format": "demo", "angle": "long wear", "claims_made": "lasts 12 hours", "awareness": "PA"}]
        recs, errs = merge_ads.build(cands, good, 60, r"\bblush\b")
        self.assertEqual(errs, [])
        self.assertEqual((recs[0]["hook_text"], recs[0]["is_winner"], recs[0]["source_tags"]),
                         ("Blush that lasts 12 hours", True, ["[C001]"]))
        bad = [{"row_id": "A0001", "format": "X", "angle": "", "claims_made": "lasts 24 hours"}, {"row_id": "A0099", "format": "DEMO", "angle": "a"}]
        _, errs = merge_ads.build(cands, bad, 60, r"\bblush\b")
        self.assertEqual(len(errs), 4)  # format, invented claim, empty angle, unknown row
        by_id = [{"ad_archive_id": "1", "format": "DEMO", "angle": "long wear", "claims_made": ""}]
        self.assertEqual(merge_ads.build(cands, by_id, 60, r"\bblush\b")[1], [])
        not_blush = [{"ad_archive_id": "3", "format": "DEMO", "angle": "kajal", "claims_made": ""}]
        self.assertIn("not about the category", merge_ads.build(cands, not_blush, 60, r"\bblush\b")[1][0])


class TestReferenceKinds(unittest.TestCase):
    def test_thread_ids_are_not_references_but_source_ids_are(self):
        import validate_state
        loaded = {"source_plan": [{"source_id": "S01"}],
                  "quotes": [{"quote_id": "Q001", "thread_id": "266c974c-7b75", "source_id": "S01"},
                             {"quote_id": "Q002", "thread_id": "1v88oqs", "source_id": "S09"}]}
        errs = validate_state.reference_errors(loaded)
        self.assertEqual(len(errs), 1)
        self.assertIn("S09", errs[0])


class TestScriptFixes(unittest.TestCase):
    def test_category_pattern_ignores_lookalike_names(self):
        import re
        pat = lib.category(lib.load_config(project="demo-serum"))["ads_keep_pattern"]
        self.assertTrue(re.search(pat, "Vitamin C serum for dark spots", re.I))
        self.assertFalse(re.search(pat, "Combo by @Serumlicious", re.I))

    def test_old_ads_files_still_read(self):
        self.assertTrue(lib.related({"blush_related": "True"}))  # files saved before the rename
        self.assertTrue(lib.related({"category_related": "True"}))
        self.assertFalse(lib.related({"category_related": "False"}))

    def test_missing_category_stops_with_the_field_named(self):
        with self.assertRaises(lib.WorkflowError) as e:
            lib.category({"_project_name": "x"})
        self.assertIn("category.name", str(e.exception))

    def test_price_band_is_per_project_and_checked(self):
        """Prices are in the project's currency, so shared settings hold none (report_rules 34)."""
        settings = (ROOT / "settings.json").read_text(encoding="utf-8").lower()
        self.assertNotRegex(settings, r"price|_(inr|usd|gbp|eur)\b")
        for bad in ([600, 200], [200], "200-600"):
            with self.assertRaises(lib.WorkflowError) as e:
                lib.category({"_project_name": "x", "currency": "USD", "category": dict(CAT, competitor_price_band=bad)})
            self.assertIn("competitor_price_band", str(e.exception))

    def test_published_copy_ignores_user_data(self):
        """Someone who clones the published repo cannot push their client's quotes, state or settings by accident."""
        import shutil, subprocess
        import publish_skill
        if not shutil.which("git"):
            self.skipTest("git not installed")
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(["git", "init", "-q", d], check=True)
            Path(d, ".gitignore").write_text(publish_skill.USER_DATA_IGNORE, encoding="utf-8")
            def ignored(rel):
                return subprocess.run(["git", "check-ignore", "-q", "--no-index", rel], cwd=d).returncode == 0
            for private in ("raw/acme/reviews.csv", "state/acme/quotes.json", "projects/acme/project.json"):
                self.assertTrue(ignored(private), private)
            for shared in ("raw/.gitkeep", "state/.gitkeep", "projects/.gitkeep", "projects/demo-serum/project.json"):
                self.assertFalse(ignored(shared), shared)

    def test_no_category_words_in_shared_code(self):
        """Category words belong in project.json, not in scripts, settings or step rules (report_rules 34)."""
        import re
        words = re.compile(r"\b(blush(?!_related)\w*|lipstick|kajal|serum)\b", re.I)
        files = [ROOT / "settings.json"] + sorted((ROOT / "scripts").glob("*.py"))
        hits = [f"{f.name}:{n}" for f in files for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1)
                if words.search(line) and "demo-serum" not in line]
        self.assertEqual(hits, [])

    def test_flipkart_state_spelling_is_in_india(self):
        import ingest_quotes
        self.assertIn("uttrakhand", ingest_quotes.REGION_STATES["india"])


class TestExactCharacters(unittest.TestCase):
    def test_excerpt_keeps_customer_characters(self):
        import lib, merge_tags
        text = "Honestly it’s SO patchy on me… I don’t get it??"
        self.assertEqual(lib.exact_span(text, "it's so patchy on me"), "it’s SO patchy on me…")
        self.assertEqual(lib.exact_span(text, "I don't get it"), "I don’t get it??")
        self.assertIsNone(lib.exact_span(text, "it's so cakey"))
        rows, errs = merge_tags.merge([{"row_id": "R1", "quote_verbatim": text, "date": "2026-01-01"}],
                                      [{"row_id": "R1", "excerpt": "I don't get it", "ingredients": "words", "intensity": "1"}])
        self.assertEqual((errs, rows[0]["quote_verbatim"]), ([], "I don’t get it??"))

    def test_verify_needs_exact_characters(self):
        import tempfile, verify_quotes
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "a.txt").write_text("I don’t get it", encoding="utf-8")
            qs = [{"quote_id": "Q1", "source_url": "u", "quote_verbatim": "I don’t get it", "flags": []},
                  {"quote_id": "Q2", "source_url": "u", "quote_verbatim": "I don't get it", "flags": []}]
            verify_quotes.verify(qs, [{"url": "u", "file": "a.txt"}], d)
            self.assertEqual([q["verified"] for q in qs], [True, False])


class TestClaimProblems(unittest.TestCase):
    def test_keyword_lists_and_other_products_rejected(self):
        import merge_ads
        keep, other = r"\b(blush|cheeks?)\b", r"\b(lip\w*|kajal)\b"
        ad = "Blush, affordable blush, best blush, pink blush, powder blush, cream blush\nLiquid lipstick: Long-lasting\nOur blush blends in seconds"
        self.assertIn("keyword", merge_ads.claim_problem("best blush", ad, keep, other))
        self.assertIn("another product", merge_ads.claim_problem("Long-lasting", ad, keep, other))
        self.assertIsNone(merge_ads.claim_problem("blends in seconds", ad, keep, other))


class TestPrecheckWording(unittest.TestCase):
    def setUp(self):
        import precheck
        self.w = precheck.report_wording

    def test_rules(self):
        rep = "\n".join([
            "## What I did",
            "- Read 606 rows. [PROCESS]",
            "- Applied decision 5 in round 2 for Q004. [PROCESS]",
            "## Key results",
            "- Evidence check (script output): [COUNT]",
            "- PASS: enough evidence. [COUNT]",
            "- Dusky skin is covered by S10. [COUNT]",
            "- Own reviews read as polished praise. [ASSUMPTION]",
            "- Reddit top-up added 4 threads. [COUNT]",
            "## Assumptions",
            "- Competitor coverage is partial. [ASSUMPTION]",
        ])
        errs = " | ".join(self.w(rep, {}))
        self.assertIn("line 2: a number on a [PROCESS]", errs)
        self.assertNotIn("line 3:", errs)
        self.assertNotIn("line 5:", errs)
        self.assertNotIn("line 6:", errs)
        self.assertIn("line 7: tagged [COUNT] but has no script number", errs)
        self.assertIn("line 8: [ASSUMPTION] not listed", errs)
        self.assertNotIn("line 9:", errs)
        self.assertNotIn("line 11:", errs)


class TestCitationsAndDrift(unittest.TestCase):
    def test_media_link_becomes_thread(self):
        import ingest_quotes
        self.assertEqual(ingest_quotes.page_url({"source_url": "https://i.redd.it/x.jpeg", "thread_id": "abc"}),
                         "https://www.reddit.com/comments/abc")
        self.assertEqual(collect.reddit_link({"id": "abc", "url": "https://i.redd.it/x.png"}),
                         "https://www.reddit.com/comments/abc")

    def test_snapshot(self):
        import record_approval
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "q.json"
            p.write_text(json.dumps([{"quote_id": "Q001", "intensity": 2, "quote_verbatim": "x"}]), encoding="utf-8")
            snap = record_approval.snapshot(p, ["Q001", "Q999"])
            self.assertEqual(list(snap), ["Q001"])
            self.assertEqual(snap["Q001"]["intensity"], 2)


class TestDriftAndBehaviour(unittest.TestCase):
    def test_drift(self):
        from approval_drift import drift
        snap = {"Q001": {"quote_verbatim": "so i use it as a blush", "intensity": 2, "flags": []},
                "Q002": {"quote_verbatim": "nice colour", "intensity": 1, "flags": []},
                "Q003": {"quote_verbatim": "fine", "intensity": 1, "flags": []}}
        now = [{"quote_id": "Q001", "quote_verbatim": "so i use it as a blush.", "verified": True, "intensity": 3, "flags": []},
               {"quote_id": "Q002", "quote_verbatim": "lovely colour", "verified": True, "intensity": 1, "flags": []},
               {"quote_id": "Q003", "quote_verbatim": "fine", "verified": True, "intensity": 1, "flags": ["over_thread_cap"]}]
        lines, words = drift(snap, now)
        text = "\n".join(lines)
        self.assertEqual(words, ["Q002"])
        self.assertIn("Q001: words corrected to the source's exact characters", text)
        self.assertIn("Q001: intensity changed from 2 to 3", text)
        self.assertIn("Q003: usable changed from yes to no", text)

    def test_behaviour(self):
        import precheck
        pat = r"\b(stopped using|switched to|started using (it|them) as)\b"
        qs = [{"quote_id": "Q1", "quote_verbatim": "so i started using it as a blush", "intensity": 2},
              {"quote_id": "Q2", "quote_verbatim": "haven't stopped using it since", "intensity": 1},
              {"quote_id": "Q3", "quote_verbatim": "I switched to cream", "intensity": 3}]
        self.assertEqual(precheck.changed_behaviour_below_3(qs, pat), ["Q1"])


class TestDriftLinesInReport(unittest.TestCase):
    def test_drift_line_needs_no_digit(self):
        import precheck
        rep = "## Decisions needed\n- Q010: flags changed from off_region to none [COUNT]\n- Q015: words corrected to the source's exact characters, from a to a. [COUNT]"
        self.assertEqual(precheck.report_wording(rep, {}), [])


class TestStaleOutput(unittest.TestCase):
    def test_stale(self):
        import precheck
        outs = ["| S01 | 13 | 7 | [COUNT]\nIntensity: 1 = 107, 2 = 41 [COUNT]", "| S01 | plan | 7 | [COUNT]"]
        rep = "| S01 | 13 | 7 | [COUNT]\n| S01 | plan | 7 | [COUNT]\nIntensity: 1 = 106, 2 = 41 [COUNT]"
        errs = precheck.stale_output(rep, outs)
        self.assertEqual(len(errs), 1)
        self.assertIn("line 3", errs[0])

    def test_round_talk(self):
        import precheck
        self.assertTrue(precheck.ROUND_TALK.search("compared with the previous fix round"))
        self.assertFalse(precheck.ROUND_TALK.search("top-up approved"))


class TestHistoryLines(unittest.TestCase):
    def test_history(self):
        import precheck
        self.assertTrue(precheck.HISTORY.search("Fixed Q032 earlier: words"))
        self.assertFalse(precheck.HISTORY.search("earlier rows were not changed"))
        self.assertTrue(precheck.CHANGE_VERB.search("Changed quotes include Q009"))


class TestThreadCapTiebreak(unittest.TestCase):
    def test_recent_wins_tie(self):
        import ingest_quotes
        src = inspect_src = Path(ingest_quotes.__file__).read_text(encoding="utf-8")
        self.assertIn("ties go to the most recent quote", src)
        group = [{"quote_id": "Q001", "intensity": 2, "date": "2023-01-01"},
                 {"quote_id": "Q002", "intensity": 2, "date": "2025-06-01"},
                 {"quote_id": "Q003", "intensity": 3, "date": "2020-01-01"}]
        r = sorted(group, key=lambda q: q["quote_id"])
        r = sorted(r, key=lambda q: q.get("date") or "", reverse=True)
        r = sorted(r, key=lambda q: -q["intensity"])
        self.assertEqual([q["quote_id"] for q in r], ["Q003", "Q002", "Q001"])


class TestBehaviourPatternSettings(unittest.TestCase):
    def test_pattern_cases(self):
        import re
        pat = re.compile(json.loads((ROOT / "settings.json").read_text(encoding="utf-8"))["changed_behaviour_pattern"], re.I)
        for t in ["lipstick works great as a cream blush", "didnt purchase it again since", "I usually mix them up with vaseline",
                  "I tried with another setting powder 2 3 different brands", "so decluttered it", "i just use that as a blush setter"]:
            self.assertTrue(pat.search(t), t)
        self.assertFalse(pat.search("the formula is really nice"))


class TestClaimWholeWords(unittest.TestCase):
    def test_cut_claim_rejected(self):
        import re, merge_ads
        body = merge_ads.norm("Get 10% OFF your first purchase above Rs 499")
        ok = lambda x: re.search(r"(?<!\w)" + re.escape(merge_ads.norm(x)) + r"(?!\w)", body)
        self.assertFalse(ok("10% OFF your first purc"))
        self.assertTrue(ok("10% OFF your first purchase above Rs 499"))


class TestRegionAndOnly(unittest.TestCase):
    def test_only_one(self):
        import precheck
        self.assertTrue(precheck.ABSOLUTE.search("only one ad sells lip and cheek"))
        self.assertTrue(precheck.ABSOLUTE.search("none shown on deep skin"))
        self.assertFalse(precheck.ABSOLUTE.search("None. All earlier questions were answered"))


class TestRoundTalkAllSteps(unittest.TestCase):
    def test_any_step(self):
        import precheck
        rep = "## What I did\n- Reran this step to fix the failures in the verifier file. [PROCESS]\n## Key results\n### What changed since the last run\n| I04 | removed | [Q030] |"
        errs = " | ".join(precheck.report_wording(rep, {}))
        self.assertIn("line 2:", errs)
        self.assertIn("line 4: a section about an earlier fix round", errs)


class TestReportRulesAreShared(unittest.TestCase):
    """Report rules must run for every step, never only inside one step's block (root cause of repeat failures)."""
    def test_generic_checks_not_in_step_blocks(self):
        src = (ROOT / "scripts" / "precheck.py").read_text(encoding="utf-8")
        steps = src[src.index("def step_scripts"):src.index("def report_picks")]
        for marker in ("ROUND_TALK", "HISTORY", "RERUN", "SELECTIVE", "ABSOLUTE", "JUDGMENT"):
            self.assertNotIn(marker, steps, f"{marker} belongs in the shared report checks, not a step block")

    def test_every_agent_points_to_shared_rules(self):
        for a in ["step0-truth", "step1-research", "step2-insight", "step3-strategy", "step4-concept", "step5-brief", "verifier"]:
            self.assertIn("docs/report_rules.md", (ROOT / ".claude" / "agents" / f"{a}.md").read_text(encoding="utf-8"), a)


class TestInsightsReadable(unittest.TestCase):
    def test_statement_parts_and_quotes_exact(self):
        import insights_readable as ir
        m = ir.STATEMENT.match("We believe women with oily skin want a blush that lasts, but it melts by noon, because formulas slide off.")
        self.assertEqual(m["who"], "women with oily skin")
        self.assertEqual(m["wrong"], "it melts by noon")
        quotes = {"Q1": {"quote_id": "Q1", "quote_verbatim": "loved it", "ingredients": ["desire"], "age_band": "hooks_ok", "intensity": 1},
                  "Q2": {"quote_id": "Q2", "quote_verbatim": "it melts off", "ingredients": ["failed_attempt"], "age_band": "hooks_ok", "intensity": 2}}
        self.assertEqual(ir.pick_quotes(["Q1", "Q2"], quotes)[0]["quote_id"], "Q2")


class TestReadablePages(unittest.TestCase):
    """Every step's plain-language page renders from schema-shaped data (Steps 3-5 before real data exists)."""
    def test_steps_3_to_5_render(self):
        import readable
        with tempfile.TemporaryDirectory() as d:
            st = Path(d)
            w = lambda n, rows: (st / f"{n}.json").write_text(json.dumps(rows), encoding="utf-8")
            w("quotes", [{"quote_id": "Q001", "quote_verbatim": "it melts off by noon", "platform": "reddit",
                          "date": "2026-01-01", "source_url": "https://www.reddit.com/comments/x"}])
            w("insights", [{"insight_id": "I01", "statement": "We believe women want X, but Y."}])
            w("proof_inventory", [{"proof_id": "PR04", "description": "Texture demo"}])
            w("allowed_claims", [{"claim_id": "AC01", "claim_text": "A lightweight liquid blush"}])
            w("concepts", [{"concept_id": "CN01", "persona_id": "P01", "persona_name": "Oily-skin commuter", "concept_name": {"persona": "Oily-skin commuter", "angle": "Melting blush angle", "visual_proof": "Texture demo video"},
                            "persona_quote_ids": ["Q001"], "insight_id": "I01", "angle": "Stays put", "proof_id": "PR04",
                            "claim_ids": ["AC01"], "awareness": "PA", "asci_check": "pass", "selected_final": True,
                            "opening_quote_ids": ["Q001"], "awareness_basis": "1 of 1"}])
            w("ad_variants", [{"variant_id": "V01", "concept_id": "CN01", "ad_name": "IMP_CN01_V01", "awareness": "PA",
                               "format": "DEMO", "hook": "it melts off by noon", "hook_quote_ids": ["Q001"],
                               "changed_element": "none", "claim_ids": ["AC01"], "claim_check": "pass"}])
            w("briefs", [{"brief_id": "B01", "ad_name": "IMP_CN01_V01", "variant_id": "V01", "concept_id": "CN01",
                          "hypothesis": "Oily-skin buyers click a wear demo", "success_metric": {"cpa_max": 250},
                          "min_spend": 1000, "hook": "it melts off by noon", "script_or_layout": "Swatch, 6h later",
                          "proof_shown": "Texture demo", "claim_ids": ["AC01"], "cta": "Shop now",
                          "landing_page_section_ids": ["LP01"], "asci_check": "pass"}])
            cfg = {"_state_dir": st, "currency": "INR"}
            p3 = "\n".join(readable.page_step3(cfg, st))
            self.assertIn("\"it melts off by noon\"", p3)
            self.assertIn("A lightweight liquid blush", p3)
            self.assertIn("Show the problem in their words first", p3)
            self.assertIn("product demo video", "\n".join(readable.page_step4(cfg, st)))
            self.assertIn("INR 1000", "\n".join(readable.page_step5(cfg, st)))


class TestFaithfulWording(unittest.TestCase):
    """Step 3 verifier findings: a lip balm quote called a lipstick, fact wording outside the claims, [AC05] tags."""
    def test_catches_each_case(self):
        import precheck
        with tempfile.TemporaryDirectory() as d:
            st = Path(d)
            w = lambda n, rows: (st / f"{n}.json").write_text(json.dumps(rows), encoding="utf-8")
            w("quotes", [{"quote_id": "Q015", "quote_verbatim": "It was too bright for my lips so i started using it as a blush."}])
            w("competitors", [{"competitor_id": "C001", "brand": "Blue Heaven", "angle": "delivery in 10 minutes"}])
            w("allowed_claims", [{"claim_id": "AC01", "claim_text": "A lightweight liquid blush", "asci_status": "pass"}])
            w("truth_sheet", [{"fact_id": "T09", "statement": "Lightweight formula that sits on skin without feeling sticky or heavy."}])
            w("concepts", [{"concept_id": "CN03", "angle": "you use a lipstick that was too bright for your lips",
                            "persona_quote_ids": ["Q015"]},
                           {"concept_id": "CN01", "angle": "a lightweight liquid blush that sits on skin without feeling sticky"}])
            cfg = {"_state_dir": st, "brand": "Demo Blush Co", "product": "Demo Liquid Blush",
                   "category": {**CAT, "product_type_terms": ["lipstick", "lip balm", "liquid blush"]}}
            report = ("## Gaps and risks\n- Keep to designed for long-lasting wear. [ZZ05]\n"
                      "- Never name competitors in the angles. [C001]\n- Q015 used a lipstick as blush. [Q015]\n"
                      "- A lightweight liquid blush for oily skin. [Q015]\n")
            probs = "\n".join(precheck.faithful_wording(cfg, 3, report))
            self.assertIn("[ZZ05] is not a tag kind", probs)
            self.assertIn("cites C001 but says nothing", probs)
            self.assertIn("report line 4: says lipstick", probs)
            self.assertNotIn("report line 5", probs)  # our own product name and claim wording are fine
            self.assertIn("concepts CN03 angle: says lipstick", probs)
            self.assertIn("concepts CN01 angle: product wording from T09", probs)


class TestContextAndAwareness(unittest.TestCase):
    def test_context_attached_only_to_excerpts(self):
        import quote_context
        quotes = [{"quote_id": "Q1", "quote_verbatim": "It was too bright for my lips", "source_url": "u"},
                  {"quote_id": "Q2", "quote_verbatim": "Whole comment.", "source_url": "v"}]
        cands = [{"quote_verbatim": "I use a lip balm as blush. It was too bright for my lips", "source_url": "u"},
                 {"quote_verbatim": "Whole comment.", "source_url": "v"}]
        self.assertEqual(quote_context.attach(quotes, cands), 1)
        self.assertIn("lip balm", quotes[0]["context"])
        self.assertNotIn("context", quotes[1])

    def test_awareness_counted_and_mixed(self):
        import awareness
        q = lambda i, ing, st="reddit": {"quote_id": i, "quote_verbatim": "x", "ingredients": ing, "source_type": st,
                                         "age_band": "hooks_ok"}
        quotes = [q("Q1", ["failed_attempt"]), q("Q2", ["failed_attempt"]), q("Q3", ["objection"]),
                  q("Q4", ["desire"]), q("Q5", ["words"]), q("Q6", ["moment"], "brand_reviews")]
        c = awareness.apply([{"concept_id": "CN1", "persona_quote_ids": ["Q1", "Q2", "Q3"]},
                             {"concept_id": "CN2", "persona_quote_ids": ["Q1", "Q3", "Q5", "Q6"]}], quotes, "Demo Blush Co", 0.5)
        self.assertEqual(c[0]["awareness"], "SA")
        self.assertIn("2 of 3", c[0]["awareness_basis"])
        self.assertEqual(c[1]["awareness"], "UN")  # four-way tie: least aware stage, marked mixed
        self.assertIn("mixed", c[1]["awareness_basis"])


class TestOpeningRules(unittest.TestCase):
    def test_step4_hooks_follow_concept_opening(self):
        import precheck
        with tempfile.TemporaryDirectory() as d:
            st = Path(d)
            (st / "concepts.json").write_text(json.dumps([{"concept_id": "CN02", "awareness": "PA", "awareness_test": "SA",
                "opening_quote_ids": ["Q1"], "test_opening_quote_ids": ["Q2"]}]), encoding="utf-8")
            (st / "ad_variants.json").write_text(json.dumps([
                {"variant_id": "V001", "concept_id": "CN02", "awareness": "PA", "changed_element": "none", "hook_quote_ids": ["Q1"]},
                {"variant_id": "V002", "concept_id": "CN02", "awareness": "SA", "changed_element": "hook", "hook_quote_ids": ["Q2"]}]),
                encoding="utf-8")
            probs = "\n".join(precheck.opening_rules({"_state_dir": st}, 4))
            self.assertNotIn("V001", probs)
            self.assertIn("V002: stage SA but concept CN02 opens at PA", probs)
            self.assertIn("V002: opening words from Q2", probs)
            self.assertIn("close call", probs)


class TestMoneyFigures(unittest.TestCase):
    def test_old_spend_in_report_is_caught(self):
        import precheck
        with tempfile.TemporaryDirectory() as d:
            st = Path(d)
            (st / "briefs.json").write_text(json.dumps([{"min_spend": 750}, {"min_spend": 750}]), encoding="utf-8")
            cfg = {"_state_dir": st, "currency": "INR", "target_cpa": 250, "test_budget": 5000, "min_spend_cpa_multiplier": [2, 3]}
            probs = precheck.money_figures(cfg, 5, "- Spend INR 750 per ad, INR 1500 total [COUNT]\n- Old: INR 3000 total [COUNT]\n")
            self.assertEqual(len(probs), 1)
            self.assertIn("INR 3000", probs[0])


class TestCitationsAreAboutTheLine(unittest.TestCase):
    """Step 5 verifier: a fact cited for a setting, and a brief naming a proof its script never shows."""
    def test_borrowed_fact_setting_and_unshown_proof(self):
        import precheck
        with tempfile.TemporaryDirectory() as d:
            st = Path(d)
            w = lambda n, rows: (st / f"{n}.json").write_text(json.dumps(rows), encoding="utf-8")
            w("truth_sheet", [{"fact_id": "T01", "statement": "Current price is Rs. 299.00 INR."}])
            w("allowed_claims", [{"claim_id": "AC10", "claim_text": "Rs. 299 (was Rs. 349)", "asci_status": "pass"}])
            w("proof_inventory", [{"proof_id": "PR01", "description": "40 on-site reviews, 4.8 stars (dated 14/10/2026)"}])
            w("briefs", [{"brief_id": "B001", "proof_shown": "PR01", "script_or_layout": "Beat 1 (0-3s): hook [AC10]. Then the page with its 40 reviews."},
                         {"brief_id": "B002", "proof_shown": "PR01", "script_or_layout": "Beat 1 (0-3s): hook. Beat 2 (3-8s): swatch."}])
            cfg = {"_state_dir": st, "target_cpa": 250, "category": CAT}
            report = ("## Notes\n- Judge each ad against CPA INR 250. [T01]\n- Judge each ad against CPA INR 250. [SETTING]\n"
                      "- The offer card shows Rs. 299 (was Rs. 349). [AC10]\n")
            probs = "\n".join(precheck.faithful_wording(cfg, 5, report))
            self.assertIn("report line 2: cites T01 but says nothing", probs)
            self.assertNotIn("report line 3", probs)
            self.assertNotIn("report line 4", probs)
            self.assertNotIn("B001", probs)
            self.assertIn("briefs B002: proof_shown PR01 but the script never shows it", probs)


class TestBriefKeepsConceptProof(unittest.TestCase):
    def test_brief_must_carry_concept_proof(self):
        import precheck
        with tempfile.TemporaryDirectory() as d:
            st = Path(d)
            w = lambda n, rows: (st / f"{n}.json").write_text(json.dumps(rows), encoding="utf-8")
            w("concepts", [{"concept_id": "CN02", "proof_id": "PR01"}])
            w("proof_inventory", [{"proof_id": "PR01", "description": "40 reviews"}, {"proof_id": "PR05", "description": "fingertip demo"}])
            w("briefs", [{"brief_id": "B002", "concept_id": "CN02", "proof_shown": "PR05", "script_or_layout": "fingertip demo"}])
            probs = "\n".join(precheck.faithful_wording({"_state_dir": st, "category": CAT}, 5, ""))
            self.assertIn("B002: concept CN02 was approved with proof PR01", probs)


class TestEveryRuleHasACheck(unittest.TestCase):
    """Step 5 needed two redos because rules existed only as words: nothing checked them before the verifier."""
    def test_rules_name_existing_checks(self):
        import re as _re
        import precheck
        text = (ROOT / "docs" / "report_rules.md").read_text(encoding="utf-8")
        blocks = _re.split(r"\n(?=\d+\. )", text)
        rules = [b for b in blocks if _re.match(r"\d+\. ", b)]
        self.assertGreaterEqual(len(rules), 24)
        for b in rules:
            num = b.split(".")[0]
            m = _re.search(r"Checked by: (.+?)\.\s*$", b.split("\n## ")[0].strip(), _re.S)
            self.assertTrue(m, f"rule {num} names no check")
            for part in m.group(1).split(","):
                part = part.strip()
                fn = _re.match(r"precheck (\w+)", part)
                if fn and fn.group(1) not in ("step",):
                    self.assertTrue(hasattr(precheck, fn.group(1)), f"rule {num}: precheck has no {fn.group(1)}")
                sc = _re.match(r"([\w]+\.py)", part)
                if sc:
                    self.assertTrue((ROOT / "scripts" / sc.group(1)).exists(), f"rule {num}: no scripts/{sc.group(1)}")


class TestCarryForward(unittest.TestCase):
    def test_brief_and_variant_keep_upstream(self):
        import precheck
        with tempfile.TemporaryDirectory() as d:
            st = Path(d)
            w = lambda n, rows: (st / f"{n}.json").write_text(json.dumps(rows), encoding="utf-8")
            w("concepts", [{"concept_id": "CN01", "claim_ids": ["AC01"]}])
            w("ad_variants", [{"variant_id": "V001", "concept_id": "CN01", "claim_ids": ["AC01", "AC09"], "hook": "melts off", "selected": True}])
            w("briefs", [{"brief_id": "B001", "concept_id": "CN01", "variant_id": "V001", "claim_ids": ["AC02"], "hook": "melts away"}])
            cfg = {"_state_dir": st, "min_spend_cpa_multiplier": [2, 3], "target_cpa": 250, "test_budget": 500, "category": CAT}
            probs = "\n".join(precheck.carry_forward(cfg, 5))
            self.assertIn("V001: claims AC09", probs)
            self.assertIn("B001: claims AC02", probs)
            self.assertIn("opening line differs", probs)
            self.assertIn("1 ads selected but the budget funds 0", probs)


class TestMessageAndScripts(unittest.TestCase):
    def setup(self, d, script, msg="Designed for long-lasting wear, even on oily skin days."):
        st = Path(d)
        w = lambda n, rows: (st / f"{n}.json").write_text(json.dumps(rows), encoding="utf-8")
        w("allowed_claims", [{"claim_id": "AC05", "claim_text": "Designed for long-lasting wear", "asci_status": "pass"},
                             {"claim_id": "AC01", "claim_text": "A lightweight liquid blush", "asci_status": "pass"}])
        w("quotes", [{"quote_id": "Q044", "quote_verbatim": "No it melts off I tried with another setting powder"}])
        w("concepts", [{"concept_id": "CN01", "proof_id": "PR04"}])
        w("ad_variants", [{"variant_id": "V001", "concept_id": "CN01", "hook": "Still melts off?"},
                          {"variant_id": "V002", "concept_id": "CN01", "hook": "Tried another powder?"}])
        w("briefs", [{"brief_id": "B001", "variant_id": "V001", "concept_id": "CN01", "claim_ids": ["AC05", "AC01"],
                      "cta": "Shop now", "single_minded_message": msg}])
        w("scripts", [script])
        return {"_state_dir": st, "category": CAT, "hooks_per_script": [2, 3], "hook_seconds": 3, "script_max_seconds": 30,
                "single_minded_max_words": 15}

    def good(self):
        return {"script_id": "SC01", "concept_id": "CN01", "brief_ids": ["B001"], "proof_id": "PR04", "claim_ids": ["AC05"],
                "hooks": [{"hook_id": "H1", "variant_id": "V001", "brief_id": "B001", "text": "Still melts off?"},
                          {"hook_id": "H2", "variant_id": "V002", "brief_id": None, "text": "Tried another powder?"}],
                "body": [{"shot": 1, "start": 3, "end": 8, "visual": "dots on hand", "voiceover": "",
                          "on_screen_text": "No it melts off", "quote_ids": ["Q044"], "shows_proof_id": "PR04"},
                         {"shot": 2, "start": 8, "end": 14, "visual": "pack shot", "voiceover": "Designed for long-lasting wear.",
                          "on_screen_text": "Shop now"}], "cta": "Shop now", "source_tags": ["[Q044]"]}

    def test_good_script_passes(self):
        import precheck
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(precheck.message_and_scripts(self.setup(d, self.good()), 5), [])

    def test_each_rule_fails(self):
        import precheck
        s = self.good()
        s["hooks"] = s["hooks"][:1]
        s["hooks"][0]["text"] = "Melts off?"
        s["body"][0]["on_screen_text"] = "It melts by noon"
        s["body"][0]["shows_proof_id"] = None
        s["body"][1]["start"] = 9
        s["body"][1]["on_screen_text"] = "Buy"
        s["claim_ids"] = ["AC05", "AC01"]
        with tempfile.TemporaryDirectory() as d:
            probs = "\n".join(precheck.message_and_scripts(self.setup(d, s, msg="Light and long-lasting. Try it."), 5))
        for want in ("exactly one of its claims", "one sentence", "1 hooks", "differs from ad version", "not exactly in",
                     "no shot shows the visual proof", "without gaps", "AC01 are listed but not said", "call to action"):
            self.assertIn(want, probs)


    def test_dropped_qualifier_fails(self):
        import precheck
        s = self.good()
        s["body"][0]["on_screen_text"] = ""
        s["body"][0]["voiceover"] = "It goes on uneven."
        with tempfile.TemporaryDirectory() as d:
            cfg = self.setup(d, s)
            (Path(d) / "quotes.json").write_text(json.dumps([{"quote_id": "Q044",
                "quote_verbatim": "sometimes it goes on uneven"}]), encoding="utf-8")
            cfg["hedge_words"] = ["sometimes"]
            self.assertTrue(any("drops its qualifier sometimes" in p for p in precheck.message_and_scripts(cfg, 5)))
            s["body"][0]["voiceover"] = "Sometimes it goes on uneven."
            (Path(d) / "scripts.json").write_text(json.dumps([s]), encoding="utf-8")
            self.assertFalse(any("qualifier" in p for p in precheck.message_and_scripts(cfg, 5)))


class TestReopen(unittest.TestCase):
    def test_reopen_supersedes_later_approvals(self):
        import record_approval as ra
        with tempfile.TemporaryDirectory() as d:
            st = Path(d)
            (st / "run_status.json").write_text(json.dumps({"project": "x", "current_step": "done", "updated_at": "t",
                "steps": {s: "done" for s in ra.STEPS}}), encoding="utf-8")
            (st / "approvals.json").write_text(json.dumps([
                {"checkpoint": "insights", "approved_ids": ["I01"], "rejected_ids": [], "notes": "", "result": "approved", "timestamp": "t"},
                {"checkpoint": "concepts", "approved_ids": ["CN01"], "rejected_ids": [], "notes": "", "result": "approved", "timestamp": "t"},
                {"checkpoint": "briefs", "approved_ids": ["B001"], "rejected_ids": [], "notes": "", "result": "approved", "timestamp": "t"}]),
                encoding="utf-8")
            for f in ("verify_step2.md", "verify_step3.md", "verify_step5.md", "fixlog_step3.md"):
                (st / f).write_text("PASS", encoding="utf-8")
            t = ra.Tracker({"_state_dir": st, "_project_name": "x"})
            with self.assertRaises(Exception):
                t.set("step3", "running")
            gone = t.reopen("step3", "visual proof changed")
            # old checker verdicts for step 3 and later are moved aside, never shown for the new output
            self.assertFalse((st / "verify_step3.md").exists() or (st / "verify_step5.md").exists()
                             or (st / "fixlog_step3.md").exists())
            self.assertTrue((st / "verify_step2.md").exists())
            self.assertEqual(len(list((st / "superseded").rglob("*.md"))), 3)
            self.assertEqual(sorted(gone), ["briefs", "concepts"])
            self.assertIsNone(t.show("concepts"))
            self.assertEqual(t.show("insights"), ["I01"])
            steps = json.loads((st / "run_status.json").read_text())["steps"]
            self.assertEqual((steps["step3"], steps["step4"], steps["step2"]), ("running", "not_started", "done"))
