from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from app import home_kinds
from app.db import SessionLocal, init_db
from app.models import (
    AgentLogEntry,
    ConfidenceLevel,
    Equipment,
    FlagSeverity,
    FlagStatus,
    Home,
    InsurancePolicy,
    LedgerFlag,
    RepairRecord,
)
from app.tools import mock_tools

# Per product review: there's no cron/scheduler driving ticks yet (a tick
# only advances when someone clicks "Advance one day"), but the intended
# production cadence is 1 tick = 1 day. At that cadence, 2 ticks means a
# flag escalates to urgent after 2 days unresolved. Revisit this number if
# the real cadence ends up being something other than daily.
STALE_AFTER_TICKS = 2

DEMO_ADDRESS = home_kinds.SEED_ADDRESS
DEMO_ZIP = "62704"
DEMO_OWNER = "Jordan Ellis"


def seed() -> None:
    """Seeds the single demo home: an 11-year-old Rheem Marathon water
    heater (12-year expected life) with no service record in years."""
    db = SessionLocal()
    try:
        if db.query(Home).first() is not None:
            return

        home = Home(address=DEMO_ADDRESS, zip_code=DEMO_ZIP, owner_name=DEMO_OWNER, current_tick=0, kind=home_kinds.SEED)
        db.add(home)
        db.flush()

        install_date = datetime.utcnow() - timedelta(days=365 * 11)
        equipment = Equipment(
            home_id=home.id,
            name="Basement Water Heater",
            category="water_heater",
            manufacturer="Rheem",
            model="Marathon",
            install_date=install_date,
            expected_lifespan_years=12,
            confidence=ConfidenceLevel.reported,
            notes="No service record on file in several years.",
        )
        db.add(equipment)

        # Deliberately undersized vs. a realistic rebuild cost, and with no
        # equipment-breakdown rider despite an aging water heater on file --
        # gives the Coverage agent a real gap to find.
        policy = InsurancePolicy(
            home_id=home.id,
            carrier="Meridian Mutual",
            policy_number="HO-3-DEMO-001",
            dwelling_coverage=180000.0,
            personal_property_coverage=90000.0,
            liability_coverage=100000.0,
            deductible=1000.0,
            riders=[],
            premium_annual=1400.0,
        )
        db.add(policy)
        db.commit()
    finally:
        db.close()


def _narrative_target_equipment(db: Session, home: Home) -> Optional[Equipment]:
    """Picks the equipment the scripted narrative below centers on. Prefers
    a water heater (the original demo scenario) but falls back to whatever
    the homeowner actually entered during onboarding, so the story still
    plays out for any home regardless of what equipment they described."""
    equipment = db.query(Equipment).filter_by(home_id=home.id, category="water_heater").first()
    if equipment is None:
        equipment = db.query(Equipment).filter_by(home_id=home.id).order_by(Equipment.id).first()
    return equipment


def _log_world_event(db: Session, home: Home, tick: int, entry_type: str, content: dict) -> None:
    db.add(AgentLogEntry(home_id=home.id, agent_name="system", tick=tick, entry_type=entry_type, content=content))


def _tick2_photo_report(db: Session, home: Home, tick: int) -> None:
    equipment = _narrative_target_equipment(db, home)
    if equipment is None:
        return

    equipment.notes = (equipment.notes or "") + (
        f"\n[Tick {tick}] Homeowner-submitted photo report: visible corrosion at the tank base."
    )
    db.add(equipment)
    _log_world_event(
        db,
        home,
        tick,
        "world_event",
        {
            "event": "homeowner_photo_report",
            "description": f"Homeowner submitted a photo showing visible corrosion on the {equipment.name}.",
            "equipment_id": equipment.id,
            "confidence": "reported",
        },
    )


def _tick3_service_call(db: Session, home: Home, tick: int) -> None:
    equipment = _narrative_target_equipment(db, home)
    if equipment is None:
        return

    quotes = mock_tools.get_contractor_quotes(equipment.category, home.zip_code)
    chosen = quotes[0]
    db.add(
        RepairRecord(
            equipment_id=equipment.id,
            date=datetime.utcnow(),
            description=f"Service call: inspected and repaired {equipment.name} following the reported issue.",
            cost=chosen["quote_low"],
            contractor=chosen["contractor"],
        )
    )
    _log_world_event(
        db,
        home,
        tick,
        "world_event",
        {
            "event": "service_call",
            "description": f"{chosen['contractor']} completed a service call on the {equipment.name}.",
            "equipment_id": equipment.id,
            "cost": chosen["quote_low"],
        },
    )


