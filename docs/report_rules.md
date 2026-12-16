# Report rules (every step, every agent)

One list, read by every step agent and the verifier. `scripts/precheck.py` enforces the
mechanical ones on every step's report; the verifier judges the rest. Do not copy these
rules into agent files: link here, so they cannot drift apart.


Every rule names the check that enforces it. A new rule is added here together with its check, in the
same change; a rule only a person can judge says "verifier". tests/test_collect.py fails otherwise.

## The report is a first-run report for the reviewer
1. Write it as if the step ran once. The reviewer only knows what they approved; fix rounds
   are invisible to them. No "since the last run", "reran this step", "fixed the verifier
   file", "earlier round", and no list of quotes a fix round changed, in any section.
    Checked by: precheck report_wording.
2. What you fixed in a fix round goes in `state/<project>/fixlog_stepN.md` (one line per
   failure: what was wrong, what you changed, which file). A fix round is any change made because a
   check (precheck or the verifier) failed, including precheck failures fixed before your first return. The verifier reads it; the
   reviewer's report never mentions it.
    Checked by: precheck report_wording.
3. Changes to items the reviewer already approved come only from
   `scripts/approval_drift.py`, pasted under Decisions needed exactly as printed.
    Checked by: approval_drift.py, precheck step 1.

## Numbers and counts
4. Every number comes from a script's printed output, pasted; tag it [COUNT]. No hand counts,
   no spelled-out counts ("six") on [PROCESS] lines.
    Checked by: precheck report_wording, stale_output.
5. A [COUNT] line must carry the script's number; a judgment is never [COUNT].
    Checked by: precheck report_wording.
6. "no / none / only one / all / every ad or quote ..." needs `count_terms.py` output on the line.
    Checked by: precheck report_wording.
7. Report numbers must equal what the scripts print now (precheck re-runs them).
    Checked by: precheck stale_output, money_figures.

## Saying only what the evidence says
8. Read each cited quote or ad again; say only what it says. A workaround that works is not a
   failure; "instead of" or "only" only when the item excludes the rest.
    Checked by: precheck faithful_wording (product names); verifier (meaning).
9. Quoted words must appear in the item they are tagged with.
    Checked by: precheck report_wording.
10. Name the region ("Indian women") only when at least settings.region_claim_min_share of the
    cited quotes have a confirmed or inferred region.
    Checked by: precheck region_claims.
11. Quotes picked as strongest, leading or hook material must be usable (not over the thread
    cap, stale or duplicate).
    Checked by: precheck report_picks.
12. Rules and definitions (intensity, scoring) are named, never restated: a paraphrase drifts.
    Checked by: precheck report_picks.

## Say only what the source says (precheck faithful_wording)
16. A product named next to a quote (lipstick, lip balm, setting powder...) must be named in that
    quote. If the quote does not say it, describe it with the quote's own words; read the source
    page if unsure (project.json category.product_type_terms).
    Checked by: precheck faithful_wording.
17. Product wording taken from a fact must be an allowed claim word for word. A fact that is not a
    claim (for example "sits on skin without feeling sticky") never goes into an angle, hook or brief.
    Checked by: precheck faithful_wording.
18. Tags are only the kinds in CLAUDE.md (sources, workflow record IDs such as AC/PR/LP, [COUNT],
    [SETTING], [PROCESS], [ASSUMPTION]). Every cited ID must exist and be about the line.
    Checked by: precheck faithful_wording.

19. Read a quote's full comment (its context) before describing it: an excerpt can leave out the
    sentence that says what "it" is.
    Checked by: precheck faithful_wording.
20. Counted decisions are made by scripts, never by judgment: buyer stage comes from
    scripts/awareness.py and is reported as [COUNT], never as an [ASSUMPTION].
    Checked by: precheck step_scripts (awareness.py).

21. Every ad opens the way its concept's counted stage says, with words from that stage's quotes
    (concepts opening_quote_ids); a close call gets one extra ad opening the other way (precheck
    opening_rules).
    Checked by: precheck opening_rules.

22. Tests are sized to be readable: each selected ad gets the top of the minimum-spend range; base ad
    per concept and close-call tests come first. Customer comments are never shown as usernames,
    screenshots or reviews of our product unless they are one.
    Checked by: name_ads.py, precheck carry_forward.

23. Every fact tag must be about the line: a cited fact shares a word or number with it. Settings
    values take [SETTING]. Ad copy fields carry no claim tags. A brief's proof_shown must be shown in
    its script.
    Checked by: precheck faithful_wording.

## Tags and sections
13. Six sections in order (CLAUDE.md). Every line ends with its source tags; [PROCESS] only
    under What I did; every [ASSUMPTION] also listed under Assumptions in the same words.
    Checked by: check_tags.py.
