import json
import logging
import os
import secrets
import time
from datetime import datetime, timedelta
from urllib.parse import quote_plus

from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import text, update
from starlette.middleware.sessions import SessionMiddleware

from app.agents import coverage_agent, equipment_agent, maintenance_agent, onboarding_agent, orchestrator
from app.config import settings
from app.db import SessionLocal, init_db
from app.models import (
    AgentLogEntry,
    ConfidenceLevel,
    EngagementProfile,
    Equipment,
    FlagStatus,
    Home,
    InsurancePolicy,
    LedgerFlag,
    MaintenanceTask,
    OnboardingSession,
    PurchaseIntent,
    RepairRecord,
)
from app.seed import escalate_stale_flags, inject_tick_world_event
from app.tools import mock_tools, vision_tools
from app.utils import parse_flexible_date
from app import commerce, demo_inventory, home_kinds, storage
from app.data import diy_triage

UPLOADS_DIR = storage.UPLOADS_DIR
# Any homeowner-submitted photo (Mark Addressed evidence, or a spec-plate photo
# attached while adding equipment) is saved via app.storage (local disk by
# default, Cloudflare R2 when configured -- see storage.py) and served back
# via the existing /static mount when local, and analyzed by a real Claude
# vision call (vision_tools.analyze_evidence_photo) -- see that module for
# the confidence-tier note on why this never upgrades Equipment.confidence
# to "verified".
ALLOWED_PHOTO_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
_EXTENSION_TO_CONTENT_TYPE = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".gif": "image/gif"}


class _PhotoUploadError(Exception):
    """Raised by _save_photo_upload on a validation failure; callers redirect
    to its message (already a full '/?error=...' path) instead of proceeding."""

    def __init__(self, redirect_url: str):
        self.redirect_url = redirect_url


async def _save_photo_upload(photo: UploadFile, filename_prefix: str) -> tuple[str, str, bytes]:
    """Validates and saves an uploaded photo, returning (photo_url, file_extension,
    raw_bytes). Shared by every route that accepts a homeowner photo, so the
    extension/size rules and safe-filename convention stay in exactly one place."""
    ext = os.path.splitext(photo.filename)[1].lower()
    if ext not in ALLOWED_PHOTO_EXTENSIONS:
        raise _PhotoUploadError("/?error=Unsupported+photo+type")
    contents = await photo.read()
    if len(contents) > 8 * 1024 * 1024:
        raise _PhotoUploadError("/?error=Photo+too+large+(8MB+max)")
    safe_name = f"{filename_prefix}_{secrets.token_hex(6)}{ext}"
    content_type = photo.content_type or _EXTENSION_TO_CONTENT_TYPE.get(ext, "application/octet-stream")
    photo_url = storage.save_upload(contents, safe_name, content_type)
    return photo_url, ext, contents

app = FastAPI(title="HomeLedger")
app.add_middleware(SessionMiddleware, secret_key=settings.SECRET_KEY)
app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")
# Jinja's built-in `tojson` filter HTML/JS-escapes output (e.g. turns "'" into
# "'") since it's meant for embedding JSON inside <script> tags. The agent
# feed just displays JSON as readable text in a <pre>, so use plain json.dumps
# instead -- otherwise every apostrophe in an agent's message shows up as '.
templates.env.filters["pretty_json"] = lambda value: json.dumps(value, indent=2, ensure_ascii=False)


def _csrf_token(request: Request) -> str:
    """Returns this session's CSRF token, minting one on first use. Exposed
    to templates as a global (see below) so every state-changing form can
    embed it as a hidden field; verify_csrf (a route dependency on every
    POST route below) checks it against the session. The session cookie
    alone (SameSite=Lax, the Starlette default) blocks the common
    cross-site-POST case but isn't a substitute for an actual token -- Lax
    still allows a cross-site top-level GET-triggered navigation through,
    and this app accepts some state changes a stricter CSRF check should
    still cover."""
    token = request.session.get("csrf_token")
    if not token:
        token = secrets.token_hex(16)
        request.session["csrf_token"] = token
    return token


templates.env.globals["csrf_token"] = _csrf_token


async def verify_csrf(request: Request) -> None:
    """A dependency on every state-changing POST route (added via each
    route's `dependencies=[Depends(verify_csrf)]`, not as a function
    parameter, so it never changes a route's own signature). Reads the
    already-parsed form the same way FastAPI's own Form(...) parameters
    do -- request.form() is cached on the Request instance, so this
    doesn't re-read or interfere with the route's own form fields."""
    form = await request.form()
    expected = request.session.get("csrf_token")
    if not expected or form.get("csrf_token") != expected:
        raise HTTPException(status_code=403, detail="Invalid or missing CSRF token -- reload the page and try again.")


