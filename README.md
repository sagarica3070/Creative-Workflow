# Creative strategy workflow (accuracy-first)

Turns real customer evidence into research-backed creative concepts and production-ready ad briefs.
Built for Claude Code; other coding agents can run it too (see [Using other AI agents](#using-other-ai-agents)).
Step 6, reading ad results to improve the next round, is planned and not built yet.

You give it a product page and brand documents; it researches the whole category, finds insights, and writes briefs.
You approve at each checkpoint. Every factual claim traces back to a customer quote, a product fact
or a competitor record. Where evidence is missing, the line is labelled an assumption and shown to you
for review.

**See what it produces:** [a worked example](examples/sample-run.md) follows one customer quote through
every step to a finished brief (made-up product and data).

Rules: [docs/workflow.md](docs/workflow.md). Agent rules: [CLAUDE.md](CLAUDE.md).

## What you need

| Need | Why | Cost |
|---|---|---|
| **An AI coding agent** | Claude Code (smoothest: runs every step for you), or Cursor, GitHub Copilot, Codex, Gemini CLI and others through [AGENTS.md](AGENTS.md) | Your agent's plan |
| **Python 3.10+** (Windows, macOS or Linux) | The scripts do all counting, checking and scoring. No packages to install. | Free |
| **A Firecrawl API key** (required) | The web scraper. It reads your product page, collects reviews from Flipkart, Nykaa, Reddit and other sites, and looks up competitors' Meta ads (Ad Library, through Firecrawl's Adyntel data provider). Without it, Step 1 cannot run. | Free plan works for a test run; a typical run uses 150-300 credits |
| **Your brand documents** | Labels, ingredient list, test reports: the only source for product claims | - |

**Optional:** the Firecrawl connector (MCP) in Claude, or a browser tool. If a site blocks the
script, the run tries these before dropping that source. Some Firecrawl data providers ask you to
accept their terms once in the Firecrawl dashboard; the run tells you if so.

You are told about the key at the start, too: `/creative-run start` checks for it and, if it is
missing, explains where to get it before anything else runs.

## How it works

```mermaid
flowchart TD
    IN[Your inputs: product page link and brand documents] --> S0
    S0[Step 0. Product truth: facts, allowed claims, proof we can film] --> S1A
    S1A[Step 1A. Source plan: finds review sites, test-collects one page each] --> C1
    C1([YOU approve sources]) --> S1B
    S1B[Step 1B. Collect and tag: reviews saved word for word, tagged by meaning] --> C2
    C2([YOU spot-check 10 percent of tags]) --> V1
    V1[Verifier checks Step 1] --> G
    G{Enough evidence?} -->|No, collect more| S1B
    G -->|Yes| S2
    S2[Step 2. Insights: patterns across many quotes, scored] --> V2
    V2[Verifier] --> C3
    C3([YOU approve insights]) --> S3
    S3[Step 3. Strategy: personas, angles, concepts] --> V3
    V3[Verifier] --> C4
    C4([YOU approve concepts]) --> S4
    S4[Step 4. Ad versions: 10 to 20 hooks per concept, sized to budget] --> S5
    S5[Step 5. Briefs and scripts: one brief per ad, three hooks, shot list] --> V5
    V5[Verifier] --> C5
    C5([YOU approve briefs]) --> OUT
    OUT[Ready to film and test] -.-> S6
    S6[Step 6. Test and learn: not built yet]
```

Rounded boxes marked YOU are your decisions. The run stops at each one until you approve in chat.
A verifier agent re-checks every output against its source before you see it; if it fails,
the step is redone (with a retry limit) and you see what failed.

| Step | What happens | What you get | Your decision |
|---|---|---|---|
| 0. Product truth | Reads the product page and your brand documents | Fact sheet, the only claims ads may make, proof that can be filmed | - |
| 1A. Source plan | Searches the whole category; test-collects one page of each source | List of sources with yield and credit estimate | Which sources to collect |
| 1B. Research | Collects reviews and competitor ads; tags each quote (moment, words, failed attempt, belief, desire, objection) | Verified quote table | Spot-check a 10% sample of tags |
| 2. Insights | Groups quotes into patterns, looks for the evidence against each, scores them with fixed rules | Ranked insights with confidence, the quotes for and against, and other ways to read them | Which insights to use |
| 3. Strategy | Builds buyer groups, angles and concepts (Persona + Angle + Visual proof) | Ranked concepts | Which concepts to make |
| 4. Ad versions | Writes hooks in customers' own words; checks every claim; fits the set to your budget | Ad versions, named and selected | - |
| 5. Briefs | One brief per ad: single message, three hooks, shot list, script | Briefs and scripts ready to film | Approve the briefs |
| 6. Test and learn | Reads ad results and decides what to keep, change or drop | Not built yet | - |

Every step also writes a plain-language page for a non-technical reviewer, with a table you can
act on without AI, and a note on how it was checked.

### Guardrails that stay on the whole way

- **Customer words are never changed.** Quotes are saved exactly as written and matched word for word against the saved page.
- **Scripts count, AI judges.** Counts, scores, dedupe and claim matching are done by scripts, never by the model.
- **Every line is tagged to its source.** A quote, product fact, competitor ad or a marked assumption. Untagged lines fail the step.
- **Only approved claims in ads.** Checked by script against the allowed-claims list, plus an advertising-standards checklist (no cure/treat/heal, no unproven "clinically proven").
- **Every insight shows the evidence against it.** Quotes that point the other way and other explanations are required; a script sets confidence and parks contested insights.
- **Works for any product category.** Category words are set per project, not built into the code.
- **Old evidence is flagged.** Only recent quotes can become ad wording.
- **You hold every approval.** Recorded only from your own words in chat.

## Words you will see on the pages

| Word | What it means |
|---|---|
| **Quote** | One customer's exact words from a public post, with its link and date. Never edited. |
| **Insight** | A problem many customers describe: who has it, what they want, what goes wrong, and why. |
| **Evidence against** | Customers who say the opposite of an insight. The AI must look for them as hard as for support; if it finds none, it says what it searched. |
| **Other explanations** | Other ways to read the same quotes (another cause, another want). If one seems more likely to you, don't approve the insight. |
| **Confidence** | High, medium or low. Counted by a script from how many people back the insight, how many kinds of source, and how many disagree. |
| **Contested** | As many people contradict the insight as support it. It is parked: no ads are built on it. |
| **Product category** | The words that say what counts as your kind of product (e.g. "vitamin C serum"). They decide which competitor ads and product names the research keeps. Set per project at the start; shown on the product page. |
| **Persona / Angle / Concept** | Who the ad is for / the argument it makes / persona + angle + the visual proof it shows. |
| **Hook** | The first 3 seconds or first line of an ad, built from customers' own words. |
| **Checkpoint** | A point where the run stops until you approve, in your own words. |

## Using other AI agents

The workflow is plain files: Python scripts, Markdown instructions and JSON state. Any coding agent
that can read files and run Python can run it. Claude Code has the smoothest path because it has
subagents and slash commands; other agents follow [AGENTS.md](AGENTS.md), which maps those to what
they have.

| Agent | How you start | Steps run as | Status |
|---|---|---|---|
| **Claude Code** | `/creative-run start my-product` | One subagent per step, started automatically | Tested end to end on a real product |
| **Cursor** | `/creative-run my-product start` (from `.cursor/commands/`) or just ask | You open a new chat per step when told | Same instructions as the tested generic-agent path below; not yet run in Cursor itself |
| **GitHub Copilot (VS Code)** | `/creative-run` prompt (from `.github/prompts/`) or just ask | You open a new chat per step when told | Same as above; not yet run in Copilot itself |
| **Codex, Gemini CLI, others** | Ask: "start the creative workflow for my-product" (they read AGENTS.md) | You open a new chat per step when told | Same as above; not yet run in these tools |

How it works without subagents: `python scripts/next_step.py --project my-product` prints the next
action in plain words (which instruction file to follow, what to paste into a new chat, which checks
to run). It reads the same run order Claude Code uses, so both paths stay in step. The checks
themselves are scripts, so they behave the same in every agent. The one difference: in a single chat,
the independent checker must be opened in a **new chat**, or it would be checking its own work.

## What has been tested

- **Scripts:** automated tests on made-up data (`python -m unittest discover -s tests`).
- **Full run:** one real product (a liquid blush sold in India), Steps 0 to 5, in Claude Code, with
  every checkpoint reviewed by a person.
- **Without Claude Code's features:** Step 4 was run by an agent limited to what Cursor or Copilot has
  (terminal and files only; no subagents, slash commands or connectors), from nothing but the instruction
  `next_step.py` printed. It passed every check. The unclear instructions it reported were fixed.
- **Every step's instructions, mechanically:** a test walks a whole run through `next_step.py` and fails if
  any instruction names a missing file, script or section, or needs a Claude-only feature.
- **Any machine:** tests fail on syntax newer than Python 3.10, on files not read as UTF-8, and on scripts
  that start Python by name; `scripts/doctor.py` checks the machine before a run.
- **Not yet:** a full run inside Cursor, Copilot or Codex themselves (that generic-agent run used Claude
  as the model), other product categories and other regions.
- **Any category:** category words (the competitor-ads filter and product names) are set per project at
  start, in `projects/<name>/project.json`, not in shared settings. Only blush has had a full run so far.

## Setup (once, about 5 minutes)

1. **Python 3.10+** on your PATH (`python --version` or `python3 --version`). No packages to install.
2. **Your AI agent** opened in this folder (Claude Code, or another agent: see [AGENTS.md](AGENTS.md)).
3. **A Firecrawl API key.** This is how the workflow reads review sites and Reddit. The free plan
   works for a test run.
   - Sign up at firecrawl.dev, then open **API Keys** and copy your key (it starts with `fc-`).
   - Create a file named `.env` in this folder containing one line:
     `FIRECRAWL_API_KEY=fc-your-key-here`
     Or paste the key when `/creative-run start` asks for it, and it writes the file for you.
   - `.env` is git-ignored. Never commit it.
4. **Check everything at once:** `python scripts/doctor.py`. It checks Python, the files, write access
   and the key (without printing it), and tells you how to fix any FAIL line. Add `--online` to test the
   key itself (1 credit). Every agent runs this first anyway.

That's all. You never copy reviews by hand: the scripts collect, save and verify everything.

## Run

```
/creative-run start my-product      # asks for brand, price, region, budget; then Step 0
/creative-run status my-product     # where the run is and what needs your decision
/creative-run approve my-product sources S01,S02 "notes"
/creative-run resume my-product     # continue after a break or /clear
```

Each step writes a plain-language report to `state/<project>/stepN_report.md`. To give
feedback, just tell Claude in chat; it saves your notes to `state/<project>/feedback_stepN.md`
and reruns that step.

## How collection works

| Stage | Who | What |
|---|---|---|
| Plan (Step 1 Part A) | research agent + `collect.py search / try` | Finds sources across the category and test-collects one page of each. A source that returns no usable reviews is not proposed. |
| Approve | you | Pick the sources. |
| Collect | `collect.py run` | Saves every page as received, plus one row per review (exact text, stars, date, city) with usernames removed. |
| Tag | research agent | Adds the Ingredient (Moment, Words, Failed attempt, Belief, Desire, Objection) and Intensity (1-3) to each row. It never types quote text. |
| Check | scripts | Each quote is matched word for word against the saved page; duplicates removed; you spot-check 10%. |

Supported sources: Flipkart reviews, Nykaa review pages, Reddit threads, and plain web pages.
Amazon.in review pages need a login, so the workflow uses Flipkart or Nykaa for the same products.
If one source fails, the run retries it, tries the Firecrawl connector or a browser if your Claude
setup has them, and otherwise drops that source and tells you. It never asks you to paste reviews.

## Cost

Firecrawl credits: about 5 per 10 Flipkart reviews, 2 per Reddit thread, 1 per web page. A typical
Step 1 run uses 150-300 credits. The source plan shows the estimate before anything is collected.

## Folders

`raw/<project>/` inputs as collected (never edited) · `state/<project>/` step outputs ·
`scripts/` deterministic tools (`python -m unittest discover -s tests` runs the tests) ·
`schemas/` file formats · `projects/<project>/project.json` brand settings ·
`.claude/agents/` step agents · `.claude/skills/creative-run/` the orchestrator ·
`AGENTS.md` how other AI agents run it · `examples/` a sample run on made-up data.

## Use this in your own folder

1. Download or clone this repository, then open the folder in Claude Code.
2. The skill is `.claude/skills/creative-run/SKILL.md`; the step agents are in `.claude/agents/`.
   Claude Code picks both up automatically when the folder is open.
3. Follow Setup above, then run `/creative-run start my-product`.

`state/` and `raw/` start empty: your own runs fill them, and nothing from anyone else's run is included.

## Publishing a new version (maintainers)

`python scripts/publish_skill.py --message "what changed"` copies only the shareable files
(never `raw/`, `state/`, `.env` or real project settings) into `dist/creative-run`, runs the tests
there, commits, and pushes. Each publish is a new commit, so older versions stay in the history.