14. Remove lines the run has made untrue.
    Checked by: verifier.

## Carried forward unchanged
24. What the reviewer approved reaches the ads and briefs unchanged: claims stay within the
    concept's, a brief keeps its ad's opening line and its concept's proof, only selected ads get briefs.
    Checked by: precheck carry_forward.

## Proof, message and script
25. A concept's proof is its visual proof, the thing the viewer sees; a filmable demo may be
    planned. Reviews and ratings are support, not the idea.
    Checked by: check_concepts.py, precheck carry_forward.
26. Every brief says one thing: its single-minded message is one sentence holding exactly one of its
    claims word for word.
    Checked by: precheck message_and_scripts.
27. Every brief has a shootable script: 2-3 hooks that are real ad versions, a timed shot list with
    word-for-word voiceover and on-screen text, the concept's visual proof shown, claims said word for
    word, customer words exactly as written, the call to action at the end.
    Checked by: precheck message_and_scripts, faithful_wording.

28. Ad wording (opening lines, on-screen customer words) comes only from recent quotes (age band
    hooks_ok); older quotes back insights only.
    Checked by: awareness.py, precheck opening_rules, faithful_wording.
29. Re-running a step that was approved reopens its approval and every later step: the reviewer
    approves the new output again. Checker verdicts and fix logs about the old output are moved to
    state/<project>/superseded/, so no page or skip rule reads an old PASS as a verdict on new work.
    Checked by: record_approval.py reopen; test TestReopen.
30. Every concept has a one-line name: Persona + Angle + Visual proof (with its format), for example
    "Mumbai commuter + Sticky humidity angle + Tissue-test demo video". Each label is short and about the
    concept's own persona, angle and proof.
    Checked by: precheck concept_names, faithful_wording.
31. A line built on a customer quote says no more than the quote: it keeps the quote's qualifiers
    (sometimes, a bit, maybe) and adds no experience the customer did not describe. Commenters are
    "they" unless the quote states otherwise.
    Checked by: precheck opening_rules and message_and_scripts (dropped qualifiers); verifier (added experience, pronouns).
32. A check finding is evidence, not an order: before correct wording is changed to satisfy a finding, the
    source it names is read; a finding the source does not support is returned as a blocker, never worked
    around. Findings quote the source they rely on so this can be seen.
    Checked by: verifier (wording weakened against its source); precheck dropped_qualifiers (quotes the sentence).
33. One run order for every agent: agents without subagents or slash commands (AGENTS.md) follow
    scripts/next_step.py, which reads the run order from SKILL.md, so the two cannot differ. The verifier
    always runs in a new chat or subagent, and checkpoints are never approved for the user.
    Checked by: tests TestNextStep (every step and agent file covered, verifier in a new chat, no self-approval).
34. Category words (the competitor-ads filter, product names a quote may use) and the competitor price
    range (in the project's currency) are set per project in project.json "category", never in shared
    settings, scripts or step rules, so any product category and any currency works.
    Checked by: lib.category (scripts and validate_state --step 1+ stop when a field is missing or the price
    range is not [low, high]); tests test_no_category_words_in_shared_code, test_price_band_is_per_project_and_checked.
35. Every insight shows the evidence against it: quotes that point the other way, other readings of the
    same quotes, and what would confirm or disprove it. Confidence and "contested" are counted by script.
    Checked by: score_insights.py (refuses missing fields, counter quotes reused as support; computes
    confidence); verifier (contradicting quotes left out, straw-man explanations); tests TestEvidenceAgainst.
36. The workflow runs the same in any agent and on any machine with Python 3.10+: standard library only,
    files read and written as UTF-8, scripts start each other with the same Python, no syntax newer than
    3.10, and scripts/doctor.py run first. Every step can be reached from next_step.py alone.
    Checked by: tests TestPortability (syntax, encoding, interpreter), TestDoctor, TestWholeRunWithoutClaude.
37. The published copy ignores raw/, state/ and every project except the demo, so whoever clones it and
    runs it for a client cannot push that client's data by accident.
    Checked by: publish_skill.py (adds the rules to the published .gitignore); test test_published_copy_ignores_user_data.

## Readable without AI
15. Every checkpoint comes with a plain-language page a person can act on with no AI help: what
    each item means, the customers' exact words, what the decision means and what to do next by
    hand, ending with "How this page was checked" (scripts, the independent checker, approvals, what
    the AI judged). It is generated by scripts/readable.py --step N from the state files, so quotes stay
    exact and numbers stay counted; precheck fails the step if the page is missing or out of date.
    Checked by: precheck readable_page.
