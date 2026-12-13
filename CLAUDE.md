# Creative Strategy Workflow: universal rules

Accuracy-first pipeline from product truth to creative brief (Steps 0-5).
Step 6 (test and learn) comes later; keep every field it needs (status, ad_name, hypothesis, success_metric).

## Locked glossary (use these words only in these meanings)
- **Quote**: one verbatim customer statement from one public source, with URL, date and platform. Never paraphrased.
- **Ingredient**: a building block tagged on a quote, one or more of: moment, words, failed attempt, belief, desire, objection.
  Intensity 1-3 (passing mention / clear frustration / changed behaviour). Full rules: docs/workflow.md.
- **Insight**: a pattern backed by several quotes from >= min_source_types_per_insight source types, scored against settings thresholds.
- **Angle**: the strategic argument for why the product solves an insight; one angle per insight per concept.
- **Persona**: a group of buyers defined by shared insights; needs >= min_quotes_per_persona quotes or it does not exist.
- **Concept**: one persona + one insight + one angle + one proof type; the unit we test.
- **Iteration**: a variant of a concept that changes one element (hook, format or awareness level) only.
- **Hook**: the first 3 seconds / first line of an ad; must come from quote language or a tagged source.

## Source tags (mandatory)
- Every statement in an output file carries one of: [Q###] quote, [T##] truth sheet / product fact, [C###] competitor record, [S##] source-plan record backed by a saved web check, or [ASSUMPTION].
  A workflow record may be cited by its own ID: [AC##] claim, [PR##] proof, [LP##] landing page section,
  [I##] insight, [CN##] concept, [V###] ad version, [B###] brief. precheck requires every cited ID to exist and
  every fact, claim, proof, page or ad cited to be about the line (it shares a word or figure with it).
- Untagged statements are forbidden. A step that produces one has failed.
- A number or table row computed by a script (counts, totals, shares) takes [COUNT], in any section of a
  report; it is not allowed in JSON source_tags.
- A value read from settings.json or project.json (target CPA, budget, thresholds) takes [SETTING] in a report;
  precheck requires the value on the line. Never borrow a fact tag for it.
- Lines under "What I did" that only describe an action (not a fact) take [PROCESS]. Never borrow
  an unrelated ID to make a line pass; a wrong tag is worse than [ASSUMPTION].
- [ASSUMPTION] items must also be listed under "Assumptions" in that step's report.

## Scripts count, AI judges
- Always done by scripts/, never by the model: quote verification against source, dedupe,
  counts, averages, scoring arithmetic, claim matching against allowed_claims, ad naming,
  buyer stage (awareness.py) and attaching each quote's full comment (quote_context.py).
- The model judges meaning (clustering, insight wording, angle choice, creative writing).
- If a script is missing for a counting task, stop and say so; do not count by hand.

## Never hardcode thresholds
- Read settings.json for workflow defaults.
- Read the active projects/<name>/project.json for brand, currency, region, target_cpa, budget.
- Project values override settings values when both exist.

## Fail fast
- Before any step runs, validate its upstream state/<project>/ files against schemas/.
- If a file is missing, empty, or fails its schema: stop with a clear error naming the file and field.
- Never fill a gap with invented data to keep going.

## Guardrails
- Claims: only claims in state/<project>/allowed_claims.json may appear in angles, ads or briefs (matched by script);
  a product fact that is not a claim is never ad wording.
- ASCI: run the ASCI cosmetic/health checklist on every concept and brief (no cure/treat/heal,
  no unsubstantiated "clinically proven", no before/after implying drug action, no disparagement).
- Cold start (no reviews or stats yet): block review-based and statistic-based ads;
  allow filmable demo proof (texture, application, visible process).
- Evidence gate: Step 2 starts only when scripts/evidence_check.py passes (settings.evidence_gate);
  otherwise top up Step 1. Sources are chosen by tested yield (collect.py try USEFUL), not reputation.
- Data age: use settings.data_age_months bands (hooks vs insights); flag older items, do not use them as primary proof.
- Region confidence on every quote: confirmed / inferred / unknown. Only confirmed or inferred count toward region claims.

## Handoff contract
- Each step writes a schema-valid data file in state/<project>/ AND state/<project>/stepN_report.md.
- The report has exactly 6 sections, in this order:
  1. What I did
  2. Key results
  3. Assumptions
  4. Gaps and risks
  5. Decisions needed
  6. Notes for the next agent
- A workflow rule is added to docs/report_rules.md together with the check that enforces it, in the same change
  (a rule only a person can judge names the verifier). A rule that exists only as words is caught by nobody until the end.
- Shared report rules: docs/report_rules.md (one list for every step; enforced by scripts/precheck.py).
- Write reports for a non-technical reviewer: plain words, short lines, tables for lists,
  one line per finding, source tags at the END of each line. No jargon, no field names in prose.
- Reviewer feedback after a step is saved to state/<project>/feedback_stepN.md and the step's agent
  is rerun to apply it. Agents act on that file, never on paraphrased feedback in a prompt.
- The next step reads the report and the data file; nothing else is passed between agents.
- Approvals live in state/<project>/approvals.json, written only by scripts/record_approval.py.
  Agents read approved IDs with `record_approval.py show <checkpoint>`, never from chat.

## Token discipline
- Scripts print summaries (counts, failures, samples), never whole files.
- Subagents return at most a 5-line summary to the main session; detail lives in state/<project>/.
- Read state files selectively (by ID or field), not in full, when they are large.

## Folders
- raw/<project>/ inputs as received (never edited) | state/<project>/ step outputs (AI tag files in state/<project>/tagging/) | scripts/ deterministic tools
- schemas/ one JSON schema per state file | projects/<name>/ project config
- .claude/agents/ step subagents | .claude/skills/creative-run/ the orchestrating skill
