# HomeLedger: run it yourself

HomeLedger is an agentic AI service that evaluates, maintains and benchmarks
the value of a home: one shared record of a home's equipment, repairs,
coverage and value, kept current by Claude tool-calling agents. See the
[project overview](../README.md) for what it is and why.

This is a runnable prototype: an agentic onboarding flow, a shared ledger,
real Claude tool-calling agents (not hardcoded if/else), and an orchestrator
that arbitrates between them. Some external integrations are mocked; the
agent reasoning is real.

## Documentation

- [Product decisions](../docs/product-decisions.md)
- [How the agents work](../docs/architecture.md)
- [Data sources: real, mocked and reference](../docs/data-sources.md)
- [Evals and results](../docs/evals.md)
- [Security and prompt injection](../docs/security.md)
- [Production-readiness notes](../docs/production-notes.md)
- [Hosting the demo](../docs/hosting.md)

## Setup

```bash
cd homeledger
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# edit .env and set ANTHROPIC_API_KEY to run a real agent conversation/tick
uvicorn app.main:app --reload
```

Visit `http://127.0.0.1:8000/` -- a new visitor is redirected to
`/onboarding` to chat with the Onboarding agent and set up their home. Once
onboarding finishes, `/` shows the dashboard: the ledger view (equipment,
insurance policy, flags, maintenance tasks, repair history, engagement
profile) plus a full agent activity feed and an **Advance one day** button.
Each tick runs the Equipment agent, then the Maintenance agent, then the
Coverage agent, then the Orchestrator, in order, against the shared ledger --
each a real, multi-turn Claude conversation, so tick latency is dominated by
API round-trips. A "Last tick: Xs (equipment Xs · maintenance Xs · coverage
Xs · orchestrator Xs)" readout shows next to the button after every tick
(also logged as a `tick_timing` entry in the activity feed, so you can
compare across ticks) -- useful for planning a live demo around real
latency instead of guessing at it.

Without `ANTHROPIC_API_KEY` set, onboarding and ticks will surface an error
banner instead of crashing (the agents need a real model call to reason and
act) -- reloading the page retries once a key is available. The mocked
tools, ledger writes, onboarding flow, and orchestrator dispatch/queue
logic can all still be exercised directly without a key -- see
`scripts/verify_wiring.py`.

## Running the evals

```bash
cd homeledger
# ANTHROPIC_API_KEY must be set -- this makes real, billed Claude API calls
python scripts/eval_agents.py
EVAL_TRIALS=3 python scripts/eval_agents.py   # more trials, more confidence
python scripts/verify_wiring.py               # no API key needed
```

See [Evals and results](../docs/evals.md) for how to read the report.

## Project structure

```
homeledger/
  app/
    config.py           # Settings from env/.env, including SECRET_KEY
    db.py                # SQLAlchemy engine/session/Base
    models.py            # Home, Equipment, RepairRecord, MaintenanceTask,
                          # LedgerFlag, AgentLogEntry, EngagementProfile,
                          # InsurancePolicy, OnboardingSession
    claude_client.py     # Anthropic Messages API wrapper
    seed.py              # Demo home/equipment/policy + scripted tick-2
                          # world event
    main.py              # FastAPI app: session middleware, onboarding
                          # routes, dashboard, /tick
    tools/
      mock_tools.py       # Mocked external integrations
      real_data_tools.py  # LIVE (non-mocked) external integrations: CPSC,
                          # FEMA, NOAA, ENERGY STAR
      vision_tools.py     # LIVE Claude vision call for Mark Addressed photos
    data/
      component_lifespans.py  # NAHB 2007 lifespan reference table
      claims_stats.py         # III/ISO claim frequency/severity table
      serial_date_rules.py    # Manual serial-to-date decode rules
      zip_fips_crosswalk.py   # Small zip -> county FIPS lookup table
      repair_cost_estimates.py # Angi 2026 typical repair cost ranges
      rebuild_cost_reference.py # NAHB/HomeAdvisor 2026 national rebuild cost reference
      census_regions.py       # US Census Bureau state -> region classification
      premium_reference.py    # Insurance.com 2026 national average premium
    agents/
      base.py             # Tool dataclass, execute_tool, run_agent_loop
      onboarding_agent.py # Interactive multi-turn onboarding chat
      equipment_agent.py
      maintenance_agent.py
      coverage_agent.py
      orchestrator.py
    templates/
      onboarding.html
      dashboard.html
    static/
      style.css
  data/                  # SQLite file lives here (gitignored)
  scripts/
    verify_wiring.py     # Exercises tool handlers + orchestrator logic
                          # directly, without a live ANTHROPIC_API_KEY
    eval_agents.py        # Golden-path agent judgment evals -- live,
                          # billed Claude calls, manual-only
    mutation_test_eval_assertions.py # Checks the evals' own assertions
                          # actually discriminate right from wrong agent
                          # behavior -- no API key needed
    eval_stability_report.py # Pass-rate stability across the full
                          # eval_results_history.jsonl, not just the last
                          # run -- no API key needed
    eval_cost_report.py   # Real per-scenario token/cost accounting,
                          # cross-referenced with mutation coverage and
                          # observed run history -- no API key needed
    prune_agent_log.py    # Opt-in AgentLogEntry retention (dry-run by
                          # default); never touches homeowner-visible
                          # entry types
  requirements.txt
  .env.example
  Dockerfile             # For Hugging Face Spaces (Docker SDK) / any
                          # standalone Docker host
```
