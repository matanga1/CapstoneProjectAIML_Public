# Production-readiness notes

> File paths on this page are relative to the [`homeledger/`](../homeledger/) folder. Back to the [project overview](../README.md).

A deliberate engineering/QA pass over everything built so far, focused on
"would this hold up at real scale/production traffic, not just as a
demo." Fixed in code:

- **DB indexes** on every FK/hot-filter column (`Equipment.home_id`,
  `LedgerFlag.home_id`/`equipment_id`, `MaintenanceTask.home_id`/
  `equipment_id`, `RepairRecord.equipment_id`, `AgentLogEntry.home_id`/
  `entry_type`) -- `AgentLogEntry` especially, since it's the
  highest-volume table and every dashboard/perception query filters by
  `home_id`. `db.py`'s `_add_missing_indexes()` backfills these onto an
  already-live table too, not just a freshly created one.
- **Rate limiting on `/tick`** -- `MIN_TICK_INTERVAL_SECONDS` (default 5s)
  via an atomic `UPDATE ... WHERE last_tick_at <= cutoff` against
  `Home.last_tick_at`, which doubles as a concurrency guard against two
  `/tick` requests for the same home racing each other. Every tick makes
  four real, billed Claude API calls -- raise this substantially (e.g.
  60-300) before any deploy where ticks aren't admin-driven; this is the
  main lever against runaway API cost from one home.
- **CSRF protection** on every state-changing POST route -- a per-session
  token (`main.py`'s `csrf_token()` template global + `verify_csrf`
  dependency), on top of (not instead of) the session cookie's own
  `SameSite=Lax` default.
- **Tick resilience** -- `/tick` catches each of the four agents'
  failures independently (a Claude API hiccup, or a plain bug) instead of
  aborting the whole tick on the first one; each failure rolls back and
  logs a `tick_agent_error` entry instead of silently skipping the rest
  or surfacing a raw 500.
- **Graceful handling of malformed equipment-form input** instead of an
  unhandled 500.
- **Injection fix** in `real_data_tools.py` -- `manufacturer`/`model`/
  `county_fips` are escaped before interpolation into the SoQL/ArcGIS
  `where` clauses those two live lookups build (neither client supports
  parameterized queries from here).
- **Startup warnings** (non-blocking) if `SECRET_KEY` is still the
  checked-in dev default or `DATABASE_URL` is still SQLite -- both are
  the right default for this demo, but silent landmines in a real deploy.
- **`scripts/prune_agent_log.py`** -- `AgentLogEntry` has no retention
  policy and grows forever (every tick writes several rows per agent).
  This opt-in tool (dry-run by default, `--apply` to actually delete)
  prunes only the internal-reasoning entry types `_humanize_entry()`
  already hides from the homeowner feed (perceive/plan/tool_call/
  tool_result/decision/tick_timing/tick_agent_error) older than
  `--days` (default 90) -- it never touches a homeowner-visible entry.
- **Object storage for uploaded photos** (`app/storage.py`) -- local
  disk by default (fine for one demo instance), but switches to
  Cloudflare R2 (an S3-compatible store, same `boto3` client as AWS S3,
  chosen for its free tier: 10GB storage, no egress fees) the moment
  `R2_ACCOUNT_ID`/`R2_ACCESS_KEY_ID`/`R2_SECRET_ACCESS_KEY`/`R2_BUCKET`/
  `R2_PUBLIC_BASE_URL` are all set -- no caller code changes either way,
  and an R2 call failing at runtime (bad credentials, bucket deleted)
  falls back to local disk rather than breaking photo uploads. See "Free
  demo hosting" below for how to actually create the bucket/token.
- **Non-blocking `/tick`** -- the four agents' real, multi-turn Claude
  conversations run via FastAPI's `BackgroundTasks` (`main.py`'s
  `_run_tick_agents`) instead of holding the HTTP response open for
  however long that takes. The browser gets its redirect immediately;
  the dashboard shows a "tick in progress" banner (and auto-refreshes
  every 3s) until that tick's `tick_timing` entry shows up, confirming
  the background work actually finished. This needed no new
  infrastructure (no Celery/Redis) -- a real background *job queue* with
  retry/backoff and multi-worker fanout is a different, bigger thing
  this isn't, but it solves the actual pain point (a user staring at a
  spinning tab) without it.
- **Daily tick scheduler** -- `POST /internal/tick-all` (shared-secret
  auth, not a browser session) plus `.github/workflows/daily-tick.yml`,
  a free GitHub Actions scheduled workflow that calls it once a day.
  Makes the "1 tick = 1 day" assumption behind the flag-staleness
  threshold (see the business-rule review below) actually true in
  production, instead of ticks only ever advancing when someone clicks
  "Advance one day." It has two cost guards, because every home it ticks
  is real, billed agent calls and anyone can create a home on a public
  demo: homes not created or opened in the last 14 days are skipped, and
  at most 25 homes tick per run, most recently active first (see
  `docs/hosting.md` for the settings). Homes also record a kind (seed,
  sample or user): sample homes use a shorter 3-day window and the seeded
  demo home is always ticked. A skipped home resumes once its
  owner opens the dashboard again, having missed the days in between.

Flagged, but deliberately **not** fixed here -- each needs a real
provisioned account/credential, not just a code change (the code above is already written to
pick these up the moment they're set -- see [Hosting the demo](hosting.md)):

- **SQLite's concurrency ceiling** -- already warned about at startup;
  resolved the moment a real Postgres `DATABASE_URL` is set.

**Update**: Neon (Postgres) and Cloudflare R2 (photo storage) are now
live on the demo deploy -- both items above are done. The business-rule
review below also happened. The daily tick scheduler's code is in and
tested; it still needs `INTERNAL_CRON_SECRET` (Render) and `CRON_SECRET`/
`APP_BASE_URL` (GitHub Actions secrets/variables) actually set to turn on
-- see [Hosting the demo](hosting.md).

## Flag-rule thresholds: product review outcome

The thresholds below were engineering guesses made to ship something
testable, not validated product decisions -- each one got an explicit
call rather than staying an unreviewed artifact of however development
happened to leave it:

- **Coverage savings materiality** (`coverage_agent.py`, 10%) -- kept as
  is. A cheaper quote still has to beat the current premium by 10%+
  before the Coverage agent surfaces it as a savings opportunity.
- **Flag staleness** (`seed.py`'s `STALE_AFTER_TICKS`, 2 ticks) -- kept
  at 2, now explicitly documented against a decided production cadence:
  **1 tick = 1 day**, made real by `POST /internal/tick-all` and
  `.github/workflows/daily-tick.yml` (see [Hosting the demo](hosting.md)) --
  a tick also still advances manually via "Advance one day" or
  `POST /tick` for testing. At daily cadence, an unresolved flag
  escalates to urgent after 2 days.
- **IoT sensor risk tiers** (`mock_tools.py`'s `get_electrical_risk_reading`,
  `elevated_risk` >= 0.7 / `monitoring` >= 0.3) -- kept as placeholders.
  There's no real device or calibration data behind these yet (see the
  mocked-IoT section in [Data sources](data-sources.md)), so tuning them now would just be guessing
  more precisely; revisit once/if a real sensor partnership exists.
- **Flag snooze window** (`main.py`'s `/flag/{id}/snooze`, previously
  1-52 ticks) -- **changed**: narrowed to **1-12 ticks**. At the
  daily-tick cadence decided above, that's up to ~2 weeks -- long enough
  to be useful, short enough that nothing gets snoozed and forgotten for
  months. Enforced both at the route (`max(1, min(ticks, 12))`) and in
  the dashboard form's own `max` attribute.