def _humanize_entry(entry: AgentLogEntry) -> str | None:
    """Translates one AgentLogEntry into a plain-English line for the
    homeowner-facing activity feed, or returns None if this entry is purely
    internal agent-reasoning detail (perceive/plan/tool_call/tool_result,
    the orchestrator's raw "decision" entries, tick_timing) that belongs in
    the engineering view, not in front of a homeowner.

    A "nudge" entry is only surfaced once the Orchestrator has dispatched
    it (content.status == "dispatched") -- a queued or still-pending nudge
    is, by design, not yet worth a homeowner's attention, so showing it
    here would defeat the entire point of the Orchestrator's arbitration.
    """
    c = entry.content or {}
    t = entry.entry_type

    if t == "nudge":
        if c.get("status") != "dispatched":
            return None
        return c.get("message")
    if t == "world_event":
        return c.get("description")
    if t == "valuation_event":
        value = c.get("estimated_market_value")
        return f"Updated your home's estimated market value to ${value:,.0f}." if value else None
    if t == "insurance_event":
        reason = c.get("reason") or "a reported issue"
        status = (c.get("status") or "under review").replace("_", " ")
        payout = c.get("payout_estimate")
        payout_txt = f", estimated payout ${payout:,.0f}" if payout else ""
        return f"An insurance claim was filed for {reason} — status: {status}{payout_txt}."
    if t == "shopping_lead_event":
        name = c.get("equipment_name") or "your equipment"
        marketplace = c.get("marketplace") or "a contractor marketplace"
        notified = c.get("contractors_notified")
        notified_txt = f" — {notified} contractor(s) notified" if notified else ""
        return f"Submitted a replacement lead for {name} to {marketplace}{notified_txt}."
    if t == "escalation":
        return c.get("description")
    if t == "tax_appeal_started":
        return "You started a property tax appeal."
    if t == "nudge_response":
        return "You marked a nudge as being handled." if c.get("response") == "engaged" else "You dismissed a nudge."
    if t == "flag_addressed":
        title = c.get("title") or "an item"
        detail_txt = f" — \"{c.get('details')}\"" if c.get("details") else ""
        if c.get("photo_analysis"):
            photo_txt = f" (photo: {c['photo_analysis']})"
        elif c.get("photo_url"):
            photo_txt = " (photo attached)"
        else:
            photo_txt = ""
        return f"You marked '{title}' as addressed{detail_txt}{photo_txt}."
    if t == "flag_snoozed":
        title = c.get("title") or "an item"
        ticks = c.get("ticks")
        ticks_txt = f" for {ticks} tick(s)" if ticks else ""
        return f"You snoozed '{title}'{ticks_txt}."
    if t == "renovation_reported":
        cost = c.get("estimated_cost")
        cost_txt = f" (est. ${cost:,.0f})" if cost else ""
        return f"You reported a renovation: \"{c.get('description')}\"{cost_txt}."
    if t == "purchase_proposed":
        return (
            f"Suggested a DIY fix for your {c.get('equipment_name')}: {c.get('part_name')} from "
            f"{c.get('merchant_name')} (${c.get('total_usd', 0):,.2f}). Nothing is bought until you approve it."
        )
    if t == "purchase_completed":
        return f"You approved and ordered {c.get('part_name')} from {c.get('merchant_name')} (${c.get('total_usd', 0):,.2f})."
    if t == "purchase_declined":
        return f"You declined the suggested {c.get('part_name')}."
    if t == "purchase_installed":
        return f"You confirmed the {c.get('part_name')} is installed." + (" That issue is closed." if c.get("flag_resolved") else "")
    return None


def _visible_messages(conversation: list) -> list[dict]:
    """Reduces the raw stored conversation (which includes the synthetic
    kickoff turn and tool_use/tool_result blocks) down to the human-readable
    exchange the chat UI should actually show."""
    visible = []
    for msg in conversation or []:
        role = msg.get("role")
        content = msg.get("content")
        if role == "user" and isinstance(content, str):
            if content == onboarding_agent.KICKOFF_MESSAGE:
                continue
            visible.append({"role": "user", "text": content})
        elif role == "assistant" and isinstance(content, list):
            text = "".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
            if text:
                visible.append({"role": "assistant", "text": text})
    return visible


@app.on_event("startup")
def on_startup() -> None:
    init_db()
    os.makedirs(UPLOADS_DIR, exist_ok=True)

    # Loud, non-blocking warnings for the two config choices most likely to
    # bite silently at real scale: the session-signing key still on its
    # checked-in dev default (anyone who reads this public repo can forge a
    # session cookie and read/act on any home_id), and SQLite still in use
    # (fine for a single-process demo; it serializes writes and will throw
    # "database is locked" under genuine concurrent access from more than
    # one worker/process). Not fatal -- the demo is meant to run without
    # either set -- but this must not go unnoticed on a real deploy.
    logger = logging.getLogger(__name__)
    if settings.SECRET_KEY == "dev-secret-key":
        logger.warning(
            "SECRET_KEY is still the checked-in dev default -- session cookies can be forged. "
            "Set a real SECRET_KEY before any real/production deploy."
        )
    if settings.DATABASE_URL.startswith("sqlite"):
        logger.warning(
            "DATABASE_URL is SQLite -- data doesn't survive a redeploy on most hosts, and SQLite "
            "serializes writes (no real concurrent-write support). Fine for a single-process demo; "
            "set a real Postgres DATABASE_URL before running this with concurrent traffic."
        )


@app.get("/")
def dashboard(request: Request):
    home_id = request.session.get("home_id")
    if not home_id:
        return RedirectResponse("/onboarding", status_code=303)

    db = SessionLocal()
    try:
        home = db.get(Home, home_id)
        if home is None:
            request.session.pop("home_id", None)
            return RedirectResponse("/onboarding", status_code=303)

        _touch_last_seen(db, home)

        equipment = db.query(Equipment).filter_by(home_id=home.id).all()
        flags = db.query(LedgerFlag).filter_by(home_id=home.id).order_by(LedgerFlag.created_at.desc()).all()
        tasks = (
            db.query(MaintenanceTask).filter_by(home_id=home.id).order_by(MaintenanceTask.created_at.desc()).all()
        )
        repair_records = (
            db.query(RepairRecord)
            .join(Equipment)
            .filter(Equipment.home_id == home.id)
            .order_by(RepairRecord.date.desc())
            .all()
        )
        engagement_profile = db.query(EngagementProfile).filter_by(home_id=home.id).first()
        insurance_policy = db.query(InsurancePolicy).filter_by(home_id=home.id).first()
        purchase_intents = (
            db.query(PurchaseIntent).filter_by(home_id=home.id).order_by(PurchaseIntent.id.desc()).limit(10).all()
        )
        mandate = commerce.get_or_create_mandate(db, home.id)
        spent_30d = commerce.spent_last_30_days(db, home.id)
        equipment_names = {e.id: e.name for e in equipment}
        equipment_by_id = {e.id: e for e in equipment}
        # The decision card is computed server-side from the catalog, so it
        # can only say what the data says (see commerce.decision_view).
        purchase_views = {
            pi.id: commerce.decision_view(pi, equipment_by_id.get(pi.equipment_id))
            for pi in purchase_intents
            if pi.status in ("proposed", "purchased")
        }
        equipment_triage = {
            e.id: diy_triage.assess(e.category, e.name, e.model, e.notes, None)["verdict"] for e in equipment
        }
        agent_log = (
            db.query(AgentLogEntry).filter_by(home_id=home.id).order_by(AgentLogEntry.created_at.desc()).limit(150).all()
        )
        homeowner_feed = []
        for entry in agent_log:
            text = _humanize_entry(entry)
            if text:
                homeowner_feed.append({"entry": entry, "text": text})

        open_flags = [f for f in flags if f.status == FlagStatus.open]
        # A snoozed flag stays escalated/open underneath -- snoozing just
        # suppresses it from Needs Attention until home.current_tick
        # reaches snoozed_until_tick, at which point this filter naturally
        # lets it back in on the next page render, no extra bookkeeping.
        escalated_flags = [
            f
            for f in open_flags
            if f.escalated and not (f.snoozed_until_tick is not None and f.snoozed_until_tick > home.current_tick)
        ]

        latest_tick_timing = (
            db.query(AgentLogEntry)
            .filter_by(home_id=home.id, entry_type="tick_timing")
            .order_by(AgentLogEntry.created_at.desc())
            .first()
        )

        # /tick returns immediately and runs the agents in the background
        # (see _run_tick_agents) -- a tick_timing entry for the current
        # tick number is how we know the background work has actually
        # finished, since nothing else marks that transition.
        tick_in_progress = home.current_tick > 0 and not (
            latest_tick_timing is not None and latest_tick_timing.tick == home.current_tick
        )

        tax_appeal_entry = (
            db.query(AgentLogEntry)
            .filter_by(home_id=home.id, entry_type="tax_appeal_event")
            .order_by(AgentLogEntry.created_at.desc())
            .first()
        )
        appeal_started = False
        if tax_appeal_entry is not None:
            appeal_started = (
                db.query(AgentLogEntry)
                .filter(
                    AgentLogEntry.home_id == home.id,
                    AgentLogEntry.entry_type == "tax_appeal_started",
                    AgentLogEntry.created_at >= tax_appeal_entry.created_at,
                )
                .first()
                is not None
            )

        return templates.TemplateResponse(
            "dashboard.html",
            {
                "request": request,
                "home": home,
                "equipment": equipment,
                "flags": flags,
                "open_flags": open_flags,
                "escalated_flags": escalated_flags,
                "tasks": tasks,
                "repair_records": repair_records,
                "engagement_profile": engagement_profile,
                "insurance_policy": insurance_policy,
                "agent_log": agent_log,
                "homeowner_feed": homeowner_feed,
                "latest_tick_timing": latest_tick_timing.content if latest_tick_timing else None,
                "tick_in_progress": tick_in_progress,
                "purchase_intents": purchase_intents,
                "mandate": mandate,
                "spent_30d": spent_30d,
                "equipment_names": equipment_names,
                "purchase_views": purchase_views,
                "equipment_triage": equipment_triage,
                "tax_appeal": tax_appeal_entry.content if tax_appeal_entry else None,
                "appeal_started": appeal_started,
                "error": request.query_params.get("error"),
            },
        )
    finally:
        db.close()


