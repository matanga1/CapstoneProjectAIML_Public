"""
Exercises the tool-execution + ledger-write + orchestrator dispatch/queue
wiring directly, bypassing the Claude API entirely. This lets the plumbing
be verified even when no ANTHROPIC_API_KEY is available: every agent's
`build_tools()` handlers are the same functions the real Claude tool-calling
loop would invoke, so calling them directly here proves the same code path
that `run_agent_loop()` will exercise once a live model call picks a tool.

Run: python scripts/verify_wiring.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DATABASE_URL"] = "sqlite:///./data/verify_wiring_tmp.db"

DB_FILE = "./data/verify_wiring_tmp.db"
if os.path.exists(DB_FILE):
    os.remove(DB_FILE)

from app.agents import equipment_agent, maintenance_agent, orchestrator  # noqa: E402
from app.agents.base import execute_tool  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.models import (  # noqa: E402
    AgentLogEntry,
    EngagementProfile,
    Equipment,
    FlagStatus,
    Home,
    LedgerFlag,
    MaintenanceTask,
)
from app.seed import inject_tick_world_event, seed  # noqa: E402

PASS = "PASS"
FAIL = "FAIL"
failures = []


def check(label: str, condition: bool):
    status = PASS if condition else FAIL
    print(f"[{status}] {label}")
    if not condition:
        failures.append(label)


def main():
    init_db()
    seed()

    db = SessionLocal()
    home = db.query(Home).first()
    check("seed created a home", home is not None)
    equipment = db.query(Equipment).filter_by(home_id=home.id).first()
    check("seed created the water heater", equipment is not None and equipment.manufacturer == "Rheem")
    check("seed equipment starts at 'reported' confidence", equipment.confidence.value == "reported")

    # --- tick 1: equipment agent tools, exercised directly ---
    tick = 1
    tools = {t.name: t for t in equipment_agent.build_tools(home, tick)}

    spec_result = execute_tool(
        tools["lookup_equipment_spec"], db, home.id, {"manufacturer": "Rheem", "model": "Marathon"}
    )
    check(
        "lookup_equipment_spec returns the known Rheem Marathon spec",
        spec_result.get("expected_lifespan_years") == 12,
    )

    quotes_result = execute_tool(
        tools["get_contractor_quotes"], db, home.id, {"equipment_category": "water_heater"}
    )
    check("get_contractor_quotes returns 3 mocked quotes", len(quotes_result["quotes"]) == 3)

    flag_result = execute_tool(
        tools["raise_flag"],
        db,
        home.id,
        {
            "equipment_id": equipment.id,
            "severity": "warning",
            "title": "Water heater approaching end of expected life",
            "description": "11 years old against a 12-year expected lifespan, no recent service record.",
        },
    )
    flag_id = flag_result["flag_id"]
    flag = db.get(LedgerFlag, flag_id)
    check("raise_flag wrote a LedgerFlag row", flag is not None and flag.status == FlagStatus.open)

    nudge_result = execute_tool(
        tools["draft_nudge"],
        db,
        home.id,
        {
            "message": "Your water heater is nearing the end of its expected life -- consider scheduling an inspection.",
            "urgency": "medium",
            "related_flag_id": flag_id,
        },
    )
    nudge_log_id = nudge_result["nudge_log_id"]
    nudge_entry = db.get(AgentLogEntry, nudge_log_id)
    check(
        "draft_nudge wrote a pending nudge AgentLogEntry",
        nudge_entry is not None and nudge_entry.content["status"] == "pending",
    )

    # --- tick 2: scripted world event ---
    tick = 2
    inject_tick_world_event(db, home, tick)
    db.refresh(equipment)
    check("tick-2 world event appended a corrosion note to the equipment", "corrosion" in equipment.notes.lower())
    world_event = (
        db.query(AgentLogEntry).filter_by(home_id=home.id, entry_type="world_event", tick=2).first()
    )
    check("tick-2 world event was logged", world_event is not None)

    perception_after_event = equipment_agent.build_perception(db, home, tick)
    check(
        "equipment agent's perception picks up the new world event",
        len(perception_after_event["recent_world_events"]) == 1,
    )
    check(
        "equipment agent's perception still reports 'reported' confidence (self-submitted, not verified)",
        perception_after_event["equipment"][0]["confidence"] == "reported",
    )

    # --- maintenance agent tools, exercised directly ---
    m_tools = {t.name: t for t in maintenance_agent.build_tools(home, tick)}

    weather_result = execute_tool(m_tools["get_weather_forecast"], db, home.id, {})
    check("get_weather_forecast returns a mocked forecast", "temp_low_f" in weather_result)

    task_result = execute_tool(
        m_tools["write_maintenance_task"],
        db,
        home.id,
        {
            "title": "Winterize water heater and inspect for corrosion",
            "description": "Homeowner reported corrosion; schedule a professional inspection before winter.",
            "trigger_reason": "seasonal:winterize",
            "equipment_id": equipment.id,
        },
    )
    task = db.get(MaintenanceTask, task_result["task_id"])
    check("write_maintenance_task wrote a MaintenanceTask row", task is not None)

    m_nudge_result = execute_tool(
        m_tools["draft_nudge"],
        db,
        home.id,
        {
            "message": "Let's get that water heater inspected before winter given the corrosion report.",
            "urgency": "high",
            "related_task_id": task.id,
            "deadline": "2026-11-01",
        },
    )
    m_nudge_id = m_nudge_result["nudge_log_id"]
    check("maintenance agent's draft_nudge wrote a second pending nudge", m_nudge_id != nudge_log_id)

    # --- orchestrator: perceive both pending nudges, dispatch/queue/update profile ---
    perception = orchestrator.build_perception(db, home, tick)
    check("orchestrator perceives both pending nudges", len(perception["pending_nudges"]) == 2)

    o_tools = {t.name: t for t in orchestrator.build_tools(home, tick)}

    dispatch_result = execute_tool(
        o_tools["dispatch_nudge"],
        db,
        home.id,
        {"nudge_log_id": m_nudge_id, "reason": "Hard deadline plus corroded tank -- dispatch now."},
    )
    check("dispatch_nudge returned dispatched status", dispatch_result["status"] == "dispatched")

    queue_result = execute_tool(
        o_tools["queue_nudge"],
        db,
        home.id,
        {"nudge_log_id": nudge_log_id, "reason": "No hard deadline; queue behind the more urgent nudge."},
    )
    check("queue_nudge returned queued status", queue_result["status"] == "queued")

    db.refresh(nudge_entry)
    m_nudge_entry = db.get(AgentLogEntry, m_nudge_id)
    check("dispatched nudge's content status updated in place", m_nudge_entry.content["status"] == "dispatched")
    check("queued nudge's content status updated in place", nudge_entry.content["status"] == "queued")

    decision_count = db.query(AgentLogEntry).filter_by(home_id=home.id, entry_type="decision").count()
    check("orchestrator logged a decision entry for each nudge it processed", decision_count == 2)

    perception_after_decisions = orchestrator.build_perception(db, home, tick)
    check(
        "orchestrator's perception no longer shows either nudge as pending",
        len(perception_after_decisions["pending_nudges"]) == 0,
    )

    profile_result = execute_tool(
        o_tools["update_engagement_profile"],
        db,
        home.id,
        {
            "preferred_channel": "sms",
            "tolerance_urgent_per_week": 1,
            "notes": "Homeowner responded quickly to the water heater nudge; comfortable with SMS for urgent items.",
        },
    )
    profile = db.get(EngagementProfile, profile_result["profile_id"])
    check(
        "update_engagement_profile wrote/updated the EngagementProfile row",
        profile is not None and profile.preferred_channel == "sms" and profile.last_updated_tick == tick,
    )

    # --- orchestrator no-ops cleanly when there's nothing pending ---
    empty_run_result = orchestrator.run(db, home, tick)
    check(
        "orchestrator.run() short-circuits without a Claude call when there are no pending nudges",
        empty_run_result["final_text"] == "No pending nudges to arbitrate this tick." and empty_run_result["actions"] == [],
    )

    db.close()

    print()
    if failures:
        print(f"{len(failures)} check(s) FAILED:")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    else:
        print("All wiring checks passed.")


if __name__ == "__main__":
    main()
    if os.path.exists(DB_FILE):
        os.remove(DB_FILE)
