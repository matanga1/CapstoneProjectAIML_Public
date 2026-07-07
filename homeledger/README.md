# HomeLedger

HomeLedger is a home-management platform, pitched primarily as an insurer
bolt-on: carriers license it as a value-added feature on a premium policy
tier, with maintenance/equipment agents that plausibly reduce claims (water
damage, HVAC failure, roof/fire).

This is a runnable prototype: a shared ledger, two real Claude tool-calling
agents (not hardcoded if/else), and an orchestrator that arbitrates between
them. External integrations are mocked; the agent reasoning is real.

## Architecture

- **Home Ledger Core** (`app/models.py`, SQLAlchemy) -- `Home`, `Equipment`,
  `RepairRecord`, `MaintenanceTask`, `LedgerFlag`, `AgentLogEntry`,
  `EngagementProfile`. `Equipment.confidence` (`verified` / `reported`) is
  the field the whole verification story depends on: a professional
  inspection or manufacturer spec lookup is trusted more than a homeowner's
  self-submitted report.
- **Equipment Lifecycle agent** (`app/agents/equipment_agent.py`) -- goal:
  minimize the cost of unplanned equipment failure. Reads `equipment[]` +
  `repair_history`; tools: `get_contractor_quotes`, `lookup_equipment_spec`,
  `raise_flag`, `draft_nudge`.
- **Maintenance agent** (`app/agents/maintenance_agent.py`) -- goal: keep
  the home ahead of preventive-maintenance windows (seasonal/weather-
  triggered, not a fixed calendar). Tools: `get_weather_forecast`,
  `write_maintenance_task`, `draft_nudge`.
- **Orchestrator** (`app/agents/orchestrator.py`, a meta-agent) -- doesn't
  judge home condition itself; perceives both agents' drafted nudges via
  `AgentLogEntry`, decides what dispatches now vs. queues (weighing
  asymmetric urgency, e.g. a hard deadline vs. a soft one), and writes a
  learned `EngagementProfile` that every agent's messaging step reads
  before it speaks.
- Every agent runs a real perceive -> plan (Claude tool-calling) -> act ->
  observe loop via the shared `run_agent_loop()` wrapper in
  `app/agents/base.py`, around the Anthropic Messages API (model
  `claude-sonnet-5` by default, configurable via `CLAUDE_MODEL`).

## Mocked external tools

`app/tools/mock_tools.py`: `get_contractor_quotes` (contractor_net),
`lookup_equipment_spec` (spec_db), `get_weather_forecast` (weather_api),
`get_climate_zone` (climate_db) -- realistic canned/randomized data, no
live API calls. Each function is clearly labeled `MOCKED` and swappable
for a real integration later without touching the agents that call them.

## Demo scenario

One home, one piece of equipment: an 11-year-old Rheem Marathon water
heater (12-year expected life), no service record in years, confidence
`reported`. On tick 2, a scripted "world event" injects a homeowner-
submitted photo report showing corrosion -- standing in for a real photo-
upload integration -- giving the Equipment agent new evidence to revise its
assessment against on a later tick.

## Setup

```bash
cd homeledger
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# edit .env and set ANTHROPIC_API_KEY to run a real agent tick
uvicorn app.main:app --reload
```

Visit `http://127.0.0.1:8000/` for the dashboard: the ledger view
(equipment, flags, maintenance tasks, repair history, engagement profile)
plus a full agent activity feed and a **Run Next Tick** button. Each tick
runs the Equipment agent, then the Maintenance agent, then the Orchestrator,
in order, against the shared ledger.

Without `ANTHROPIC_API_KEY` set, the dashboard and ledger views work fine,
but clicking "Run Next Tick" will surface an error banner (the agents need
a real model call to reason and act). The mocked tools, ledger writes, and
orchestrator dispatch/queue logic can still be exercised directly -- see
`scripts/verify_wiring.py`.

## Project structure

```
homeledger/
  app/
    config.py           # Settings from env/.env
    db.py                # SQLAlchemy engine/session/Base
    models.py            # Home, Equipment, RepairRecord, MaintenanceTask,
                          # LedgerFlag, AgentLogEntry, EngagementProfile
    claude_client.py     # Anthropic Messages API wrapper
    seed.py              # Demo home/equipment + scripted tick-2 world event
    main.py              # FastAPI app: dashboard + /tick
    tools/
      mock_tools.py       # Mocked external integrations
    agents/
      base.py             # Tool dataclass, execute_tool, run_agent_loop
      equipment_agent.py
      maintenance_agent.py
      orchestrator.py
    templates/
      dashboard.html
    static/
      style.css
  data/                  # SQLite file lives here (gitignored)
  scripts/
    verify_wiring.py     # Exercises tool handlers + orchestrator logic
                          # directly, without a live ANTHROPIC_API_KEY
  requirements.txt
  .env.example
```