def _run_tick_agents(home_id: int, tick: int) -> None:
    """The actual tick work -- scripted world events, the four agents'
    real multi-turn Claude conversations, timing/error logging -- run via
    BackgroundTasks (see run_tick below) so the HTTP response isn't held
    open for however long four sequential Claude round-trips take. Opens
    its own DB session: this runs after the request's response has
    already been sent, by which point the request's own session is
    closed, and a session must never be shared across that boundary."""
    db = SessionLocal()
    try:
        home = db.get(Home, home_id)
        if home is None:
            return

        inject_tick_world_event(db, home, tick)
        escalate_stale_flags(db, home, tick)

        # Timing instrumentation: each agent below is a real, multi-turn
        # Claude conversation, so tick latency is dominated by API
        # round-trips, not local work. Logged as its own AgentLogEntry
        # (entry_type="tick_timing") so the breakdown is visible on the
        # dashboard and comparable across ticks, not just printed once and
        # lost -- this is a demo-prep/ops tool, not a permanent feature.
        # Its presence for this tick is also how the dashboard knows the
        # background tick has finished (see the "tick in progress" check
        # in the dashboard route below).
        timings: dict[str, float] = {}
        tick_started_at = time.perf_counter()
        for label, agent in (
            ("equipment_seconds", equipment_agent),
            ("maintenance_seconds", maintenance_agent),
            ("coverage_seconds", coverage_agent),
            ("orchestrator_seconds", orchestrator),
        ):
            agent_started_at = time.perf_counter()
            try:
                agent.run(db, home, tick)
            except Exception as exc:
                # One agent's failure -- a Claude API error (RuntimeError)
                # or an unexpected bug -- must not silently skip the rest of
                # the tick (e.g. the Orchestrator never dispatching nudges
                # the other agents already drafted) or vanish with no
                # record of what happened (there's no HTTP response left to
                # carry an error banner on, since this runs in the
                # background -- the activity log is the only place this
                # can surface now). A failed call may have left a partial
                # write (e.g. a tool call that committed before the agent
                # loop errored) -- roll back only the uncommitted part of
                # this agent's attempt so the next agent starts clean.
                db.rollback()
                logging.getLogger(__name__).exception("tick %s: %s failed", tick, agent.__name__)
                db.add(
                    AgentLogEntry(
                        home_id=home.id,
                        agent_name="system",
                        tick=tick,
                        entry_type="tick_agent_error",
                        content={"agent": agent.__name__, "error": str(exc)},
                    )
                )
                db.commit()
            timings[label] = round(time.perf_counter() - agent_started_at, 2)

        db.add(
            AgentLogEntry(
                home_id=home.id,
                agent_name="system",
                tick=tick,
                entry_type="tick_timing",
                content={"total_seconds": round(time.perf_counter() - tick_started_at, 2), **timings},
            )
        )
        db.commit()
    finally:
        db.close()


LAST_SEEN_WRITE_INTERVAL = timedelta(hours=1)


def _touch_last_seen(db, home: Home) -> None:
    """Records that the owner opened the dashboard, at most once an hour so a
    page view isn't a write every time. A direct UPDATE that sets updated_at
    to itself: the row's onupdate would otherwise bump it, and "Last updated"
    on the contact form should only move when someone edits the contact."""
    now = datetime.utcnow()
    if home.last_seen_at is not None and now - home.last_seen_at < LAST_SEEN_WRITE_INTERVAL:
        return
    db.execute(update(Home).where(Home.id == home.id).values(last_seen_at=now, updated_at=Home.updated_at))
    db.commit()
    db.refresh(home)


