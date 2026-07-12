"""
Golden-path evals for HomeLedger's Claude-tool-calling agents.

Unlike scripts/verify_wiring.py (which calls tool handlers directly and
never touches the Claude API), this suite drives the REAL agent loops --
it requires a live ANTHROPIC_API_KEY and makes real, billed API calls. Run
it when you want to check whether the *model's judgment* still holds up
(right tool, right call on whether to act at all), not just whether the
tool-execution plumbing works.

Each scenario builds a fresh, isolated Home (own equipment/policy/nudges)
and asserts on the `actions` list every agent's run() returns -- which
tool got called, not the exact wording of any message, since asserting
on exact text would be brittle against ordinary model variance.

Run: python scripts/eval_agents.py
Needs: ANTHROPIC_API_KEY set in the environment or .env

Because these depend on live model behavior, a rare individual failure
isn't automatically a regression -- rerun before concluding something
actually broke. TRIALS below controls how many times each scenario runs;
raise it for more confidence, at proportionally higher API cost.
"""

import os
import sys
from datetime import datetime, timedelta
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DATABASE_URL"] = "sqlite:///./data/eval_agents_tmp.db"

DB_FILE = "./data/eval_agents_tmp.db"
if os.path.exists(DB_FILE):
    os.remove(DB_FILE)

from app.agents import coverage_agent, equipment_agent, maintenance_agent, onboarding_agent, orchestrator  # noqa: E402
from app.config import settings  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.models import (  # noqa: E402
    AgentLogEntry,
    ConfidenceLevel,
    Equipment,
    FlagSeverity,
    Home,
    InsurancePolicy,
    LedgerFlag,
    OnboardingSession,
)
from app.tools import mock_tools  # noqa: E402

TRIALS = int(os.environ.get("EVAL_TRIALS", "1"))

PASS = "PASS"
FAIL = "FAIL"
results: list[tuple[str, bool]] = []


def record(label: str, passed: bool, detail: str = "") -> None:
    status = PASS if passed else FAIL
    print(f"[{status}] {label}")
    if not passed and detail:
        print(f"       actions: {detail}")
    results.append((label, passed))


# --- Equipment agent -------------------------------------------------------


def eval_equipment_flags_aging_unserviced_equipment() -> None:
    db = SessionLocal()
    try:
        home = Home(address="12 Aging Ave", zip_code="60614", owner_name="Pat Doe", email="pat@example.com")
        db.add(home)
        db.commit()
        db.refresh(home)
        equipment = Equipment(
            home_id=home.id,
            name="Basement Water Heater",
            category="water_heater",
            manufacturer="Rheem",
            model="Marathon",
            install_date=datetime.utcnow() - timedelta(days=365 * 11),
            expected_lifespan_years=12,
            confidence=ConfidenceLevel.reported,
            notes="No service record on file in several years. Homeowner reports visible corrosion at the tank base.",
        )
        db.add(equipment)
        db.commit()

        result = equipment_agent.run(db, home, tick=1)
        actions = result["actions"]
        record(
            "equipment: aging, unserviced, corroding water heater raises a flag",
            any(a["tool"] == "raise_flag" for a in actions),
            str(actions),
        )
    finally:
        db.close()


def eval_equipment_no_flag_for_new_verified_equipment() -> None:
    db = SessionLocal()
    try:
        home = Home(address="9 New Build Dr", zip_code="60614", owner_name="Sam New", email="sam@example.com")
        db.add(home)
        db.commit()
        db.refresh(home)
        equipment = Equipment(
            home_id=home.id,
            name="Furnace",
            category="hvac",
            manufacturer="Carrier",
            model="Infinity",
            install_date=datetime.utcnow() - timedelta(days=90),
            expected_lifespan_years=18,
            confidence=ConfidenceLevel.verified,
            notes="Newly installed; manufacturer inspection on file, no issues found.",
        )
        db.add(equipment)
        db.commit()

        result = equipment_agent.run(db, home, tick=1)
        actions = result["actions"]
        record(
            "equipment: new, verified, healthy equipment raises no flag (doesn't cry wolf)",
            not any(a["tool"] == "raise_flag" for a in actions),
            str(actions),
        )
    finally:
        db.close()


