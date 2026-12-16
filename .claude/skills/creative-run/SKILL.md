---
name: creative-run
description: "Run the accuracy-first creative strategy workflow (Steps 0–5) for a project, with human checkpoints"
argument-hint: "<project> [start|status|approve|resume]"
---

# /creative-run

Arguments: `$ARGUMENTS`. Accept either order: `<project> <command> ...` or `<command> <project> ...`.
Commands: start, status, approve, resume. No command given: treat as status.
In everything below, P = the project name and every script gets `--project P`:
`python scripts/<script>.py --project P ...`. Run tracking lives in state/P/run_status.json and
state/P/approvals.json and is changed ONLY through `scripts/record_approval.py`.

## Commands

**start P**
0. `python scripts/doctor.py`: checks Python, files, write access and that a key exists. Fix any FAIL
   line (it says how) before going on; use the Python command it names for every script.
1. If projects/P/project.json is missing, or lacks any of brand, product, product_url, currency,
   target_cpa, test_budget, region: ask the user for the missing values in one message, then write
   the file (numbers as numbers; add `"cold_start": true`). Never invent a value.
   Then add the product category to the same file as `"category"`: `name` (the product type in buyers'
   words, e.g. "vitamin C serum"), `ads_keep_pattern` (regex: an ad is about this category: the type,
   its plural and the body area or problem it is for), `ads_other_products_pattern` (regex: other
   products a competitor ad may also sell) and `product_type_terms` (products in and next to the
   category that a quote might name) and `competitor_price_band` ([low, high] in the project's currency:
   the price range of comparable competitors). Propose these yourself from the product page and category,
   show them to the user in one short table, and write them; change them if the user objects.
   Scripts refuse to run Step 1 without them (lib.category).
2. `python scripts/record_approval.py --project P init` (creates state/P/, raw/P/, run_status.json,
   approvals.json). If it says run_status already exists, stop and suggest `resume`.
3. Web access check: `python scripts/collect.py --project P check`.
   - OK: agents collect and check sources themselves through scripts/collect.py. Nothing manual.
   - No key: tell the user, once, in plain words: "Research needs a Firecrawl API key (free plan
     works). Get it at firecrawl.dev > API Keys, then paste it here or into a file named .env in
     the project folder as FIRECRAWL_API_KEY=fc-..." If they paste it in chat, write it to .env
     yourself (.env is git-ignored; never echo the key back, never commit it), rerun check.
     This is the only setup step a user ever does.
4. Create raw/P/brand/. If it is empty, ask the user to put brand documents there (labels,
   ingredient list, test reports) and stop; otherwise continue with the run order at Step 0.

**status P**
Run `record_approval.py --project P status` and
`report_section.py --project P latest "Decisions needed"`. Show both outputs. Nothing else.
If run_status.json is missing, say "P has not started; run `/creative-run start P`".

**approve P CHECKPOINT IDS|all [notes]**
Run `record_approval.py --project P approve CHECKPOINT IDS --notes "<notes>"`. If it fails, show
its output and stop. Then regenerate that step's page (`readable.py --project P --step N`) so it records the approval. If it succeeds, continue as in resume.

**resume P**
First `python scripts/doctor.py --project P`; stop on any FAIL line and show it.
Run `record_approval.py --project P status` and act on current_step and its status:
- not_started or running: run that step from the run order (running = interrupted; redo it).
- awaiting_approval: show that checkpoint again (see Checkpoints) and stop.
- verifier_failed: show `report_section.py --project P verify N` and stop.
- done: say the run is complete and where the briefs are (state/P/briefs.json).

To re-run a step that is already done (approved or finished), use
`record_approval.py --project P reopen <step> --reason "..."`: it supersedes that approval and every later one
and resets later steps, so nothing approved for the old output carries over.

Before sending a fix round, read each finding against the source it quotes; send only findings the source
supports, and report the rest as a fault in the check (docs/report_rules.md 32).

## Run order
One subagent per step, one at a time, never in parallel. Before each agent:
`record_approval.py --project P set <step> running`. Agent prompt: "Project: P." plus the step
line below, nothing more. Never put approved IDs in a prompt; agents read approvals.json.

| step | agent | prompt adds | after the agent |
|---|---|---|---|
| step0 | step0-truth | "Run Step 0." | `set step0 done`, go to step1a |
| step1a | step1-research | "Run Part A only." | `set step1a awaiting_approval`, CHECKPOINT sources |
| step1b | COLLECT (below), then step1-research | "Run Part B." | EVIDENCE GATE (below), `set step1b awaiting_approval`, CHECKPOINT spot_check |
| step2 | verifier, then step2-insight | "Verify Step 1." / "Run Step 2." | VERIFY 1 before the agent, VERIFY 2 after, then `set step2 awaiting_approval`, CHECKPOINT insights |
| step3 | step3-strategy | "Run Step 3." | VERIFY 3, `set step3 awaiting_approval`, CHECKPOINT concepts |
| step4 | step4-concept | "Run Step 4." | `set step4 done`, go to step5 |
| step5 | step5-brief | "Run Step 5." (briefs and scripts) | VERIFY 5, `set step5 awaiting_approval`, CHECKPOINT briefs |

