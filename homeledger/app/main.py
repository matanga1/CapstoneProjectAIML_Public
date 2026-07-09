import json

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.agents import equipment_agent, maintenance_agent, orchestrator
from app.db import SessionLocal, init_db
from app.models import AgentLogEntry, EngagementProfile, Equipment, Home, LedgerFlag, MaintenanceTask, RepairRecord
from app.seed import inject_tick_world_event, seed

app = FastAPI(title="HomeLedger")
app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")
# Jinja's built-in `tojson` filter HTML/JS-escapes output (e.g. turns "'" into
# "'") since it's meant for embedding JSON inside <script> tags. The agent
# feed just displays JSON as readable text in a <pre>, so use plain json.dumps
# instead -- otherwise every apostrophe in an agent's message shows up as '.
templates.env.filters["pretty_json"] = lambda value: json.dumps(value, indent=2, ensure_ascii=False)


@app.on_event("startup")
def on_startup() -> None:
    init_db()
    seed()


@app.get("/")
def dashboard(request: Request):
    db = SessionLocal()
    try:
        home = db.query(Home).first()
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
                "agent_log": agent_log,
                "error": request.query_params.get("error"),
            },
        )
    finally:
        db.close()


@app.post("/tick")
def run_tick():
    db = SessionLocal()
    try:
        home = db.query(Home).first()
        home.current_tick += 1
        tick = home.current_tick
        db.add(home)
        db.commit()
        db.refresh(home)

        inject_tick_world_event(db, home, tick)

        try:
            equipment_agent.run(db, home, tick)
            maintenance_agent.run(db, home, tick)
            orchestrator.run(db, home, tick)
        except RuntimeError as exc:
            return RedirectResponse(f"/?error={exc}", status_code=303)

        return RedirectResponse("/", status_code=303)
    finally:
        db.close()
