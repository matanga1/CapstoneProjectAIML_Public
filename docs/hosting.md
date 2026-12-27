# Hosting the demo

> File paths on this page are relative to the [`homeledger/`](../homeledger/) folder. Back to the [project overview](../README.md).

**Recommended: Render**, below. Hugging Face Spaces was the original plan
here, but as of this writing Hugging Face now marks the Docker SDK as
**Paid** for new accounts -- that changed after this project's Docker
Space setup was first documented, so if you're just getting a demo up,
skip straight to Render. The Hugging Face instructions are kept further
down in case that policy changes back or you have an older account that's
still grandfathered into free Docker Spaces.

## Render (recommended)

`render.yaml` at the repo root is a Render Blueprint: Render reads it
automatically and pre-fills the service config below, deploying straight
from this GitHub repo's `homeledger/` subdirectory on every push to
`main` -- no separate mirror step, no Dockerfile required.

1. Go to https://dashboard.render.com and sign up (no credit card
   required for the free tier).
2. **New +** -> **Blueprint** -> connect this GitHub repo (Render will
   ask for repo access the first time). Render detects `render.yaml`
   automatically and shows the `homeledger-demo` service it defines.
3. Click through to create it. Render will prompt for the secrets marked
   `sync: false` in `render.yaml`:
   - `ANTHROPIC_API_KEY`
   - `SECRET_KEY` (any random string -- signs the session cookie)
   - `DATABASE_URL` -- optional, see **Persistent data** below. Leave it
     blank to start; the app falls back to ephemeral SQLite either way.
4. Deploy. First build takes a few minutes; after that, Render watches
   `main` and redeploys automatically on every push touching
   `homeledger/**`.
5. Your demo link is `https://homeledger-demo.onrender.com` (or whatever
   Render assigns/you customize).

Free-tier tradeoff: the service spins down after 15 minutes of
inactivity (first request after that takes ~30-60s to wake back up).

**To delete everything from Render later** (e.g. migrating to a more
scalable host): Render dashboard -> the service -> Settings -> scroll to
"Delete Web Service". That's it -- your GitHub repo is completely
untouched, since Render only ever reads from it.

### Persistent data (so you don't have to re-onboard after every deploy)

By default, `DATABASE_URL` isn't set, and the app falls back to SQLite on
Render's own disk -- which is ephemeral, so onboarding data resets on
every redeploy (including ones triggered by a routine code push) and
every restart, not just a manual reset. For a demo you're actually going
to keep test-driving over time, point `DATABASE_URL` at a real Postgres
instance instead, so data survives redeploys and restarts:

1. Create a free Postgres database at https://neon.com (or
   https://neon.tech) -- no credit card required, and unlike Render's own
   free Postgres (which expires 30 days after creation), Neon's free tier
   doesn't expire.
2. Copy the connection string Neon gives you (starts with `postgresql://`).
3. On Render: your service -> **Environment** -> set `DATABASE_URL` to
   that connection string -> save. Render redeploys automatically; the
   app creates its tables on that database on first boot (no separate
   migration step needed).

From then on, onboarding a home once is enough -- it'll still be there
the next time you (or Render, on a new push) redeploy. `psycopg2-binary`
is already in `requirements.txt` so no other setup is needed for Postgres
to work.

### Persistent photo storage (so uploaded photos survive a redeploy too)

By the same reasoning as above: local disk (where photo uploads land by
default) is wiped on every Render redeploy. `app/storage.py` already
supports Cloudflare R2 (an S3-compatible object store) as a drop-in --
set these five env vars and every new upload goes there instead, with
zero other code changes:

1. Create a free Cloudflare account, then **R2 Object Storage** -> create
   a bucket (any name). The free tier (10GB storage, no egress fees) is
   far more than a demo needs.
2. **R2** -> **Manage API Tokens** -> create a token with read/write
   access to that bucket. Note the **Access Key ID** and **Secret Access
   Key** it gives you (shown once).
3. On the bucket's **Settings** tab, enable **Public Access** via the
   bucket's own `r2.dev` subdomain (simplest option -- a custom domain
   works too, but isn't necessary for a demo). Copy that public URL.
