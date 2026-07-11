import json
import secrets
from datetime import datetime

from fastapi import FastAPI, Form, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from app.agents import coverage_agent, equipment_agent, maintenance_agent, onboarding_agent, orchestrator
from app.config import settings
from app.db import SessionLocal, init_db
from app.models import (
    AgentLogEntry,
    ConfidenceLevel,
    EngagementProfile,
    Equipment,
    Home,
    InsurancePolicy,
    LedgerFlag,
    MaintenanceTask,
    OnboardingSession,
    RepairRecord,
)
from app.seed import inject_tick_world_event

app = FastAPI(title="HomeLedger")
app.add_middleware(SessionMiddleware, secret_key=settings.SECRET_KEY)
app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")
# Jinja's built-in `tojson` filter HTML/JS-escapes output (e.g. turns "'" into
# "'") since it's meant for embedding JSON inside <script> tags. The agent
# feed just displays JSON as readable text in a <pre>, so use plain json.dumps
# instead -- otherwise every apostrophe in an agent's message shows up as '.
templates.env.filters["pretty_json"] = lambda value: json.dumps(value, indent=2, ensure_ascii=False)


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
        agent_log = (
            db.query(AgentLogEntry).filter_by(home_id=home.id).order_by(AgentLogEntry.created_at.desc()).limit(150).all()
        )

        return templates.TemplateResponse(
            "dashboard.html",
            {
                "request": request,
                "home": home,
                "equipment": equipment,
                "flags": flags,
                "tasks": tasks,
                "repair_records": repair_records,
                "engagement_profile": engagement_profile,
                "insurance_policy": insurance_policy,
                "agent_log": agent_log,
                "error": request.query_params.get("error"),
            },
        )
    finally:
        db.close()


@app.post("/tick")
def run_tick(request: Request):
    home_id = request.session.get("home_id")
    if not home_id:
        return RedirectResponse("/onboarding", status_code=303)

    db = SessionLocal()
    try:
        home = db.get(Home, home_id)
        if home is None:
            request.session.pop("home_id", None)
            return RedirectResponse("/onboarding", status_code=303)

        home.current_tick += 1
        tick = home.current_tick
        db.add(home)
        db.commit()
        db.refresh(home)

        inject_tick_world_event(db, home, tick)

        try:
            equipment_agent.run(db, home, tick)
            maintenance_agent.run(db, home, tick)
            coverage_agent.run(db, home, tick)
            orchestrator.run(db, home, tick)
        except RuntimeError as exc:
            return RedirectResponse(f"/?error={exc}", status_code=303)

        return RedirectResponse("/", status_code=303)
    finally:
        db.close()


@app.post("/equipment")
def add_equipment(
    request: Request,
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
        home = db.get(Home, home_id)
        if home is None:
            request.session.pop("home_id", None)
            return RedirectResponse("/onboarding", status_code=303)

        equipment = Equipment(
            home_id=home.id,
            name=name,
            category=category,
            manufacturer=manufacturer or None,
            model=model or None,
            install_date=datetime.fromisoformat(install_date) if install_date else None,
            expected_lifespan_years=int(expected_lifespan_years) if expected_lifespan_years else None,
            confidence=ConfidenceLevel(confidence),
            notes=notes or None,
        )
        db.add(equipment)
        db.commit()
        return RedirectResponse("/", status_code=303)
    finally:
        db.close()


@app.post("/equipment/{equipment_id}")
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

        equipment.name = name
        equipment.category = category
        equipment.manufacturer = manufacturer or None
        equipment.model = model or None
        equipment.install_date = datetime.fromisoformat(install_date) if install_date else None
        equipment.expected_lifespan_years = int(expected_lifespan_years) if expected_lifespan_years else None
        equipment.confidence = ConfidenceLevel(confidence)
        equipment.notes = notes or None
        equipment.updated_at = datetime.utcnow()
        db.add(equipment)
        db.commit()
        return RedirectResponse("/", status_code=303)
    finally:
        db.close()


@app.post("/home/contact")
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


@app.post("/onboarding/message")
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
