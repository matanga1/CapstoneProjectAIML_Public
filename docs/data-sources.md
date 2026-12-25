# Data sources: real, mocked and reference

> File paths on this page are relative to the [`homeledger/`](../homeledger/) folder. Back to the [project overview](../README.md).

## Mocked external tools

`app/tools/mock_tools.py`: `get_contractor_quotes` (contractor_net),
`lookup_equipment_spec` (spec_db), `get_weather_forecast` (weather_api),
`get_climate_zone` (climate_db), `get_policy_details` (the licensing
insurer's own policy system), `get_rebuild_cost_estimate` (a replacement-
cost estimator), `get_market_quotes` (an open-market quote engine),
`get_carrier_catalog_quotes` (the licensing insurer's own repricing/
retention catalog), `get_leak_sensor_reading` and `get_electrical_risk_reading`
(insurer-partnered IoT sensor kits) -- realistic canned/randomized data, no
live API calls. Each function is clearly labeled `MOCKED` and swappable for a
real integration later without touching the agents that call them. In a real
deployment, policy data realistically comes from the insurer's own system
via `get_policy_details` (that's why onboarding's `link_policy` tool takes
just a policy number, not the homeowner typing in coverage limits by hand).

`get_leak_sensor_reading` and `get_electrical_risk_reading` are the
Equipment agent's two mocked IoT sensor feeds, grounded in real
insurer-partnered hardware a free/cheap build can't actually integrate
without a real partnership: a water
leak/freeze sensor in the shape Hippo's Roost kit or Resideo/Honeywell's
Lyric (the one vendor with a documented public API format: presence/temp/
humidity/alarm fields) would return, and an electrical arc-fault/fire-risk
sensor in the shape State Farm's Ting (built by Whisker Labs) would return
-- continuous micro-arc "scintillation" monitoring with a cloud-ML-style
`risk_score` and `status` tier, mirroring Ting's own published behavior of
rarely escalating past routine monitoring. No device is actually connected;
no public API schema exists for either real product, so these are
realistic-shaped mocks, not real-data lookups like `real_data_tools.py`
below. Because this is continuous monitoring rather than a homeowner's own
claim, the Equipment agent calls both routinely each tick (the same
discipline as `check_recalls`) and treats a `water_detected=true` or
`status="elevated_risk"` reading as a strong signal on its own, outranking
a "reported" equipment note on the same subject. Since a sensor reading
isn't always about one specific piece of equipment on file, `raise_flag`'s
`equipment_id` is optional -- omitted for a
home-level signal, supplied when a specific piece of equipment is clearly
the subject.

`app/tools/commerce_tools.py` is the mocked parts marketplace behind the
DIY-repair flow described in [agentic commerce](agentic-commerce.md):
`search_parts`, `check_compatibility`, `create_checkout_session`,
`issue_payment_token` and `complete_checkout`. Merchants, brands, models
and part numbers are all invented, no network call is made and no money
moves. The checkout session is shaped after the Agentic Commerce Protocol
(written from public descriptions, not validated against the spec).
`app/demo_inventory.py` is a matching synthetic house of fifteen appliances
and devices, loadable from the dashboard, so the triage and purchasing
logic has a realistic spread of cases to work on.

## Real (non-mocked) external tools

`app/tools/real_data_tools.py` holds this codebase's first non-mocked external
integrations -- labeled `LIVE:` instead of `MOCKED:` so it's never ambiguous
which tools actually hit the network:

- `check_recalls` (Equipment agent) -- CPSC SaferProducts.gov recall lookup.
- `get_hazard_risk` (Coverage agent) -- FEMA National Risk Index county hazard
  ratings (flood, wildfire, wind, winter weather).
- `get_recent_storm_events` (Maintenance agent) -- NOAA NCEI Storm Events
  Database, recent severe-weather history for the home's county.