def _tick4_valuation_impact(db: Session, home: Home, tick: int) -> None:
    equipment = _narrative_target_equipment(db, home)
    recent_work = f"Recent service on the {equipment.name} resolved a deferred-maintenance issue." if equipment else None
    valuation = mock_tools.get_home_valuation_estimate(home.zip_code, recent_work=recent_work)
    home.estimated_value = valuation["estimated_market_value"]
    home.last_valuation_note = valuation["note"]
    db.add(home)
    _log_world_event(db, home, tick, "valuation_event", valuation)


def _tick5_insurance_event(db: Session, home: Home, tick: int) -> None:
    policy = db.query(InsurancePolicy).filter_by(home_id=home.id).first()
    equipment = _narrative_target_equipment(db, home)
    if policy is None or equipment is None:
        return

    claim = mock_tools.file_insurance_claim(
        policy.policy_number, reason=f"{equipment.name} corrosion repair", zip_code=home.zip_code
    )
    _log_world_event(db, home, tick, "insurance_event", claim)


def _tick7_tax_appeal(db: Session, home: Home, tick: int) -> None:
    if not home.estimated_value:
        return

    assessment = mock_tools.get_property_tax_assessment(home.zip_code, home.estimated_value)
    _log_world_event(db, home, tick, "tax_appeal_event", assessment)


def _tick9_appliance_lead(db: Session, home: Home, tick: int) -> None:
    equipment = _narrative_target_equipment(db, home)
    if equipment is None:
        return

    lead = mock_tools.submit_replacement_lead(equipment.category, home.zip_code)
    _log_world_event(
        db, home, tick, "shopping_lead_event", {**lead, "equipment_id": equipment.id, "equipment_name": equipment.name}
    )


_WORLD_EVENTS = {
    2: _tick2_photo_report,
    3: _tick3_service_call,
    4: _tick4_valuation_impact,
    5: _tick5_insurance_event,
    7: _tick7_tax_appeal,
    9: _tick9_appliance_lead,
}


def escalate_stale_flags(db: Session, home: Home, tick: int) -> None:
    """Deterministic system-level check, no Claude call: any open flag that
    has sat unresolved for STALE_AFTER_TICKS or more ticks since it was
    raised gets escalated toward 'urgent' and logged, so a flag an agent
    didn't circle back on doesn't just sit quietly forever. Runs before the
    agents each tick so their perception already reflects the escalation."""
    stale_flags = db.query(LedgerFlag).filter_by(home_id=home.id, status=FlagStatus.open, escalated=False).all()
    for flag in stale_flags:
        if flag.tick_raised is None:
            continue
        ticks_open = tick - flag.tick_raised
        if ticks_open < STALE_AFTER_TICKS:
            continue

        previous_severity = flag.severity
        flag.severity = FlagSeverity.urgent
        flag.escalated = True
        db.add(flag)
        db.commit()

        db.add(
            AgentLogEntry(
                home_id=home.id,
                agent_name="system",
                tick=tick,
                entry_type="escalation",
                content={
                    "event": "flag_escalated",
                    "flag_id": flag.id,
                    "title": flag.title,
                    "ticks_open": ticks_open,
                    "previous_severity": previous_severity.value,
                    "new_severity": flag.severity.value,
                    "description": (
                        f"'{flag.title}' has been open for {ticks_open} ticks with no resolving "
                        "action -- escalated to urgent."
                    ),
                },
            )
        )
        db.commit()


def inject_tick_world_event(db: Session, home: Home, tick: int) -> None:
    """Scripted "world events" for the demo, standing in for real
    integrations and agent domains that don't exist yet (photo upload,
    claims filing, tax assessment, a contractor-lead marketplace). Spread
    across a home's first 10 ticks so a fresh demo home develops a full
    story arc: an equipment issue is reported, serviced, nudges a home
    valuation, triggers an insurance claim, surfaces a tax-appeal
    opportunity, and ends in a replacement-shopping lead."""
    handler = _WORLD_EVENTS.get(tick)
    if handler is None:
        return
    handler(db, home, tick)
    db.commit()


if __name__ == "__main__":
    init_db()
    seed()
    print("Seeded demo home.")