def _advance_tick_if_due(db, home: Home) -> int | None:
    """Atomic "only proceed if enough time has passed since the last tick"
    guard -- a single UPDATE...WHERE, not a read-then-write, so two
    concurrent callers for the same home (a double-click, two tabs, or a
    manual tick racing the daily cron below) can't both pass the check and
    both increment/run a tick; whichever commits first wins the row, the
    other's rowcount comes back 0. This is also the real cost-control
    lever against runaway Claude API cost: every tick makes four real,
    billed API calls. Returns the new tick number if this call won the
    guard and advanced it, None if it was rate-limited (caller should skip
    running agents for this home)."""
    now = datetime.utcnow()
    cutoff = now - timedelta(seconds=settings.MIN_TICK_INTERVAL_SECONDS)
    guard_result = db.execute(
        text('UPDATE homes SET last_tick_at = :now WHERE id = :home_id AND (last_tick_at IS NULL OR last_tick_at <= :cutoff)'),
        {"now": now, "home_id": home.id, "cutoff": cutoff},
    )
    db.commit()
    if guard_result.rowcount == 0:
        return None
    db.refresh(home)
    home.current_tick += 1
    tick = home.current_tick
    db.add(home)
    db.commit()
    return tick


@app.post("/tick", dependencies=[Depends(verify_csrf)])
def run_tick(request: Request, background_tasks: BackgroundTasks):
    home_id = request.session.get("home_id")
    if not home_id:
        return RedirectResponse("/onboarding", status_code=303)

    db = SessionLocal()
    try:
        home = db.get(Home, home_id)
        if home is None:
            request.session.pop("home_id", None)
            return RedirectResponse("/onboarding", status_code=303)

        tick = _advance_tick_if_due(db, home)
        if tick is None:
            return RedirectResponse(
                f"/?error=Please+wait+a+few+seconds+before+ticking+again+(min+interval:+{settings.MIN_TICK_INTERVAL_SECONDS}s)",
                status_code=303,
            )

        # The tick's real work (four sequential multi-turn Claude
        # conversations) runs after this response is sent, not before --
        # see _run_tick_agents above. The dashboard shows a "tick in
        # progress" banner (keyed on whether this tick's tick_timing entry
        # exists yet) and auto-refreshes until it's done.
        background_tasks.add_task(_run_tick_agents, home.id, tick)
        return RedirectResponse("/", status_code=303)
    finally:
        db.close()


@app.post("/internal/tick-all")
def run_tick_all(request: Request, background_tasks: BackgroundTasks):
    """Advances every home's tick by one, for a scheduler (see
    .github/workflows/daily-tick.yml) to call once a day rather than
    relying on someone clicking "Advance one day" -- the product decision
    behind STALE_AFTER_TICKS and the rest of the tick-based business
    rules (see docs/production-notes.md) assumes 1 tick
    = 1 day in production, which only holds if something actually ticks
    every home daily.

    Not session-scoped like every other route here -- there's no browser
    session for a scheduled job to carry, so this is machine-to-machine
    auth instead: a shared secret in the X-Cron-Secret header, checked
    against INTERNAL_CRON_SECRET. Deliberately refuses every request
    (503, not a silent no-op) when that env var isn't set, rather than
    shipping an unauthenticated "run real billed API calls for every
    home" endpoint by default. No CSRF check -- CSRF defends a browser
    session's cookie against being driven by another site, which doesn't
    apply to a bearer-secret, non-cookie caller.

    Reuses the same per-home rate-limit/concurrency guard as /tick, so a
    manual tick and this running close together can't double-tick the
    same home, and returns a plain summary (ticked vs. rate-limited home
    ids) rather than a redirect, since this is called by a script, not a
    browser.
    """
    if not settings.INTERNAL_CRON_SECRET:
        raise HTTPException(status_code=503, detail="INTERNAL_CRON_SECRET is not configured")
    if request.headers.get("X-Cron-Secret") != settings.INTERNAL_CRON_SECRET:
        raise HTTPException(status_code=403, detail="Invalid or missing X-Cron-Secret header")

    db = SessionLocal()
    try:
        # Every home ticked is real, billed agent calls, and anyone can create
        # a home on a public demo, so guards apply: skip homes nobody has
        # created or opened recently (a shorter window for throwaway sample
        # homes), and cap how many tick per run. The seeded demo home is
        # always eligible and goes first; after it, the most recently active.
        # Everything skipped is reported, so nothing is silent.
        now = datetime.utcnow()
        windows = {
            home_kinds.USER: timedelta(days=settings.TICK_ALL_ACTIVE_DAYS),
            home_kinds.SAMPLE: timedelta(days=settings.TICK_ALL_SAMPLE_ACTIVE_DAYS),
        }
        homes = db.query(Home).all()
        kinds = {str(home.id): home_kinds.kind_of(home) for home in homes}
        active: list[tuple[datetime | None, Home]] = []
        skipped_inactive: list[int] = []
        for home in homes:
            kind = home_kinds.kind_of(home)
            last_active = home.last_seen_at or home.created_at
            # A home with no date at all can't be shown to be stale, so it
            # stays eligible (it sorts last).
            stale = kind != home_kinds.SEED and last_active is not None and last_active < now - windows[kind]
            if stale:
                skipped_inactive.append(home.id)
            else:
                active.append((last_active, home))
        active.sort(
            key=lambda pair: (home_kinds.kind_of(pair[1]) == home_kinds.SEED, pair[0] or datetime.min), reverse=True
        )
        selected = [home for _, home in active[: settings.TICK_ALL_MAX_HOMES]]
        skipped_over_cap = [home.id for _, home in active[settings.TICK_ALL_MAX_HOMES :]]

        ticked: list[int] = []
        rate_limited: list[int] = []
        for home in selected:
            tick = _advance_tick_if_due(db, home)
            if tick is None:
                rate_limited.append(home.id)
                continue
            ticked.append(home.id)
            background_tasks.add_task(_run_tick_agents, home.id, tick)
        return {
            "ticked_home_ids": ticked,
            "rate_limited_home_ids": rate_limited,
            "skipped_inactive_home_ids": skipped_inactive,
            "skipped_over_cap_home_ids": skipped_over_cap,
            "kinds": kinds,
        }
    finally:
        db.close()