- `lookup_energy_star_spec` (Equipment agent) -- ENERGY STAR certification
  data via the `sodapy` Socrata client. **Not yet functional out of the box**:
  the Socrata dataset ID per product category is an opaque, non-guessable
  string, and `ENERGY_STAR_DATASET_IDS` in `real_data_tools.py` ships with
  `TODO-VERIFY` placeholders -- browse data.energystar.gov and fill in real
  dataset IDs before this one returns actual results. Until then it
  short-circuits to `None` (a clean "not certified," not a crash).

All four are real network calls: they can fail, time out, or be rate-limited
by services this app doesn't control, and every one is built to fail
gracefully -- a 5-second timeout, caught exceptions, and a result shape that
always tells the caller whether the lookup actually succeeded
(`lookup_succeeded: bool`) rather than silently treating a failure the same
as a clean negative result. `check_recalls` is the sharpest example of why
that distinction matters: an agent that can't tell "the CPSC service was
unreachable" apart from "no recalls found" could tell a homeowner their
equipment is recall-free when the check never actually completed -- see
`eval_equipment_recall_api_failure_not_treated_as_clear` in
`scripts/eval_agents.py`.

Static reference tables back this up, alongside the mocked tools --
`app/data/component_lifespans.py` (NAHB 2007 industry-average component
lifespans) and `app/data/claims_stats.py` (III/ISO homeowners claim
frequency/severity by peril), both plain, versioned Python dicts an eval can
assert exact values against, deliberately not a vector store or embeddings.
A third, `app/data/serial_date_rules.py`, has no public dataset source at all
-- it's a manually compiled serial-to-manufacture-date decode table, and only
carries real confidence for 3 of the 10 documented brands (Rheem, A.O. Smith,
GE); the rest return an honest "not implemented" rather than a guessed rule.
`app/data/zip_fips_crosswalk.py` is a small, illustrative zip-to-county-FIPS
table (the two live tools that need a county rather than a zip code) covering
only the zip codes this repo actually seeds or exercises in evals -- not the
full ~30,000-row Census crosswalk. A fourth, `app/data/repair_cost_estimates.py`,
is a typical-repair-cost-range table (water heater, HVAC, roof, refrigerator,
dishwasher, washing machine, dryer, range) sourced from Angi's 2026 Cost
Guide series -- the Equipment agent's `lookup_repair_cost_estimate` tool
uses it to sanity-check a mocked `get_contractor_quotes` result against a
real-world prior. Same sandbox network caveat as the other real-data
sources: these figures came from web search snippets of Angi's current
pages, not a full page fetch (angi.com is blocked the same way the
government APIs are) -- verify against the live pages before relying on
exact values, not just their relative ordering.

`roof` was the one gap in this table: it's one of only three categories
`mock_tools.CONTRACTOR_RATES` special-cases with its own mock quote range
(alongside water heater and HVAC), but had no real Angi anchor to sanity-
check against at first -- meaning the category with the widest, most
volatile mock range ($400-$15,000, since it spans everything from a patch
repair to a full replacement) was silently exempt from the real-data
grounding every other category already got. `CONTRACTOR_RATES`' own
remaining rough spots -- the five appliance categories that had fallen
back to a generic `(200, 2000)` mock range instead of a category-tuned one
-- were tightened at the same time, each keeping roughly the same 1.7-2x
headroom above its real `typical_high_usd` that water heater and HVAC
already had, so an occasional pricier-than-typical mock quote still shows
up without every ordinary dishwasher or dryer quote looking artificially
"outside the typical range" from mock-data noise alone.

