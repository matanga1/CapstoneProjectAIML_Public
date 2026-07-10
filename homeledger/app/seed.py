from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.db import SessionLocal, init_db
from app.models import AgentLogEntry, ConfidenceLevel, Equipment, Home, InsurancePolicy

DEMO_ADDRESS = "142 Maple Grove Ct, Springfield, IL"
DEMO_ZIP = "62704"
DEMO_OWNER = "Jordan Ellis"


def seed() -> None:
    """Seeds the single demo home: an 11-year-old Rheem Marathon water
    heater (12-year expected life) with no service record in years."""
    db = SessionLocal()
    try:
        if db.query(Home).first() is not None:
            return

        home = Home(address=DEMO_ADDRESS, zip_code=DEMO_ZIP, owner_name=DEMO_OWNER, current_tick=0)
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


def inject_tick_world_event(db: Session, home: Home, tick: int) -> None:
    """Scripted "world events" for the demo, standing in for real
    integrations (e.g. a photo-upload feature) that don't exist yet."""
    if tick != 2:
        return

    equipment = db.query(Equipment).filter_by(home_id=home.id, category="water_heater").first()
    if equipment is None:
        return

    equipment.notes = (equipment.notes or "") + (
        "\n[Tick 2] Homeowner-submitted photo report: visible corrosion at the tank base."
    )
    db.add(equipment)

    db.add(
        AgentLogEntry(
            home_id=home.id,
            agent_name="system",
            tick=tick,
            entry_type="world_event",
            content={
                "event": "homeowner_photo_report",
                "description": "Homeowner submitted a photo showing visible corrosion at the water heater tank base.",
                "equipment_id": equipment.id,
                "confidence": "reported",
            },
        )
    )
    db.commit()


if __name__ == "__main__":
    init_db()
    seed()
    print("Seeded demo home.")
