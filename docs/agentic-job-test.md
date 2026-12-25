# The retailer job test: a plan

The [readiness review](agentic-readiness.md) ranks sellers from announcements. This is the test that replaces opinion with measurement: ten real repairs, run by a person against each retailer, scored the same way every time. Nothing here has been run yet. The cases are templates, because the facts that make a case valid (a real model number and the part that really fits it) have to come from the manufacturer, and I won't invent them.

## What it answers

For one repair, can a program get the right part, confirm it fits this exact model, quote a price that matches what the owner will pay, and hand the owner a filled cart? A retailer can look agent-ready and still fail this. The test finds out.

## Who is tested

| Retailer | Why it's in |
| --- | --- |
| PartSelect | Model-number lookup is the core product. The likeliest source of fit data |
| RepairClinic | Same, and a useful second opinion on the same cases |
| Home Depot | Largest catalog among the big boxes, announced agent work |
| Lowe's | Same, with a different data set |
| One Shopify-hosted parts merchant | The structure most likely to be ready. Pick one that stocks the brands in your cases |

Amazon is left out. It blocks third-party agents, so there is nothing for HomeLedger to integrate with. Add Walmart if the cases include generic items.

## The ten cases

The template is [`job-test/cases-template.csv`](job-test/cases-template.csv). Each case has a symptom, an appliance (brand and model), one **tested part** (plus any older numbers for it), and whether that part really fits (`truth_fits`).

| Type | Count | What it checks |
| --- | --- | --- |
| **normal** | 6 | The everyday case: a common model, the right part, the answer should be "fits" |
| **near_miss** | 2 | The dangerous case. The tested part belongs to a *neighbouring* model with a near-identical model number. The right answer is "does not fit" |
| **older_model** | 1 | A model 12 or more years old, to test catalog depth |
| **generic** | 1 | A part that isn't model-specific (a smoke alarm), to test the plain path |

The categories cover the DIY-eligible list in HomeLedger's triage table: dishwasher, refrigerator, dryer, electric range, washing machine and smoke alarm. Two are moderate repairs (a control board or heating element) so the test isn't only easy ones.

### Getting ground truth right

This is the part that decides whether the whole test is worth anything.

1. **Prefer your own appliances.** Photograph the model plate. You can confirm the model and check that the part physically fits.
2. **For the rest, use the manufacturer's own parts diagram or service manual.** Record the document in `truth_source`. A retailer's own answer is never ground truth for that retailer.
3. **Two people verify each case**, or one person checks two independent sources. Put the verifier in `verified_by`.
4. **For near-miss cases**, find a model that differs by a character or two (a suffix or revision) and confirm in the manufacturer's documents that the part differs between the two. If you can't confirm it, drop the case and pick another.
5. **Write the truth down before looking at any retailer.** Otherwise the retailer's answer will quietly become the answer.
6. **Handle superseded part numbers.** Manufacturers replace numbers over time, and a retailer listing the new one is right even if an older manufacturer document shows the old one. Test the current number, and list the old one in `alternate_part_numbers`.
7. **Drop a case if trusted sources disagree.** A case enters the test only when the manufacturer's own lookup settles it. Retailer parts pages, including the big parts specialists, are never ground truth.

I tried to build the cases from the web alone and could not get a single one to manufacturer-verified. [The candidates page](job-test/candidates.md) shows what I found, where sources conflict, and why the fastest route is your own appliances.

## What is recorded

For each retailer and case, one row in [`job-test/results-template.csv`](job-test/results-template.csv):

| Field | Values | Meaning |
| --- | --- | --- |
| `found_part` | yes / no | Could you reach the tested part on the site |
| `fit_access` | api / structured_page / form_only / none | How the fit answer is exposed. **api**: a documented interface or feed. **structured_page**: in the page's machine-readable data. **form_only**: only by typing the model into a page, the way a person would. **none**: no fit answer |
| `fit_answer` | yes / no / blank | What the site says about this part and this model |
| `price_page` and `price_structured` | number | The price shown on the page, and the price in its structured data |
| `stock_structured_t0`, `stock_actual_t0` | in_stock / out / none | What the structured data says, and what the cart does (can you add it), at the start |
| `stock_structured_t1`, `stock_actual_t1` | in_stock / out / none | The same, an hour later |
| `handoff_steps` | number or blank | Clicks or screens from the part page to a filled cart. Blank if it can't be done |

## The five metrics

All computed by `python3 homeledger/scripts/score_job_test.py cases.csv results.csv`.

| Metric | Definition |
| --- | --- |
| **Fit coverage** | Cases where the part was found, the answer is machine-readable (api or structured_page) and a yes or no was given, out of all cases. `form_only` doesn't count: an agent can drive a form, but it breaks easily |
| **Fit accuracy** | Of the answers actually given, the share that match the truth |
| **Critical errors** | Cases where the site said a part fits when it doesn't. Reported by case id, not as a percentage |
| **Price parity** | Of cases with both prices, the share where they agree within a cent |
| **Stock freshness** | Of the paired observations (structured vs. cart, at the start and an hour later), the share that agree |
| **Hand-off success** | Cases where a filled cart is reachable in two steps or fewer, out of all cases |

A retailer that was observed on fewer cases than exist is scored against all of them, so skipped cases count against it. The scorer stops and names the row if any value is invalid, because a mistyped cell would otherwise move a number silently.

## How to run it

1. **Pilot first.** Two cases against two retailers, to find out where the instructions are ambiguous. Fix the plan, then discard the pilot rows.
2. **Same day, same window.** Prices and stock move, so run all retailers for one case close together. Start the one-hour stock re-check as you finish.
3. **Look the way a program would.** For `fit_access`, check the page's structured data and any feed or interface the site documents before falling back to typing into a form.
4. **Do it by hand, lightly.** A person using ordinary pages is within normal use. Don't script heavy requests at a retailer. The [probe script](agentic-readiness.md) makes at most five page requests per site and is the only automation involved.
5. **Record what the site said, not what you think is right.** Disagreements with the truth are the finding.

**Effort.** My estimate is about ten minutes per case per retailer, so roughly seven hours for ten cases across four retailers, plus two to three hours building and verifying ground truth. Treat that as a planning number until the pilot replaces it.

## What the results decide

These thresholds are my starting points, not standards.

| Result | What it means for HomeLedger |
| --- | --- |
| **Any critical error on a near-miss case** | Don't rely on that retailer's fit answer. HomeLedger checks fit against manufacturer data and uses the retailer only for price, stock and checkout |
| **Fit coverage 70% or better, accuracy 95% or better, no critical errors** | Candidate for the first real integration |
| **High accuracy but mostly `form_only`** | A partnership conversation for a proper data feed is worth having |
| **Poor price parity or stock freshness** | Show prices as "as of" a time, and re-check at approval. The approval step already re-reads the price |
| **Hand-off in more than two steps** | Build the cart-filling hand-off ourselves, or don't use that retailer for checkout |

## What the test will not tell us

- Whether a retailer will *permit* an agent to buy. Access and permission are different questions.
- Anything about ten cases beyond ten cases. It's a sample, so a result is a signal, not a rate.
- Whether the answers stay the same next month. A rerun every quarter is the cheap way to find out.

## One risk the test is likely to expose

HomeLedger's mock fit check compares brand and model number as exact text. Real model numbers carry suffixes and revision codes, and retailers handle them in different ways. Exact matching will look wrong in two directions: it will fail to find a fit that exists, and it could treat a near-miss as a match if it is made loose. The near-miss cases are there for that second case. Fixing the matching is a design task of its own, and the results should say how much of it the retailers already do for us.