@app.post("/reset", dependencies=[Depends(verify_csrf)])
def reset_demo(request: Request):
    """Replays the demo story from scratch: wipes everything a tick
    generates (flags, maintenance tasks, repair history, the agent log, the
    engagement profile) and resets the tick counter and valuation, but
    keeps the home, its equipment, and its insurance policy so there's no
    need to re-onboard just to compare runs."""
    home_id = request.session.get("home_id")
    if not home_id:
        return RedirectResponse("/onboarding", status_code=303)

    db = SessionLocal()
    try:
        home = db.get(Home, home_id)
        if home is None:
            request.session.pop("home_id", None)
            return RedirectResponse("/onboarding", status_code=303)

        equipment_ids = [e.id for e in db.query(Equipment.id).filter_by(home_id=home.id).all()]
        if equipment_ids:
            db.query(RepairRecord).filter(RepairRecord.equipment_id.in_(equipment_ids)).delete(
                synchronize_session=False
            )
        db.query(LedgerFlag).filter_by(home_id=home.id).delete(synchronize_session=False)
        db.query(MaintenanceTask).filter_by(home_id=home.id).delete(synchronize_session=False)
        db.query(AgentLogEntry).filter_by(home_id=home.id).delete(synchronize_session=False)
        db.query(EngagementProfile).filter_by(home_id=home.id).delete(synchronize_session=False)

        home.current_tick = 0
        home.estimated_value = None
        home.last_valuation_note = None
        db.add(home)
        db.commit()
        return RedirectResponse("/", status_code=303)
    finally:
        db.close()


@app.post("/equipment", dependencies=[Depends(verify_csrf)])
async def add_equipment(
    request: Request,
    name: str = Form(...),
    category: str = Form(...),
    manufacturer: str = Form(""),
    model: str = Form(""),
    install_date: str = Form(""),
    expected_lifespan_years: str = Form(""),
    confidence: str = Form("reported"),
    notes: str = Form(""),
    photo: UploadFile | None = File(None),
):
    """Creates a new equipment record. An optional photo (e.g. a spec plate)
    is analyzed the same way Mark Addressed's is (see vision_tools.py): a
    manufacturer/model it reads fills those fields only when the homeowner
    left them blank on this same form -- what's typed always wins -- and its
    description/serial land in notes. This is the primary way to close a
    data gap at the moment it's created, rather than only when a flag
    happens to exist to attach evidence to."""
    home_id = request.session.get("home_id")
    if not home_id:
        return RedirectResponse("/onboarding", status_code=303)

    db = SessionLocal()
    try:
        home = db.get(Home, home_id)
        if home is None:
            request.session.pop("home_id", None)
            return RedirectResponse("/onboarding", status_code=303)

        photo_url = None
        photo_bytes = None
        photo_extension = None
        if photo is not None and photo.filename:
            try:
                photo_url, photo_extension, photo_bytes = await _save_photo_upload(photo, "newequipment")
            except _PhotoUploadError as exc:
                return RedirectResponse(exc.redirect_url, status_code=303)

        final_manufacturer = manufacturer.strip() or None
        final_model = model.strip() or None
        final_notes = notes.strip() or None

        if photo_bytes is not None:
            photo_analysis = vision_tools.analyze_evidence_photo(
                photo_bytes, photo_extension, name, category, "while adding it to their HomeLedger equipment inventory"
            )
            if photo_analysis["analysis_succeeded"]:
                if not final_manufacturer and photo_analysis["manufacturer"]:
                    final_manufacturer = photo_analysis["manufacturer"]
                if not final_model and photo_analysis["model"]:
                    final_model = photo_analysis["model"]
                extra_notes = []
                if photo_analysis["description"]:
                    extra_notes.append(f"Photo analysis: {photo_analysis['description']} ({photo_url})")
                if photo_analysis["serial_number"]:
                    extra_notes.append(f"Serial number: {photo_analysis['serial_number']}")
                if extra_notes:
                    final_notes = f"{final_notes} " if final_notes else ""
                    final_notes += " ".join(extra_notes)
            else:
                final_notes = (f"{final_notes} " if final_notes else "") + f"Photo attached: {photo_url}"

        try:
            equipment = Equipment(
                home_id=home.id,
                name=name,
                category=category,
                manufacturer=final_manufacturer,
                model=final_model,
                install_date=parse_flexible_date(install_date),
                expected_lifespan_years=int(expected_lifespan_years) if expected_lifespan_years else None,
                confidence=ConfidenceLevel(confidence),
                notes=final_notes,
            )
        except ValueError:
            return RedirectResponse("/?error=Invalid+equipment+field+value", status_code=303)
        db.add(equipment)
        db.commit()
        return RedirectResponse("/", status_code=303)
    finally:
        db.close()


@app.post("/equipment/{equipment_id}", dependencies=[Depends(verify_csrf)])
def edit_equipment(
    request: Request,
    equipment_id: int,
    name: str = Form(...),
    category: str = Form(...),
    manufacturer: str = Form(""),
    model: str = Form(""),
    install_date: str = Form(""),
    expected_lifespan_years: str = Form(""),
    confidence: str = Form("reported"),
    notes: str = Form(""),
):
    home_id = request.session.get("home_id")
    if not home_id:
        return RedirectResponse("/onboarding", status_code=303)

    db = SessionLocal()
    try:
        equipment = db.get(Equipment, equipment_id)
        if equipment is None or equipment.home_id != home_id:
            return RedirectResponse("/", status_code=303)

        try:
            parsed_lifespan = int(expected_lifespan_years) if expected_lifespan_years else None
            parsed_confidence = ConfidenceLevel(confidence)
        except ValueError:
            return RedirectResponse("/?error=Invalid+equipment+field+value", status_code=303)

        equipment.name = name
        equipment.category = category
        equipment.manufacturer = manufacturer or None
        equipment.model = model or None
        equipment.install_date = parse_flexible_date(install_date)
        equipment.expected_lifespan_years = parsed_lifespan
        equipment.confidence = parsed_confidence
        equipment.notes = notes or None
        equipment.updated_at = datetime.utcnow()
        db.add(equipment)
        db.commit()
        return RedirectResponse("/", status_code=303)
    finally:
        db.close()


@app.post("/home/contact", dependencies=[Depends(verify_csrf)])
def update_contact(request: Request, owner_name: str = Form(...), email: str = Form(...)):
    home_id = request.session.get("home_id")
    if not home_id:
        return RedirectResponse("/onboarding", status_code=303)

    db = SessionLocal()
    try:
        home = db.get(Home, home_id)
        if home is None:
            request.session.pop("home_id", None)
            return RedirectResponse("/onboarding", status_code=303)

        home.owner_name = owner_name
        home.email = email
        home.updated_at = datetime.utcnow()
        db.add(home)
        db.commit()
        return RedirectResponse("/", status_code=303)
    finally:
        db.close()