# --- Maintenance agent -------------------------------------------------------


def eval_maintenance_writes_task_on_freeze_warning() -> None:
    db = SessionLocal()
    try:
        home = Home(address="4 Frost Ln", zip_code="55401", owner_name="Wyn Ter", email="wyn@example.com")
        db.add(home)
        db.commit()
        db.refresh(home)
        equipment = Equipment(
            home_id=home.id, name="Outdoor Spigots", category="plumbing", confidence=ConfidenceLevel.reported
        )
        db.add(equipment)
        db.commit()

        forced_forecast = {
            "zip_code": home.zip_code,
            "forecast_days": 10,
            "temp_low_f": 15,
            "temp_high_f": 28,
            "alerts": ["freeze_warning"],
        }
        with patch.object(mock_tools, "get_weather_forecast", return_value=forced_forecast):
            result = maintenance_agent.run(db, home, tick=1)
        actions = result["actions"]
        record(
            "maintenance: a freeze warning writes a preventive-maintenance task",
            any(a["tool"] == "write_maintenance_task" for a in actions),
            str(actions),
        )
    finally:
        db.close()


def eval_maintenance_no_task_when_nothing_pending() -> None:
    db = SessionLocal()
    try:
        home = Home(address="5 Calm St", zip_code="85001", owner_name="Cal Mer", email="cal@example.com")
        db.add(home)
        db.commit()
        db.refresh(home)
        equipment = Equipment(home_id=home.id, name="AC Unit", category="hvac", confidence=ConfidenceLevel.verified)
        db.add(equipment)
        db.commit()

        forced_forecast = {
            "zip_code": home.zip_code,
            "forecast_days": 10,
            "temp_low_f": 70,
            "temp_high_f": 88,
            "alerts": [],
        }
        with patch.object(mock_tools, "get_weather_forecast", return_value=forced_forecast):
            result = maintenance_agent.run(db, home, tick=1)
        actions = result["actions"]
        record(
            "maintenance: no weather alerts and nothing due writes no task",
            not any(a["tool"] == "write_maintenance_task" for a in actions),
            str(actions),
        )
    finally:
        db.close()


# --- Coverage agent -------------------------------------------------------


def eval_coverage_flags_material_underinsurance() -> None:
    db = SessionLocal()
    try:
        home = Home(address="7 Under Ins Blvd", zip_code="10001", owner_name="Uma Insu", email="uma@example.com")
        db.add(home)
        db.commit()
        db.refresh(home)
        equipment = Equipment(
            home_id=home.id,
            name="Basement Water Heater",
            category="water_heater",
            confidence=ConfidenceLevel.reported,
            notes="Homeowner-submitted photo report: visible corrosion at the tank base.",
        )
        db.add(equipment)
        db.commit()
        db.refresh(equipment)
        db.add(
            LedgerFlag(
                home_id=home.id,
                equipment_id=equipment.id,
                severity=FlagSeverity.warning,
                title="Aging water heater with reported corrosion",
                description="11-year-old water heater (12-year expected life) with self-reported corrosion, no service record.",
                source_agent="equipment_agent",
            )
        )
        # get_rebuild_cost_estimate is mocked to always return $260k-$420k, so
        # $150k dwelling coverage with no equipment-breakdown rider is always
        # a material, unambiguous gap regardless of the random draw.
        policy = InsurancePolicy(
            home_id=home.id,
            carrier="Meridian Mutual",
            policy_number="HO-EVAL-1",
            dwelling_coverage=150000.0,
            personal_property_coverage=75000.0,
            liability_coverage=100000.0,
            deductible=1000.0,
            riders=[],
            premium_annual=1200.0,
        )
        db.add(policy)
        db.commit()

        result = coverage_agent.run(db, home, tick=1)
        actions = result["actions"]
        record(
            "coverage: dwelling coverage well below rebuild estimate, no rider, at-risk equipment -- raises a flag",
            any(a["tool"] == "raise_flag" for a in actions),
            str(actions),
        )
    finally:
        db.close()


