# Sample run, on made-up data

> **Everything on this page is invented.** "Demo Serum Co" is not a real brand; the quotes come from
> the test files in `tests/fixtures/` and the URLs do not exist. The page shows what each step
> produces and how one idea is traced from a customer's words to a brief. A real run has far
> more rows (60+ quotes, several insights and concepts) and each step also writes a report and a
> plain-language review page.

## Input: `projects/demo-serum/project.json`

| Field | Value |
|---|---|
| Brand, product | Demo Serum Co, Demo Hydrating Serum (vitamin C, 30 ml) |
| Product page | https://example.com/products/demo-hydrating-serum |
| Currency, target cost per purchase, test budget, region | INR, 500, 5,000, India |
| Category | vitamin C serum: competitor ads kept only if they mention serums, vitamin C, dark spots, pigmentation or glow |

The business values are asked for by `/creative-run start` (or by any agent following AGENTS.md);
none are guessed. The category words are proposed by the AI from the product page, shown to you,
and saved in the same file, so the workflow is not tied to one kind of product.

## Step 0: Product truth

| ID | Fact | Source | Can be an ad claim? |
|---|---|---|---|
| T01 | Contains 10% vitamin C | Label (brand document) | Yes, as AC01 "10% vitamin C" |
| T02 | Water-light texture, absorbs in under a minute | Brand test report | Yes, as AC02 |
| T03 | Price Rs 899 for 30 ml | Product page | Yes, as AC03 |
| PR01 | Texture can be filmed: drop on the hand, rubbed in, no residue | Proof list | Proof, filmable now |

Anything not in the allowed-claims list (here AC01 to AC03) can never appear in an ad. Dark spots
fading is **not** a claim here: the brand has no study, so the ads cannot promise it.

## Step 1: Research

**Source plan** (you approve): S01 Nykaa reviews of 3 competitor serums, S02 Reddit threads in
r/IndianSkincareAddicts, S03 the brand's own reviews. Each was test-collected before it was proposed.

**Quotes** (collected and checked by script, word for word against the saved page; usernames removed):

| ID | Customer's exact words | Source, date | Tagged as | Intensity |
|---|---|---|---|---|
| Q010 | "Tried four serums for dark spots, none did anything visible in two months." | Reddit, 2026-03-15 | failed attempt | 2 |
| Q006 | "Pigmentation on my cheeks after pregnancy made me avoid photos." | Nykaa, 2026-05-18 | moment | 3 |
| Q007 | "I want my skin to look even without needing filters." | Nykaa, 2026-04-02 | desire | 2 |
| Q011 | "What finally worked for me was being consistent with one serum and sunscreen daily." | Reddit, 2026-03-16 | words | 1 |
| Q009 | "Price is high for 30ml, I’m not sure it lasts a month." | Nykaa, 2025-08-10 | objection | 1 |

You check a random 10% of the tags. The evidence gate (`evidence_check.py`) must pass before Step 2:
enough recent quotes, enough different people, at least two kinds of source.

## Step 2: Insight

| ID | Insight | Supported by | Score | Decision |
|---|---|---|---|---|
| I01 | We believe women with post-pregnancy pigmentation want even-looking skin in photos, but they have tried several serums with no visible change, because they switch products before any one has time to work. | Q006, Q007, Q010, Q011 (Nykaa and Reddit) | 19 of 25 | Make ads |

**Evidence against I01** (required for every insight; the script refuses one without it)

| Part | Content |
|---|---|
| Quotes pointing the other way | None found. Searched belief and objection quotes for "worked in a week" and "switching was fine". |
| Other ways to read the same quotes | The serums may simply not suit their skin, whatever the routine. [Q010] Price may drive the switching more than impatience. [Q009] |
| What would confirm or disprove it | Ask buyers who switched: did they stop because of results, price or irritation? |
| Confidence (counted by script) | Low in this tiny sample: too few people. A real run needs 6+ people from 2+ kinds of source for medium. |

Frequency, intensity and confidence are counted by script; purchase relevance, product fit and
differentiation are judged by AI, and each judgment must cite IDs. An insight that as many people
contradict as support is parked as "contested". You approve which insights go forward.

## Step 3: Concept

**Concept = Persona + Angle + Visual proof**

| ID | Persona | Angle | Visual proof | Stage |
|---|---|---|---|---|
| CN01 | Serum-switcher after pregnancy | Stick with one serum | Daily texture routine demo video | Problem aware |

The persona exists only because enough quotes share this insight; the angle may only use allowed
claims (AC01, AC02); the proof is PR01, which can be filmed today. You approve the concepts.

## Step 4: Ad versions

| Ad name (by script) | Hook (first 3 seconds) | Built on |
|---|---|---|
| DSC_PA_DEMO_CN01_V001 | "Tried four serums for dark spots and switched every few weeks?" | Q010 |
| DSC_PA_DEMO_CN01_V002 | "Avoiding photos since pregnancy?" | Q006 |

Hooks come from customers' own words, keep their qualifiers, and promise nothing the brand cannot
prove. A script matches every claim against the allowed list.

## Step 5: Brief (excerpt)

| Field | Content |
|---|---|
| Brief | B001, for DSC_PA_DEMO_CN01_V001 |
| Single-minded message | One light serum you will actually use every day. (AC02) |
| Hooks | H1 from Q010, H2 from Q006, H3 from Q007 |
| Shot list | 1. Drawer of half-used serums. 2. One drop on the back of the hand. 3. Rubbed in, no shine left (PR01). 4. Same bottle on the shelf, day after day. |
| Must not say | "Fades dark spots", "clinically proven", any before/after that implies a medical effect |
| Test | Rs 750 minimum spend; success metric and hypothesis recorded for Step 6 |

Every line in a real brief carries its source tag, and the brief is checked against the claims list,
the advertising-standards checklist and the product page before you see it.
