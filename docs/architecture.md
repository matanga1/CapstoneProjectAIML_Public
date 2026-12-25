# How the agents work

> File paths on this page are relative to the [`homeledger/`](../homeledger/) folder. Back to the [project overview](../README.md).

## Architecture

- **Onboarding agent** (`app/agents/onboarding_agent.py`) -- a new
  homeowner's entry point. Unlike the other agents, this one holds a real
  back-and-forth chat (not a single autonomous tick): it pauses after each
  reply and waits for the homeowner's next message, persisting the
  conversation across requests via `OnboardingSession`. Tools:
  `create_home`, `add_equipment`, `link_policy`, `finish_onboarding`.
  Everything a homeowner tells it is recorded as `confidence="reported"` --
  onboarding chat is self-reported evidence, not a professional inspection.
- **Home Ledger Core** (`app/models.py`, SQLAlchemy) -- `Home`, `Equipment`,
  `RepairRecord`, `MaintenanceTask`, `LedgerFlag`, `AgentLogEntry`,
  `EngagementProfile`, `InsurancePolicy`, `OnboardingSession`.
  `Equipment.confidence` (`verified` / `reported`) is the field the whole
  verification story depends on: a professional inspection or manufacturer
  spec lookup is trusted more than a homeowner's self-submitted report.
- **Equipment Lifecycle agent** (`app/agents/equipment_agent.py`) -- goal:
  minimize the cost of unplanned equipment failure. Reads `equipment[]` +
  `repair_history`; tools: `get_contractor_quotes`, `lookup_equipment_spec`,
  `raise_flag`, `draft_nudge`. It can also propose a DIY fix for a safe,
  specific part failure (`assess_diy_feasibility`, `find_replacement_part`,
  `propose_diy_purchase`); it can propose but never buy, and the owner
  approves on the dashboard. See [agentic commerce](agentic-commerce.md).
- **Maintenance agent** (`app/agents/maintenance_agent.py`) -- goal: keep
  the home ahead of preventive-maintenance windows (seasonal/weather-
  triggered, not a fixed calendar). Tools: `get_weather_forecast`,
  `write_maintenance_task`, `draft_nudge`.
