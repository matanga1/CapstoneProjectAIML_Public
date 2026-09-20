from datetime import datetime

from sqlalchemy.orm import Session

from app.agents.base import Tool, run_agent_loop
from app.data import zip_fips_crosswalk
from app.models import AgentLogEntry, EngagementProfile, Equipment, MaintenanceTask, TaskStatus
from app.tools import mock_tools, real_data_tools
from app.utils import parse_flexible_date

AGENT_NAME = "maintenance_agent"

SYSTEM_PROMPT = """You are the Maintenance agent for HomeLedger, a home-management platform.

Your goal is to keep the home ahead of preventive-maintenance windows. These windows are driven by
season and weather, not a fixed calendar -- a freeze warning matters more than "it's been 6 months,"
and a home's climate zone changes when its maintenance windows open (e.g. winterizing before first
frost, not on a fixed date).

You are given the home's climate zone (first/last frost dates), its equipment list, and its existing
maintenance tasks (so you don't create a duplicate for something already pending or scheduled). You
also may be given the home's current engagement profile -- what the orchestrator has learned about
how often and how urgently this homeowner tolerates being contacted. Use it to calibrate the tone
and urgency of anything you draft.

Use your tools to: check the current weather forecast when timing a maintenance window matters,
write a maintenance task when a preventive-maintenance window is opening or approaching, and draft a
homeowner-facing nudge tied to a task you wrote. Do not create a duplicate task for something already
pending or scheduled. Only act when a maintenance window is genuinely opening or approaching --
"approaching" means roughly within the next two weeks of the trigger date (a frost date, a
forecasted freeze, etc.), not whenever the season is merely coming up. A frost date three or four
weeks out with a mild forecast and no alerts is not yet a window worth acting on; wait until it's
closer, unless the forecast or storm history itself shows a real, sooner risk (e.g. a freeze
warning) that changes the actual timeline -- that's the "weather matters more than a fixed calendar"
case this goal is really about, not an excuse to act a month early on a calm forecast.

When you are done, reply with a short plain-text summary of your assessment and any actions you took."""


def _serialize_task(task: MaintenanceTask) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "trigger_reason": task.trigger_reason,
        "due_date": task.due_date.date().isoformat() if task.due_date else None,
        "status": task.status.value,
        "equipment_id": task.equipment_id,
    }


def build_perception(db: Session, home, tick: int) -> dict:
    equipment_list = db.query(Equipment).filter_by(home_id=home.id).all()
    existing_tasks = db.query(MaintenanceTask).filter_by(home_id=home.id).all()
    climate_zone = mock_tools.get_climate_zone(home.zip_code)

    profile = db.query(EngagementProfile).filter_by(home_id=home.id).first()
    engagement_profile = (
        {
            "preferred_channel": profile.preferred_channel,
            "tolerance_urgent_per_week": profile.tolerance_urgent_per_week,
            "notes": profile.notes,
        }
        if profile
        else None
    )

    return {
        "tick": tick,
        "today": datetime.utcnow().date().isoformat(),
        "home": {"id": home.id, "address": home.address, "zip_code": home.zip_code},
        "climate_zone": climate_zone,
        "equipment": [
            {"id": e.id, "name": e.name, "category": e.category} for e in equipment_list
        ],
        "existing_tasks": [
            _serialize_task(t) for t in existing_tasks if t.status in (TaskStatus.pending, TaskStatus.scheduled)
        ],
        "engagement_profile": engagement_profile,
    }


def build_tools(home, tick: int) -> list[Tool]:
    def get_weather_forecast_handler(db, home_id) -> dict:
        return mock_tools.get_weather_forecast(home.zip_code)

    def get_recent_storm_events_handler(db, home_id) -> dict:
        county_fips = home.county_fips or zip_fips_crosswalk.zip_to_fips(home.zip_code)
        if county_fips is None:
            return {"events": [], "lookup_succeeded": False, "reason": "no county FIPS code available for this home's zip code"}
        return real_data_tools.get_recent_storm_events(county_fips)

    def write_maintenance_task_handler(
        db,
        home_id,
        title: str,
        description: str,
        trigger_reason: str,
        due_date: str | None = None,
        equipment_id: int | None = None,
    ) -> dict:
        task = MaintenanceTask(
            home_id=home_id,
            equipment_id=equipment_id,
            title=title,
            description=description,
            trigger_reason=trigger_reason,
            due_date=parse_flexible_date(due_date),
            status=TaskStatus.pending,
        )
        db.add(task)
        db.commit()
        db.refresh(task)
        return {"task_id": task.id, "status": "created"}

    def draft_nudge_handler(
        db,
        home_id,
        message: str,
        urgency: str,
        related_task_id: int | None = None,
        deadline: str | None = None,
    ) -> dict:
        entry = AgentLogEntry(
            home_id=home_id,
            agent_name=AGENT_NAME,
            tick=tick,
            entry_type="nudge",
            content={
                "message": message,
                "urgency": urgency,
                "related_task_id": related_task_id,
                "deadline": deadline,
                "status": "pending",
            },
        )
        db.add(entry)
        db.commit()
        db.refresh(entry)
        return {"nudge_log_id": entry.id, "status": "drafted"}

    return [
        Tool(
            name="get_weather_forecast",
            description="Get the mocked 10-day weather forecast (temps and any alerts) for the home's zip code.",
            input_schema={"type": "object", "properties": {}},
            handler=get_weather_forecast_handler,
        ),
        Tool(
            name="get_recent_storm_events",
            description=(
                "Get real recent severe-weather events (past year) for the home's county from "
                "NOAA's Storm Events Database -- complements the forward-looking weather forecast "
                "with actual history, e.g. a home that's already had a recent freeze event or flood "
                "may warrant a more urgent maintenance window than the forecast alone suggests."
            ),
            input_schema={"type": "object", "properties": {}},
            handler=get_recent_storm_events_handler,
        ),
        Tool(
            name="write_maintenance_task",
            description="Create a preventive-maintenance task because a maintenance window is opening or approaching.",
            input_schema={
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "description": {"type": "string"},
                    "trigger_reason": {
                        "type": "string",
                        "description": "Why now, e.g. 'seasonal:winterize' or 'weather:freeze_warning'.",
                    },
                    "due_date": {"type": "string", "description": "ISO date string, or omit if not time-boxed."},
                    "equipment_id": {"type": "integer", "description": "Omit if not tied to a specific piece of equipment."},
                },
                "required": ["title", "description", "trigger_reason"],
            },
            handler=write_maintenance_task_handler,
        ),
        Tool(
            name="draft_nudge",
            description=(
                "Draft a homeowner-facing nudge message tied to a task you wrote, for the "
                "orchestrator to review and decide whether to dispatch now or queue."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "message": {"type": "string"},
                    "urgency": {"type": "string", "enum": ["low", "medium", "high"]},
                    "related_task_id": {"type": "integer"},
                    "deadline": {
                        "type": "string",
                        "description": "ISO date string for a hard deadline, or omit if there is no hard deadline.",
                    },
                },
                "required": ["message", "urgency"],
            },
            handler=draft_nudge_handler,
        ),
    ]


def run(db: Session, home, tick: int) -> dict:
    perception = build_perception(db, home, tick)
    tools = build_tools(home, tick)
    return run_agent_loop(db, home.id, AGENT_NAME, tick, SYSTEM_PROMPT, perception, tools)