A fifth, `app/data/rebuild_cost_reference.py`, closes the largest remaining
gap of this kind: `mock_tools.get_rebuild_cost_estimate` -- the figure the
Coverage agent's primary dwelling-coverage-gap flag is actually compared
against -- was pure flat-random ($260k-$420k) with no real anchor at all,
and didn't even vary by zip code despite taking one as a parameter. The
Coverage agent's new `lookup_rebuild_cost_reference` tool gives it a real
national reference (NAHB's 2026 Cost of Construction Survey average for a
~2,657 sqft home, excluding land -- the right basis for a rebuild-cost
comparison, since land doesn't burn down -- and HomeAdvisor's 2026 range)
to sanity-check that mocked figure against, the same discipline every
other mocked cost figure in this app already gets. It's a single national
number, not adjusted by region or home size (`Home` has no square-footage
field to scale a per-sqft rate against, and construction cost swings 2-3x
by region) -- an honest limitation noted in the tool's own docstring and
system-prompt description, not glossed over.

That regional gap has real (if partial) context: a sixth file,
`app/data/census_regions.py`, is a stable federal classification rather
than a priced figure -- the U.S. Census Bureau's four-region breakdown by
state, resolved from a home's `county_fips` (its first two digits are the
state FIPS code). `lookup_rebuild_cost_reference` echoes the home's
real region alongside the verified national range, with an explicit
regional-variance note, when one can be resolved. It deliberately stops
there rather than inventing a dollar figure per region: NAHB's own survey
does publish a regional breakdown, but every secondary source quoting it
gave conflicting, unsourced numbers for the
same regions (one gave a Northeast range of $275-$550/sqft, another
$250-$350, a third $210-$275, none traceable to NAHB's own table) -- the
same "don't guess at an unverifiable number" discipline as the
`ENERGY_STAR_DATASET_IDS` gap in `real_data_tools.py`.

A seventh, `app/data/premium_reference.py`, grounds the savings side of
the Coverage agent's reasoning the same way: a real (Insurance.com 2026)
national average annual premium on a $300k dwelling-coverage basis, via a
new `lookup_premium_reference` tool, to judge whether the current policy's
own `premium_annual` -- or a mocked `get_market_quotes` figure -- is
plausible before reasoning about savings. Same caveat as the others: a
state-by-state NAIC breakdown would be sharper, but secondary sources
citing NAIC's own report gave conflicting per-state figures, so this stays a single, clearly-sourced national
number rather than an unverifiable table.

A homeowner can also directly report a renovation or major update (a new
pool, a finished basement, solar panels) via the dashboard's "Report a
Renovation" form (`POST /home/renovation`) -- not tied to a single piece
of equipment the way a repair or symptom report is, so it's its own
`renovation_reported` AgentLogEntry rather than equipment notes. The
Coverage agent sees the last few of these in its perception
(`recent_renovations`) and weighs them with the same self-reported,
not-verified discipline it already applies elsewhere -- a plausible
value- or exposure-changing renovation (more square footage, a pool's
liability exposure, solar needing its own rider) is worth reassessing
coverage over; a cosmetic one generally isn't. Two golden-set
scenarios cover this: a reported pool should raise a gap flag on an
otherwise-adequate policy, and a reported cosmetic renovation (new paint,
new countertops) should not.

**Demo-day caveat**: these tools call real third-party government/nonprofit
services HomeLedger doesn't control. They may be rate-limited, occasionally
unavailable, or slow, especially during a live demo -- that's expected
behavior for a `LIVE:` tool, not a bug, and is exactly what the graceful
degradation above exists for. If a tick's tool call quietly returns
`lookup_succeeded: false` mid-demo, that's the failure path working as
designed, not the demo breaking.

`app/tools/vision_tools.py` is a related but distinct kind of `LIVE:` tool:
it calls Claude's own vision capability directly (a real, billed Anthropic
API call), not a third-party government API, and it isn't part of an
agent's own tool loop -- it's a one-shot analysis triggered the moment a
homeowner submits a photo, whether via Mark Addressed or Add Equipment (see
[How the agents work](architecture.md)), not something an agent decides to invoke. Same
`analysis_succeeded: bool` discipline as the tools above: a failed vision
call falls back to the old non-analyzed behavior rather than blocking the
homeowner's action.