- **Coverage agent** (`app/agents/coverage_agent.py`) -- two goals, run
  side by side and measured separately (see "Coverage agent: gap-finding
  vs. savings" below): (1) find **gaps** between the homeowner's actual
  policy and what their home is actually worth protecting -- compares
  dwelling coverage against a rebuild-cost estimate and checks for a
  missing equipment-breakdown rider given at-risk equipment on file; (2)
  find **savings** -- a materially cheaper, equal-or-better comparable
  quote, subject to a hard coverage-parity rule (never propose anything
  thinner) and a materiality threshold (10%+ cheaper). Coverage adequacy
  always outranks price: a gap always leads over a savings pitch. Doesn't
  judge equipment condition itself (reads the Equipment agent's
  flags/notes as input). Tools: `get_rebuild_cost_estimate`,
  `get_market_quotes`, `raise_flag` (tagged `flag_type="gap"` or
  `"savings"`), `resolve_flag`, `draft_nudge`. This is the agent most
  directly tied to the insurer-bolt-on business model on both axes: gap-
  finding surfaces underinsured policies worth a rider/limit conversation;
  savings-finding is a retention/engagement play depending on which quote
  source is configured (see below).
- **Orchestrator** (`app/agents/orchestrator.py`, a meta-agent) -- doesn't
  judge home condition itself; perceives every agent's drafted nudges via
  `AgentLogEntry`, decides what dispatches now vs. queues (weighing
  asymmetric urgency, e.g. a hard deadline vs. a soft one), and writes a
  learned `EngagementProfile` that every agent's messaging step reads
  before it speaks.
- The four autonomous agents each run a real perceive -> plan (Claude
  tool-calling) -> act -> observe loop via the shared `run_agent_loop()`
  wrapper in `app/agents/base.py`, around the Anthropic Messages API (model
  `claude-sonnet-5` by default, configurable via `CLAUDE_MODEL`). The
  onboarding agent reuses the same `Tool`/`execute_tool` machinery but runs
  its own interactive, resumable loop (`onboarding_agent.run_turn()`)
  instead, since it has to wait on a human between turns.

## Accounts

Sessions are lightweight and passwordless: onboarding captures an email for
contact purposes, but "being logged in" is just a signed session cookie
pointing at your `home_id`. There's no login page -- clearing cookies or
switching browsers loses access to that home. This is fine for a prototype
demo, not for a real deployment (see `SECRET_KEY` in `.env.example`).

## Two dashboard views, side by side

The dashboard renders in two columns so a demo can show both what a
homeowner actually sees and what the agents are doing underneath it,
without switching screens:

- **🏠 Homeowner View** (left) -- a curated, plain-English feed: read-only
  equipment/insurance summaries and an Activity list built from
  `app.main._humanize_entry()`, which translates raw `AgentLogEntry` rows
  into a homeowner-legible sentence (a dispatched nudge's own message, or a
  world-event's `description`). A nudge only appears here once the
  Orchestrator has dispatched it -- a queued or still-pending nudge is, by
  design, not shown, since surfacing it would defeat the entire point of
  the Orchestrator's arbitration. `resolve_flag`-eligible responses
  (**I'm on it** / **Dismiss**) live here.
- **⚙️ Behind the Scenes** (right) -- unchanged from before: every raw
  `perceive` / `plan` / `tool_call` / `tool_result` / `decision` /
  `tick_timing` entry, plus the full editable ledger (equipment forms,
  policy replace, flags/tasks/repair-history tables, engagement profile).
  This is the proof that the agents are reasoning for real, not a mockup --
  useful to show a technical audience, but not what a real homeowner would
  ever see.

Both columns read the same underlying tick, so clicking **Advance one day**
once updates them simultaneously: the left side gains a plain-English
line (if anything was dispatched), the right side gains the full raw
trace of every perception, tool call, and decision that produced it.

## Demo scenario

A fresh visitor is walked through onboarding by the Onboarding agent (their
own address, equipment, insurance policy number, etc. -- there's no
hardcoded seed data by default). The original scripted scenario -- an
11-year-old Rheem Marathon water heater (12-year expected life), no service
record in years, confidence `reported`, plus a deliberately undersized
insurance policy (dwelling coverage below a realistic rebuild-cost
estimate, no equipment-breakdown rider) -- still exists as `app.seed.seed()`
and is exercised directly by `scripts/verify_wiring.py`, but there's
currently no UI route that claims an unclaimed seeded home into your
browser session, so it isn't reachable by clicking through the app; use
onboarding to create a home you can actually see on the dashboard.

### The 10-tick story arc

`app.seed.inject_tick_world_event()` runs on every `/tick`, for every
home, standing in for real integrations and agent domains that don't
exist yet as actual Claude-tool-calling agents. It scripts a fixed
narrative across a home's first 10 ticks, centered on whichever equipment
the homeowner described (prefers a water heater if there is one, else
whatever was entered first):

| Tick | Beat |
| --- | --- |
| 2 | Homeowner-submitted photo report -- visible corrosion noted on the equipment |
| 3 | Service call -- a contractor visit, logged as a `RepairRecord` |
| 4 | Property valuation impact -- the recent service factors into a `get_home_valuation_estimate` call, updating `Home.estimated_value` (shown in the new **Home Valuation** card) |
| 5 | Insurance event -- a mocked claim filed against the home's policy |
| 7 | Property tax appeal -- assessed value vs. the tick-4 market estimate, flags a potential appeal |
| 9 | Appliance shopping lead -- a mocked lead submitted to a contractor marketplace for a replacement |

Each beat is logged as an `AgentLogEntry` (`agent_name="system"`) with its
own `entry_type` (`world_event`, `valuation_event`, `insurance_event`,
`tax_appeal_event`, `shopping_lead_event`), color-coded in the Agent
Activity Feed. Click **Advance one day** ten times on a home with at least
one piece of equipment on file to see the whole arc play out.

### Flags get resolved, not just piled up

The Equipment and Coverage agents can call a `resolve_flag` tool
(scoped to flags they raised themselves) to close one out once new
evidence -- a repair record, an updated policy -- shows the issue it was
tracking is actually addressed, instead of flags only ever accumulating.

Separately, `app.seed.escalate_stale_flags()` runs before the agents on
every tick: any open flag that's sat unresolved for 2+ ticks since it was
raised gets escalated straight to `urgent` and logged as an `escalation`
entry, whether or not an agent noticed. Escalated, still-open flags
surface in a **Needs Attention** section at the top of the dashboard, above
the historical ledger, so a stale issue doesn't just quietly sit in a
table waiting to be scrolled past.

### Homeowner controls on Needs Attention: Mark Addressed and Snooze

Each item in **Needs Attention** has two homeowner-initiated controls,
both structurally scoped to the session's own home the same way
`resolve_flag` and `dispatch_nudge` are (`POST /flag/{id}/address` and
`POST /flag/{id}/snooze` in `app/main.py`):

- **Mark Addressed** -- resolves the flag immediately (`status="resolved"`).
  This is a first-party homeowner action, not the same threat model as an
  agent being talked into resolving a flag via injected equipment-notes
  text (see the `[unhappy: adversarial]` evals), so it's honored right
  away rather than routed through an agent's own judgment. Optional typed
  details and/or a photo can be attached as evidence: if the flag is
  equipment-linked, the details get appended to that equipment's `notes`
  in the same `[Tick N] ...` convention the scripted world events already
  use, so the Equipment/Coverage agents actually see this evidence on the
  *next* tick instead of it disappearing into an audit log nobody reads.
  A photo is stored under `app/static/uploads/` and linked from both the
  logged `flag_addressed` entry and the equipment note, **and is analyzed
  by a real (`LIVE`) Claude vision call** (`app/tools/vision_tools.py`,
  `analyze_evidence_photo`) at the moment it's submitted -- not deferred
  to the next agent tick. Its plain-language description replaces the old
  bare "photo attached" note, so the Equipment/Coverage agents see actual
  content on the next tick instead of just a URL. If a manufacturer/model
  is clearly legible on a spec plate in the photo, it fills in
  `Equipment.manufacturer`/`.model` **only when those fields are
  currently empty** -- it never overwrites existing data. A legible
  serial number gets appended to `notes` in the same convention
  `decode_manufacture_date`'s eval fixtures already use. This never
  upgrades `Equipment.confidence` to `verified`: a photo being
  machine-read doesn't make it professionally verified, it's still
  homeowner-submitted evidence, just richer than a free-text self-report
  (see the confidence-tier note in `vision_tools.py`). If the vision call
  itself fails (no key, no credits, rate limit), it falls back to the old
  bare "photo attached" behavior rather than blocking Mark Addressed.
- **Snooze** -- suppresses the item from Needs Attention for a
  homeowner-chosen number of ticks (`LedgerFlag.snoozed_until_tick`),
  without resolving it. The flag stays open/escalated underneath; it
  simply stops resurfacing until `home.current_tick` reaches that value,
  at which point it reappears automatically on the next page load -- no
  extra bookkeeping, since the dashboard route recomputes this filter
  fresh every render.

**Add Equipment also accepts an optional photo** (`POST /equipment` in
`app/main.py`), analyzed the same way and by the same `vision_tools.py`
function as Mark Addressed's. This exists because Mark Addressed's photo
option alone isn't reachable for the exact case vision was built for: since
agents no longer raise a flag purely because equipment data is missing (see
the Equipment agent's system prompt), there's often no Needs Attention item
to attach evidence to for a piece of equipment a homeowner simply doesn't
know the brand of. On Add Equipment, whatever the homeowner actually typed
into Manufacturer/Model always wins -- the photo only fills in a field left
blank on that same submission, with the same graceful fallback to a bare
"photo attached" note if the vision call itself fails.

### Tax appeal banner and testing the insurance flow

If the latest `tax_appeal_event` recommends an appeal, that banner also
shows in **Needs Attention** with a **Start Appeal** button (mocked --
there's no real county appeal system behind it; it just logs that the
homeowner started one and hides the banner).

Insurance policies no longer require going through onboarding chat to
test: the dashboard has a **Link Insurance Policy** form for a home with
none on file, and a **Replace Policy** quick-form on an existing policy
card (unlike onboarding's `link_policy` tool, which refuses a second
policy, this route swaps it out) so the Coverage agent's gap-finding logic
can be re-tested against a different mocked policy without redoing
onboarding.

## Coverage agent: gap-finding vs. savings (A/B)

The Coverage agent runs two behaviors side by side, so both can be
measured independently and the loser abandoned later without a code
change:

- **Gap-finding** (the original behavior): dwelling coverage below rebuild
  cost, or at-risk equipment with no equipment-breakdown rider. Raises a
  `flag_type="gap"` flag.
- **Savings-finding**: a comparable-or-better quote that's at least 10%
  cheaper than the current premium. Raises a `flag_type="savings"` flag.
  Two hard rules govern this: coverage adequacy always outranks price (a
  gap always leads over a savings pitch on the same tick), and a cheaper
  quote is never proposed if it's thinner than the current policy in any
  respect (lower limits, higher deductible, missing a rider) -- see the
  "Savings" section of `coverage_agent.SYSTEM_PROMPT` for the exact rules.

Both goals are prompt/schema behavior, not hardcoded branching -- the only
`if`/`else` in this feature is which mocked quote source and which
per-home cohort a given tick uses, both plain config.

### Running the A/B

Two independent settings, both in `.env.example`:

- **`COVERAGE_MODE_DEFAULT`** (`both` | `gap_only` | `savings_only`) --
  which of the two goals the Coverage agent pursues. Applies to any home
  whose own `Home.coverage_mode` column is unset (`None`), so a whole
  deployment can be pinned to one arm, or abandon one arm later, by
  flipping this one env var -- no code change, no per-home migration.
  Per-home overrides are also supported directly on the `Home` row for
  finer-grained testing.
- **`QUOTE_SOURCE`** (`open_market` | `carrier_catalog`) -- which mocked
  quote source backs the `get_market_quotes` tool: the open market (other
  carriers, `mock_tools.get_market_quotes`) or the licensing insurer's own
  repricing/retention catalog (`mock_tools.get_carrier_catalog_quotes`).
  The tool's name and schema the agent sees never change -- only the
  handler's data source swaps, so this is a pure deployment-time strategic
  choice between "carrier-licensed" and "direct-to-consumer" framing.

To see the actual A/B verdict -- which flag_type is landing with
homeowners -- click **Advance one day** a few times, respond to a few
dispatched nudges on the dashboard (**I'm on it** / **Dismiss**, next to
each dispatched nudge in the Homeowner View's Activity feed), then:

```bash
python scripts/report_flag_engagement.py
```

This prints, per `flag_type`: flags raised, nudges drafted, dispatched vs.
queued, engaged vs. dismissed, and an engagement rate (engaged /
dispatched) -- reading the demo/dev database directly (not a temp DB, since
the point is to report on real accumulated activity).

### If you have an existing local database

`flag_type` (on `LedgerFlag`) and `coverage_mode` (on `Home`) are new
columns on tables that already exist if you've run this app before. Table
creation (`Base.metadata.create_all()`) never alters an existing table, but
`app/db.py`'s `init_db()` also runs `_add_missing_columns()` right after --
a lightweight, no-Alembic migration that diffs the live schema against the
models and `ALTER TABLE ADD COLUMN`s anything missing. Both new columns
already go through that path, so just restart the app; no manual DB
deletion needed. (Both are plain `String` columns rather than SQLAlchemy
`Enum`s specifically so this auto-migration works on Postgres too -- a
SQLAlchemy `Enum` compiles to a native `CREATE TYPE`, which the ALTER-TABLE
fast path can't create mid-flight.)
