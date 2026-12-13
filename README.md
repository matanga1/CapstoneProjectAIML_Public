# HomeLedger

**An agentic AI service that evaluates, maintains and benchmarks the value of a home.**

Think of it as a vehicle history report, like CARFAX, but for a house: one trusted record of the home that many people can use.

> AI Product Academy capstone project, built by Juan Camilo Camargo.

**[Try the live demo](https://homeledger-demo.onrender.com)** (the first load can take about a minute while the free host wakes up).

![HomeLedger dashboard after one simulated week for a sample home: open flags, coverage and the homeowner's equipment](docs/img/dashboard.png)

## The problem

A home is most people's largest asset, yet its history is scattered or lost. Few owners know how old their water heater is, when the roof was last serviced, or whether their insurance would cover a rebuild. Buyers, insurers, lenders and tax assessors each rebuild that picture from scratch.

HomeLedger keeps one shared record of the home, its equipment, repairs, coverage and value, and puts AI agents to work on it:

- **Evaluate:** spot aging equipment, recalls, local hazards and coverage gaps.
- **Maintain:** nudge the owner before a failure, timed to the season and local weather.
- **Benchmark:** track how repairs and renovations change the home's estimated value, and flag when a tax assessment looks too high.

## What it shows

- **Five Claude agents and an orchestrator, not scripted rules.** Onboarding, equipment lifecycle, maintenance and coverage agents each reason with real tool calls. An orchestrator decides which nudges go out now and which wait, so the homeowner isn't flooded.
- **Verified versus self-reported data.** Every piece of equipment on file carries a trust level. A professional inspection outweighs a homeowner's note, a photo read by AI still counts as self-reported, and a live sensor alarm outweighs a homeowner's "it's fine." That's what would let a buyer, lender or insurer rely on the record.
- **Tested like a product, not a demo.** 49 eval scenarios, including prompt-injection attacks, missing data, edge-of-threshold cases and outside services going down, with run history tracked to catch model drift.

## Results

| What was measured | Result | Source |
| --- | --- | --- |
| Full eval sweep (43 scenarios then, 1 trial each, Sep 20, 2026) | 42 of 43 passed | [`eval_results_history.jsonl`](homeledger/data/eval_results_history.jsonl) |
| Risky-vs-healthy decisions across equipment, maintenance and coverage agents | 10 true positives, 18 true negatives, 0 false alarms, 1 miss (96.6% accuracy) | same run |
| The one miss (underinsured *and* overpaying: the gap must lead) | Passed 3 of 3 on both later reruns | Sep 21 and Oct 11 runs |
| Prompt-injection scenarios | 4 of 4 passed in the full sweep; equipment attacks passed 3 of 3 on rerun | same history file |
| Model usage for one full sweep | 99 model calls, about 404K input and 51K output tokens | same run |

Six scenarios were added after the last full sweep, so the suite now has 49. Some protections don't depend on the model at all and are checked as plain code: an agent can't close a flag it didn't raise, touch another home's data, or type in its own coverage amounts.

## What's real and what's mocked

The agents' reasoning is real (Anthropic Messages API, Claude Sonnet 5 by default). Recall checks (CPSC), county hazard ratings (FEMA) and storm history (NOAA) are live public data. Home valuation, tax assessments, insurance policy lookup, contractor and insurance quotes, and smart-home leak and electrical sensors are realistic mocks, because each needs a commercial data partner. Every mocked tool is labeled and can be swapped for a real integration without touching the agents.

## Learn more

- [Product decisions](docs/product-decisions.md): who it could serve, why trust levels matter, what was mocked and why, and what comes next
- [How the agents work](docs/architecture.md)
- [Data sources: real, mocked and reference](docs/data-sources.md)
- [Evals and results](docs/evals.md)
- [Security and prompt injection](docs/security.md)
- [Production-readiness notes](docs/production-notes.md) and [hosting the demo](docs/hosting.md)
- [Run it yourself](homeledger/README.md): local setup
