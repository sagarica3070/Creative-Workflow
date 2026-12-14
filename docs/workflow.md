# Creative strategy workflow (accuracy-first version)

Source of truth for every agent and script.
Turns real customer evidence into research-backed concepts and production-ready ad briefs (Steps 0–5),
with guardrails that stop agents from inventing facts, misreading terms or passing broken data between
steps. Step 6 (reading ad results) is planned, not built.
Where this file and an agent file disagree, this file wins.

## Part A: Ground rules for every step

### A1. Locked glossary
| Term | Exact meaning | Example |
|---|---|---|
| Quote | Verbatim customer words from a real source | "My clothes stick after lotion" |
| Ingredient | Moment / Words / Failed attempt / Belief / Desire / Objection | |
| Insight | A hypothesis about why customers behave a certain way, backed by quote IDs | "They skip moisturiser because comfort beats hydration" |
| Angle | The reason to buy we choose to argue | "Hydration without the sticky layer" |
| Persona | A customer group defined by a shared moment, backed by quotes | Gym-goer |
| Concept | Angle + Persona + Awareness level + core idea | |
| Iteration | Same concept, different hook, format or visual | |
| Hook | First line or first visual moment | |

### A2. Every statement carries a source tag
| Tag | Means |
|---|---|
| [Q012] | Backed by a customer quote |
| [T04] | Backed by the product truth sheet |
| [C007] | Backed by a competitor ad record |
| [ASSUMPTION] | No evidence yet; must be shown at the next checkpoint |
An untagged statement is not allowed in any output file. This one rule catches most hallucinations.
(Implementation additions, agreed during the dry run: [S01] = a source-plan record backed by a saved
web check in raw/<project>/source_checks_*.md; [PROCESS] = an action line under "What I did".)

### A3. Fixed file contracts between steps
Each step writes one file in a fixed format to a shared state/ folder. The next step checks the file
first (required columns present, every ID resolves) and stops with an error if anything is missing,
rather than guessing.

### A4. Scripts count, AI judges
| Done by a script | Done by AI (with anchored rules) |
|---|---|
| Verifying quotes match the source word for word | Tagging ingredients |
| Deduplication and per-thread caps | Writing insights |
| Frequency counts | Purchase relevance, product fit, differentiation scores |
| Claim matching against the allowed list | Angles, hooks, concepts, briefs |
| Naming-convention generation | Interpreting results |
| Reading the Meta CSV and grouping results by tag (Step 6, planned, not built) | |

### A5. Default numbers are settings, not facts
Thresholds such as 18/25, 60+ days or a 30% hook rate are starting heuristics. Keep them in one
settings file and tune them per brand once real data exists.

## Part B: One subagent per step
Each step runs in its own subagent (Claude Code) or its own fresh chat (other agents, see AGENTS.md)
that sees only the files it needs. A fresh agent cannot carry over
assumptions from earlier steps or grade its own work.

| Step | Subagent | Reads | Writes |
|---|---|---|---|
| 0 | Product truth agent | Product URL, brand documents | truth_sheet, allowed_claims, proof_inventory, landing_page_snapshot |
| 1 | Research agent | truth_sheet, approved source plan | quotes, competitors |
| 2 | Insight agent | quotes, competitors, truth_sheet | insights |
| 3 | Strategy agent | Approved insights, quotes, allowed_claims, proof_inventory | concepts |
| 4 | Concept agent | Approved concepts, quotes, allowed_claims | ad_variants |
| 5 | Brief agent | ad_variants and every linked ID | briefs |
| 6 (planned, not built yet) | Learning agent | Meta CSV, briefs, insights | results_by_tag, learning_log, insight statuses |
| Before each checkpoint | Verifier agent | The step's output and its sources | Verification report |

Rules
- Scripts (quote verification, dedupe, counting, claim matching, naming, CSV parsing) are tools the
  subagents call, not subagents.
- The verifier agent checks every output against its sources before a human checkpoint. It reports
  problems and never edits.
- No subagent reads the chat history. Everything passes through state/ files, so nothing depends on memory.