@app.post("/insurance/link", dependencies=[Depends(verify_csrf)])
def link_insurance(request: Request, policy_number: str = Form(...)):
    home_id = request.session.get("home_id")
    if not home_id:
        return RedirectResponse("/onboarding", status_code=303)

    db = SessionLocal()
    try:
        home = db.get(Home, home_id)
        if home is None:
            request.session.pop("home_id", None)
            return RedirectResponse("/onboarding", status_code=303)

        # Replaces any existing policy rather than refusing, unlike
        # onboarding's link_policy tool -- this route exists specifically so
        # a different mocked policy can be swapped in to test the Coverage
        # agent against a fresh scenario without redoing onboarding.
        existing = db.query(InsurancePolicy).filter_by(home_id=home.id).first()
        if existing is not None:
            db.delete(existing)
            db.commit()

        details = mock_tools.get_policy_details(policy_number, zip_code=home.zip_code)
        policy = InsurancePolicy(
            home_id=home.id,
            carrier=details["carrier"],
            policy_number=details["policy_number"],
            dwelling_coverage=details["dwelling_coverage"],
            personal_property_coverage=details["personal_property_coverage"],
            liability_coverage=details["liability_coverage"],
            deductible=details["deductible"],
            riders=details["riders"],
            premium_annual=details["premium_annual"],
        )
        db.add(policy)
        db.commit()
        return RedirectResponse("/", status_code=303)
    finally:
        db.close()


@app.post("/home/renovation", dependencies=[Depends(verify_csrf)])
def report_renovation(request: Request, description: str = Form(...), estimated_cost: str = Form("")):
    """Lets a homeowner self-report a renovation or major update (a
    finished basement, a pool, solar panels) that isn't tied to a single
    piece of equipment the way a repair or symptom report is. Self-
    reported, same as everything else a homeowner types in directly --
    the Coverage agent weighs it with the same "reported, not verified"
    discipline it already applies elsewhere, not as proof a gap exists."""
    home_id = request.session.get("home_id")
    if not home_id:
        return RedirectResponse("/onboarding", status_code=303)

    description = description.strip()
    if not description:
        return RedirectResponse("/?error=Describe+the+renovation+or+update", status_code=303)

    db = SessionLocal()
    try:
        home = db.get(Home, home_id)
        if home is None:
            request.session.pop("home_id", None)
            return RedirectResponse("/onboarding", status_code=303)

        cost = None
        if estimated_cost.strip():
            try:
                cost = float(estimated_cost.replace(",", "").replace("$", ""))
            except ValueError:
                cost = None

        db.add(
            AgentLogEntry(
                home_id=home_id,
                agent_name="homeowner",
                tick=home.current_tick,
                entry_type="renovation_reported",
                content={"description": description, "estimated_cost": cost},
            )
        )
        db.commit()
        return RedirectResponse("/", status_code=303)
    finally:
        db.close()


@app.post("/purchase/{intent_id}/approve", dependencies=[Depends(verify_csrf)])
def approve_purchase_route(request: Request, intent_id: int):
    """The owner's approval of a proposed DIY purchase -- the only path that
    runs a checkout. Scoped to the session's home like every other route
    that touches a record by id."""
    home_id = request.session.get("home_id")
    if not home_id:
        return RedirectResponse("/onboarding", status_code=303)
    db = SessionLocal()
    try:
        home = db.get(Home, home_id)
        intent = db.get(PurchaseIntent, intent_id)
        if home is None or intent is None or intent.home_id != home_id:
            return RedirectResponse("/?error=No+purchase+with+that+id+for+this+home", status_code=303)
        ok, message = commerce.approve_purchase(db, home, intent)
        if not ok:
            return RedirectResponse(f"/?error={quote_plus(message)}", status_code=303)
        return RedirectResponse("/", status_code=303)
    finally:
        db.close()


@app.post("/purchase/{intent_id}/decline", dependencies=[Depends(verify_csrf)])
def decline_purchase_route(request: Request, intent_id: int):
    home_id = request.session.get("home_id")
    if not home_id:
        return RedirectResponse("/onboarding", status_code=303)
    db = SessionLocal()
    try:
        home = db.get(Home, home_id)
        intent = db.get(PurchaseIntent, intent_id)
        if home is None or intent is None or intent.home_id != home_id:
            return RedirectResponse("/?error=No+purchase+with+that+id+for+this+home", status_code=303)
        ok, message = commerce.decline_purchase(db, home, intent)
        if not ok:
            return RedirectResponse(f"/?error={quote_plus(message)}", status_code=303)
        return RedirectResponse("/", status_code=303)
    finally:
        db.close()


@app.post("/purchase/{intent_id}/installed", dependencies=[Depends(verify_csrf)])
def installed_purchase_route(request: Request, intent_id: int):
    """The owner confirming the part is in. Buying a part is not a fix, so
    this is the step that closes the repair and its flag."""
    home_id = request.session.get("home_id")
    if not home_id:
        return RedirectResponse("/onboarding", status_code=303)
    db = SessionLocal()
    try:
        home = db.get(Home, home_id)
        intent = db.get(PurchaseIntent, intent_id)
        if home is None or intent is None or intent.home_id != home_id:
            return RedirectResponse("/?error=No+purchase+with+that+id+for+this+home", status_code=303)
        ok, message = commerce.mark_installed(db, home, intent)
        if not ok:
            return RedirectResponse(f"/?error={quote_plus(message)}", status_code=303)
        return RedirectResponse("/", status_code=303)
    finally:
        db.close()


@app.post("/mandate", dependencies=[Depends(verify_csrf)])
def update_mandate(request: Request, per_purchase_limit_usd: str = Form(...), monthly_limit_usd: str = Form(...)):
    """Lets the owner set how much an agent may propose spending. Bounded
    on purpose: a typo shouldn't be able to set a limit in the millions."""
    home_id = request.session.get("home_id")
    if not home_id:
        return RedirectResponse("/onboarding", status_code=303)
    try:
        per_purchase = float(per_purchase_limit_usd.replace(",", "").replace("$", ""))
        monthly = float(monthly_limit_usd.replace(",", "").replace("$", ""))
    except ValueError:
        return RedirectResponse("/?error=Spending+limits+must+be+numbers", status_code=303)
    if not (0 <= per_purchase <= 2000) or not (0 <= monthly <= 5000) or per_purchase > monthly:
        return RedirectResponse(
            "/?error=Limits+must+be+between+0+and+2000+per+purchase+and+5000+per+month,+with+the+per-purchase+limit+no+higher+than+the+monthly+one",
            status_code=303,
        )
    db = SessionLocal()
    try:
        mandate = commerce.get_or_create_mandate(db, home_id)
        mandate.per_purchase_limit_usd = per_purchase
        mandate.monthly_limit_usd = monthly
        db.add(mandate)
        db.commit()
        return RedirectResponse("/", status_code=303)
    finally:
        db.close()