4. On Render: your service -> **Environment** -> set `R2_ACCOUNT_ID`
   (shown on the R2 overview page), `R2_ACCESS_KEY_ID`,
   `R2_SECRET_ACCESS_KEY`, `R2_BUCKET` (the bucket name), and
   `R2_PUBLIC_BASE_URL` (the `r2.dev` URL from step 3) -> save. Render
   redeploys automatically.

From then on, every new photo upload goes to R2 instead of local disk.
Leave any of the five unset to keep using local disk exactly as before.

### Making ticks actually advance daily (not just when someone clicks a button)

The tick-based business rules decided during product review (flag
staleness, the snooze window -- see [Production-readiness notes](production-notes.md))
assume **1 tick = 1 day** in production. That's only true if something
actually ticks every home once a day; otherwise a tick still only
advances when someone clicks "Advance one day" on the dashboard.
`.github/workflows/daily-tick.yml` is that something -- a free GitHub
Actions scheduled workflow that calls the app's own
`POST /internal/tick-all` once a day:

1. Generate a random secret (anything long and unguessable --
   `openssl rand -hex 32` works, or any password generator).
2. On Render: your service -> **Environment** -> set
   `INTERNAL_CRON_SECRET` to that secret -> save. Render redeploys
   automatically. Until this is set, `/internal/tick-all` refuses every
   request (503) rather than running as an unauthenticated endpoint.
3. On GitHub: this repo -> **Settings** -> **Secrets and variables** ->
   **Actions** -> **New repository secret** -> name it `CRON_SECRET`,
   value = the same secret from step 1.
4. Same page, **Variables** tab -> **New repository variable** -> name
   it `APP_BASE_URL`, value = your Render URL (e.g.
   `https://homeledger-demo.onrender.com`, no trailing slash).

From then on, the workflow runs daily (13:00 UTC) and advances every
home's tick by one. You can also trigger it on demand from this repo's
**Actions** tab -> **Daily HomeLedger Tick** -> **Run workflow**, useful
for testing without waiting for the schedule. Leave either secret/variable
unset to keep this off -- the workflow no-ops instead of failing.

Every home it ticks makes real, billed agent calls, and anyone can create a
home on a public demo, so the daily run has two cost guards. It only ticks
homes that were created or opened in the last 14 days
(`TICK_ALL_ACTIVE_DAYS`), and at most 25 homes per run
(`TICK_ALL_MAX_HOMES`), most recently active first. Sample homes (made by
the "Explore a sample home" button) use a 3-day window
(`TICK_ALL_SAMPLE_ACTIVE_DAYS`), and the seeded demo home is always ticked,
first. These are optional Render environment variables. A value that isn't a positive whole number
falls back to the default. The response lists every home it skipped, as
`skipped_inactive_home_ids` and `skipped_over_cap_home_ids`, so nothing is
dropped silently, and `kinds` maps every home id to `seed`, `sample` or
`user`. A home that was skipped starts ticking again the next day
after its owner opens the dashboard.

Every home records a `kind`: `seed` (the demo home from `app/seed.py`),
`sample` (the sample-home button) or `user` (the onboarding chat). Homes
that predate the column are labeled at startup from their address, and
anything unrecognized is a `user` home. Sample and seed homes show a
"sample home" notice on the dashboard. To see them all in Neon:
`select id, kind, address, owner_name, created_at, last_seen_at from homes
order by id;`.

## Keeping a public copy in sync (e.g. for a resume link)