### Handoff report: every subagent writes one
| Report section | Contains |
|---|---|
| What I did | Inputs used and counts at each stage (for example 214 scraped, 163 verified, 141 after dedupe) |
| Key results | Top items with their IDs |
| Assumptions | Every [ASSUMPTION] flag |
| Gaps and risks | Thin evidence, missing sources, weak region data |
| Decisions needed | Exactly what the human must approve, by ID |
| Notes for the next agent | What the next step must watch for |
The next agent reads the data file plus the Assumptions, Gaps and Notes sections. The human reads
the whole report at the checkpoint.

## Step 0: Product truth sheet
Lock what is true about the product and offer before anything creative happens.
Input: product page URL, product details from the brand, test reports, reviews, current offer.
1. Read the landing page and record its headline, above-the-fold promises, price, offer, and whether
   reviews or a demo are shown.
2. Fill the truth sheet. Each line gets an ID (T01, T02…) and a source (brand document, test report, landing page).
3. Build the allowed-claims list: exact claim wording plus its evidence. Use an allowed list, not a
   banned list, because AI can invent claims no banned list predicts.
4. Build the proof inventory in two parts: existing proof (reviews, ratings, test data) and creatable
   proof (demos you can film: jeans test, jewellery test, tissue test).
Guardrails
- No claim enters the allowed list without a source. "Non-sticky" needs at least a filmable demo;
  "24h hydration" needs test data.
- Skin and health claims follow ASCI guidelines and cosmetic rules (no treating or curing conditions).
  Treat this as a checklist, not legal advice; have a qualified person review borderline claims.
- Cold start (no reviews or data): ads relying on reviews, ratings or numbers are blocked. Demo-based
  proof ads are allowed.
Output: truth_sheet (T-IDs), allowed_claims, proof_inventory, landing_page_snapshot