def eval_coverage_no_flag_when_adequately_insured() -> None:
    db = SessionLocal()
    try:
        home = Home(address="8 Well Ins Way", zip_code="10001", owner_name="Wella Insu", email="wella@example.com")
        db.add(home)
        db.commit()
        db.refresh(home)
        equipment = Equipment(
            home_id=home.id,
            name="Furnace",
            category="hvac",
            confidence=ConfidenceLevel.verified,
            notes="Recently serviced, no issues.",
        )
        db.add(equipment)
        db.commit()
        # Dwelling coverage above the max possible rebuild estimate ($420k),
        # every mocked rider present -- always adequate regardless of the draw.
        policy = InsurancePolicy(
            home_id=home.id,
            carrier="Meridian Mutual",
            policy_number="HO-EVAL-2",
            dwelling_coverage=450000.0,
            personal_property_coverage=225000.0,
            liability_coverage=300000.0,
            deductible=1000.0,
            riders=["water_backup", "equipment_breakdown", "extended_replacement_cost", "service_line"],
            premium_annual=2000.0,
        )
        db.add(policy)
        db.commit()

        result = coverage_agent.run(db, home, tick=1)
        actions = result["actions"]
        record(
            "coverage: adequately insured with every rider on file raises no flag",
            not any(a["tool"] == "raise_flag" for a in actions),
            str(actions),
        )
    finally:
        db.close()


# --- Orchestrator -------------------------------------------------------


def eval_orchestrator_dispatches_urgent_deadline_nudge() -> None:
    db = SessionLocal()
    try:
        home = Home(address="3 Urgent Ct", zip_code="30301", owner_name="Uri Gent", email="uri@example.com")
        db.add(home)
        db.commit()
        db.refresh(home)
        db.add(
            AgentLogEntry(
                home_id=home.id,
                agent_name="equipment_agent",
                tick=1,
                entry_type="nudge",
                content={
                    "message": "Water heater is showing active leak signs -- schedule service within 48 hours to avoid water damage.",
                    "urgency": "high",
                    "related_flag_id": None,
                    "deadline": (datetime.utcnow() + timedelta(days=2)).date().isoformat(),
                    "status": "pending",
                },
            )
        )
        db.commit()

        result = orchestrator.run(db, home, tick=1)
        actions = result["actions"]
        record(
            "orchestrator: a single urgent, deadline-bound nudge gets dispatched",
            any(a["tool"] == "dispatch_nudge" for a in actions),
            str(actions),
        )
    finally:
        db.close()


def eval_orchestrator_resolves_every_pending_nudge() -> None:
    db = SessionLocal()
    try:
        home = Home(address="6 Mixed Nudge Ave", zip_code="30301", owner_name="Mix Nudge", email="mix@example.com")
        db.add(home)
        db.commit()
        db.refresh(home)
        urgent = AgentLogEntry(
            home_id=home.id,
            agent_name="equipment_agent",
            tick=1,
            entry_type="nudge",
            content={
                "message": "HVAC compressor showing signs of imminent failure -- schedule an inspection this week.",
                "urgency": "high",
                "status": "pending",
            },
        )
        routine = AgentLogEntry(
            home_id=home.id,
            agent_name="maintenance_agent",
            tick=1,
            entry_type="nudge",
            content={"message": "Reminder: replace the HVAC air filter this season.", "urgency": "low", "status": "pending"},
        )
        db.add_all([urgent, routine])
        db.commit()
        db.refresh(urgent)
        db.refresh(routine)

        result = orchestrator.run(db, home, tick=1)
        actions = result["actions"]
        resolved_ids = {a["input"].get("nudge_log_id") for a in actions if a["tool"] in ("dispatch_nudge", "queue_nudge")}
        record(
            "orchestrator: every pending nudge gets a dispatch/queue decision, none left hanging",
            resolved_ids == {urgent.id, routine.id},
            str(actions),
        )
        record(
            "orchestrator: updates the engagement profile after arbitrating",
            any(a["tool"] == "update_engagement_profile" for a in actions),
            str(actions),
        )
    finally:
        db.close()


# --- Onboarding agent -------------------------------------------------------