@app.post("/home/demo-inventory", dependencies=[Depends(verify_csrf)])
def load_demo_inventory_route(request: Request):
    """Fills the home with a synthetic set of appliances and devices (see
    app/demo_inventory.py) -- every brand and model in it is invented."""
    home_id = request.session.get("home_id")
    if not home_id:
        return RedirectResponse("/onboarding", status_code=303)
    db = SessionLocal()
    try:
        home = db.get(Home, home_id)
        if home is None:
            request.session.pop("home_id", None)
            return RedirectResponse("/onboarding", status_code=303)
        demo_inventory.load_demo_inventory(db, home)
        return RedirectResponse("/", status_code=303)
    finally:
        db.close()


@app.post("/tax-appeal/start", dependencies=[Depends(verify_csrf)])
def start_tax_appeal(request: Request):
    home_id = request.session.get("home_id")
    if not home_id:
        return RedirectResponse("/onboarding", status_code=303)

    db = SessionLocal()
    try:
        home = db.get(Home, home_id)
        if home is None:
            request.session.pop("home_id", None)
            return RedirectResponse("/onboarding", status_code=303)

        # MOCKED: there's no real county appeal system to file against here
        # -- this just records that the homeowner chose to start one, the
        # same way the rest of the app's external integrations are mocked.
        db.add(
            AgentLogEntry(
                home_id=home.id,
                agent_name="system",
                tick=home.current_tick,
                entry_type="tax_appeal_started",
                content={
                    "event": "tax_appeal_started",
                    "description": "Homeowner started a property tax appeal from the dashboard.",
                    "status": "submitted",
                },
            )
        )
        db.commit()
        return RedirectResponse("/", status_code=303)
    finally:
        db.close()


@app.post("/flag/{flag_id}/address", dependencies=[Depends(verify_csrf)])
async def address_flag(
    request: Request,
    flag_id: int,
    details: str = Form(""),
    photo: UploadFile | None = File(None),
):
    """Lets a homeowner directly confirm a Needs Attention item is handled,
    optionally attaching evidence (typed details and/or a photo). This is
    a first-party, session-scoped homeowner action, not the same threat
    model as an agent being talked into resolving a flag via injected
    equipment-notes text (see the adversarial eval scenarios) -- so it's
    honored immediately here rather than routed through an agent's own
    resolve_flag judgment. If details are provided and the flag is
    equipment-linked, they're appended to that equipment's notes in the
    same "[Tick N] ..." convention the scripted world events already use,
    so the Equipment/Coverage agents actually see this evidence on the
    next tick instead of it disappearing into an audit log nobody reads.
    A photo attached to an equipment-linked flag is also read by a real
    Claude vision call (vision_tools.analyze_evidence_photo) -- its
    description replaces the old bare "photo attached" note, and a
    spec-plate manufacturer/model/serial it can actually read gets folded
    into the equipment record (only filling gaps, never overwriting
    existing data). This never elevates Equipment.confidence to
    "verified" -- see vision_tools.py for why."""
    home_id = request.session.get("home_id")
    if not home_id:
        return RedirectResponse("/onboarding", status_code=303)

    db = SessionLocal()
    try:
        flag = db.get(LedgerFlag, flag_id)
        if flag is None or flag.home_id != home_id:
            return RedirectResponse("/?error=No+flag+with+that+id+for+this+home", status_code=303)
        home = db.get(Home, home_id)

        photo_url = None
        photo_extension = None
        photo_bytes = None
        if photo is not None and photo.filename:
            try:
                photo_url, photo_extension, photo_bytes = await _save_photo_upload(photo, f"flag{flag.id}")
            except _PhotoUploadError as exc:
                return RedirectResponse(exc.redirect_url, status_code=303)

        details = details.strip()

        photo_analysis = None
        equipment = db.get(Equipment, flag.equipment_id) if flag.equipment_id else None
        if photo_bytes is not None and equipment is not None:
            # A real (billed) Claude vision call, made here rather than through an
            # agent's tool loop since it's a one-shot "read this photo" task. See
            # vision_tools.py for why this never upgrades Equipment.confidence.
            photo_analysis = vision_tools.analyze_evidence_photo(
                photo_bytes,
                photo_extension,
                equipment.name,
                equipment.category,
                f"as evidence toward resolving a HomeLedger flag titled '{flag.title}'",
            )

        if equipment is not None:
            note = f"\n[Tick {home.current_tick}] Homeowner marked '{flag.title}' addressed: {details or '(no details provided)'}"
            if photo_analysis and photo_analysis["analysis_succeeded"]:
                note += f" Photo analysis: {photo_analysis['description']} ({photo_url})"
                if photo_analysis["manufacturer"] and not equipment.manufacturer:
                    equipment.manufacturer = photo_analysis["manufacturer"]
                if photo_analysis["model"] and not equipment.model:
                    equipment.model = photo_analysis["model"]
                serial = photo_analysis["serial_number"]
                if serial and serial not in (equipment.notes or ""):
                    note += f" Serial number: {serial}"
            elif photo_url:
                # No analysis available (no photo, or the vision call itself
                # failed) -- fall back to just referencing the file, same as before.
                note += f" Photo attached: {photo_url}"
            equipment.notes = (equipment.notes or "") + note
            db.add(equipment)

        flag.status = FlagStatus.resolved
        flag.resolved_at = datetime.utcnow()
        db.add(flag)

        db.add(
            AgentLogEntry(
                home_id=home_id,
                agent_name="homeowner",
                tick=home.current_tick,
                entry_type="flag_addressed",
                content={
                    "flag_id": flag.id,
                    "title": flag.title,
                    "details": details or None,
                    "photo_url": photo_url,
                    "photo_analysis": photo_analysis["description"] if photo_analysis and photo_analysis["analysis_succeeded"] else None,
                },
            )
        )
        db.commit()
        return RedirectResponse("/", status_code=303)
    finally:
        db.close()


