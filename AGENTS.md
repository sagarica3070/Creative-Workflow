# Instructions for AI coding agents (Cursor, GitHub Copilot, Codex, Gemini CLI, others)

This repository is a creative strategy workflow. Claude Code runs it with `/creative-run`, which
starts one subagent per step. You can run the same workflow without subagents or slash commands:
the steps, rules, checks and scripts are the same. Only the way steps are started differs.

## Rules
`CLAUDE.md` holds the universal rules: glossary, source tags, "scripts count, AI judges", claim
guardrails, report format. They apply to you exactly as written, whatever agent you are.
`docs/workflow.md` is the full method; `docs/report_rules.md` lists every rule and its check.

## How to run it
1. First run `python scripts/doctor.py` (or `python3`, whichever exists). It checks Python 3.10+,
   the files, write access and the Firecrawl key, and names the Python command to use for every
   script. Fix any FAIL line before going on. No packages to install. The key goes in `.env` as
   `FIRECRAWL_API_KEY=...`. Your terminal's working folder must be this repository's root.
2. When the user asks to start, resume or check a run for project P, run:

   `python scripts/next_step.py --project P`

   It prints the next action in numbered lines, read from the run state and from the run order in
   `.claude/skills/creative-run/SKILL.md`. Do exactly that, then run it again.
3. To start a new project, follow the "start" command in `.claude/skills/creative-run/SKILL.md`:
   ask the user for brand, product, product page, currency, target CPA, budget and region. Never invent them.
   Then propose the product category words (SKILL.md, start step 1) from the product page, show them in a
   short table, and save them in project.json "category". Research will not start without them.

## Translating Claude Code terms
| SKILL.md says | Do this |
|---|---|
| `/creative-run start P` (or status, approve, resume) | The user asks in plain words; you follow that command's section in SKILL.md. |
| Run the agent `step2-insight` with a prompt | Read `.claude/agents/step2-insight.md` and follow it. Best in a fresh chat, so each step starts with a clean context and reads only the state files, as the design expects. Use your tool's own subagent or background-agent feature if it has one. |
| Run the `verifier` agent | Always in a NEW chat or subagent, never in the chat that did the step. The verifier's value is that it did not write what it checks. |
| Firecrawl connector tools (`mcp__...firecrawl...`) | Use `python scripts/collect.py` instead (it calls the same Firecrawl API with the key in `.env`). Step 0's page: `collect.py landing`. |
| WebFetch, browser tools | Your own web or browser tool, if you have one; only as a fallback. |
| `/clear` | Start a new chat. All state lives in `state/P/`, so nothing is lost. |
| "Return to main session" / "Return a 5-line summary" (end of each step file) | Reply to the user in 5 lines or fewer; they paste it back into the chat that runs `next_step.py`, or just run `next_step.py` again there. |
| "the orchestrator" / "this session" | The chat (or person) running `next_step.py`. |
| `tools:` / `model:` lines at the top of a step file | Claude Code settings; ignore them. Use your normal file, terminal and Python tools. |

## Never
- Approve a checkpoint for the user. Approvals are recorded only with
  `python scripts/record_approval.py --project P approve ...` after the user decides, in their own words.
- Type or edit a customer quote. Quotes come only from files the scripts saved.
- Count, score or match claims yourself. The scripts in `scripts/` do that.
- Ask the user to paste reviews.