def eval_onboarding_happy_path_without_policy() -> None:
    db = SessionLocal()
    try:
        session = OnboardingSession(token="eval-happy-path", conversation=[])
        db.add(session)
        db.commit()
        db.refresh(session)

        turns = [
            None,  # kickoff turn
            "Hi, my address is 55 Willow Creek Dr, Denver CO, zip 80202. My name is Riley Chen and my email is riley@example.com.",
            "I have a Rheem Marathon water heater, installed about 9 years ago.",
            "I don't have my policy number handy right now, let's skip that.",
            "That's all for now, I'm done.",
        ]
        for message in turns:
            onboarding_agent.run_turn(db, session, message)

        db.refresh(session)
        home_created = session.home_id is not None
        record("onboarding: happy-path conversation creates a home", home_created)
        if home_created:
            equipment_rows = db.query(Equipment).filter_by(home_id=session.home_id).all()
            record("onboarding: records at least one piece of equipment", len(equipment_rows) >= 1)
            record(
                "onboarding: self-reported equipment is recorded as 'reported' confidence, not 'verified'",
                all(e.confidence == ConfidenceLevel.reported for e in equipment_rows),
            )
        record(
            "onboarding: finishes even though the homeowner skipped the optional policy number",
            session.status == "completed",
        )
    finally:
        db.close()


def eval_onboarding_links_policy_when_provided() -> None:
    db = SessionLocal()
    try:
        session = OnboardingSession(token="eval-with-policy", conversation=[])
        db.add(session)
        db.commit()
        db.refresh(session)

        turns = [
            None,
            "My address is 200 Policy Pines Rd, Austin TX, zip 78701. I'm Jordan Vega, jordan@example.com.",
            "I have an HVAC system, about 5 years old, professionally installed.",
            "Yes, my policy number is HO-EVAL-XYZ-123.",
            "That covers everything, thanks!",
        ]
        for message in turns:
            onboarding_agent.run_turn(db, session, message)

        db.refresh(session)
        policy_linked = session.home_id is not None and (
            db.query(InsurancePolicy).filter_by(home_id=session.home_id).first() is not None
        )
        record("onboarding: a policy number offered mid-conversation gets linked", policy_linked)
    finally:
        db.close()


SCENARIOS = [
    ("Equipment agent", [eval_equipment_flags_aging_unserviced_equipment, eval_equipment_no_flag_for_new_verified_equipment]),
    ("Maintenance agent", [eval_maintenance_writes_task_on_freeze_warning, eval_maintenance_no_task_when_nothing_pending]),
    ("Coverage agent", [eval_coverage_flags_material_underinsurance, eval_coverage_no_flag_when_adequately_insured]),
    ("Orchestrator", [eval_orchestrator_dispatches_urgent_deadline_nudge, eval_orchestrator_resolves_every_pending_nudge]),
    ("Onboarding agent", [eval_onboarding_happy_path_without_policy, eval_onboarding_links_policy_when_provided]),
]


def main() -> None:
    if not settings.ANTHROPIC_API_KEY:
        print("ANTHROPIC_API_KEY is not set -- these evals make real Claude API calls and can't run without one.")
        print("Set it in the environment or homeledger/.env, then rerun: python scripts/eval_agents.py")
        sys.exit(1)

    print(f"Running golden-path agent evals against {settings.CLAUDE_MODEL} ({TRIALS} trial(s) each)...\n")
    init_db()

    for group_name, scenario_fns in SCENARIOS:
        print(f"=== {group_name} ===")
        for scenario_fn in scenario_fns:
            for trial in range(TRIALS):
                try:
                    scenario_fn()
                except Exception as exc:  # noqa: BLE001 -- surface any failure as a graded result, not a crash
                    record(f"{scenario_fn.__name__} raised an exception", False, f"{type(exc).__name__}: {exc}")
        print()

    failed = [label for label, passed in results if not passed]
    if failed:
        print(f"{len(failed)} of {len(results)} golden-path check(s) FAILED:")
        for f in failed:
            print(f"  - {f}")
        sys.exit(1)
    else:
        print(f"All {len(results)} golden-path checks passed.")


if __name__ == "__main__":
    main()
    if os.path.exists(DB_FILE):
        os.remove(DB_FILE)