This repo is private (it's capstone coursework), but `.github/workflows/sync-public-repo.yml`
mirrors its `main` branch -- real commit history included, not a flattened
snapshot -- to a separate public repo on every push, so there's a
checkable public link without making the private repo itself public.
Order matters here: the public repo has to exist before you can scope a
token to it.

1. Create a new **public** repo on GitHub (github.com/new) -- empty, no
   README/`.gitignore`/license so the first sync seeds it cleanly. Any
   name works; `homeledger` reads clearly on a resume link.
2. **Settings** -> **Developer settings** -> **Personal access tokens** ->
   **Fine-grained tokens** -> **Generate new token**. Scope it to **only**
   that new repo (Repository access -> Only select repositories), with
   **Contents: Read and write** permission. Copy the token (shown once).
3. On the **private** repo (this one): **Settings** -> **Secrets and
   variables** -> **Actions** -> **Secrets** tab -> **New repository
   secret** -> name it `PUBLIC_REPO_TOKEN`, value = the token from step 2.
4. Same page, **Variables** tab -> **New repository variable** -> name it
   `PUBLIC_REPO`, value = `your-username/your-repo-name` (e.g.
   `matanga1/homeledger`).
5. Trigger the first sync: this repo's **Actions** tab -> **Sync to
   public showcase repo** -> **Run workflow** (or just push any commit to
   `main`). The public repo now has this one's full history.

From then on, every push to `main` here automatically force-pushes the
same `main` branch to the public repo, so it never drifts out of date.
Leave either secret/variable unset to keep this off.

## Hugging Face Spaces (alternate, may require a paid plan)

A GitHub Action (`.github/workflows/sync-hf-space.yml`) mirrors the
`homeledger/` directory to a free Hugging Face Space on every push to
`main`. **GitHub stays the source of truth** -- the Space is just a deploy
target the workflow pushes a flattened, single-commit copy to; nothing
about the repo's structure or history changes, and this is easy to drop
later if you outgrow the free tier and move to something more scalable
(Render, Fly, a real cloud host, etc.) using this same GitHub repo.

### One-time setup

1. **Create the Space.** On huggingface.co: New Space -> pick an owner/name
   (e.g. `your-username/homeledger-demo`) -> SDK: **Docker** -> Visibility:
   your choice -> Create Space. Don't worry about what it contains yet --
   the first sync will populate it.
2. **Create an access token.** huggingface.co -> your profile -> Access
   Tokens -> New token -> type **Write** -> copy it (you won't see it
   again).
3. **Add two things to this GitHub repo's Settings -> Secrets and
   variables -> Actions:**
   - A **secret** named `HF_TOKEN` with the token from step 2.
   - A **variable** named `HF_SPACE` with the value `your-username/homeledger-demo`
     (whatever you named the Space in step 1).
4. **Add the app's own secrets to the Space itself** (not GitHub): on the
   Space's page -> Settings -> Variables and secrets -> add secrets
   `ANTHROPIC_API_KEY` and `SECRET_KEY`. These are what the running app
   reads at request time; without `ANTHROPIC_API_KEY` the demo still loads
   but onboarding/ticks show a graceful error instead of reasoning for
   real (same behavior as running it locally with no key).
5. **Trigger the first sync**: push anything touching `homeledger/**` to
   `main` (merging a PR does this), or run the workflow manually from the
   GitHub Actions tab (`Sync HomeLedger to Hugging Face Space` -> Run
   workflow). The Space will show a build log and go live at
   `https://huggingface.co/spaces/your-username/homeledger-demo` once the
   Docker image finishes building.

If `HF_TOKEN` or `HF_SPACE` aren't set, the workflow just skips the sync
step instead of failing the build -- it's safe to leave this unconfigured
until you actually want a demo link.

### What resets vs. what doesn't

The free tier's storage is ephemeral -- the SQLite file resets whenever
the Space restarts or rebuilds (e.g. every sync). That's generally fine
for a demo (everyone gets a fresh onboarding flow) but don't rely on it
for anything you want to keep.

### Deleting everything from Hugging Face (e.g. to migrate elsewhere)

Your GitHub repo is untouched by any of this -- deleting the Hugging Face
side is purely cleanup on their platform, not a migration of your actual
code:

1. **Delete the Space**: on the Space's page -> Settings -> scroll to
   "Delete this Space" -> type the Space name to confirm. This removes
   the Space, its build history, and its own git repo on Hugging Face.
2. **Revoke the access token**: huggingface.co -> your profile -> Access
   Tokens -> find the token from setup step 2 -> revoke/delete it.
3. **(Optional) Delete your Hugging Face account**, only if you created
   it solely for this and don't want it around: Settings -> Delete
   Account. Skip this if you might use Hugging Face for anything else.
4. **Clean up the GitHub side** (optional, no cost either way, just
   tidiness): remove the `HF_TOKEN` secret and `HF_SPACE` variable from
   this repo's Settings -> Secrets and variables -> Actions, and either
   delete `.github/workflows/sync-hf-space.yml` or leave it in place
   disabled (it no-ops automatically without those two values).

Then point whatever new host you're migrating to at this same GitHub
repo -- nothing about the app itself needs to change for that.
