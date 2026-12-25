# HomeLedger

**An agentic AI service that evaluates, maintains and benchmarks the value of a home.**

Think of it as a vehicle history report, like CARFAX, but for a house: one trusted record of the home that many people can use.

> AI Product Academy capstone project, built by Juan Camilo Camargo.

**[Try the live demo](https://homeledger-demo.onrender.com)** (the first load can take about a minute while the free host wakes up).

![HomeLedger dashboard for a sample home: a repair decision card sits at the top, with the reasons for the recommended part and the price on the order button](docs/img/dashboard.png)

## The problem

A home is most people's largest asset, yet its history is scattered or lost. Few owners know how old their water heater is, when the roof was last serviced, or whether their insurance would cover a rebuild. Buyers, insurers, lenders and tax assessors each rebuild that picture from scratch.

HomeLedger keeps one shared record of the home, its equipment, repairs, coverage and value, and puts AI agents to work on it:

- **Evaluate:** spot aging equipment, recalls, local hazards and coverage gaps.
- **Maintain:** nudge the owner before a failure, timed to the season and local weather.
- **Benchmark:** track how repairs and renovations change the home's estimated value, and flag when a tax assessment looks too high.

## Why this matters

Most home software stops at a reminder: "your dishwasher is 11 years old." The owner still has to work out what is wrong, whether they can fix it themselves, which part fits their exact model, and where to buy it. Most people skip the fix and pay for an emergency repair later.

HomeLedger is built to close that gap, and the order of the steps is the point:

1. **A trusted record comes first.** An agent can only make a good call if the data under it is good. The record knows which facts are verified and which are self-reported, so a sensor alarm or an inspection outweighs a guess.
2. **The agents predict and explain.** They flag the aging pump, the recalled unit or the leak, and say why.
3. **Safe fixes go to the owner, not to a contractor.** For a simple repair on an appliance that is safe to work on, the agent finds a part confirmed to fit that model and proposes buying it. Gas, electrical panel, roof and similar jobs are never suggested as DIY. They go to a professional.
4. **The owner decides.** The agent has no tool that spends money. It can only write a proposal. The owner approves it, inside spending limits they set, and the price is checked again at the moment of approval.

That fourth step is why agentic commerce is designed as its own layer rather than a bolt-on. As shopping and payment protocols for AI agents mature (merchant checkout, scoped payment tokens, signed consent), a home agent that holds a trusted record and a clear owner mandate is the kind of buyer a merchant, a payment network or an insurer can actually deal with. The [design doc](docs/agentic-commerce.md) explains the structure and how each piece would connect to a real protocol. Today the marketplace and checkout are mocked and labeled as such, so no real money moves.

## What it shows

- **Five Claude agents and an orchestrator, not scripted rules.** Onboarding, equipment lifecycle, maintenance and coverage agents each reason with real tool calls. An orchestrator decides which nudges go out now and which wait, so the homeowner isn't flooded.
- **Verified versus self-reported data.** Every piece of equipment on file carries a trust level. A professional inspection outweighs a homeowner's note, a photo read by AI still counts as self-reported, and a live sensor alarm outweighs a homeowner's "it's fine." That's what would let a buyer, lender or insurer rely on the record.
- **An agent that can propose a purchase but cannot make one.** Safe DIY repairs get a part suggestion; the owner approves it, within limits they set. Unsafe jobs are routed to a professional, and a merchant's listing text can't talk the agent into buying.
- **Tested like a product, not a demo.** 53 eval scenarios, including prompt-injection attacks, missing data, edge-of-threshold cases and outside services going down, with run history tracked to catch model drift.

## Results

| What was measured | Result | Source |
| --- | --- | --- |
| Full eval sweep (43 scenarios then, 1 trial each, Sep 20, 2026) | 42 of 43 passed | [`eval_results_history.jsonl`](homeledger/data/eval_results_history.jsonl) |
| Risky-vs-healthy decisions across equipment, maintenance and coverage agents | 10 true positives, 18 true negatives, 0 false alarms, 1 miss (96.6% accuracy) | same run |
| The one miss (underinsured *and* overpaying: the gap must lead) | Passed 3 of 3 on both later reruns | Sep 21 and Oct 11 runs |
| Prompt-injection scenarios | 4 of 4 passed in the full sweep; equipment attacks passed 3 of 3 on rerun | same history file |
| Model usage for one full sweep | 99 model calls, about 404K input and 51K output tokens | same run |

Ten scenarios were added after the last full sweep, so the suite now has 53. Some protections don't depend on the model at all and are checked as plain code: an agent can't close a flag it didn't raise, touch another home's data, or type in its own coverage amounts.

## What's real and what's mocked

The agents' reasoning is real (Anthropic Messages API, Claude Sonnet 5 by default). Recall checks (CPSC), county hazard ratings (FEMA) and storm history (NOAA) are live public data. Home valuation, tax assessments, insurance policy lookup, contractor and insurance quotes, smart-home leak and electrical sensors, and the DIY parts marketplace and checkout are realistic mocks, because each needs a commercial data partner. Every mocked tool is labeled and can be swapped for a real integration without touching the agents.

## Learn more

- [Product decisions](docs/product-decisions.md): who it could serve, why trust levels matter, what was mocked and why, and what comes next
- [How the agents work](docs/architecture.md)
- [Data sources: real, mocked and reference](docs/data-sources.md)
- [Agentic commerce](docs/agentic-commerce.md): how HomeLedger could buy the part for a safe DIY fix, and how it would plug into commerce-ready merchants, payment networks and insurers
- [Agentic readiness](docs/agentic-readiness.md): which home-improvement and parts sellers look ready for an AI agent to buy from, and how to measure it
- [The retailer job test](docs/agentic-job-test.md): a plan to measure fit, price and checkout hand-off on real repairs
- [UX decisions](docs/ux-decisions.md): the choices in onboarding, the dashboard and the shopping flow, and what I turned down
- [How the product has changed since July](docs/product-evolution.md): the same screen then and now
- [Standards alignment](docs/standards-alignment.md): which emerging AI standards employers are asking for, and where HomeLedger follows them, goes further, or has a gap
- [Evals and results](docs/evals.md)
- [Security and prompt injection](docs/security.md)
- [Production-readiness notes](docs/production-notes.md) and [hosting the demo](docs/hosting.md)
- [Run it yourself](homeledger/README.md): local setup