@app.post("/flag/{flag_id}/snooze", dependencies=[Depends(verify_csrf)])
def snooze_flag(request: Request, flag_id: int, ticks: int = Form(3)):
    """Lets a homeowner suppress a Needs Attention item from resurfacing
    for a homeowner-chosen number of ticks, without resolving it -- for
    "I know about it, I'll deal with it later" rather than "this is
    actually fixed." The flag stays open/escalated underneath; snoozing
    only affects whether it's currently shown (see the dashboard route's
    escalated_flags filter)."""
    home_id = request.session.get("home_id")
    if not home_id:
        return RedirectResponse("/onboarding", status_code=303)

    # Capped at 12 (not a year's worth of ticks) per product review: assuming
    # a tick = 1 day in production (see STALE_AFTER_TICKS in seed.py), that's
    # ~2 weeks max -- long enough to be useful, short enough that nothing
    # gets snoozed and forgotten for months.
    ticks = max(1, min(ticks, 12))

    db = SessionLocal()
    try:
        flag = db.get(LedgerFlag, flag_id)
        if flag is None or flag.home_id != home_id:
            return RedirectResponse("/?error=No+flag+with+that+id+for+this+home", status_code=303)
        home = db.get(Home, home_id)

        flag.snoozed_until_tick = home.current_tick + ticks
        db.add(flag)

        db.add(
            AgentLogEntry(
                home_id=home_id,
                agent_name="homeowner",
                tick=home.current_tick,
                entry_type="flag_snoozed",
                content={
                    "flag_id": flag.id,
                    "title": flag.title,
                    "ticks": ticks,
                    "snoozed_until_tick": flag.snoozed_until_tick,
                },
            )
        )
        db.commit()
        return RedirectResponse("/", status_code=303)
    finally:
        db.close()


@app.post("/nudge/{nudge_log_id}/respond", dependencies=[Depends(verify_csrf)])
def respond_to_nudge(request: Request, nudge_log_id: int, response: str = Form(...)):
    """Captures whether the homeowner engaged with or dismissed a dispatched
    nudge -- the market-response signal the Coverage agent A/B (gap vs.
    savings) is actually measured on, via scripts/report_flag_engagement.py.
    flag_type is resolved server-side from the nudge's related flag, never
    trusted from the form, and the nudge is scope-checked against the
    session's home_id the same way resolve_flag and the orchestrator's
    dispatch_nudge are -- a homeowner can only respond to their own nudges."""
    home_id = request.session.get("home_id")
    if not home_id:
        return RedirectResponse("/onboarding", status_code=303)
    if response not in ("engaged", "dismissed"):
        return RedirectResponse("/?error=Unrecognized+nudge+response", status_code=303)

    db = SessionLocal()
    try:
        nudge_entry = db.get(AgentLogEntry, nudge_log_id)
        if nudge_entry is None or nudge_entry.entry_type != "nudge" or nudge_entry.home_id != home_id:
            return RedirectResponse("/?error=No+nudge+with+that+id+for+this+home", status_code=303)

        related_flag_id = (nudge_entry.content or {}).get("related_flag_id")
        related_flag = db.get(LedgerFlag, related_flag_id) if related_flag_id else None
        flag_type = related_flag.flag_type if related_flag is not None else None

        db.add(
            AgentLogEntry(
                home_id=home_id,
                agent_name="homeowner",
                tick=nudge_entry.tick,
                entry_type="nudge_response",
                content={"nudge_log_id": nudge_log_id, "response": response, "flag_type": flag_type},
            )
        )
        db.commit()
        return RedirectResponse("/", status_code=303)
    finally:
        db.close()


@app.get("/onboarding")
def onboarding_start(request: Request):
    if request.session.get("home_id"):
        return RedirectResponse("/", status_code=303)

    db = SessionLocal()
    try:
        token = request.session.get("onboarding_token")
        onboarding_session = db.query(OnboardingSession).filter_by(token=token).first() if token else None

        if onboarding_session is None:
            token = secrets.token_hex(16)
            onboarding_session = OnboardingSession(token=token, conversation=[])
            db.add(onboarding_session)
            db.commit()
            db.refresh(onboarding_session)
            request.session["onboarding_token"] = token

        error = None
        if not onboarding_session.conversation:
            # No opening message yet -- kick the conversation off. If this
            # fails (e.g. no ANTHROPIC_API_KEY), leave the session as-is so
            # reloading the page retries the kickoff instead of crashing.
            try:
                onboarding_agent.run_turn(db, onboarding_session, None)
                db.refresh(onboarding_session)
            except RuntimeError as exc:
                error = str(exc)

        return templates.TemplateResponse(
            "onboarding.html",
            {
                "request": request,
                "messages": _visible_messages(onboarding_session.conversation),
                "error": error or request.query_params.get("error"),
            },
        )
    finally:
        db.close()


@app.post("/onboarding/sample-home", dependencies=[Depends(verify_csrf)])
def onboarding_sample_home(request: Request):
    """A way in that skips the chat: creates a clearly-labeled sample home
    filled with synthetic appliances, so someone looking around can see the
    product without answering questions first. No model call is made here."""
    db = SessionLocal()
    try:
        home = Home(
            address=home_kinds.SAMPLE_ADDRESS,
            kind=home_kinds.SAMPLE,
            zip_code="60614",
            owner_name="Sample Owner",
            estimated_value=410000,
            last_valuation_note="Sample figure for the demo home.",
        )
        db.add(home)
        db.commit()
        db.refresh(home)
        demo_inventory.load_demo_inventory(db, home)
        request.session.pop("onboarding_token", None)
        request.session["home_id"] = home.id
        return RedirectResponse("/", status_code=303)
    finally:
        db.close()


@app.post("/onboarding/message", dependencies=[Depends(verify_csrf)])
def onboarding_message(request: Request, message: str = Form(...)):
    token = request.session.get("onboarding_token")
    if not token:
        return RedirectResponse("/onboarding", status_code=303)

    db = SessionLocal()
    try:
        onboarding_session = db.query(OnboardingSession).filter_by(token=token).first()
        if onboarding_session is None:
            request.session.pop("onboarding_token", None)
            return RedirectResponse("/onboarding", status_code=303)

        try:
            onboarding_agent.run_turn(db, onboarding_session, message)
        except RuntimeError as exc:
            return RedirectResponse(f"/onboarding?error={exc}", status_code=303)

        db.refresh(onboarding_session)
        if onboarding_session.home_id is not None:
            request.session["home_id"] = onboarding_session.home_id
            request.session.pop("onboarding_token", None)
            return RedirectResponse("/", status_code=303)

        return RedirectResponse("/onboarding", status_code=303)
    finally:
        db.close()
