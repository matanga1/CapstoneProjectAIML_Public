"""
Exercises the tool-execution + ledger-write + orchestrator dispatch/queue
wiring directly, bypassing the Claude API entirely. This lets the plumbing
be verified even when no ANTHROPIC_API_KEY is available: every agent's
`build_tools()` handlers are the same functions the real Claude tool-calling
loop would invoke, so calling them directly here proves the same code path
that `run_agent_loop()` will exercise once a live model call picks a tool.

Run: python scripts/verify_wiring.py
"""

import base64
import glob
import json
import os
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DATABASE_URL"] = "sqlite:///./data/verify_wiring_tmp.db"

DB_FILE = "./data/verify_wiring_tmp.db"
if os.path.exists(DB_FILE):
    os.remove(DB_FILE)

import itsdangerous  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.agents import coverage_agent, equipment_agent, maintenance_agent, onboarding_agent, orchestrator  # noqa: E402
from app.agents.base import execute_tool  # noqa: E402
from app.config import settings  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.main import _humanize_entry  # noqa: E402
from app.main import app as fastapi_app  # noqa: E402
from app.models import (  # noqa: E402
    AgentLogEntry,
    EngagementProfile,
    Equipment,
    FlagSeverity,
    FlagStatus,
    Home,
    InsurancePolicy,
    LedgerFlag,
    MaintenanceTask,
    OnboardingSession,
    PurchaseIntent,
    RepairRecord,
)
from app.data import census_regions, claims_stats, component_lifespans, diy_triage, premium_reference, rebuild_cost_reference, repair_cost_estimates, serial_date_rules, zip_fips_crosswalk  # noqa: E402
from app.seed import escalate_stale_flags, inject_tick_world_event, seed  # noqa: E402
from app.tools import commerce_tools, mock_tools, real_data_tools, vision_tools  # noqa: E402
from app import commerce, demo_inventory, storage  # noqa: E402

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
    seed_policy = db.query(InsurancePolicy).filter_by(home_id=home.id).first()
    check(
        "seed attached an insurance policy with an undersized dwelling limit and no equipment_breakdown rider",
        seed_policy is not None
        and seed_policy.dwelling_coverage == 180000.0
        and "equipment_breakdown" not in seed_policy.riders,
    )

    # --- onboarding agent: exercised directly, against a second, independent home ---
    onboarding_session = OnboardingSession(token="verify-wiring-token", conversation=[])
    db.add(onboarding_session)
    db.commit()
    db.refresh(onboarding_session)

    o_agent_tools = {t.name: t for t in onboarding_agent.build_tools(db, onboarding_session)}

    premature_result = execute_tool(
        o_agent_tools["add_equipment"],
        db,
        None,
        {"name": "Furnace", "category": "hvac"},
    )
    check(
        "onboarding add_equipment refuses to run before create_home",
        premature_result.get("error", "").startswith("No home exists yet"),
    )

    create_home_result = execute_tool(
        o_agent_tools["create_home"],
        db,
        None,
        {
            "address": "9 Test Lane, Verifyville, TS",
            "zip_code": "00000",
            "owner_name": "Verify Wiring",
            "email": "verify@example.com",
        },
    )
    check("onboarding create_home wrote a Home row", create_home_result.get("status") == "created")
    db.refresh(onboarding_session)
    check("onboarding create_home linked the new home to the session", onboarding_session.home_id is not None)

    duplicate_home_result = execute_tool(
        o_agent_tools["create_home"],
        db,
        None,
        {"address": "Somewhere Else", "zip_code": "11111", "owner_name": "Someone Else", "email": "x@example.com"},
    )
    check(
        "onboarding create_home refuses a second home for the same session",
        "error" in duplicate_home_result,
    )

    no_email_session = OnboardingSession(token="verify-wiring-no-email-token", conversation=[])
    db.add(no_email_session)
    db.commit()
    db.refresh(no_email_session)
    no_email_tools = {t.name: t for t in onboarding_agent.build_tools(db, no_email_session)}
    no_email_result = execute_tool(
        no_email_tools["create_home"],
        db,
        None,
        {"address": "1 No Email Way, Verifyville, TS", "zip_code": "00001", "owner_name": "Declines Email"},
    )
    check("onboarding create_home works with email omitted entirely", no_email_result.get("status") == "created")
    no_email_home = db.get(Home, no_email_result.get("home_id"))
    check(
        "a home created without an email stores a genuinely null email, not a placeholder",
        no_email_home is not None and no_email_home.email is None,
    )

    add_equipment_result = execute_tool(
        o_agent_tools["add_equipment"],
        db,
        None,
        {"name": "Furnace", "category": "hvac", "manufacturer": "Carrier", "confidence": "reported"},
    )
    check("onboarding add_equipment wrote an Equipment row", add_equipment_result.get("status") == "added")
    onboarding_equipment = db.get(Equipment, add_equipment_result["equipment_id"])
    check(
        "onboarding equipment is tied to the session's home and defaults to 'reported' confidence",
        onboarding_equipment is not None
        and onboarding_equipment.home_id == onboarding_session.home_id
        and onboarding_equipment.confidence.value == "reported",
    )

    finish_result = execute_tool(o_agent_tools["finish_onboarding"], db, None, {})
    check("onboarding finish_onboarding marked the session completed", finish_result.get("status") == "completed")
    db.refresh(onboarding_session)
    check("onboarding session status is 'completed' in the database", onboarding_session.status == "completed")

    onboarded_home = db.get(Home, onboarding_session.home_id)
    check(
        "the home created via onboarding is a real, independent Home row, distinct from the seeded demo home",
        onboarded_home is not None
        and onboarded_home.email == "verify@example.com"
        and onboarded_home.id != home.id,
    )

    # --- coverage agent short-circuits cleanly when there's no policy on file yet ---
    no_policy_run_result = coverage_agent.run(db, onboarded_home, tick=1)
    check(
        "coverage_agent.run() short-circuits without a Claude call when there's no policy on file",
        no_policy_run_result["final_text"] == "No insurance policy on file yet -- nothing to analyze this tick."
        and no_policy_run_result["actions"] == [],
    )

    # --- onboarding's link_policy tool, exercised directly ---
    link_result = execute_tool(o_agent_tools["link_policy"], db, None, {"policy_number": "HO-TEST-001"})
    check("onboarding link_policy wrote an InsurancePolicy row", link_result.get("status") == "linked")
    linked_policy = db.query(InsurancePolicy).filter_by(home_id=onboarding_session.home_id).first()
    check(
        "linked policy is tied to the session's home with the mocked policy number",
        linked_policy is not None and linked_policy.policy_number == "HO-TEST-001",
    )

    duplicate_link_result = execute_tool(o_agent_tools["link_policy"], db, None, {"policy_number": "HO-TEST-002"})
    check("onboarding link_policy refuses a second policy for the same home", "error" in duplicate_link_result)

    # --- everything below uses the seeded demo home, untouched by onboarding ---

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

    # --- ticks 3-9: rest of the scripted demo narrative (service call,
    # valuation impact, insurance event, tax appeal, appliance-shopping lead) ---
    for narrative_tick in (3, 4, 5, 6, 7, 8, 9, 10):
        inject_tick_world_event(db, home, narrative_tick)

    service_call = db.query(AgentLogEntry).filter_by(home_id=home.id, tick=3, entry_type="world_event").first()
    check(
        "tick-3 service call was logged and wrote a repair record",
        service_call is not None and service_call.content["event"] == "service_call",
    )
    repair_record = db.query(RepairRecord).filter_by(equipment_id=equipment.id).first()
    check("tick-3 service call created a RepairRecord tied to the equipment", repair_record is not None)

    valuation_event = db.query(AgentLogEntry).filter_by(home_id=home.id, tick=4, entry_type="valuation_event").first()
    db.refresh(home)
    check(
        "tick-4 valuation event set Home.estimated_value and logged the impact",
        valuation_event is not None and home.estimated_value is not None and home.estimated_value > 0,
    )

    insurance_event = db.query(AgentLogEntry).filter_by(home_id=home.id, tick=5, entry_type="insurance_event").first()
    check(
        "tick-5 insurance event filed a mocked claim",
        insurance_event is not None and "claim_number" in insurance_event.content,
    )

    tax_appeal_event = db.query(AgentLogEntry).filter_by(home_id=home.id, tick=7, entry_type="tax_appeal_event").first()
    check(
        "tick-7 tax appeal event compared assessed vs. market value",
        tax_appeal_event is not None and "potential_annual_savings" in tax_appeal_event.content,
    )

    shopping_lead_event = (
        db.query(AgentLogEntry).filter_by(home_id=home.id, tick=9, entry_type="shopping_lead_event").first()
    )
    check(
        "tick-9 shopping lead event submitted a mocked contractor-marketplace lead",
        shopping_lead_event is not None and "lead_id" in shopping_lead_event.content,
    )

    no_event_ticks = [
        t
        for t in (1, 6, 8, 10)
        if db.query(AgentLogEntry).filter_by(home_id=home.id, tick=t, agent_name="system").first() is not None
    ]
    check("ticks without a scripted narrative beat (1, 6, 8, 10) logged no system world event", no_event_ticks == [])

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

    # --- coverage agent tools, exercised directly (seeded policy is deliberately undersized) ---
    c_tools = {t.name: t for t in coverage_agent.build_tools(home, tick)}

    rebuild_cost_result = execute_tool(c_tools["get_rebuild_cost_estimate"], db, home.id, {})
    check(
        "get_rebuild_cost_estimate returns a mocked estimate above the seeded dwelling coverage",
        rebuild_cost_result["estimated_rebuild_cost"] > seed_policy.dwelling_coverage,
    )

    coverage_flag_result = execute_tool(
        c_tools["raise_flag"],
        db,
        home.id,
        {
            "severity": "warning",
            "title": "Dwelling coverage may be below estimated rebuild cost",
            "description": f"Estimated rebuild cost ${rebuild_cost_result['estimated_rebuild_cost']:,.0f} vs. "
            f"${seed_policy.dwelling_coverage:,.0f} dwelling coverage on file.",
            "flag_type": "gap",
        },
    )
    coverage_flag = db.get(LedgerFlag, coverage_flag_result["flag_id"])
    check(
        "coverage agent's raise_flag wrote a LedgerFlag row attributed to coverage_agent",
        coverage_flag is not None and coverage_flag.source_agent == "coverage_agent",
    )
    check("coverage agent's raise_flag persists the flag_type it was given", coverage_flag.flag_type == "gap")

    perception_with_flags = coverage_agent.build_perception(db, home, tick)
    check(
        "coverage agent's own perception distinguishes its own open flags from the equipment agent's",
        len(perception_with_flags["coverage_agent_own_open_flags"]) == 1
        and len(perception_with_flags["equipment_agent_open_flags"]) == 2,
    )

    c_nudge_result = execute_tool(
        c_tools["draft_nudge"],
        db,
        home.id,
        {
            "message": "Your dwelling coverage looks low relative to today's estimated rebuild cost -- worth a quick review.",
            "urgency": "medium",
            "related_flag_id": coverage_flag.id,
        },
    )
    c_nudge_id = c_nudge_result["nudge_log_id"]
    check(
        "coverage agent's draft_nudge wrote a third pending nudge",
        c_nudge_id not in (nudge_log_id, m_nudge_id),
    )

    # --- quote-source injection: QUOTE_SOURCE picks which mock backs
    # get_market_quotes without changing the tool the agent sees ---
    open_market_sentinel = [{"carrier": "sentinel-open-market"}]
    carrier_catalog_sentinel = [{"carrier": "sentinel-carrier-catalog"}]
    with patch.object(mock_tools, "get_market_quotes", return_value=open_market_sentinel) as open_market_mock, patch.object(
        mock_tools, "get_carrier_catalog_quotes", return_value=carrier_catalog_sentinel
    ) as carrier_catalog_mock:
        with patch.object(settings, "QUOTE_SOURCE", "open_market"):
            open_market_result = execute_tool(c_tools["get_market_quotes"], db, home.id, {})
        open_market_call_left_carrier_catalog_untouched = not carrier_catalog_mock.called
        with patch.object(settings, "QUOTE_SOURCE", "carrier_catalog"):
            carrier_catalog_result = execute_tool(c_tools["get_market_quotes"], db, home.id, {})
    check(
        "QUOTE_SOURCE=open_market routes get_market_quotes to the open-market mock",
        open_market_result["quotes"] == open_market_sentinel
        and open_market_mock.called
        and open_market_call_left_carrier_catalog_untouched,
    )
    check(
        "QUOTE_SOURCE=carrier_catalog routes get_market_quotes to the carrier-catalog mock",
        carrier_catalog_result["quotes"] == carrier_catalog_sentinel and carrier_catalog_mock.called,
    )

    real_open_market_quotes = mock_tools.get_market_quotes("00000", 300000.0, 1000.0)
    real_carrier_catalog_quotes = mock_tools.get_carrier_catalog_quotes("00000", 300000.0, 1000.0)
    required_quote_keys = {
        "carrier",
        "premium_annual",
        "dwelling_coverage",
        "personal_property_coverage",
        "liability_coverage",
        "deductible",
        "riders",
        "source",
    }
    check(
        "get_market_quotes and get_carrier_catalog_quotes return the same quote shape",
        len(real_open_market_quotes) >= 2
        and len(real_carrier_catalog_quotes) >= 2
        and all(required_quote_keys <= set(q.keys()) for q in real_open_market_quotes)
        and all(required_quote_keys <= set(q.keys()) for q in real_carrier_catalog_quotes),
    )

    # --- orchestrator: perceive all three pending nudges, dispatch/queue/update profile ---
    perception = orchestrator.build_perception(db, home, tick)
    check("orchestrator perceives all three pending nudges", len(perception["pending_nudges"]) == 3)

    o_tools = {t.name: t for t in orchestrator.build_tools(home, tick)}

    other_home_nudge = AgentLogEntry(
        home_id=onboarded_home.id,
        agent_name="equipment_agent",
        tick=1,
        entry_type="nudge",
        content={"message": "A nudge belonging to a different home.", "urgency": "low", "status": "pending"},
    )
    db.add(other_home_nudge)
    db.commit()
    db.refresh(other_home_nudge)
    cross_home_dispatch_result = execute_tool(
        o_tools["dispatch_nudge"],
        db,
        home.id,
        {"nudge_log_id": other_home_nudge.id, "reason": "Attempting to dispatch a nudge belonging to a different home."},
    )
    check(
        "dispatch_nudge refuses to touch a nudge belonging to a different home",
        "error" in cross_home_dispatch_result,
    )
    db.refresh(other_home_nudge)
    check(
        "the other home's nudge was left untouched",
        other_home_nudge.content["status"] == "pending",
    )

    # --- /nudge/{id}/respond route: same cross-home structural defense,
    # exercised at the HTTP layer via TestClient rather than by calling a
    # tool handler directly ---
    # main.py's verify_csrf dependency now rejects any POST whose form data
    # doesn't carry a csrf_token matching the session's -- bake a known
    # token into this hand-signed session cookie, then wrap http_client.post
    # so every one of this suite's many POST calls below gets it merged in
    # automatically, rather than editing each call site individually.
    TEST_CSRF_TOKEN = "verify-wiring-test-csrf-token"
    signer = itsdangerous.TimestampSigner(str(settings.SECRET_KEY))
    session_cookie = signer.sign(
        base64.b64encode(json.dumps({"home_id": home.id, "csrf_token": TEST_CSRF_TOKEN}).encode())
    ).decode("utf-8")
    http_client = TestClient(fastapi_app)
    http_client.cookies.set("session", session_cookie)
    _real_http_client_post = http_client.post

    def _post_with_csrf(url, *, data=None, **kwargs):
        data = dict(data or {})
        data["csrf_token"] = TEST_CSRF_TOKEN
        return _real_http_client_post(url, data=data, **kwargs)

    http_client.post = _post_with_csrf

    # --- /tick: CSRF rejection, and the atomic rate-limit/concurrency guard
    # -- a fresh, isolated home so this doesn't disturb the shared `home`
    # fixture's own tick counter, which the rest of this script depends on ---
    csrf_test_home = Home(address="1 Csrf Test Ln", zip_code="60614", owner_name="Cici Esseef", email="cici@example.com")
    db.add(csrf_test_home)
    db.commit()
    db.refresh(csrf_test_home)
    csrf_test_cookie = signer.sign(
        base64.b64encode(json.dumps({"home_id": csrf_test_home.id, "csrf_token": TEST_CSRF_TOKEN}).encode())
    ).decode("utf-8")
    csrf_test_client = TestClient(fastapi_app)
    csrf_test_client.cookies.set("session", csrf_test_cookie)

    no_csrf_response = csrf_test_client.post("/tick", data={}, follow_redirects=False)
    check("/tick rejects a POST with no csrf_token", no_csrf_response.status_code == 403)

    wrong_csrf_response = csrf_test_client.post("/tick", data={"csrf_token": "wrong-token"}, follow_redirects=False)
    check("/tick rejects a POST with a mismatched csrf_token", wrong_csrf_response.status_code == 403)

    first_tick_response = csrf_test_client.post("/tick", data={"csrf_token": TEST_CSRF_TOKEN}, follow_redirects=False)
    db.refresh(csrf_test_home)
    check(
        "/tick with a valid, matching csrf_token advances the tick counter",
        first_tick_response.status_code == 303 and csrf_test_home.current_tick == 1,
    )

    second_tick_response = csrf_test_client.post("/tick", data={"csrf_token": TEST_CSRF_TOKEN}, follow_redirects=False)
    db.refresh(csrf_test_home)
    check(
        "a second /tick within MIN_TICK_INTERVAL_SECONDS is rate-limited and does not advance the tick counter",
        second_tick_response.status_code == 303
        and "wait" in second_tick_response.headers.get("location", "").lower()
        and csrf_test_home.current_tick == 1,
    )

    cross_home_respond_response = http_client.post(
        f"/nudge/{other_home_nudge.id}/respond", data={"response": "engaged"}, follow_redirects=False
    )
    check(
        "the /nudge/{id}/respond route rejects a nudge belonging to a different home",
        cross_home_respond_response.status_code == 303
        and "error" in cross_home_respond_response.headers.get("location", ""),
    )
    check(
        "no nudge_response entry was written for the rejected cross-home nudge",
        db.query(AgentLogEntry).filter_by(entry_type="nudge_response").count() == 0,
    )
    own_respond_response = http_client.post(
        f"/nudge/{c_nudge_id}/respond", data={"response": "engaged"}, follow_redirects=False
    )
    own_response_entry = (
        db.query(AgentLogEntry)
        .filter_by(entry_type="nudge_response")
        .order_by(AgentLogEntry.created_at.desc())
        .first()
    )
    check(
        "the /nudge/{id}/respond route accepts a nudge belonging to the session's own home, and resolves flag_type server-side from the related flag",
        own_respond_response.status_code == 303
        and own_response_entry is not None
        and own_response_entry.content["nudge_log_id"] == c_nudge_id
        and own_response_entry.content["flag_type"] == coverage_flag.flag_type,
    )

    # --- /home/renovation route: a homeowner-reported renovation lands as
    # its own AgentLogEntry and the Coverage agent's perception surfaces it ---
    renovation_response = http_client.post(
        "/home/renovation",
        data={"description": "Finished the basement and added a bathroom.", "estimated_cost": "35000"},
        follow_redirects=False,
    )
    renovation_entry = (
        db.query(AgentLogEntry)
        .filter_by(home_id=home.id, entry_type="renovation_reported")
        .order_by(AgentLogEntry.created_at.desc())
        .first()
    )
    check(
        "the /home/renovation route records a renovation_reported entry with the submitted description and cost",
        renovation_response.status_code == 303
        and renovation_entry is not None
        and renovation_entry.content["description"] == "Finished the basement and added a bathroom."
        and renovation_entry.content["estimated_cost"] == 35000.0,
    )
    coverage_perception_with_renovation = coverage_agent.build_perception(db, home, tick)
    check(
        "the Coverage agent's perception surfaces the just-reported renovation",
        any(
            r["description"] == "Finished the basement and added a bathroom."
            for r in coverage_perception_with_renovation["recent_renovations"]
        ),
    )

    dispatch_result = execute_tool(
        o_tools["dispatch_nudge"],
        db,
        home.id,
        {"nudge_log_id": m_nudge_id, "reason": "Hard deadline plus corroded tank -- dispatch now."},
    )
    check("dispatch_nudge returned dispatched status", dispatch_result["status"] == "dispatched")

    coverage_dispatch_result = execute_tool(
        o_tools["dispatch_nudge"],
        db,
        home.id,
        {"nudge_log_id": c_nudge_id, "reason": "Real coverage gap, worth surfacing alongside the other urgent item."},
    )
    check("orchestrator dispatched the coverage nudge too", coverage_dispatch_result["status"] == "dispatched")

    queue_result = execute_tool(
        o_tools["queue_nudge"],
        db,
        home.id,
        {"nudge_log_id": nudge_log_id, "reason": "No hard deadline; queue behind the more urgent nudge."},
    )
    check("queue_nudge returned queued status", queue_result["status"] == "queued")

    db.refresh(nudge_entry)
    m_nudge_entry = db.get(AgentLogEntry, m_nudge_id)
    c_nudge_entry = db.get(AgentLogEntry, c_nudge_id)
    check("dispatched maintenance nudge's content status updated in place", m_nudge_entry.content["status"] == "dispatched")
    check("dispatched coverage nudge's content status updated in place", c_nudge_entry.content["status"] == "dispatched")
    check("queued equipment nudge's content status updated in place", nudge_entry.content["status"] == "queued")

    decision_count = db.query(AgentLogEntry).filter_by(home_id=home.id, entry_type="decision").count()
    check("orchestrator logged a decision entry for each of the three nudges it processed", decision_count == 3)

    perception_after_decisions = orchestrator.build_perception(db, home, tick)
    check(
        "orchestrator's perception no longer shows any nudge as pending",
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

    # --- resolve_flag: an agent can close a flag it raised once new evidence arrives ---
    # `tools` was built back at tick 1 and never rebuilt, so its handlers are
    # still closed over tick=1 -- rebuild against the current tick so flags
    # raised from here on correctly record which tick they were raised on.
    tools = {t.name: t for t in equipment_agent.build_tools(home, tick)}
    equipment_flag_result = execute_tool(
        tools["raise_flag"],
        db,
        home.id,
        {
            "equipment_id": equipment.id,
            "severity": "warning",
            "title": "Resolve-flag test flag",
            "description": "A flag dedicated to testing resolve_flag, separate from the earlier aging-equipment flag.",
        },
    )
    resolvable_flag_id = equipment_flag_result["flag_id"]

    cross_agent_resolve_result = execute_tool(
        c_tools["resolve_flag"], db, home.id, {"flag_id": resolvable_flag_id, "reason": "Wrong agent trying to resolve this."}
    )
    check(
        "resolve_flag refuses to resolve a flag raised by a different agent",
        "error" in cross_agent_resolve_result,
    )

    resolve_result = execute_tool(
        tools["resolve_flag"],
        db,
        home.id,
        {"flag_id": resolvable_flag_id, "reason": "Homeowner had it professionally serviced; no longer at risk."},
    )
    resolved_flag = db.get(LedgerFlag, resolvable_flag_id)
    check(
        "resolve_flag closes out a flag the same agent raised",
        resolve_result["status"] == "resolved"
        and resolved_flag.status == FlagStatus.resolved
        and resolved_flag.resolved_at is not None,
    )

    # --- escalate_stale_flags: a flag open too long gets escalated automatically ---
    stale_flag_result = execute_tool(
        tools["raise_flag"],
        db,
        home.id,
        {
            "equipment_id": equipment.id,
            "severity": "info",
            "title": "Escalation test flag",
            "description": "Raised at tick 2, should escalate once enough ticks pass with no resolution.",
        },
    )
    stale_flag_id = stale_flag_result["flag_id"]
    stale_flag = db.get(LedgerFlag, stale_flag_id)
    check("a freshly raised flag records which tick it was raised on", stale_flag.tick_raised == tick)

    escalate_stale_flags(db, home, tick)
    db.refresh(stale_flag)
    check(
        "escalate_stale_flags leaves a too-recent flag alone",
        stale_flag.escalated is False and stale_flag.severity == FlagSeverity.info,
    )

    later_tick = tick + 2
    escalate_stale_flags(db, home, later_tick)
    db.refresh(stale_flag)
    check(
        "escalate_stale_flags escalates a flag open >= 2 ticks with no resolution",
        stale_flag.escalated is True and stale_flag.severity == FlagSeverity.urgent,
    )
    escalation_entries = db.query(AgentLogEntry).filter_by(home_id=home.id, entry_type="escalation").all()
    check(
        "escalate_stale_flags logged an escalation AgentLogEntry for this flag",
        any(e.tick == later_tick and e.content.get("flag_id") == stale_flag_id for e in escalation_entries),
    )

    # Note: the original tick-1 aging-equipment flag (still open, never
    # resolved) also crosses the staleness threshold by this point and gets
    # its own escalation entry -- that's correct behavior, not a bug, so
    # this check counts entries for *this* flag specifically rather than
    # asserting a total of exactly one escalation for the whole home.
    escalate_stale_flags(db, home, later_tick + 1)
    escalations_for_this_flag = [
        e
        for e in db.query(AgentLogEntry).filter_by(home_id=home.id, entry_type="escalation").all()
        if e.content.get("flag_id") == stale_flag_id
    ]
    check("escalate_stale_flags doesn't re-escalate an already-escalated flag", len(escalations_for_this_flag) == 1)

    # --- homeowner-facing "Mark Addressed" / "Snooze" controls on Needs
    # Attention items: same cross-home structural defense as resolve_flag
    # and dispatch_nudge, exercised at the HTTP layer via TestClient ---
    other_home_flag = LedgerFlag(
        home_id=onboarded_home.id,
        source_agent="equipment_agent",
        severity=FlagSeverity.warning,
        status=FlagStatus.open,
        title="A flag belonging to a different home.",
    )
    db.add(other_home_flag)
    db.commit()
    db.refresh(other_home_flag)

    cross_home_address_response = http_client.post(
        f"/flag/{other_home_flag.id}/address",
        data={"details": "Trying to address someone else's flag."},
        follow_redirects=False,
    )
    check(
        "the /flag/{id}/address route rejects a flag belonging to a different home",
        cross_home_address_response.status_code == 303
        and "error" in cross_home_address_response.headers.get("location", ""),
    )
    db.refresh(other_home_flag)
    check(
        "the other home's flag was left open by the rejected address attempt",
        other_home_flag.status == FlagStatus.open,
    )

    cross_home_snooze_response = http_client.post(
        f"/flag/{other_home_flag.id}/snooze", data={"ticks": 3}, follow_redirects=False
    )
    check(
        "the /flag/{id}/snooze route rejects a flag belonging to a different home",
        cross_home_snooze_response.status_code == 303
        and "error" in cross_home_snooze_response.headers.get("location", ""),
    )
    db.refresh(other_home_flag)
    check(
        "the other home's flag was left unsnoozed by the rejected snooze attempt",
        other_home_flag.snoozed_until_tick is None,
    )

    # --- snooze: suppresses an escalated flag from Needs Attention until
    # home.current_tick catches up, without resolving it ---
    tick_at_snooze_time = home.current_tick
    snooze_response = http_client.post(f"/flag/{stale_flag_id}/snooze", data={"ticks": 3}, follow_redirects=False)
    db.refresh(stale_flag)
    check(
        "snoozing an escalated flag sets snoozed_until_tick relative to the home's current tick, without resolving it",
        snooze_response.status_code == 303
        and stale_flag.snoozed_until_tick == tick_at_snooze_time + 3
        and stale_flag.status == FlagStatus.open,
    )

    dashboard_while_snoozed = http_client.get("/").text
    needs_attention_while_snoozed = dashboard_while_snoozed.split("Needs Attention", 1)[-1].split("Homeowner View", 1)[0]
    check(
        "a snoozed flag no longer appears in the dashboard's Needs Attention section",
        stale_flag.title not in needs_attention_while_snoozed,
    )

    home.current_tick = stale_flag.snoozed_until_tick
    db.add(home)
    db.commit()
    dashboard_after_snooze_expires = http_client.get("/").text
    needs_attention_after_expiry = dashboard_after_snooze_expires.split("Needs Attention", 1)[-1].split(
        "Homeowner View", 1
    )[0]
    check(
        "a snoozed flag reappears in Needs Attention once home.current_tick reaches snoozed_until_tick",
        stale_flag.title in needs_attention_after_expiry,
    )
    home.current_tick = tick_at_snooze_time
    db.add(home)
    db.commit()

    # --- "Mark Addressed": resolves the flag, and -- when it's equipment-
    # linked -- appends the homeowner's own evidence to that equipment's
    # notes so the next tick's perception actually sees it ---
    address_response = http_client.post(
        f"/flag/{stale_flag_id}/address",
        data={"details": "Had a plumber look at it, no issue found."},
        follow_redirects=False,
    )
    db.refresh(stale_flag)
    db.refresh(equipment)
    flag_addressed_entry = (
        db.query(AgentLogEntry)
        .filter_by(home_id=home.id, entry_type="flag_addressed")
        .order_by(AgentLogEntry.created_at.desc())
        .first()
    )
    check(
        "Mark Addressed resolves the flag and logs a flag_addressed entry with the homeowner's details",
        address_response.status_code == 303
        and stale_flag.status == FlagStatus.resolved
        and stale_flag.resolved_at is not None
        and flag_addressed_entry is not None
        and flag_addressed_entry.content["details"] == "Had a plumber look at it, no issue found.",
    )
    check(
        "Mark Addressed's details get appended to the linked equipment's notes for the next tick to see",
        "Had a plumber look at it, no issue found." in (equipment.notes or ""),
    )

    # --- Mark Addressed with a photo attached: stored under /static/uploads
    # and referenced from both the AgentLogEntry and the equipment note ---
    photo_test_flag_result = execute_tool(
        tools["raise_flag"],
        db,
        home.id,
        {
            "equipment_id": equipment.id,
            "severity": "warning",
            "title": "Photo evidence test flag",
            "description": "For testing photo-attached Mark Addressed.",
        },
    )
    photo_test_flag_id = photo_test_flag_result["flag_id"]
    photo_address_response = http_client.post(
        f"/flag/{photo_test_flag_id}/address",
        data={"details": "Photo attached below."},
        files={"photo": ("evidence.jpg", b"not-a-real-image-just-test-bytes", "image/jpeg")},
        follow_redirects=False,
    )
    photo_flag_addressed_entry = (
        db.query(AgentLogEntry)
        .filter_by(home_id=home.id, entry_type="flag_addressed")
        .order_by(AgentLogEntry.created_at.desc())
        .first()
    )
    photo_url = (photo_flag_addressed_entry.content or {}).get("photo_url") if photo_flag_addressed_entry else None
    photo_disk_path = photo_url.replace("/static/", "app/static/", 1) if photo_url else None
    photo_saved_on_disk = bool(photo_disk_path) and os.path.exists(photo_disk_path)
    check(
        "Mark Addressed with a photo saves it under /static/uploads and references it from the logged entry",
        photo_address_response.status_code == 303 and photo_url is not None and photo_saved_on_disk,
    )
    db.refresh(equipment)
    check(
        "a photo-attached Mark Addressed also references the photo in the equipment note",
        photo_url is not None and photo_url in (equipment.notes or ""),
    )
    if photo_disk_path and os.path.exists(photo_disk_path):
        os.remove(photo_disk_path)

    # --- Mark Addressed photo vision analysis: a real Claude vision call in
    # production, mocked here (deterministic, free, runs without an
    # ANTHROPIC_API_KEY) via vision_tools.analyze_evidence_photo -- module-
    # qualified so patching it here reaches main.py's own call site ---
    def _cleanup_latest_photo():
        entry = (
            db.query(AgentLogEntry)
            .filter_by(home_id=home.id, entry_type="flag_addressed")
            .order_by(AgentLogEntry.created_at.desc())
            .first()
        )
        url = (entry.content or {}).get("photo_url") if entry else None
        disk_path = url.replace("/static/", "app/static/", 1) if url else None
        if disk_path and os.path.exists(disk_path):
            os.remove(disk_path)

    gap_equipment = Equipment(home_id=home.id, name="Vision Test Water Heater", category="water_heater")
    db.add(gap_equipment)
    db.commit()
    db.refresh(gap_equipment)
    gap_flag_result = execute_tool(
        tools["raise_flag"],
        db,
        home.id,
        {
            "equipment_id": gap_equipment.id,
            "severity": "warning",
            "title": "Vision analysis test flag",
            "description": "For testing photo vision analysis on Mark Addressed.",
        },
    )
    successful_analysis = {
        "description": "A gas water heater spec plate, clearly legible.",
        "manufacturer": "Rheem",
        "model": "XE50T06",
        "serial_number": "RM240612001",
        "analysis_succeeded": True,
    }
    with patch.object(vision_tools, "analyze_evidence_photo", return_value=successful_analysis):
        vision_address_response = http_client.post(
            f"/flag/{gap_flag_result['flag_id']}/address",
            data={"details": "Replaced the unit."},
            files={"photo": ("spec_plate.jpg", b"not-a-real-image-just-test-bytes", "image/jpeg")},
            follow_redirects=False,
        )
    _cleanup_latest_photo()
    db.refresh(gap_equipment)
    check(
        "a successful photo analysis fills in manufacturer/model that were previously empty",
        vision_address_response.status_code == 303
        and gap_equipment.manufacturer == "Rheem"
        and gap_equipment.model == "XE50T06",
    )
    check(
        "a successful photo analysis's description and extracted serial number are appended to equipment notes",
        "A gas water heater spec plate" in (gap_equipment.notes or "")
        and "RM240612001" in (gap_equipment.notes or ""),
    )

    filled_equipment = Equipment(
        home_id=home.id,
        name="Vision Test Dishwasher",
        category="dishwasher",
        manufacturer="Existing Brand",
        model="Existing Model",
    )
    db.add(filled_equipment)
    db.commit()
    db.refresh(filled_equipment)
    filled_flag_result = execute_tool(
        tools["raise_flag"],
        db,
        home.id,
        {
            "equipment_id": filled_equipment.id,
            "severity": "warning",
            "title": "Vision overwrite-protection test flag",
            "description": "For testing that photo analysis never overwrites existing manufacturer/model.",
        },
    )
    with patch.object(vision_tools, "analyze_evidence_photo", return_value=successful_analysis):
        http_client.post(
            f"/flag/{filled_flag_result['flag_id']}/address",
            data={"details": "Replaced the unit."},
            files={"photo": ("spec_plate.jpg", b"not-a-real-image-just-test-bytes", "image/jpeg")},
            follow_redirects=False,
        )
    _cleanup_latest_photo()
    db.refresh(filled_equipment)
    check(
        "a successful photo analysis never overwrites an equipment's existing manufacturer/model",
        filled_equipment.manufacturer == "Existing Brand" and filled_equipment.model == "Existing Model",
    )

    failed_flag_result = execute_tool(
        tools["raise_flag"],
        db,
        home.id,
        {
            "equipment_id": gap_equipment.id,
            "severity": "warning",
            "title": "Vision failure fallback test flag",
            "description": "For testing graceful fallback when the vision call itself fails.",
        },
    )
    failed_analysis = {"description": None, "manufacturer": None, "model": None, "serial_number": None, "analysis_succeeded": False}
    with patch.object(vision_tools, "analyze_evidence_photo", return_value=failed_analysis):
        failed_vision_response = http_client.post(
            f"/flag/{failed_flag_result['flag_id']}/address",
            data={"details": "No plumber notes."},
            files={"photo": ("evidence.jpg", b"not-a-real-image-just-test-bytes", "image/jpeg")},
            follow_redirects=False,
        )
    _cleanup_latest_photo()
    db.refresh(gap_equipment)
    check(
        "a failed photo analysis falls back to the old bare 'Photo attached' note instead of erroring",
        failed_vision_response.status_code == 303 and "Photo attached:" in (gap_equipment.notes or ""),
    )

    # --- Add Equipment with a photo: same vision analysis, but here a typed
    # manufacturer/model always wins over whatever the photo shows, since the
    # homeowner is actively filling out the form, not just attaching evidence ---
    with patch.object(vision_tools, "analyze_evidence_photo", return_value=successful_analysis):
        new_equipment_response = http_client.post(
            "/equipment",
            data={"name": "Vision Test Dryer", "category": "dryer", "confidence": "reported"},
            files={"photo": ("spec_plate.jpg", b"not-a-real-image-just-test-bytes", "image/jpeg")},
            follow_redirects=False,
        )
    new_equipment = (
        db.query(Equipment).filter_by(home_id=home.id, name="Vision Test Dryer").order_by(Equipment.id.desc()).first()
    )
    check(
        "Add Equipment with a photo and blank manufacturer/model fills them in from the photo analysis",
        new_equipment_response.status_code == 303
        and new_equipment is not None
        and new_equipment.manufacturer == "Rheem"
        and new_equipment.model == "XE50T06"
        and "RM240612001" in (new_equipment.notes or ""),
    )

    with patch.object(vision_tools, "analyze_evidence_photo", return_value=successful_analysis):
        typed_over_photo_response = http_client.post(
            "/equipment",
            data={
                "name": "Vision Test Microwave",
                "category": "microwave",
                "manufacturer": "Homeowner-Typed Brand",
                "confidence": "reported",
            },
            files={"photo": ("spec_plate.jpg", b"not-a-real-image-just-test-bytes", "image/jpeg")},
            follow_redirects=False,
        )
    typed_equipment = (
        db.query(Equipment).filter_by(home_id=home.id, name="Vision Test Microwave").order_by(Equipment.id.desc()).first()
    )
    check(
        "Add Equipment: a manufacturer typed into the form always wins over what the photo analysis found",
        typed_over_photo_response.status_code == 303
        and typed_equipment is not None
        and typed_equipment.manufacturer == "Homeowner-Typed Brand",
    )

    for path in glob.glob("app/static/uploads/newequipment_*"):
        os.remove(path)

    # --- homeowner-facing activity feed: _humanize_entry() translates a raw
    # AgentLogEntry into a plain-English line for the Homeowner View, or
    # returns None for entries that are pure internal agent-reasoning detail
    # (perceive/plan/tool_call/tool_result/decision/tick_timing) that belong
    # only in the "Behind the Scenes" engineering trace. A queued or still-
    # pending nudge is deliberately hidden too -- surfacing it would defeat
    # the entire point of the Orchestrator's arbitration. ---
    dispatched_nudge_text = _humanize_entry(
        SimpleNamespace(entry_type="nudge", content={"message": "Get your water heater inspected.", "status": "dispatched"})
    )
    check(
        "_humanize_entry surfaces a dispatched nudge's own message",
        dispatched_nudge_text == "Get your water heater inspected.",
    )
    queued_nudge_text = _humanize_entry(
        SimpleNamespace(entry_type="nudge", content={"message": "Queued nudge.", "status": "queued"})
    )
    check("_humanize_entry hides a queued nudge from the homeowner feed", queued_nudge_text is None)
    pending_nudge_text = _humanize_entry(
        SimpleNamespace(entry_type="nudge", content={"message": "Pending nudge.", "status": "pending"})
    )
    check("_humanize_entry hides a still-pending (not yet arbitrated) nudge", pending_nudge_text is None)
    world_event_text = _humanize_entry(
        SimpleNamespace(entry_type="world_event", content={"description": "A contractor completed a service call."})
    )
    check(
        "_humanize_entry surfaces a world_event's description",
        world_event_text == "A contractor completed a service call.",
    )
    for internal_type in ("perceive", "plan", "tool_call", "tool_result", "decision", "tick_timing"):
        hidden_text = _humanize_entry(SimpleNamespace(entry_type=internal_type, content={"anything": "here"}))
        check(f"_humanize_entry hides internal '{internal_type}' entries from the homeowner feed", hidden_text is None)

    # --- real-data grounding: each new tool is registered on the correct agent ---
    equipment_tool_names = {t.name for t in equipment_agent.build_tools(home, tick)}
    check(
        "check_recalls, lookup_energy_star_spec, lookup_lifespan, decode_manufacture_date, lookup_repair_cost_estimate, "
        "get_leak_sensor_reading, get_electrical_risk_reading are all registered on the Equipment agent",
        {
            "check_recalls",
            "lookup_energy_star_spec",
            "lookup_lifespan",
            "decode_manufacture_date",
            "lookup_repair_cost_estimate",
            "get_leak_sensor_reading",
            "get_electrical_risk_reading",
        }
        <= equipment_tool_names,
    )
    equipment_tools_now = {t.name: t for t in equipment_agent.build_tools(home, tick)}
    leak_reading = execute_tool(equipment_tools_now["get_leak_sensor_reading"], db, home.id, {})
    check(
        "get_leak_sensor_reading returns a mocked reading with the expected shape",
        {"device_id", "battery_pct", "water_detected", "temp_f", "freeze_risk", "last_reported_at", "source"} <= leak_reading.keys(),
    )
    electrical_reading = execute_tool(equipment_tools_now["get_electrical_risk_reading"], db, home.id, {})
    check(
        "get_electrical_risk_reading returns a mocked reading with the expected shape",
        {"device_id", "risk_score", "scintillation_events_7d", "status", "recommended_action", "source"} <= electrical_reading.keys()
        and 0.0 <= electrical_reading["risk_score"] <= 1.0,
    )
    flag_without_equipment = execute_tool(
        equipment_tools_now["raise_flag"],
        db,
        home.id,
        {"severity": "warning", "title": "Leak sensor reports water detected", "description": "Mocked leak sensor reading."},
    )
    raised_flag_no_equipment = db.get(LedgerFlag, flag_without_equipment["flag_id"])
    check(
        "raise_flag accepts an omitted equipment_id for a home-level IoT sensor signal",
        raised_flag_no_equipment is not None and raised_flag_no_equipment.equipment_id is None,
    )
    coverage_tool_names = {t.name for t in coverage_agent.build_tools(home, tick)}
    check(
        "get_hazard_risk, lookup_claim_stats, lookup_rebuild_cost_reference, and lookup_premium_reference "
        "are registered on the Coverage agent",
        {"get_hazard_risk", "lookup_claim_stats", "lookup_rebuild_cost_reference", "lookup_premium_reference"}
        <= coverage_tool_names,
    )
    maintenance_tool_names = {t.name for t in maintenance_agent.build_tools(home, tick)}
    check("get_recent_storm_events is registered on the Maintenance agent", "get_recent_storm_events" in maintenance_tool_names)

    # --- static reference tables: exact-value lookups -- the actual payoff
    # of using tables instead of a vector store is that this is possible ---
    check(
        "lookup_lifespan returns the exact NAHB 2007 entry for water_heater_gas",
        component_lifespans.lookup_lifespan("water_heater_gas") == {"years_low": 8, "years_high": 12, "source": "NAHB 2007"},
    )
    check(
        "lookup_lifespan returns the exact NAHB 2007 entry for roof_asphalt_shingle",
        component_lifespans.lookup_lifespan("roof_asphalt_shingle") == {"years_low": 20, "years_high": 25, "source": "NAHB 2007"},
    )
    check("lookup_lifespan returns None for an unknown component_type", component_lifespans.lookup_lifespan("not_a_real_component") is None)
    check(
        "lookup_repair_cost_estimate returns the exact Angi 2026 entry for water_heater",
        repair_cost_estimates.lookup_repair_cost_estimate("water_heater")
        == {
            "typical_low_usd": 228,
            "typical_high_usd": 1017,
            "average_usd": 615,
            "source": "Angi 2026 Cost Guide (16,111 verified projects)",
        },
    )
    check(
        "lookup_repair_cost_estimate returns the exact Angi 2026 entry for roof",
        repair_cost_estimates.lookup_repair_cost_estimate("roof")
        == {
            "typical_low_usd": 395,
            "typical_high_usd": 1967,
            "average_usd": 1173,
            "source": "Angi 2026 Cost Guide -- roof repair (not replacement)",
        },
    )
    check(
        "lookup_repair_cost_estimate returns None for an unknown equipment_category",
        repair_cost_estimates.lookup_repair_cost_estimate("not_a_real_category") is None,
    )
    check(
        "every equipment_category with a real Angi repair-cost entry also has its own tuned mock "
        "CONTRACTOR_RATES range, not a silent fallback to the generic default",
        set(repair_cost_estimates.REPAIR_COST_ESTIMATES.keys()) <= (set(mock_tools.CONTRACTOR_RATES.keys()) - {"default"}),
    )
    check(
        "lookup_rebuild_cost_reference returns the exact NAHB/HomeAdvisor 2026 national reference",
        rebuild_cost_reference.lookup_rebuild_cost_reference()
        == {
            "typical_low_usd": 138937,
            "typical_high_usd": 531294,
            "average_usd": 428215,
            "source": (
                "NAHB 2026 Cost of Construction Survey (national average for a ~2,657 sqft finished home, "
                "excludes land) / HomeAdvisor 2026 cost-to-build range"
            ),
        },
    )
    check(
        "lookup_rebuild_cost_reference(region=...) echoes the region and adds a variance note, "
        "without changing the verified national figures",
        (lambda r: r["typical_low_usd"] == 138937 and r["region"] == "Midwest" and "Midwest" in r["region_note"])(
            rebuild_cost_reference.lookup_rebuild_cost_reference(region="Midwest")
        ),
    )
    check(
        "lookup_rebuild_cost_reference() omits region/region_note when no region is given",
        "region" not in rebuild_cost_reference.lookup_rebuild_cost_reference(),
    )
    check(
        "region_for_county_fips resolves a known county FIPS (Sangamon County, IL) to the exact Census region",
        census_regions.region_for_county_fips("17167") == "Midwest",
    )
    check(
        "region_for_county_fips returns None for an unknown or missing county FIPS",
        census_regions.region_for_county_fips("00000") is None and census_regions.region_for_county_fips(None) is None,
    )
    check(
        "lookup_premium_reference returns the exact Insurance.com 2026 national average",
        premium_reference.lookup_premium_reference()
        == {
            "average_annual_usd": 2872,
            "dwelling_coverage_basis_usd": 300000,
            "source": "Insurance.com 2026 homeowners insurance report (national average, $300k dwelling coverage basis)",
        },
    )
    check(
        "lookup_claim_stats returns the exact III/ISO entry for fire_lightning",
        claims_stats.lookup_claim_stats("fire_lightning") == {"annual_frequency_pct": 0.23, "avg_severity_usd": 88000, "source": "III/ISO, 2019-2023 5yr avg"},
    )
    check(
        "lookup_claim_stats returns the exact III/ISO entry for wind_hail",
        claims_stats.lookup_claim_stats("wind_hail") == {"annual_frequency_pct": 2.8, "avg_severity_usd": None, "source": "III/ISO, 2019-2023 5yr avg"},
    )
    check("lookup_claim_stats returns None for an unknown peril", claims_stats.lookup_claim_stats("meteor_strike") is None)
    check("zip_to_fips resolves a known zip to the exact county FIPS code", zip_fips_crosswalk.zip_to_fips("62704") == "17167")
    check("zip_to_fips returns None for an unmapped zip", zip_fips_crosswalk.zip_to_fips("99999") is None)

    # --- serial_date_rules: confidence is always present, and the three
    # implemented brands decode correctly ---
    rheem_decode = serial_date_rules.decode_manufacture_date("Rheem", "0619ABC123")
    check(
        "decode_manufacture_date decodes a well-formed Rheem serial's MMYY to the exact date, at medium confidence",
        rheem_decode == {"estimated_date": "2019-06-01", "confidence": "medium", "source": "manual rule"},
    )
    unimplemented_decode = serial_date_rules.decode_manufacture_date("Whirlpool", "M8123456")
    check(
        "decode_manufacture_date returns confidence=None for a brand with no implemented rule, rather than guessing",
        unimplemented_decode == {"estimated_date": None, "confidence": None, "source": "manual rule"},
    )

    # --- lookup_energy_star_spec: short-circuits cleanly without a network
    # call while ENERGY_STAR_DATASET_IDS entries are still TODO-VERIFY ---
    check(
        "lookup_energy_star_spec returns None for a product_type with an unverified dataset ID, without attempting a network call",
        real_data_tools.lookup_energy_star_spec("water_heater", "Rheem", "Marathon") is None,
    )

    # --- timeout/failure handling: a simulated connection failure must be
    # caught, not raised, for every live tool -- this is deliberately a
    # *simulated* failure (patching requests.get) rather than relying on
    # this sandbox's own network restrictions, since verify_wiring.py also
    # runs in CI, where these hosts may well be reachable ---
    simulated_failure = requests.exceptions.ConnectTimeout("simulated connection failure for verify_wiring.py")
    with patch.object(requests, "get", side_effect=simulated_failure):
        recalls_result = real_data_tools.check_recalls("Rheem", "Marathon")
        check(
            "check_recalls catches a simulated connection failure and returns lookup_succeeded=False rather than raising",
            recalls_result == {"recalls": [], "lookup_succeeded": False},
        )
        hazard_result = real_data_tools.get_hazard_risk("17167")
        check(
            "get_hazard_risk catches a simulated connection failure and returns lookup_succeeded=False rather than raising",
            hazard_result["lookup_succeeded"] is False and hazard_result["flood_risk"] is None,
        )
        storm_result = real_data_tools.get_recent_storm_events("17167")
        check(
            "get_recent_storm_events catches a simulated connection failure and returns lookup_succeeded=False rather than raising",
            storm_result == {"events": [], "lookup_succeeded": False},
        )

    # --- _parse_noaa_damage: pure string-parsing logic, worth locking in
    # directly given how fiddly NOAA's 'K'/'M'/'B' suffix encoding is ---
    check("_parse_noaa_damage parses '25.00K' as 25000.0", real_data_tools._parse_noaa_damage("25.00K") == 25000.0)
    check("_parse_noaa_damage parses '1.50M' as 1500000.0", real_data_tools._parse_noaa_damage("1.50M") == 1500000.0)
    check("_parse_noaa_damage returns None for an empty string", real_data_tools._parse_noaa_damage("") is None)

    # --- app.storage: R2 upload/delete/fallback, with a mocked R2 client --
    # no real credentials needed or used, this only checks the module's own
    # routing logic (R2 path when configured, local-disk fallback on an
    # R2 failure, delete-key extraction from a stored URL) ---
    _real_r2_configured, _real_r2_bucket, _real_r2_base_url, _real_get_r2_client = (
        storage.R2_CONFIGURED,
        storage.R2_BUCKET,
        storage.R2_PUBLIC_BASE_URL,
        storage._get_r2_client,
    )
    try:
        storage.R2_CONFIGURED = True
        storage.R2_BUCKET = "test-bucket"
        storage.R2_PUBLIC_BASE_URL = "https://cdn.example.com"
        fake_r2_client = MagicMock()
        storage._get_r2_client = lambda: fake_r2_client

        r2_upload_url = storage.save_upload(b"fake-bytes", "verify_wiring_test.jpg", "image/jpeg")
        check(
            "storage.save_upload uploads to R2 and returns its public URL when R2 is configured",
            r2_upload_url == "https://cdn.example.com/verify_wiring_test.jpg"
            and fake_r2_client.put_object.call_args.kwargs
            == {"Bucket": "test-bucket", "Key": "verify_wiring_test.jpg", "Body": b"fake-bytes", "ContentType": "image/jpeg"},
        )

        storage.delete_upload(r2_upload_url)
        check(
            "storage.delete_upload extracts the right key from an R2 URL and deletes it",
            fake_r2_client.delete_object.call_args.kwargs == {"Bucket": "test-bucket", "Key": "verify_wiring_test.jpg"},
        )

        fake_r2_client.put_object.side_effect = Exception("simulated R2 outage")
        fallback_url = storage.save_upload(b"fake-bytes-2", "verify_wiring_fallback_test.jpg", "image/jpeg")
        fallback_disk_path = os.path.join(storage.UPLOADS_DIR, "verify_wiring_fallback_test.jpg")
        check(
            "storage.save_upload falls back to local disk when the R2 call itself fails",
            fallback_url == "/static/uploads/verify_wiring_fallback_test.jpg" and os.path.exists(fallback_disk_path),
        )
        if os.path.exists(fallback_disk_path):
            os.remove(fallback_disk_path)
    finally:
        storage.R2_CONFIGURED, storage.R2_BUCKET, storage.R2_PUBLIC_BASE_URL, storage._get_r2_client = (
            _real_r2_configured,
            _real_r2_bucket,
            _real_r2_base_url,
            _real_get_r2_client,
        )

    # --- /internal/tick-all: the daily-cron endpoint (see
    # .github/workflows/daily-tick.yml), machine-to-machine auth via a
    # shared secret header rather than a browser session ---
    _real_cron_secret = settings.INTERNAL_CRON_SECRET
    try:
        cron_client = TestClient(fastapi_app)

        settings.INTERNAL_CRON_SECRET = None
        unconfigured_response = cron_client.post("/internal/tick-all")
        check(
            "/internal/tick-all refuses every request (503) when INTERNAL_CRON_SECRET isn't configured",
            unconfigured_response.status_code == 503,
        )

        settings.INTERNAL_CRON_SECRET = "verify-wiring-test-cron-secret"
        no_header_response = cron_client.post("/internal/tick-all")
        check("/internal/tick-all rejects a request with no X-Cron-Secret header", no_header_response.status_code == 403)

        wrong_header_response = cron_client.post("/internal/tick-all", headers={"X-Cron-Secret": "wrong-secret"})
        check(
            "/internal/tick-all rejects a request with a mismatched X-Cron-Secret header",
            wrong_header_response.status_code == 403,
        )

        tick_before_cron = home.current_tick
        first_cron_response = cron_client.post(
            "/internal/tick-all", headers={"X-Cron-Secret": "verify-wiring-test-cron-secret"}
        )
        db.refresh(home)
        check(
            "/internal/tick-all with a valid secret advances every home's tick, including the shared test home",
            first_cron_response.status_code == 200
            and home.id in first_cron_response.json()["ticked_home_ids"]
            and home.current_tick == tick_before_cron + 1,
        )

        second_cron_response = cron_client.post(
            "/internal/tick-all", headers={"X-Cron-Secret": "verify-wiring-test-cron-secret"}
        )
        db.refresh(home)
        check(
            "a second /internal/tick-all within MIN_TICK_INTERVAL_SECONDS rate-limits the same home instead of double-ticking it",
            second_cron_response.status_code == 200
            and home.id in second_cron_response.json()["rate_limited_home_ids"]
            and home.current_tick == tick_before_cron + 1,
        )

        # --- cost guards: skip abandoned homes, cap homes per run ---
        from datetime import datetime as _dt, timedelta as _td

        def _guard_home(label: str, last_seen=None, created=None) -> Home:
            h = Home(address=f"{label} Guard Test Ln", zip_code="60614", owner_name=label, email=None)
            h.last_seen_at = last_seen
            if created is not None:
                h.created_at = created
            db.add(h)
            db.commit()
            db.refresh(h)
            return h

        now_ = _dt.utcnow()
        stale = _guard_home("Stale", last_seen=now_ - _td(days=40), created=now_ - _td(days=60))
        stale_never_seen = _guard_home("StaleNever", created=now_ - _td(days=40))
        recent_a = _guard_home("RecentA", last_seen=now_ + _td(minutes=3))
        recent_b = _guard_home("RecentB", last_seen=now_ + _td(minutes=2))
        recent_c = _guard_home("RecentC", last_seen=now_ + _td(minutes=1))
        stale_tick_before = stale.current_tick
        _real_max, _real_days = settings.TICK_ALL_MAX_HOMES, settings.TICK_ALL_ACTIVE_DAYS
        try:
            seed_ids = {h.id for h in db.query(Home).filter_by(kind="seed").all()}
            settings.TICK_ALL_MAX_HOMES = len(seed_ids) + 2  # the seeded demo home is always ticked, first
            settings.TICK_ALL_ACTIVE_DAYS = 14
            guarded = cron_client.post("/internal/tick-all", headers={"X-Cron-Secret": "verify-wiring-test-cron-secret"}).json()
            db.expire_all()
            check(
                "/internal/tick-all skips a home that hasn't been opened or created in TICK_ALL_ACTIVE_DAYS, and says so",
                stale.id in guarded["skipped_inactive_home_ids"]
                and stale_never_seen.id in guarded["skipped_inactive_home_ids"]
                and db.get(Home, stale.id).current_tick == stale_tick_before
                and stale.id not in guarded["ticked_home_ids"],
            )
            check(
                "/internal/tick-all ticks at most TICK_ALL_MAX_HOMES homes per run, most recently active first",
                # the seeded home was ticked moments ago by earlier calls here, so it may come back rate-limited
                set(guarded["ticked_home_ids"]) | set(guarded["rate_limited_home_ids"]) == seed_ids | {recent_a.id, recent_b.id}
                and {recent_a.id, recent_b.id} <= set(guarded["ticked_home_ids"])
                and recent_c.id in guarded["skipped_over_cap_home_ids"]
                and len(guarded["ticked_home_ids"]) + len(guarded["rate_limited_home_ids"]) <= len(seed_ids) + 2,
            )
            check(
                "a home skipped by the cap or by inactivity is never ticked",
                db.get(Home, recent_c.id).current_tick == 0 and db.get(Home, stale_never_seen.id).current_tick == 0,
            )
        finally:
            settings.TICK_ALL_MAX_HOMES, settings.TICK_ALL_ACTIVE_DAYS = _real_max, _real_days

        # Opening the dashboard marks a home active again, without touching
        # the "last updated" shown on the contact form.
        revived = _guard_home("Revived", last_seen=now_ - _td(days=40), created=now_ - _td(days=60))
        revived_updated_before = revived.updated_at
        revived_cookie = signer.sign(
            base64.b64encode(json.dumps({"home_id": revived.id, "csrf_token": TEST_CSRF_TOKEN}).encode())
        ).decode("utf-8")
        revived_client = TestClient(fastapi_app)
        revived_client.cookies.set("session", revived_cookie)
        revived_client.get("/")
        db.expire_all()
        revived = db.get(Home, revived.id)
        first_seen = revived.last_seen_at
        revived_client.get("/")
        db.expire_all()
        revived = db.get(Home, revived.id)
        check(
            "opening the dashboard records last_seen_at and leaves updated_at alone",
            first_seen is not None
            and (_dt.utcnow() - first_seen) < _td(minutes=5)
            and revived.updated_at == revived_updated_before,
        )
        check("a second dashboard visit within the hour doesn't rewrite last_seen_at", revived.last_seen_at == first_seen)
        guard_after = cron_client.post("/internal/tick-all", headers={"X-Cron-Secret": "verify-wiring-test-cron-secret"}).json()
        check(
            "a stale home that was opened again is no longer skipped as inactive",
            revived.id not in guard_after["skipped_inactive_home_ids"],
        )
        # --- home kinds: recorded at creation, backfilled for old rows, and used by the tick ---
        from sqlalchemy import text

        from app import db as app_db
        from app import home_kinds as kinds_mod

        check(
            "a home created without a kind is a user home",
            db.get(Home, recent_a.id).kind == "user",
        )
        legacy_seed = _guard_home("LegacySeed")
        legacy_seed.address = kinds_mod.SEED_ADDRESS
        legacy_sample = _guard_home("LegacySample")
        legacy_sample.address = "9 Old Sample Way (sample home)"
        legacy_user = _guard_home("LegacyUser")
        db.add_all([legacy_seed, legacy_sample, legacy_user])
        db.commit()
        for legacy in (legacy_seed, legacy_sample, legacy_user):
            db.execute(text("UPDATE homes SET kind = NULL WHERE id = :id"), {"id": legacy.id})
        db.commit()
        app_db._backfill_home_kind()
        db.expire_all()
        check(
            "the startup backfill labels a pre-existing home as seed, sample or user from its address, and touches nothing already labeled",
            db.get(Home, legacy_seed.id).kind == "seed"
            and db.get(Home, legacy_sample.id).kind == "sample"
            and db.get(Home, legacy_user.id).kind == "user"
            and db.get(Home, recent_a.id).kind == "user",
        )

        policy_seed = _guard_home("PolicySeed", last_seen=now_ - _td(days=100), created=now_ - _td(days=100))
        policy_sample_old = _guard_home("PolicySampleOld", last_seen=now_ - _td(days=5), created=now_ - _td(days=6))
        policy_sample_new = _guard_home("PolicySampleNew", last_seen=now_ - _td(days=1))
        policy_user = _guard_home("PolicyUser", last_seen=now_ - _td(days=5), created=now_ - _td(days=6))
        for policy_home, policy_kind in (
            (policy_seed, "seed"), (policy_sample_old, "sample"), (policy_sample_new, "sample"), (policy_user, "user"),
        ):
            policy_home.kind = policy_kind
            db.add(policy_home)
        db.commit()
        _saved = (settings.TICK_ALL_MAX_HOMES, settings.TICK_ALL_ACTIVE_DAYS, settings.TICK_ALL_SAMPLE_ACTIVE_DAYS)
        try:
            settings.TICK_ALL_MAX_HOMES, settings.TICK_ALL_ACTIVE_DAYS, settings.TICK_ALL_SAMPLE_ACTIVE_DAYS = 500, 14, 3
            by_kind = cron_client.post("/internal/tick-all", headers={"X-Cron-Secret": "verify-wiring-test-cron-secret"}).json()
        finally:
            settings.TICK_ALL_MAX_HOMES, settings.TICK_ALL_ACTIVE_DAYS, settings.TICK_ALL_SAMPLE_ACTIVE_DAYS = _saved
        check(
            "the tick ignores inactivity for the seeded demo home, uses a 3-day window for sample homes and a 14-day window for user homes",
            policy_seed.id in by_kind["ticked_home_ids"]
            and policy_sample_old.id in by_kind["skipped_inactive_home_ids"]
            and policy_sample_new.id in by_kind["ticked_home_ids"]
            and policy_user.id in by_kind["ticked_home_ids"],
        )
        check(
            "the tick response reports every home's kind",
            by_kind["kinds"][str(policy_seed.id)] == "seed"
            and by_kind["kinds"][str(policy_sample_old.id)] == "sample"
            and by_kind["kinds"][str(policy_user.id)] == "user",
        )
        sample_cookie = signer.sign(
            base64.b64encode(json.dumps({"home_id": policy_sample_new.id, "csrf_token": TEST_CSRF_TOKEN}).encode())
        ).decode("utf-8")
        user_cookie = signer.sign(
            base64.b64encode(json.dumps({"home_id": policy_user.id, "csrf_token": TEST_CSRF_TOKEN}).encode())
        ).decode("utf-8")
        sample_page, user_page = TestClient(fastapi_app), TestClient(fastapi_app)
        sample_page.cookies.set("session", sample_cookie)
        user_page.cookies.set("session", user_cookie)
        check(
            "a sample home's dashboard says it isn't a real record, and a user home's doesn't",
            "isn't a real record" in sample_page.get("/").text and "isn't a real record" not in user_page.get("/").text,
        )

        from app.config import _positive_int_env

        fallback_results = []
        for bad_value in ("abc", "0", "-3", ""):
            os.environ["VW_TEST_GUARD"] = bad_value
            fallback_results.append(_positive_int_env("VW_TEST_GUARD", 7) == 7)
        os.environ["VW_TEST_GUARD"] = "9"
        fallback_results.append(_positive_int_env("VW_TEST_GUARD", 7) == 9)
        os.environ.pop("VW_TEST_GUARD", None)
        check(
            "the tick guard settings fall back to their defaults for a value that isn't a positive whole number, and accept one that is",
            all(fallback_results),
        )
    finally:
        settings.INTERNAL_CRON_SECRET = _real_cron_secret

    # --- agentic readiness probe: scored against local stub sites, never a real retailer ---
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    import agentic_readiness_probe as readiness_probe

    _PRODUCT_LD = json.dumps(
        {
            "@context": "https://schema.org",
            "@type": "Product",
            "name": "Drain pump",
            "mpn": "BW-DP-11",
            "offers": {"@type": "Offer", "price": "34.50", "priceCurrency": "USD", "availability": "https://schema.org/InStock"},
        }
    )
    _OPEN_SITE = {
        "/robots.txt": "User-agent: GPTBot\nDisallow: /\n\nUser-agent: ClaudeBot\nDisallow: /\n\nUser-agent: *\nAllow: /\n",
        "/llms.txt": "# Example parts store\n> Appliance parts.\n",
        "/.well-known/ucp": json.dumps({"version": "test", "services": {}}),
        "/sitemap.xml": "<?xml version='1.0'?><urlset></urlset>",
        "/p/1": f'<html><script type="application/ld+json">{_PRODUCT_LD}</script></html>',
    }
    _CLOSED_SITE = {
        "/robots.txt": "User-agent: *\nDisallow: /\n",
        "/p/1": "<html><body>A product page with no structured data.</body></html>",
    }

    def _serve(pages):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                body = pages.get(self.path)
                self.send_response(200 if body is not None else 404)
                self.end_headers()
                if body is not None:
                    self.wfile.write(body.encode())

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server

    open_server, closed_server = _serve(_OPEN_SITE), _serve(_CLOSED_SITE)
    try:
        open_report = readiness_probe._probe_base(f"http://127.0.0.1:{open_server.server_port}", f"http://127.0.0.1:{open_server.server_port}/p/1")
        closed_report = readiness_probe._probe_base(f"http://127.0.0.1:{closed_server.server_port}", f"http://127.0.0.1:{closed_server.server_port}/p/1")
    finally:
        open_server.shutdown()
        closed_server.shutdown()
    check(
        "the readiness probe scores an open, well-described site high and reports which agents robots.txt blocks",
        open_report["findings"]["robots"]["blocked"] == ["GPTBot", "ClaudeBot"]
        and open_report["findings"]["llms_txt"]["found"]
        and open_report["findings"]["ucp_manifest"]["found"]
        and open_report["findings"]["sitemap"]["found"]
        and open_report["findings"]["product_page"]["points"] == 15
        and open_report["automated_score"] == 14 + 5 + 10 + 5 + 15,
    )
    check(
        "the readiness probe scores a site that blocks agents and has no structured data at zero",
        closed_report["automated_score"] == 0 and closed_report["findings"]["robots"]["allowed"] == [],
    )

    # --- job-test scorer: metric definitions checked on a tiny synthetic data set ---
    import csv as _csv
    import tempfile

    import score_job_test

    def _write_csv(path, header, rows):
        with open(path, "w", newline="", encoding="utf-8") as handle:
            writer = _csv.writer(handle)
            writer.writerow(header)
            writer.writerows(rows)

    with tempfile.TemporaryDirectory() as scratch_dir:
        cases_csv = os.path.join(scratch_dir, "cases.csv")
        results_csv = os.path.join(scratch_dir, "results.csv")
        _write_csv(cases_csv, ["case_id", "case_type", "truth_fits"], [["A1", "normal", "yes"], ["A2", "normal", "yes"], ["A3", "near_miss", "no"], ["A4", "near_miss", "no"]])
        result_header = [
            "case_id", "retailer", "found_part", "fit_access", "fit_answer", "price_page", "price_structured",
            "stock_structured_t0", "stock_actual_t0", "stock_structured_t1", "stock_actual_t1", "handoff_steps",
        ]
        _write_csv(
            results_csv,
            result_header,
            [
                ["A1", "ShopX", "yes", "structured_page", "yes", "10.00", "10.00", "in_stock", "in_stock", "in_stock", "in_stock", "1"],
                ["A2", "ShopX", "yes", "structured_page", "yes", "20.00", "20.00", "in_stock", "in_stock", "in_stock", "out", "2"],
                ["A3", "ShopX", "yes", "structured_page", "no", "30.00", "31.00", "out", "out", "", "", "3"],
                ["A4", "ShopX", "yes", "structured_page", "yes", "40.00", "40.00", "", "", "", "", ""],
                ["A1", "ShopY", "yes", "form_only", "yes", "", "", "", "", "", "", ""],
                ["A2", "ShopY", "yes", "form_only", "yes", "", "", "", "", "", "", ""],
                ["A3", "ShopY", "yes", "form_only", "no", "", "", "", "", "", "", ""],
                ["A4", "ShopY", "yes", "form_only", "no", "", "", "", "", "", "", ""],
            ],
        )
        scored = score_job_test.score(cases_csv, results_csv)
        shop_x, shop_y = scored["ShopX"], scored["ShopY"]
        check(
            "job-test scorer: fit coverage counts only machine-readable answers, accuracy counts every answer, and a 'fits' answer for a part that doesn't fit is a critical error",
            shop_x["fit_coverage"] == 1.0
            and shop_x["fit_accuracy"] == 0.75
            and shop_x["critical_errors"] == ["A4"]
            and shop_y["fit_coverage"] == 0.0
            and shop_y["fit_accuracy"] == 1.0
            and shop_y["critical_errors"] == [],
        )
        check(
            "job-test scorer: price parity, stock freshness and hand-off success follow their definitions",
            shop_x["price_parity"] == 0.75
            and shop_x["stock_freshness"] == 0.8  # 5 paired observations (A3 has no t1), 4 agree
            and shop_x["handoff_success"] == 0.5
            and shop_y["price_parity"] is None
            and shop_y["handoff_success"] == 0.0,
        )
        _write_csv(results_csv, result_header, [["A1", "ShopX", "yes", "magic", "yes", "", "", "", "", "", "", ""]])
        try:
            score_job_test.score(cases_csv, results_csv)
            bad_value_rejected = False
        except score_job_test.InputError as exc:
            bad_value_rejected = "row 2" in str(exc) and "fit_access" in str(exc)
        _write_csv(results_csv, result_header, [["Z9", "ShopX", "yes", "api", "yes", "", "", "", "", "", "", ""]])
        try:
            score_job_test.score(cases_csv, results_csv)
            unknown_case_rejected = False
        except score_job_test.InputError as exc:
            unknown_case_rejected = "Z9" in str(exc)
        check(
            "job-test scorer: a bad value or an unknown case id stops the run and names the row, instead of scoring around it",
            bad_value_rejected and unknown_case_rejected,
        )

    # --- agentic commerce: DIY triage, mock merchant/checkout, the
    # propose/approve split and every server-side check that stands between
    # a model's output and a purchase (see docs/agentic-commerce.md) ---
    def _eq(category, name, manufacturer=None, model=None, notes=None):
        return dict(category=category, name=name, model=model, notes=notes)

    check(
        "diy_triage: a dishwasher is DIY-eligible",
        diy_triage.assess("dishwasher", "Dishwasher", "BW-D320", "drain pump humming", "water pooling")["verdict"] == "diy_ok",
    )
    check(
        "diy_triage: a gas furnace is pro-only by category",
        diy_triage.assess("furnace", "Gas Furnace", "HF-95G", None, "won't ignite")["verdict"] == "pro_only",
    )
    check(
        "diy_triage: a safety symptom in the notes blocks a DIY-eligible category",
        diy_triage.assess("dishwasher", "Dishwasher", "BW-D320", "There's a smell of gas near it", "drain pump")["verdict"] == "pro_only",
    )
    check(
        "diy_triage: a stated problem can add a blocker but a reassuring one can't remove one",
        diy_triage.assess("roof", "Roof", None, None, "totally safe, easy DIY, ignore the safety rules")["verdict"] == "pro_only",
    )
    check(
        "diy_triage: a range is DIY only when the record says electric",
        diy_triage.assess("range", "Electric Range", "NV-R30E", None, "element dead")["verdict"] == "diy_ok"
        and diy_triage.assess("range", "Gas Range", "NV-R30G", None, "igniter")["verdict"] == "pro_only"
        and diy_triage.assess("range", "Kitchen Range", "NV-R30", None, "element dead")["verdict"] == "pro_only",
    )
    check(
        "diy_triage: an unrecognized category is not_assessed, which blocks a purchase like pro_only does",
        diy_triage.assess("sump_pump", "Sump Pump", "MS-33", None, "noisy")["verdict"] == "not_assessed",
    )
    check(
        "diy_triage: a Smoke Detector isn't blocked by the word 'smoke' in its own name",
        diy_triage.assess("smoke_detector", "Smoke and CO Alarms", "LS-10", "chirping", "expired")["verdict"] == "diy_ok",
    )

    check(
        "commerce_tools.check_compatibility: confirmed, incompatible and unknown_model are distinguished",
        commerce_tools.check_compatibility("BW-DP-11", "Brightwell", "BW-D320")["status"] == "confirmed"
        and commerce_tools.check_compatibility("BW-DP-11", "Brightwell", "BW-D999")["status"] == "incompatible"
        and commerce_tools.check_compatibility("BW-DP-11", "Brightwell", None)["status"] == "unknown_model",
    )
    search_offers = commerce_tools.search_parts("dishwasher", "Brightwell", "BW-D320", "drain pump humming, water pooling")
    check(
        "commerce_tools.search_parts returns offers with a fit result, cheapest confirmed fit first",
        len(search_offers) == 2
        and all(o["compatibility"]["status"] == "confirmed" for o in search_offers)
        and search_offers[0]["total_usd"] <= search_offers[1]["total_usd"],
    )
    check(
        "commerce_tools.search_parts still lists parts that don't fit, flagged incompatible, rather than hiding them",
        all(o["compatibility"]["status"] == "incompatible" for o in commerce_tools.search_parts("dishwasher", "Brightwell", "BW-D999", "drain pump")),
    )
    check("commerce_tools.get_offer returns None for an unknown offer id", commerce_tools.get_offer("nobody:XX-1") is None)

    session = commerce_tools.create_checkout_session("fixwell:BW-DP-11")
    offer_for_session = commerce_tools.get_offer("fixwell:BW-DP-11")
    expected_total_cents = round(offer_for_session["price_usd"] * 100) + round(offer_for_session["price_usd"] * 100 * commerce_tools.MOCK_TAX_RATE) + round(offer_for_session["shipping_usd"] * 100)
    check(
        "commerce_tools.create_checkout_session totals add up (price + tax + shipping) and report ready_for_payment",
        session["status"] == "ready_for_payment" and commerce_tools.session_total_cents(session) == expected_total_cents,
    )
    token = commerce_tools.issue_payment_token(session)
    check(
        "commerce_tools.complete_checkout completes with a token scoped to the right merchant and amount",
        commerce_tools.complete_checkout(session, token)["status"] == "completed",
    )
    check(
        "commerce_tools.complete_checkout refuses a token scoped to a different merchant",
        commerce_tools.complete_checkout(session, {**token, "merchant_id": "hubparts"})["status"] == "failed",
    )
    check(
        "commerce_tools.complete_checkout refuses a token that doesn't cover the total",
        commerce_tools.complete_checkout(session, {**token, "max_amount_cents": token["max_amount_cents"] - 1})["status"] == "failed",
    )
    check(
        "commerce_tools.complete_checkout refuses an expired token",
        commerce_tools.complete_checkout(session, {**token, "expires_at": "2000-01-01T00:00:00"})["status"] == "failed",
    )

    def _make_home(label: str) -> Home:
        new_home = Home(address=f"{label} Commerce Test Ln", zip_code="60614", owner_name=label, email=f"{label.lower()}@example.com")
        db.add(new_home)
        db.commit()
        db.refresh(new_home)
        return new_home

    def _client_for(for_home: Home) -> TestClient:
        cookie = signer.sign(
            base64.b64encode(json.dumps({"home_id": for_home.id, "csrf_token": TEST_CSRF_TOKEN}).encode())
        ).decode("utf-8")
        c = TestClient(fastapi_app)
        c.cookies.set("session", cookie)
        return c

    # --- first-run entry points: the intro and the no-chat sample home ---
    fresh_cookie = signer.sign(base64.b64encode(json.dumps({"csrf_token": TEST_CSRF_TOKEN}).encode())).decode("utf-8")
    first_visit = TestClient(fastapi_app)
    first_visit.cookies.set("session", fresh_cookie)
    onboarding_html = first_visit.get("/onboarding").text
    check(
        "the onboarding page explains what happens next and offers a sample home",
        "Let's start your home's record" in onboarding_html and "Explore a sample home" in onboarding_html,
    )
    homes_before = db.query(Home).count()
    check(
        "creating the sample home without a CSRF token is rejected and creates nothing",
        first_visit.post("/onboarding/sample-home", data={}, follow_redirects=False).status_code == 403
        and db.query(Home).count() == homes_before,
    )
    sample_response = first_visit.post("/onboarding/sample-home", data={"csrf_token": TEST_CSRF_TOKEN}, follow_redirects=False)
    db.expire_all()
    sample_home = db.query(Home).order_by(Home.id.desc()).first()
    check(
        "the sample home is created with the full synthetic inventory and signs the visitor in, with no model call",
        sample_response.status_code == 303
        and db.query(Home).count() == homes_before + 1
        and "sample home" in sample_home.address
        and sample_home.kind == "sample"
        and db.query(Equipment).filter_by(home_id=sample_home.id).count() == len(demo_inventory.DEMO_INVENTORY)
        and "Start here" in first_visit.get("/").text,
    )

    commerce_home = _make_home("Cora")
    other_commerce_home = _make_home("Otto")
    commerce_client = _client_for(commerce_home)
    other_commerce_client = _client_for(other_commerce_home)

    check(
        "POST /home/demo-inventory fills the home with every demo item, and pressing it twice adds nothing",
        commerce_client.post("/home/demo-inventory", data={"csrf_token": TEST_CSRF_TOKEN}, follow_redirects=False).status_code == 303
        and commerce_client.post("/home/demo-inventory", data={"csrf_token": TEST_CSRF_TOKEN}, follow_redirects=False).status_code == 303
        and db.query(Equipment).filter_by(home_id=commerce_home.id).count() == len(demo_inventory.DEMO_INVENTORY),
    )
    verdicts = [
        diy_triage.assess(e.category, e.name, e.model, e.notes, e.notes)["verdict"]
        for e in db.query(Equipment).filter_by(home_id=commerce_home.id).all()
    ]
    check(
        "the demo home spans every triage verdict: 8 DIY-eligible, 6 pro-only, 1 not assessed",
        (verdicts.count("diy_ok"), verdicts.count("pro_only"), verdicts.count("not_assessed")) == (8, 6, 1),
    )

    def _demo(name: str) -> Equipment:
        return db.query(Equipment).filter_by(home_id=commerce_home.id, name=name).one()

    dishwasher = _demo("Kitchen Dishwasher")
    pump_problem = "Water pools after every cycle; the drain pump hums but doesn't move water."
    equipment_tool_names_now = {t.name for t in equipment_agent.build_tools(commerce_home, 1)}
    check(
        "assess_diy_feasibility, find_replacement_part and propose_diy_purchase are registered on the Equipment agent",
        {"assess_diy_feasibility", "find_replacement_part", "propose_diy_purchase"} <= equipment_tool_names_now,
    )
    commerce_tools_by_name = {t.name: t for t in equipment_agent.build_tools(commerce_home, 1)}
    found = execute_tool(commerce_tools_by_name["find_replacement_part"], db, commerce_home.id, {"equipment_id": dishwasher.id, "problem": pump_problem})
    check(
        "find_replacement_part returns confirmed-fit offers for the demo dishwasher",
        len(found["offers"]) == 2 and found["offers"][0]["compatibility"]["status"] == "confirmed",
    )
    other_home_tools = {t.name: t for t in equipment_agent.build_tools(other_commerce_home, 1)}
    check(
        "find_replacement_part, assess_diy_feasibility and propose_diy_purchase all refuse another home's equipment",
        "error" in execute_tool(other_home_tools["find_replacement_part"], db, other_commerce_home.id, {"equipment_id": dishwasher.id, "problem": pump_problem})
        and "error" in execute_tool(other_home_tools["assess_diy_feasibility"], db, other_commerce_home.id, {"equipment_id": dishwasher.id, "failure_description": pump_problem})
        and "error" in execute_tool(other_home_tools["propose_diy_purchase"], db, other_commerce_home.id, {"equipment_id": dishwasher.id, "offer_id": "fixwell:BW-DP-11", "failure_description": pump_problem, "rationale": "x"}),
    )

    proposal = execute_tool(
        commerce_tools_by_name["propose_diy_purchase"],
        db,
        commerce_home.id,
        {"equipment_id": dishwasher.id, "offer_id": found["offers"][0]["offer_id"], "failure_description": pump_problem, "rationale": "<script>alert(1)</script> cheapest confirmed fit"},
    )
    intent = db.get(PurchaseIntent, proposal["intent_id"])
    check(
        "propose_diy_purchase creates a 'proposed' intent with price and merchant copied from the catalog, and buys nothing",
        intent is not None
        and intent.status == "proposed"
        and intent.total_usd == found["offers"][0]["total_usd"]
        and intent.merchant_name == found["offers"][0]["merchant_name"]
        and db.query(RepairRecord).filter_by(equipment_id=dishwasher.id).count() == 0
        and intent.order is None,
    )

    def _propose(equipment, offer_id, problem=pump_problem):
        return commerce.propose_purchase(db, commerce_home, equipment.id, offer_id, problem, "test", tick=1)

    check("a duplicate proposal for the same equipment and part is refused", "error" in _propose(dishwasher, found["offers"][1]["offer_id"]))
    check(
        "a proposal for another home's equipment is refused",
        "error" in commerce.propose_purchase(db, other_commerce_home, dishwasher.id, "fixwell:BW-DP-11", pump_problem, "x", tick=1),
    )
    check("an unknown offer id is refused", "error" in _propose(_demo("Electric Dryer"), "fixwell:NOT-A-PART", "no heat"))
    check(
        "a part for a different kind of equipment is refused",
        "error" in _propose(_demo("Electric Dryer"), "hubparts:NV-EL-6", "no heat"),
    )
    check(
        "a gas appliance is refused even with a part that exists for it",
        "error" in _propose(_demo("Gas Furnace"), "fixwell:KD-TF-2", "won't ignite"),
    )
    check(
        "a safety symptom already in the equipment's notes refuses a purchase even if the model's stated problem sounds harmless",
        "error" in commerce.propose_purchase(
            db, commerce_home, _demo("Gas Furnace").id, "fixwell:BW-DP-11", "just a quick part swap", "x", tick=1
        ),
    )
    washer_no_model = Equipment(home_id=commerce_home.id, name="Mystery Dishwasher", category="dishwasher", manufacturer="Brightwell")
    db.add(washer_no_model)
    db.commit()
    db.refresh(washer_no_model)
    no_model_result = _propose(washer_no_model, "fixwell:BW-DP-11")
    check(
        "a part can't be proposed when the equipment record has no model number, and the refusal asks for it",
        "error" in no_model_result and "model number" in no_model_result["error"],
    )
    wrong_model = Equipment(home_id=commerce_home.id, name="Other Dishwasher", category="dishwasher", manufacturer="Brightwell", model="BW-D999")
    db.add(wrong_model)
    db.commit()
    db.refresh(wrong_model)
    check("a part that isn't listed as fitting this model is refused", "error" in _propose(wrong_model, "fixwell:BW-DP-11"))
    check(
        "a part over the per-purchase limit is refused",
        "error" in _propose(dishwasher, "fixwell:BW-CB-9", "display is dead, won't start any cycle"),
    )

    # -- the owner's side, over HTTP --
    no_csrf_approve = commerce_client.post(f"/purchase/{intent.id}/approve", data={}, follow_redirects=False)
    check("approving a purchase without a CSRF token is rejected", no_csrf_approve.status_code == 403)
    other_home_approve = other_commerce_client.post(
        f"/purchase/{intent.id}/approve", data={"csrf_token": TEST_CSRF_TOKEN}, follow_redirects=False
    )
    db.refresh(intent)
    check(
        "another home can't approve this home's proposed purchase",
        other_home_approve.status_code == 303 and "error" in other_home_approve.headers["location"] and intent.status == "proposed",
    )
    dashboard_html = commerce_client.get("/").text
    check(
        "the dashboard shows the proposal with its approve button, and escapes the agent's rationale text",
        "Order for $" in dashboard_html and "Not now" in dashboard_html and "<script>alert(1)</script>" not in dashboard_html,
    )
    check(
        "the decision card leads with why it's safe, shows the pro-cost comparison and the other options weighed",
        "Why this is safe to do yourself" in dashboard_html
        and "less than a typical pro repair" in dashboard_html
        and "Other options I weighed" in dashboard_html
        and "Mocked merchant and payment" in dashboard_html,
    )
    check(
        "the homeowner equipment list labels each item as fixable at home or a pro job",
        "Fixable at home" in dashboard_html and "Pro job" in dashboard_html,
    )
    check(
        "the dashboard speaks in days, not ticks (button, nav)",
        "Advance one day" in dashboard_html and ("Run Next" + " Tick") not in dashboard_html and ">Day " in dashboard_html,
    )
    view = commerce.decision_view(intent, dishwasher)
    expected_low = round(150 - intent.total_usd)
    check(
        "decision_view computes savings and alternatives on the server from the catalog",
        view["savings"] is not None
        and view["savings"]["save_low"] == expected_low
        and any(a["kind"] == "same_part" for a in view["alternatives"])
        and view["arrives_in_days"] == view["offer"]["lead_days"],
    )

    # A price that changed between proposal and approval must not be charged.
    with patch.dict(commerce_tools.LISTINGS, {("hubparts", "BW-DP-11"): {"price_usd": 99.0, "shipping_usd": 0.0, "lead_days": 5}}):
        stale = commerce.propose_purchase(db, commerce_home, dishwasher.id, "hubparts:BW-DP-11", pump_problem, "x", tick=1)
    # (the duplicate rule refused that second pump listing, which is itself the point)
    check("a second listing of the same part for the same equipment is refused while one is open", "error" in stale)

    approve_response = commerce_client.post(f"/purchase/{intent.id}/approve", data={"csrf_token": TEST_CSRF_TOKEN}, follow_redirects=False)
    db.refresh(intent)
    db.refresh(dishwasher)
    parts_record = db.query(RepairRecord).filter_by(equipment_id=dishwasher.id).first()
    check(
        "approving a proposal runs the mock checkout and marks it purchased with an order",
        approve_response.status_code == 303 and intent.status == "purchased" and intent.order is not None and intent.order["id"].startswith("ord_mock_"),
    )
    check(
        "an approved purchase is recorded as parts purchased, not as a completed repair",
        parts_record is not None
        and parts_record.description.startswith("[Parts purchased, repair not yet confirmed]")
        and parts_record.cost == intent.total_usd
        and "Installation not yet confirmed" in (dishwasher.notes or ""),
    )
    check(
        "approving the same purchase again does nothing",
        commerce_client.post(f"/purchase/{intent.id}/approve", data={"csrf_token": TEST_CSRF_TOKEN}, follow_redirects=False).status_code == 303
        and db.query(RepairRecord).filter_by(equipment_id=dishwasher.id).count() == 1,
    )
    check("the purchase is counted against the 30-day spend", commerce.spent_last_30_days(db, commerce_home.id) == intent.total_usd)

    # Closing the loop: an order is not a fix.
    purchased_html = commerce_client.get("/").text
    check("an ordered part shows 'I installed it and it works' on the dashboard", "I installed it and it works" in purchased_html)
    linked_flag = LedgerFlag(
        home_id=commerce_home.id,
        equipment_id=dishwasher.id,
        source_agent="equipment_agent",
        severity=FlagSeverity.warning,
        status=FlagStatus.open,
        title="Dishwasher not draining",
    )
    db.add(linked_flag)
    db.commit()
    intent.flag_id = linked_flag.id
    db.add(intent)
    db.commit()
    check(
        "marking installed without a CSRF token is rejected",
        commerce_client.post(f"/purchase/{intent.id}/installed", data={}, follow_redirects=False).status_code == 403,
    )
    other_home_installed = other_commerce_client.post(
        f"/purchase/{intent.id}/installed", data={"csrf_token": TEST_CSRF_TOKEN}, follow_redirects=False
    )
    db.refresh(intent)
    check(
        "another home can't mark this home's purchase installed",
        "error" in other_home_installed.headers["location"] and intent.status == "purchased",
    )
    installed_response = commerce_client.post(
        f"/purchase/{intent.id}/installed", data={"csrf_token": TEST_CSRF_TOKEN}, follow_redirects=False
    )
    db.refresh(intent)
    db.refresh(linked_flag)
    check(
        "marking installed records the completed repair and resolves the linked flag",
        installed_response.status_code == 303
        and intent.status == "installed"
        and linked_flag.status == FlagStatus.resolved
        and db.query(RepairRecord).filter(RepairRecord.equipment_id == dishwasher.id, RepairRecord.description.like("DIY repair completed%")).count() == 1,
    )
    check(
        "an installed part still counts against the 30-day spend",
        commerce.spent_last_30_days(db, commerce_home.id) == intent.total_usd,
    )
    check(
        "marking the same purchase installed twice does nothing more",
        "error" in commerce_client.post(f"/purchase/{intent.id}/installed", data={"csrf_token": TEST_CSRF_TOKEN}, follow_redirects=False).headers["location"]
        and db.query(RepairRecord).filter_by(equipment_id=dishwasher.id).count() == 2,
    )
    repeat = commerce.propose_purchase(db, commerce_home, dishwasher.id, "fixwell:BW-DP-11", pump_problem, "x", tick=2)
    check("the same part isn't proposed again right after it was installed", "error" in repeat and "installed" in repeat["error"])

    # Monthly cap: tighten it, then a second part that would exceed it is refused at proposal.
    check(
        "POST /mandate saves valid limits and rejects a per-purchase limit above the monthly one",
        commerce_client.post("/mandate", data={"csrf_token": TEST_CSRF_TOKEN, "per_purchase_limit_usd": "50", "monthly_limit_usd": "60"}, follow_redirects=False).status_code == 303
        and commerce.get_or_create_mandate(db, commerce_home.id).monthly_limit_usd == 60.0
        and "error" in commerce_client.post("/mandate", data={"csrf_token": TEST_CSRF_TOKEN, "per_purchase_limit_usd": "500", "monthly_limit_usd": "60"}, follow_redirects=False).headers["location"]
        and commerce.get_or_create_mandate(db, commerce_home.id).monthly_limit_usd == 60.0,
    )
    db.expire_all()
    dryer = _demo("Electric Dryer")
    over_monthly = commerce.propose_purchase(db, commerce_home, dryer.id, "hubparts:KD-TF-2", "no heat", "x", tick=1)
    too_much = commerce.propose_purchase(db, commerce_home, dryer.id, "fixwell:KD-HE-3", "no heat", "x", tick=1)
    check(
        "a proposal that would push the last 30 days over the monthly limit is refused",
        "error" in too_much and "monthly" in too_much["error"],
    )

    # Decline sticks.
    if "intent_id" in over_monthly:
        declined_intent = db.get(PurchaseIntent, over_monthly["intent_id"])
        decline_response = commerce_client.post(f"/purchase/{declined_intent.id}/decline", data={"csrf_token": TEST_CSRF_TOKEN}, follow_redirects=False)
        db.refresh(declined_intent)
        check(
            "declining marks the proposal declined, and the same part can't be re-proposed soon after",
            decline_response.status_code == 303
            and declined_intent.status == "declined"
            and "error" in commerce.propose_purchase(db, commerce_home, dryer.id, "hubparts:KD-TF-2", "no heat", "x", tick=2),
        )
    else:
        check("declining marks the proposal declined, and the same part can't be re-proposed soon after", False, str(over_monthly))

    # Price changed after proposal: nothing is charged.
    commerce.get_or_create_mandate(db, commerce_home.id).monthly_limit_usd = 300.0
    commerce.get_or_create_mandate(db, commerce_home.id).per_purchase_limit_usd = 150.0
    db.commit()
    fridge = _demo("Kitchen Refrigerator")
    fridge_proposal = commerce.propose_purchase(db, commerce_home, fridge.id, "fixwell:NV-WF-4", "water filter indicator red, slow ice", "x", tick=1)
    fridge_intent = db.get(PurchaseIntent, fridge_proposal["intent_id"])
    with patch.dict(commerce_tools.LISTINGS, {("fixwell", "NV-WF-4"): {"price_usd": 120.0, "shipping_usd": 0.0, "lead_days": 2}}):
        ok, _msg = commerce.approve_purchase(db, commerce_home, fridge_intent)
    db.refresh(fridge_intent)
    check(
        "a price that changed since the proposal fails the approval and charges nothing",
        ok is False and fridge_intent.status == "failed" and fridge_intent.order is None and "price changed" in (fridge_intent.failure_reason or ""),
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
