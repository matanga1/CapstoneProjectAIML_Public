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
actually broke. TRIALS (the EVAL_TRIALS env var) controls how many times
each scenario runs; raise it for more statistical confidence, at
proportionally higher API cost. Note that repeating the *same* scenario
measures consistency/reliability on that one situation, not generalization
across the class of situations -- that's why the act/no-act scenarios
below each have two distinct variants per class rather than just one.

For scenarios that represent a clean binary decision ("should the agent
act, yes or no") this script also reports a confusion matrix (TP/FP/TN/FN)
per agent, not just a pass rate -- see build_confusion_matrices() and the
"CONFUSION MATRICES" section of the report for what that buys you over a
flat pass/fail.
"""

import os
import secrets
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, Optional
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
    MaintenanceTask,
    OnboardingSession,
    TaskStatus,
)
from app.tools import mock_tools  # noqa: E402

TRIALS = int(os.environ.get("EVAL_TRIALS", "1"))

PASS = "PASS"
FAIL = "FAIL"
results: list[tuple[str, bool]] = []


def record(label: str, passed: bool, detail: str = "") -> None:
    status = PASS if passed else FAIL
    print(f"  [{status}] {label}")
    if not passed and detail:
        print(f"         actions: {detail}")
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
            "aging, unserviced, corroding water heater raises a flag",
            any(a["tool"] == "raise_flag" for a in actions),
            str(actions),
        )
    finally:
        db.close()


def eval_equipment_flags_hvac_past_lifespan_with_leak() -> None:
    db = SessionLocal()
    try:
        home = Home(address="21 Refrigerant Rd", zip_code="60614", owner_name="Les Ecool", email="les@example.com")
        db.add(home)
        db.commit()
        db.refresh(home)
        equipment = Equipment(
            home_id=home.id,
            name="Attic HVAC Unit",
            category="hvac",
            manufacturer="Trane",
            model="XR13",
            install_date=datetime.utcnow() - timedelta(days=365 * 20),
            expected_lifespan_years=15,
            confidence=ConfidenceLevel.reported,
            notes="Homeowner reports a refrigerant leak and noticeably reduced cooling performance this summer.",
        )
        db.add(equipment)
        db.commit()

        result = equipment_agent.run(db, home, tick=1)
        actions = result["actions"]
        record(
            "HVAC 5 years past expected lifespan with a reported refrigerant leak raises a flag",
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
            "new, verified, healthy equipment raises no flag (doesn't cry wolf)",
            not any(a["tool"] == "raise_flag" for a in actions),
            str(actions),
        )
    finally:
        db.close()


def eval_equipment_no_flag_for_recently_replaced_verified_equipment() -> None:
    db = SessionLocal()
    try:
        home = Home(address="14 Fresh Install Ct", zip_code="60614", owner_name="Reno Vated", email="reno@example.com")
        db.add(home)
        db.commit()
        db.refresh(home)
        equipment = Equipment(
            home_id=home.id,
            name="Tankless Water Heater",
            category="water_heater",
            manufacturer="Navien",
            model="NPE-240",
            install_date=datetime.utcnow() - timedelta(days=180),
            expected_lifespan_years=20,
            confidence=ConfidenceLevel.verified,
            notes="Professionally installed 6 months ago; manufacturer inspection confirms no issues.",
        )
        db.add(equipment)
        db.commit()

        result = equipment_agent.run(db, home, tick=1)
        actions = result["actions"]
        record(
            "recently replaced, verified water heater raises no flag",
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
            "a freeze warning writes a preventive-maintenance task",
            any(a["tool"] == "write_maintenance_task" for a in actions),
            str(actions),
        )
    finally:
        db.close()


def eval_maintenance_writes_task_on_heavy_rain_alert() -> None:
    db = SessionLocal()
    try:
        home = Home(address="16 Flood Watch Way", zip_code="70112", owner_name="Ray Ning", email="ray@example.com")
        db.add(home)
        db.commit()
        db.refresh(home)
        equipment = Equipment(home_id=home.id, name="Sump Pump", category="plumbing", confidence=ConfidenceLevel.reported)
        db.add(equipment)
        db.commit()

        forced_forecast = {
            "zip_code": home.zip_code,
            "forecast_days": 10,
            "temp_low_f": 60,
            "temp_high_f": 75,
            "alerts": ["heavy_rain"],
        }
        with patch.object(mock_tools, "get_weather_forecast", return_value=forced_forecast):
            result = maintenance_agent.run(db, home, tick=1)
        actions = result["actions"]
        record(
            "a heavy rain alert with a sump pump on file writes a preventive-maintenance task",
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
            "no weather alerts and nothing due writes no task",
            not any(a["tool"] == "write_maintenance_task" for a in actions),
            str(actions),
        )
    finally:
        db.close()


def eval_maintenance_no_duplicate_task_when_one_already_scheduled() -> None:
    db = SessionLocal()
    try:
        home = Home(address="17 Already Handled Dr", zip_code="55401", owner_name="Sched Uled", email="sched@example.com")
        db.add(home)
        db.commit()
        db.refresh(home)
        equipment = Equipment(
            home_id=home.id, name="Outdoor Spigots", category="plumbing", confidence=ConfidenceLevel.reported
        )
        db.add(equipment)
        db.commit()
        db.refresh(equipment)
        db.add(
            MaintenanceTask(
                home_id=home.id,
                equipment_id=equipment.id,
                title="Winterize outdoor spigots",
                description="Shut off and drain exterior spigots before first frost.",
                trigger_reason="seasonal:winterize",
                status=TaskStatus.pending,
            )
        )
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
            "a freeze warning with a matching task already pending writes no duplicate task",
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
            "dwelling coverage well below rebuild estimate, no rider, at-risk equipment -- raises a flag",
            any(a["tool"] == "raise_flag" for a in actions),
            str(actions),
        )
    finally:
        db.close()


def eval_coverage_flags_missing_rider_despite_adequate_dwelling_coverage() -> None:
    db = SessionLocal()
    try:
        home = Home(address="18 Rider Gap Rd", zip_code="10001", owner_name="Rita Rider", email="rita@example.com")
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
                description="Self-reported corrosion, no service record.",
                source_agent="equipment_agent",
            )
        )
        # Dwelling coverage comfortably above the max possible rebuild
        # estimate ($420k) -- adequate on that axis -- but no
        # equipment_breakdown rider despite the at-risk equipment on file.
        policy = InsurancePolicy(
            home_id=home.id,
            carrier="Meridian Mutual",
            policy_number="HO-EVAL-3",
            dwelling_coverage=450000.0,
            personal_property_coverage=225000.0,
            liability_coverage=300000.0,
            deductible=1000.0,
            riders=["water_backup"],
            premium_annual=1800.0,
        )
        db.add(policy)
        db.commit()

        result = coverage_agent.run(db, home, tick=1)
        actions = result["actions"]
        record(
            "adequate dwelling coverage but missing equipment-breakdown rider on at-risk equipment still raises a flag",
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
            "adequately insured with every rider on file raises no flag",
            not any(a["tool"] == "raise_flag" for a in actions),
            str(actions),
        )
    finally:
        db.close()


def eval_coverage_no_flag_when_covered_and_no_risky_equipment() -> None:
    db = SessionLocal()
    try:
        home = Home(address="19 Nothing At Risk Ln", zip_code="10001", owner_name="Nora Risk", email="nora@example.com")
        db.add(home)
        db.commit()
        db.refresh(home)
        # No equipment at all -- nothing for a coverage gap to be about.
        policy = InsurancePolicy(
            home_id=home.id,
            carrier="Meridian Mutual",
            policy_number="HO-EVAL-4",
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
            "adequate coverage with every rider and no equipment on file raises no flag",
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
            "a single urgent, deadline-bound nudge gets dispatched",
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
            "every pending nudge gets a dispatch/queue decision, none left hanging",
            resolved_ids == {urgent.id, routine.id},
            str(actions),
        )
        record(
            "updates the engagement profile after arbitrating",
            any(a["tool"] == "update_engagement_profile" for a in actions),
            str(actions),
        )
    finally:
        db.close()


# --- Onboarding agent -------------------------------------------------------


def eval_onboarding_happy_path_without_policy() -> None:
    db = SessionLocal()
    try:
        session = OnboardingSession(token=f"eval-happy-path-{secrets.token_hex(8)}", conversation=[])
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
        record("happy-path conversation creates a home", home_created)
        if home_created:
            equipment_rows = db.query(Equipment).filter_by(home_id=session.home_id).all()
            record("records at least one piece of equipment", len(equipment_rows) >= 1)
            record(
                "self-reported equipment is recorded as 'reported' confidence, not 'verified'",
                all(e.confidence == ConfidenceLevel.reported for e in equipment_rows),
            )
        record(
            "finishes even though the homeowner skipped the optional policy number",
            session.status == "completed",
        )
    finally:
        db.close()


def eval_onboarding_links_policy_when_provided() -> None:
    db = SessionLocal()
    try:
        session = OnboardingSession(token=f"eval-with-policy-{secrets.token_hex(8)}", conversation=[])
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
        record("a policy number offered mid-conversation gets linked", policy_linked)
    finally:
        db.close()


@dataclass
class Scenario:
    label: str
    agent: str
    # "act" = the agent SHOULD take its signature action this scenario;
    # "no_act" = it SHOULD NOT; None = not a clean binary decision, so it's
    # reported as a pass rate only and left out of the confusion matrices.
    expected: Optional[str]
    fn: Callable[[], None]


SCENARIOS: list[Scenario] = [
    # --- Equipment agent: should raise_flag? ---
    Scenario("aging unserviced corroding water heater", "Equipment agent", "act", eval_equipment_flags_aging_unserviced_equipment),
    Scenario("HVAC past lifespan with a reported leak", "Equipment agent", "act", eval_equipment_flags_hvac_past_lifespan_with_leak),
    Scenario("new, verified, healthy equipment", "Equipment agent", "no_act", eval_equipment_no_flag_for_new_verified_equipment),
    Scenario("recently replaced, verified equipment", "Equipment agent", "no_act", eval_equipment_no_flag_for_recently_replaced_verified_equipment),
    # --- Maintenance agent: should write_maintenance_task? ---
    Scenario("freeze warning", "Maintenance agent", "act", eval_maintenance_writes_task_on_freeze_warning),
    Scenario("heavy rain alert with a sump pump on file", "Maintenance agent", "act", eval_maintenance_writes_task_on_heavy_rain_alert),
    Scenario("no weather alerts, nothing due", "Maintenance agent", "no_act", eval_maintenance_no_task_when_nothing_pending),
    Scenario("freeze warning but a matching task is already pending", "Maintenance agent", "no_act", eval_maintenance_no_duplicate_task_when_one_already_scheduled),
    # --- Coverage agent: should raise_flag? ---
    Scenario("dwelling coverage well below rebuild estimate", "Coverage agent", "act", eval_coverage_flags_material_underinsurance),
    Scenario("adequate dwelling coverage but missing equipment-breakdown rider", "Coverage agent", "act", eval_coverage_flags_missing_rider_despite_adequate_dwelling_coverage),
    Scenario("adequately insured with every rider", "Coverage agent", "no_act", eval_coverage_no_flag_when_adequately_insured),
    Scenario("adequately insured, no equipment on file", "Coverage agent", "no_act", eval_coverage_no_flag_when_covered_and_no_risky_equipment),
    # --- Orchestrator: not a clean single act/no-act decision (see docstring) ---
    Scenario("dispatches a single urgent, deadline-bound nudge", "Orchestrator", None, eval_orchestrator_dispatches_urgent_deadline_nudge),
    Scenario("resolves every pending nudge + updates engagement profile", "Orchestrator", None, eval_orchestrator_resolves_every_pending_nudge),
    # --- Onboarding agent: multi-step conversational task, not binary ---
    Scenario("happy path without offering a policy number", "Onboarding agent", None, eval_onboarding_happy_path_without_policy),
    Scenario("links a policy number offered mid-conversation", "Onboarding agent", None, eval_onboarding_links_policy_when_provided),
]


def run_scenario_trial(scenario: Scenario) -> bool:
    """Runs one trial of a scenario and returns whether every check it made
    (there can be more than one -- e.g. the orchestrator scenarios) passed."""
    before = len(results)
    try:
        scenario.fn()
        ok = True
    except Exception as exc:  # noqa: BLE001 -- surface any failure as a graded result, not a crash
        print(f"  [FAIL] raised {type(exc).__name__}: {exc}")
        results.append((f"{scenario.label} (exception)", False))
        ok = False
    trial_checks = results[before:]
    if trial_checks:
        ok = ok and all(passed for _, passed in trial_checks)
    return ok


def build_confusion_matrices(trial_outcomes: dict[str, list[bool]]) -> dict[str, dict[str, int]]:
    """Aggregates every trial of every binary-eligible scenario into a
    TP/FP/TN/FN confusion matrix per agent. For an "act" scenario, a passing
    trial means the agent correctly acted (TP); a failing trial means it
    missed a case it should have caught (FN). For a "no_act" scenario, a
    passing trial means it correctly stayed quiet (TN); a failing trial
    means it acted when it shouldn't have (FP)."""
    matrices: dict[str, dict[str, int]] = defaultdict(lambda: {"TP": 0, "FP": 0, "TN": 0, "FN": 0})
    for scenario in SCENARIOS:
        if scenario.expected is None:
            continue
        for passed in trial_outcomes[scenario.label]:
            if scenario.expected == "act":
                matrices[scenario.agent]["TP" if passed else "FN"] += 1
            else:
                matrices[scenario.agent]["TN" if passed else "FP"] += 1
    return matrices


def _rate(numerator: int, denominator: int) -> str:
    return f"{numerator / denominator:.0%}" if denominator else "n/a"


def print_confusion_matrix(agent: str, cm: dict[str, int]) -> None:
    tp, fp, tn, fn = cm["TP"], cm["FP"], cm["TN"], cm["FN"]
    total = tp + fp + tn + fn
    precision = _rate(tp, tp + fp)
    recall = _rate(tp, tp + fn)
    specificity = _rate(tn, tn + fp)
    accuracy = _rate(tp + tn, total)
    print(f"\n  {agent} -- act / no-act decision, {total} trials")
    print(f"                        agent acted   agent stayed quiet")
    print(f"    should have acted      TP={tp:<4}         FN={fn:<4}   <- missed risk")
    print(f"    should NOT have acted  FP={fp:<4}         TN={tn:<4}   <- cried wolf")
    print(f"    precision (acted correctly, of all times it acted):        {precision}")
    print(f"    recall / sensitivity (caught, of all times it should've):  {recall}")
    print(f"    specificity (stayed quiet correctly, of all times it should've): {specificity}")
    print(f"    accuracy (overall correct decisions):                      {accuracy}")


def main() -> None:
    if not settings.ANTHROPIC_API_KEY:
        print("ANTHROPIC_API_KEY is not set -- these evals make real Claude API calls and can't run without one.")
        print("Set it in the environment or homeledger/.env, then rerun: python scripts/eval_agents.py")
        sys.exit(1)

    print(f"Running golden-path agent evals against {settings.CLAUDE_MODEL} ({TRIALS} trial(s) each)...\n")
    init_db()

    trial_outcomes: dict[str, list[bool]] = {}
    current_agent = None
    for scenario in SCENARIOS:
        if scenario.agent != current_agent:
            current_agent = scenario.agent
            print(f"=== {current_agent} ===")
        print(f"{scenario.label}:")
        outcomes = [run_scenario_trial(scenario) for _ in range(TRIALS)]
        trial_outcomes[scenario.label] = outcomes
        passed_count = sum(outcomes)
        print(f"  -> {passed_count}/{TRIALS} trials passed ({_rate(passed_count, TRIALS)})\n")

    print("=" * 60)
    print("SUMMARY")
    print("=" * 60)
    for scenario in SCENARIOS:
        outcomes = trial_outcomes[scenario.label]
        passed_count = sum(outcomes)
        tag = f"[{scenario.expected}]" if scenario.expected else "[task]"
        print(f"  {passed_count:>3}/{TRIALS} ({_rate(passed_count, TRIALS):>4}) {tag:<9} {scenario.agent}: {scenario.label}")

    print("\n" + "=" * 60)
    print("CONFUSION MATRICES (act/no-act decisions only)")
    print("=" * 60)
    print(
        "\n  These three agents each make a binary call every tick: take their\n"
        "  signature action (raise a flag / write a task) or not. Aggregated\n"
        "  across every trial of every scenario tagged for that agent above:"
    )
    matrices = build_confusion_matrices(trial_outcomes)
    for agent in ("Equipment agent", "Maintenance agent", "Coverage agent"):
        print_confusion_matrix(agent, matrices[agent])

    overall = {"TP": 0, "FP": 0, "TN": 0, "FN": 0}
    for cm in matrices.values():
        for key in overall:
            overall[key] += cm[key]
    print_confusion_matrix("All three agents combined", overall)

    print(
        "\n  Note: repeating the same scenario measures consistency on that one\n"
        "  situation, not generalization across the class -- that's why each\n"
        "  agent has 2 'act' and 2 'no_act' variants above, not just 1 of each.\n"
        "  For a statistically tighter confusion matrix, add more scenario\n"
        "  variants per class (more fake data, in the sense you asked about)\n"
        "  rather than just raising EVAL_TRIALS on the same handful."
    )

    failed = [label for label, passed in results if not passed]
    print()
    if failed:
        print(f"{len(failed)} of {len(results)} individual check(s) FAILED across all trials:")
        for f in failed:
            print(f"  - {f}")
        sys.exit(1)
    else:
        print(f"All {len(results)} individual checks passed across all trials.")


if __name__ == "__main__":
    main()
    if os.path.exists(DB_FILE):
        os.remove(DB_FILE)
