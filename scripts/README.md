# scripts/: the counting layer

Standard library only (Python 3.12). Run from the repo root. Every script reads thresholds from
settings.json plus projects/<name>/project.json, prints a short summary, exits 1 on failure.

| Step | Script | Does |
|------|--------|------|
| any | `validate_state.py --step N` | Fail-fast gate: upstream state files vs schemas, duplicate IDs, unknown ID references |
| any | `check_tags.py FILE...` | Reports: 6 sections + tags; other .md: tags; JSON: valid source_tags per record |
| 0 | `check_claims.py --text "..."` | Screen one claim's wording before adding it to allowed_claims |
| 1 | `ingest_quotes.py raw/x.csv` | CSV -> state/quotes.json: Q### IDs, age_band, dedupe, thread cap, region flags, language/gloss |
| 1 | `verify_quotes.py` | Quote text must appear in saved source (raw/sources/index.csv: url,file); fails above spot_check_max_error_rate |
| 1 | `spot_check.py sample` / `score --errors Q..` | Random sample of tagging for review; pass/fail on error rate |
| 1 | `competitor_winners.py` | days_live, is_winner (>= competitor_winner_min_days) |
| 2 | `score_insights.py` | Scores 5 criteria out of 25 (frequency by unique users, intensity 1-3 average, 3 cited judged scores); needs a quote under 24 months and 2 source types; product_fit 1 = rejected |
| 3 | `check_concepts.py` | Persona quote minimum, concepts per persona, final count range, cold start proof |
| 3-4 | `budget_gate.py --count N` | Min spend per ad and how many ads the test budget funds |
| 4-5 | `name_ads.py` | ad_name = BRAND_AWARENESS_FORMAT_CN##_V###; briefs get ad_name and min_spend |
| 4-5 | `check_claims.py` | Allowed claims only, banned wording, ASCI screen; hooks: cited usable quotes, wording_check, real-quote formats |
| all | `check_report.py state/stepN_report.md` | 6 sections in order, every statement tagged, assumptions listed |

Usable quote = verified and not flagged duplicate / over_thread_cap / stale / unverified.
`project.cold_start` defaults to true when absent (blocks review and statistic proof).

Tests: `python -m unittest discover -s tests` (fixture: tests/fixtures/face_serum_quotes_test.csv, synthetic).

| evidence_check.py | Evidence gate before Step 2: recent usable quotes, distinct people and source types per source and in total, against settings.evidence_gate. Exit 1 = top up Step 1. |
| merge_ads.py | Builds competitors.json from collected ads (ads_candidates.csv) plus the agent's judgments (ads_tags.csv); claims must appear word for word in the ad. |
| count_terms.py | How many competitor ads or quotes mention a theme (regex, whole words), with IDs; backs every "most / none / N say X" report line. |
| step1_stats.py | Every number a Step 1 report needs (per source collected/tagged/usable/recent, own share, Ingredients, intensity, age, region, flags), each line tagged [COUNT]. |

| readable.py | Plain-language page for each step (what it produced, exact customer words, decisions, next steps by hand, how it was checked). insights_readable.py is the Step 2 shortcut. |
| approval_drift.py | What changed in spot-checked quotes since the reviewer approved them (pasted into the report as printed). |
| quote_context.py | Attaches the full original comment to each quote that is an excerpt, copied by script, so no quote is read out of context. |
| awareness.py | Counts each concept's buyer stage from its persona quotes and writes the reason (Step 3). |
| (precheck) message_and_scripts | Step 5: single-minded message holds one claim; scripts have 2-3 real hooks, timed shots, the visual proof, claims word for word, exact customer words and the call to action. |