## COLLECT (start of step1b; run by this session, not an agent)
1. `python scripts/collect.py --project P plan` (jobs and credit estimate of approved sources).
2. `python scripts/collect.py --project P run --test`. If any job FAILED or returned 0 rows,
   follow the fallback below for that source; otherwise
3. `python scripts/collect.py --project P run`. Show the user one line: rows collected and credits.
   (Skip step 2 when Part A's `try` already tested every job: the same pages would be paid twice.)
   Rate limits (429) are waited out by the script; redo a failed job with `run --only S05:2`.
4. Competitor ads: `collect.py --project P ads --test`, show the user its table (category ads per
   brand) and the credit line, then `ads` for the full pages only if the user agrees to the cost.
Fallback, in order, per failing source (never ask the user to copy reviews):
   a. Rerun it once (temporary errors).
   b. Firecrawl connector tools in this session, if present: run the same provider call or page
      scrape; when the result is saved to a file, copy that file into raw/P/sources/ unchanged and
      add it to index.csv. Never retype a result.
   c. Built-in browser / Chrome tools, if present: open the page and save get_page_text output
      to raw/P/sources/ unchanged.
   d. Still failing: drop that source, record it under Gaps, and continue if at least 2 source
      types remain; otherwise stop and tell the user which source failed and why.

## EVIDENCE GATE (after step1b's agent)
`python scripts/evidence_check.py --project P`. Exit 0: continue to the checkpoint.
Exit 1 (thin evidence): show its output at the spot_check checkpoint and recommend a TOP-UP; do
not approve the spot-check or start Step 2 until the gate passes or the user explicitly accepts
thin evidence (their words go in the approval notes).
TOP-UP, after the user agrees in chat (write their decision to state/P/feedback_step1.md first):
1. `set step1a running`; step1-research: "Run a top-up. Apply state/P/feedback_step1.md."
2. `set step1a awaiting_approval`; show the new sources. The user's go-ahead for the top-up,
   quoted, is the approval note; approve ALL sources (old + new) in one record.
3. `set step1b running`; `collect.py run --only <new S##>`; step1-research: "Run Part B of the
   top-up."; then EVIDENCE GATE again.

Step 2 starts with VERIFY 1 only if `report_section.py --project P verify 1` does not already
report PASS. A step is only marked done by `set ... done` (no checkpoint) or by `approve`.
If an agent returns a blocker or error instead of finishing, set nothing further, show its
5-line return and stop.
Review pause: when settings.review_every_step is true, after step0 and step4 (the steps with no
checkpoint) show the full stepN_report.md, set the step done, and STOP for feedback; the user
continues with `/creative-run resume P`. Feedback given in chat is written to state/P/feedback_stepN.md
(the user's decisions, one numbered line each, nothing added), confirmed back to the user, and
the step's agent is rerun with "Apply state/P/feedback_stepN.md." Then show the new report.

## VERIFY N
0. First `python scripts/precheck.py --project P --step N`. On FAIL, rerun that step's agent with "Fix every problem precheck.py prints; write the report as a first run (docs/report_rules.md) and log fixes in state/P/fixlog_stepN.md." (up to 2 times, no user stop), then continue.
1. Run the verifier agent: "Project: P. Verify Step N." It writes state/P/verify_stepN.md.
2. `report_section.py --project P verify N`. Exit 0 (PASS): continue.
3. FAIL: `record_approval.py --project P retry <step>` (the step that produced Step N's files:
   1 -> step1b, 2 -> step2, 3 -> step3, 5 -> step5).
   (Up to settings.verifier_max_retries fix rounds run without asking; then it stops for the user.)
   - Retry allowed: rerun that step's agent with "Run Step N again. Fix every failure listed in
     state/P/verify_stepN.md. Write the report as a first run (docs/report_rules.md); log
     what you fixed in state/P/fixlog_stepN.md." Then go back to 1.
   - Retry refused (exit 1, status now verifier_failed): show the verify summary with the failing
     IDs and stop.

## Checkpoints
At a checkpoint, after setting awaiting_approval, STOP and show only:
0. The step's plain-language page, regenerated now so it includes the checker's verdict:
   `python scripts/readable.py --project P --step N`, then point to the file it wrote (product_readable,
   research_readable, insights_readable, concepts_readable, ads_readable or briefs_readable .md) and
   summarise its first table in plain words.
1. The step report state/P/stepN_report.md in full (it is one page and written for the reviewer)
   when settings.review_every_step is true; otherwise `report_section.py --project P stepN "Decisions needed"` output (N = 1 for sources and
   spot_check, 2 insights, 3 concepts, 5 briefs).
2. The verifier summary (`report_section.py --project P verify N`) where a VERIFY ran.
3. The exact command to type, for example:
   - sources: `/creative-run approve P sources S01,S02,S04 "notes"`
   - spot_check: `/creative-run approve P spot_check <sampled IDs whose tags are correct, or all>`
     (sampled IDs left out count as tagging errors)
   - insights: `/creative-run approve P insights I01,I03`
   - concepts: `/creative-run approve P concepts CN01,CN02`
   - briefs: `/creative-run approve P briefs all`
4. One line: "You can /clear now and continue later with `/creative-run resume P`."

## Token rules
- Read only: subagents' 5-line returns, report_section.py output, and record_approval.py output.
- Never open state/ or raw/ files directly or paste whole files; agents and scripts do that.
- Never approve a checkpoint yourself, edit a state file, or skip a step or a verifier.
