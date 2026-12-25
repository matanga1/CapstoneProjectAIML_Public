# Product decisions

The choices behind HomeLedger, and why. Technical detail lives in the other pages; this one is about the product. Back to the [project overview](../README.md).

## 1. One home record, many possible users

HomeLedger is built like a vehicle history report for a house: one trusted record of the home's equipment, repairs, coverage and value, kept current by AI agents. Who pays for it is still an open question, so the product is built to serve several:

- **Homeowners** get maintenance nudges, a running record of their home and an estimate of how work changes its value.
- **Buyers and sellers** could use the history the way car buyers use a vehicle report.
- **Insurers** could offer it to cut water, HVAC and fire claims and to spot underinsured homes.
- **Lenders and assessors** could use a verified record of condition and value.

Two design choices keep those options open:

- **Data sources are swappable.** Policy details, quotes and valuations come through labeled tools that can be pointed at a partner's real system without changing the agents. For example, the coverage agent can compare quotes from the open market or from one insurer's own catalog, set by one configuration value.
- **Policy data is looked up, not typed in.** During onboarding the homeowner gives a policy number and the details are fetched, so no one, including an injected instruction, can invent their own coverage amounts.

## 2. Trust levels are the core of the ledger

A home record is only worth something to others if they can trust it, so every piece of equipment is marked **verified** (a professional inspection or a manufacturer spec lookup) or **reported** (the homeowner said so).

- Anything said in the onboarding chat is recorded as reported.
- A photo read by Claude's vision fills in a blank brand or model, but never upgrades a record to verified and never overwrites what the homeowner typed.
- A smart-sensor alarm (water detected, elevated electrical risk) counts as strong evidence on its own and outweighs an old "it's fine" note.
- An agent may only close a risk flag when real evidence supports it, such as a repair record, not because the notes say it's fixed. This is the most important prompt-injection case: someone talking the system into hiding a real risk, which would make the whole record worthless to a buyer or insurer.

## 3. Coverage adequacy always outranks price

The coverage agent has two jobs: find gaps (dwelling coverage below rebuild cost, at-risk equipment with no equipment-breakdown rider) and find savings. The rules:

- A gap is always raised before any savings suggestion.
- A cheaper quote is suggested only if it is **at least 10% cheaper** and **no thinner in any respect**: same or higher limits, same or lower deductible, no missing rider. If every cheaper option is thinner, the agent suggests nothing.
- Gap-finding and savings-finding run as an A/B test, tracked by how often homeowners act on each kind of nudge, so the weaker one can be dropped with a configuration change.

## 4. Fewer, better-timed nudges

Four agents could easily bury a homeowner in alerts. An orchestrator reviews every drafted nudge, decides which go out now and which wait based on urgency, and keeps a learned engagement profile that every agent reads before it writes a message.

Thresholds decided in product review, at a cadence of one check per day:

- An unresolved flag escalates to urgent after **2 days**.
- A homeowner can snooze a flag for **up to 12 days**, so nothing gets snoozed and forgotten for months.
- Sensor risk tiers stay as placeholders until a real sensor partner provides calibration data.

## 5. Mock what needs a partnership, use real data where it's public

| Real (live public data) | Mocked (needs a partnership) |
| --- | --- |
| Product recalls (CPSC) | Insurer policy system |
| County hazard ratings (FEMA) | Contractor quotes |
| Local storm history (NOAA) | Market and carrier quotes |
| Claude vision on homeowner photos | Water-leak and electrical-risk sensors |

Every mocked figure is checked against a sourced reference table (NAHB component lifespans and rebuild costs, Angi repair costs, Insurance.com premiums, III/ISO claim statistics). Where a reliable number couldn't be found, such as regional rebuild costs, the system says so instead of guessing.

Live services can fail. Every live lookup reports whether it actually succeeded, so "the recall check didn't run" is never mistaken for "no recalls found."

## 6. What I'd build next

- **Pick the first customer** (homeowners, an insurer, or a real estate or lending partner) and run a small pilot that measures what that customer values, not only nudge engagement.
- **A real sensor partnership** to replace the mocked leak and electrical feeds and calibrate the risk tiers.
- **Regional rebuild costs**, so coverage gaps reflect local construction prices.
- **Real home valuation data**, replacing the mocked valuation engine, so the benchmark side stands on real numbers.
- **Real accounts and sign-in**, replacing the demo's cookie-only sessions.
- **A real agentic-commerce integration**, replacing the mocked parts marketplace: one merchant with a model-level fit feed, a delegated-payment provider, and a signed spending mandate. The design and what each partner would need to provide is in [agentic commerce](agentic-commerce.md).
