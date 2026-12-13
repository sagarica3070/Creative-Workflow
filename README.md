# Creative strategy workflow (accuracy-first)

Turns real customer evidence into tested ad briefs, in Claude Code. You give it a product page
and brand documents; it researches the whole category, finds insights, and writes briefs.
You approve at each checkpoint. Nothing is invented: every line traces back to a customer quote,
a product fact, or a competitor record.

Rules: [docs/workflow.md](docs/workflow.md). Agent rules: [CLAUDE.md](CLAUDE.md).

## Setup (once, about 5 minutes)

1. **Python 3.10+** on your PATH (`python --version`). No packages to install.
2. **Claude Code** (CLI, desktop app or IDE) opened in this folder.
3. **A Firecrawl API key.** This is how the workflow reads review sites and Reddit. The free plan
   works for a test run.
   - Sign up at firecrawl.dev, then open **API Keys** and copy your key (it starts with `fc-`).
   - Create a file named `.env` in this folder containing one line:
     `FIRECRAWL_API_KEY=fc-your-key-here`
     Or paste the key when `/creative-run start` asks for it, and it writes the file for you.
   - `.env` is git-ignored. Never commit it.
   - Check it with: `python scripts/collect.py check`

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
`.claude/agents/` step agents · `.claude/skills/creative-run/` the orchestrator.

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