## Step 1: Customer research
Collect real customer evidence for the 6 ingredients, plus competitor claims. Research covers the
whole category (competitors' buyers, other blush formats), not only our product: the category shows
the problem; our own reviews supply proof, hook wording and a reality check (about 15% own / 85% category).
1. Collect raw data with scripts/collect.py (Firecrawl API) into raw/ files. The AI never types quotes itself,
   and the user is never asked to paste reviews.
2. Strip usernames. Keep source URL, platform, date, thread ID, region and region confidence
   (confirmed, inferred or unknown).
3. Verify quotes (script): every quote must appear word for word in a raw file, or it is rejected.
4. Deduplicate (script): remove identical or near-identical text, count each user once per pain,
   cap each thread at 3 quotes.
5. Tag (AI): one or more ingredients per quote, plus intensity:
   1 = mentioned in passing, praise, a wish, a belief, or a plain complaint stated flatly
       ("lotion is a bit sticky", "I find it patchy");
   2 = clear frustration: emotion ("I hate how my clothes stick", "so annoying") or one failed
       attempt described ("it doesn't stay at all", "lasted only 2 hours");
   3 = changed behaviour or strong emotion: switched, stopped using or buying, did not buy again,
       repurposed (uses a lipstick as blush), gave away or decluttered; repeated effort the customer states ("tried 2-3 different brands", "the blushes I have bought so far",
       "no matter how much I apply"; a general "many blushes don't stay" with no stated effort is 2);
       a habitual workaround ("I usually mix it with vaseline"); or strong emotion
       ("NEVER going back"). Script-checked by settings.changed_behaviour_pattern.
   Score like cases alike. Intensity is judgment, so two careful judges will differ on a few
   borderline quotes: the verifier fails the step on intensity only when its disagreements exceed
   settings.intensity_max_disagreement_share of all quotes; below that it lists them for the reviewer. When several quotes from one thread tie on intensity for the 3-per-thread
   cap, the most recent one counts first.
6. Keep the original language (Hinglish etc.) and add an English gloss in a separate column. Never
   overwrite the original.
7. Tag every quote with an age band (under 12 months, 12–24 months, over 24 months) and apply the
   data age rule below.
8. Human spot-check: review a random 10% of tags. More than 2 in 10 wrong means rerun tagging with
   corrected examples.
9. Competitor records (C-IDs): brand, ad text, format, Ad Library start date, days running. Running
   60+ days is a sign the message probably works, not proof.

Source quality
| Quality | Source |
|---|---|
| High | Own reviews, DMs, customer emails, buyer surveys |
| High | Nykaa / Amazon.in 3-star reviews of competing products |
| Medium | Instagram comments under competitor ads and influencer reels |
| Medium | Reddit (r/IndianSkincareAddicts) |
| Low | Blogs and general Google results (mostly skip) |

Source plan (first task of Step 1): the research agent proposes 3–5 sources where this product's
buyers actually talk. The human approves the plan before any scraping.
| Product type | Where buyers talk |
|---|---|
| Beauty and personal care | Nykaa, Amazon, Instagram comments, Reddit |
| Gadgets | Amazon, Flipkart, YouTube review comments, Reddit |
| Apps and software | Play Store, App Store, G2, Reddit |
| Local services | Google Maps reviews, Justdial |
| Courses and info products | YouTube comments, Reddit, Quora |

Region confidence: confirmed when the platform fixes it (amazon.in, a city subreddit); inferred when
guessed from language or slang; unknown otherwise. Never present an inferred region as confirmed.

Tools
| Tool | Free limit | Use for |
|---|---|---|
| Firecrawl API via scripts/collect.py | Free plan credits per month | Flipkart reviews, Reddit threads, Nykaa pages, product page, web search for the source plan |
| Firecrawl data provider Adyntel via collect.py ads | Same credits | Competitor Meta ads (Ad Library) |
| Firecrawl connector or a browser tool, if the agent has one | - | Fallback when a site blocks the script |
Not supported yet: Instagram comments and YouTube comments.
Manual paste is not used: collection is automatic, and the user is never asked to copy reviews.

Collection rules
1. Each source is test-collected first (collect.py try / run --test) and kept only if it returns usable rows
   with date, URL and region fields.
2. At least two source types, so Step 2's two-source-type rule holds.
3. Every run has a credit cap (settings.collection.max_credits); the plan shows the estimate first.
4. Competitor products' reviews are kept only inside settings.collection.competitor_stars (2–4 stars by default).
5. Raw files are saved once and reused across batches; saved pages are never paid for twice.
6. Credits used per run are logged (raw/<project>/credit_log.csv) and reported in the step report.

Data age rule: recent quotes carry full weight; quotes older than 24 months only support what recent
quotes already show.
| Age | How to use it |
|---|---|
| Under 12 months | Full weight. Can be used for hooks and customer lines. |
| 12–24 months | Full weight for insights. Check the wording still sounds current before using it in hooks. |
| Over 24 months | Supporting evidence only. Counts toward an insight only if a recent quote says the same thing; never quoted in an ad. |
Don't rely on old data for exact customer words in hooks, product-specific complaints, anything
time-sensitive (prices, trends, platform habits), or testimonials shown inside the ad.
Old data is fine for deep, lasting pains and desires, confirming a pattern (a 2022 and a 2026 quote
saying the same thing), and spotting patterns to check in fresh data.
Sort scrapes by most recent, not most helpful.
Evidence rules (learned on the first live run, December 2026)
1. Pick sources by tested yield, not by reputation. Every planned job gets a one-page test
   (`collect.py try`); the test reports USEFUL rows = recent (under 24 months) and at least
   settings.collection.min_useful_chars long. A job with fewer than min_useful_rows_per_test
   useful rows is dropped or kept to 1 page. (Marketplace reviews of competitors were mostly
   one-word praise; Indian Reddit problem threads gave 5-10x more usable quotes per credit.)
2. Recent beats old. Choose threads and sort orders that return the last 24 months. Older
   quotes are kept, never deleted, but count only beside a recent quote saying the same thing.
3. Every audience topic in the plan (for blush: oily skin and fading, dusky/deep skin and shades,
   liquid vs cream vs powder, too pigmented or hard to blend, budget) needs a source that
   actually returned usable quotes. A topic with 0 is a gap to top up, not a finding.
4. The 3-per-thread cap stays: one busy thread must not look like many separate people. More
   evidence comes from more threads, not from lifting the cap.
5. Evidence gate before Step 2 (scripts/evidence_check.py, thresholds in settings.evidence_gate):
   enough recent usable quotes, from enough distinct people, from at least 2 source types.
   Below the gate, Step 1 is topped up (new sources S##, tested, approved, collected, tagged)
   before the spot-check is approved. Step 2 never starts on thin evidence.
6. Every Firecrawl call is logged with its credits (raw/<project>/credit_log.csv); each part of
   Step 1 has a hard cap (settings.collection.max_credits). At the cap the script stops and the
   reviewer decides.
7. Competitor ads come from the Meta Ad Library through `collect.py ads` (brands and their web
   domains in project.json "competitor_ads"; empty lookups are free, each page of about 25 ads
   about 9 credits, cap settings.collection.max_credits.ads). The library lists a brand's most-shown
   ads first, so big brands' first pages are often sales and other products: a script keeps only
   ads whose text mentions the category (project.json category.ads_keep_pattern) and merges copies.
   Keyword search across all brands works only with a SPECIFIC phrase that names the product
   type the way ads do (tested 2026-12-12: "liquid blush" 38% of ads about blush, 8 real brands;
   "Blush Hour" 29%, mostly small sellers; "cream blush" 13%; the single word "blush" 0%: it
   matches images and landing pages, not ad text). The `ads` command prints each search's share of
   ads about the category; under settings.collection.ads_min_relevant_share it is marked LOW
   YIELD: make the phrase more specific or drop it before paying for more pages. The agent judges only format, angle, awareness and which
   claims the ad states (copied word for word, checked by scripts/merge_ads.py).
8. Reports say only what the evidence says. Every "how many / none / most" sentence is counted by
   scripts/count_terms.py; judgments are tagged with the IDs they rest on, never [COUNT]; the
   agent runs a self-check (agent file, "Report self-check") before the verifier sees the report.
   Lesson from the first run: the facts were right, but report wording overstated them twice and
   each verifier round stopped the run.
9. Quotes keep the customer's exact characters (curly apostrophes, emoji, case): merge_tags.py
   copies the matching span from the collected text, never the agent's excerpt, and
   verify_quotes.py requires an exact match (only spacing may differ).
10. Report numbers come from scripts/step1_stats.py, evidence_check.py, count_terms.py or
   `collect.py credits`; competitor claims must be statements about the category product
   (merge_ads.py rejects keyword lists and claims made about another product in the ad).
11. precheck faithful_wording (every step): a product named beside a quote must be in that quote; fact wording outside the allowed claims is refused in angles, hooks, briefs and report lines; only real tag kinds; competitor tags must be about those ads. After every step, scripts/readable.py writes a plain-language page for the reviewer (product_readable, research_readable, insights_readable, concepts_readable, ads_readable, briefs_readable .md): what was produced, customers' exact words, what each decision means, what to do next by hand, and how it was checked. precheck fails a step whose page is missing or out of date. Report rules for every step live in one file, docs/report_rules.md (agents link to it; nothing is copied). Fix-round notes go to state/<project>/fixlog_stepN.md, never the report. Every step (0-5) runs scripts/precheck.py before its report is checked: schemas, tags, the step's scripts re-run on a copy, and report wording (counts, quoted words, absolute statements). It also fails: numbers on [PROCESS] lines (counts come from scripts as [COUNT]); [COUNT] lines with no script number; [ASSUMPTION] lines not repeated under Assumptions; and quotes at intensity 2-3 without a failed attempt or objection tag (praise, a wish or a belief is intensity 1). Quotes whose words state a past behaviour change (settings.changed_behaviour_pattern: switched, stopped using, repurposed) must be intensity 3. Quote links must be the discussion page, never an image file. Customer words are never edited: quote text is copied from the source by script, and a changed text after approval fails unless it now matches the source exactly. What changed in spot-checked quotes since approval is printed by scripts/approval_drift.py (record_approval saves what the reviewer saw) and pasted under Decisions needed as printed; insights, concepts and briefs may name the region (e.g. "Indian women") only when at least settings.region_claim_min_share of their quotes have a confirmed or inferred region; "only one ad" / "none are" statements need a script count; ad claims must be whole words copied from the ad, with any condition kept (merge_ads rejects a claim cut mid-word); report quotes picked as strongest or as hooks must be usable (not over the thread cap, stale or duplicate); the report refers to the intensity definitions by name instead of restating them; the report may not claim any other change, and never compares with an earlier fix round or lists quotes changed in one, even under What I did (the reviewer only saw what they approved). Report numbers must equal what the scripts print now (precheck re-runs them). Changes since approval are a decision for the reviewer to re-confirm, not a step failure. Mechanical slips are fixed automatically; the verifier then judges meaning only.
12. Each quote keeps its source ID, so the report shows usable quotes per source and the gate
   can name the thin ones. Numbers computed by a script carry the [COUNT] tag.

Output: quotes (Q-IDs, verified, deduplicated, tagged), competitors (C-IDs)

## Step 2: Insights and scoring
1. Find tensions (AI) with 5 comparisons: Desire vs Failed attempt, Belief vs Product truth,
   Moment vs Desire, Customer words vs Competitor claims, Objection vs Proof.
2. Write each insight as a hypothesis: "We believe [who] wants [desire], but [obstacle], because
   [reason]," plus supporting Q-IDs. Then the evidence against it: quotes that point the other way,
   other ways to read the same quotes, and what research would confirm or disprove it. A script counts
   people on each side and sets confidence (high / medium / low, settings.insight_confidence); an
   insight contradicted by as many people as support it is parked as contested.
3. Score each insight with the anchored rubric below.
4. Accuracy rules: support from at least 2 different source types; product fit = 1 means rejected,
   whatever the total; a score without cited IDs is invalid and gets redone.

| Criterion | Scored by | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|---|
| Frequency | Script | 1–2 unique sources | 3–5 | 6–10 | 11–14 | 15+ |
| Intensity | Script (average of tags) | below 1.4 | 1.4–1.8 | 1.8–2.2 | 2.2–2.6 | above 2.6 |
| Purchase relevance | AI, cites Q-IDs | No link to buying | Mild wish | Clear want | Spends money or effort on it | Already paying for failed fixes |
| Product fit | AI, cites T-IDs | Doesn't solve it | Indirectly | Partly, no proof | Clearly, creatable proof | Clearly, existing proof |
| Differentiation | Script + AI | Most competitors say it | Several | A few | One | None say it this way |

Data age in scoring: an insight needs at least one supporting quote under 24 months old. Quotes over
24 months count toward frequency only when a recent quote says the same thing; otherwise the insight
is parked as "needs fresh evidence."
Default thresholds: 18+ make ads; 13–17 test one concept; below 13 park.
Output: insights (I-IDs, scores, cited IDs, status = untested)
Checkpoint 1 (human): review insight, score, top 3 quotes and any [ASSUMPTION] flags; approve by ID.

## Step 3: Personas, angles and the concept matrix
1. Personas come from evidence: each needs at least 5 supporting quotes sharing a moment. Suggested
   personas stay hypotheses until quotes confirm them; unsupported ones are flagged [ASSUMPTION].
2. Build angles from approved insights using the lenses: pain, desire, failed attempt, contrarian,
   enemy, gap, mechanism. Write them in customer language.
3. Combine into concepts: Angle × Persona × Awareness level.
4. Eligibility gates before ranking. Remove a concept if its awareness level needs proof you don't
   have, its persona fails the evidence check, or its angle needs a claim not on the allowed list.
5. Rank the remaining concepts by insight score.
6. Diversity rules: no two concepts share both angle and persona; at most 2 concepts per persona.
7. Budget gate: number of concepts = test budget ÷ (target CPA × 2–3).

Hierarchy: Angle (the argument) -> Concept (angle + persona + visual proof + counted opening) -> Brief (hypothesis, single-minded message, claims, proof) -> Script (hooks H1-H3 on one film body, timed shot list, word-for-word voiceover and on-screen text; Step 5, scripts.json). Visual proof is chosen at concept stage and may be a planned demo.

Buyer stage is counted, not judged: scripts/awareness.py classifies each persona quote (names our product or reviews it = PRA; tried a fix that failed or reviews a rival = SA; states the problem, moment or want = PA; otherwise UN) and takes the largest group if it holds settings.awareness_min_share; a mixed persona gets the less aware stage and Step 4 tests the other. Quotes cut from a longer comment carry the full comment as context (scripts/quote_context.py).

| Awareness level | Customer thinking | Lead with |
|---|---|---|
| Unaware | "That's just life" | Moments |
| Problem-aware | "I'm burnt out" / "I hate sticky lotion" | Exact words + beliefs |
| Solution-aware | "I've tried stuff" | Failed attempts |
| Product-aware | "Seen it, not sure" | Proof + objections |
| Most aware | "Want it, not yet" | Offer and urgency |
Output: concepts (CON-IDs linked to I-, A- and P-IDs, awareness level, rank)
Checkpoint 2 (human): choose the final concepts from the ranked list (default 3–5).

## Step 4: Concept engine
1. Choose visual proof first, from the proof inventory. A concept with no visual proof goes back to Checkpoint 2.
2. Generate 10–20 hooks per concept, each citing the Q-IDs it came from. A hook with no Q-ID fails.
3. Hook checklist: specific, customer words, one idea, works with the visual, implies the promise.
4. Claims check (script): every claim in a hook or script must match the allowed-claims list.
   Unmatched claims are blocked and listed.
5. Format rules: Notes-app or Reddit-screenshot ads use only real quotes from the database, with
   permission where needed; a dramatisation is labelled as one. UGC testimonials come only from real
   users; paid creators follow ASCI disclosure rules and never pose as unpaid customers.
6. Quantity = concepts × hooks × formats, sized by the budget gate (5 × 3 × 2 = 30 with enough
   budget; 3 × 2 × 1 = 6 with a small one).
Formats: Demo / one-take; Jewellery test; Side-by-side; Texture close-up; UGC testimonial (real user);
Notes app / Reddit screenshot (real, verified quote); Us vs them; Premium static.
A new concept changes the angle, persona or core idea. An iteration changes the hook, headline,
format, colour or model.
Output: ad_variants (hook, Q-IDs, format, claim-check result; the visual proof comes from its concept's proof_id)

## Step 5: The brief
| Field | Source |
|---|---|
| Objective | Concept |
| Hypothesis | "We believe [P] at [awareness] will buy because [I]. We'll know if [metric]." |
| Target persona + awareness | P-ID |
| Insight | I-ID |
| Angle | A-ID |
| Single-minded message | The one thing to remember |
| Hooks (3) | With Q-IDs |
| Opening scene | Moment quote Q-ID |
| Customer lines | 3–5 Q-IDs |
| Promise | Allowed claim (T-ID) |
| Mechanism | T-ID |
| Visual proof | Proof inventory |
| Format, visual concept, art direction | Step 4 |
| Must avoid | Competitor clichés (C-IDs) + blocked claims |
| Landing page match | Is the hook's promise visible above the fold? If not, flag: update the page or change the hook |
| Ad name | Generated by script |
| Success metric + minimum data | Settings |
Naming convention: CON03_A02_P02_PA_DEMO_H1_v1 (Concept 03, Angle 02, Persona 02, Problem-aware,
Demo, Hook 1, version 1). Awareness codes UN / PA / SA / PRA / MA. Format codes STAT / DEMO / UGC / SBS / TEX.
Checkpoint 3 (human): review brief, claim-check result, landing-page match and all [ASSUMPTION]
flags. Nothing goes to production with an unresolved flag.
