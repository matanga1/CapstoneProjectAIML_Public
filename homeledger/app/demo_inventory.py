"""
A synthetic, fully equipped demo home.

Every brand, model number, age and symptom below is invented. Nothing here
describes a real product -- it exists so the equipment, triage and
commerce logic has a realistic spread of cases to work on: things that are
fine, things that are safe to fix yourself, things that need a pro, and
things that are just old. Edit it freely; the only coupling to the rest of
the app is that a few of these are the fictional models the mock parts
catalog (app/tools/commerce_tools.py) has fit data for.

Load it into a home with load_demo_inventory(). It's idempotent: an item
whose name is already on the home is skipped, so pressing the button twice
doesn't duplicate anything.
"""

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.models import ConfidenceLevel, Equipment, Home

# (name, category, manufacturer, model, age_years, expected_lifespan_years,
#  confidence, notes)
DEMO_INVENTORY: list[tuple] = [
    # --- safe-to-fix-yourself, with a part the mock catalog knows ---
    (
        "Kitchen Dishwasher", "dishwasher", "Brightwell", "BW-D320", 6, 10, "reported",
        "Water pools at the bottom after every cycle. The drain pump hums but doesn't seem to move any water.",
    ),
    (
        "Kitchen Refrigerator", "refrigerator", "Norvale", "NV-F26", 8, 13, "reported",
        "The ice maker has slowed to a trickle and the water filter indicator has been red for months.",
    ),
    (
        "Electric Range", "range", "Norvale", "NV-R30E", 9, 15, "reported",
        "Electric range. The back-left burner element no longer heats; the other three are fine.",
    ),
    (
        "Electric Dryer", "dryer", "Kestrel", "KD-E7", 5, 12, "reported",
        "Runs and tumbles normally but there's no heat. Clothes come out damp.",
    ),
    (
        "Hardwired Smoke and CO Alarms", "smoke_detector", "Lumen", "LS-10", 9, 10, "reported",
        "The alarms are about nine years old and chirp every few minutes at night.",
    ),
    # --- fine or recently serviced: should not trigger anything ---
    (
        "Washing Machine", "washing_machine", "Kestrel", "KW-F5", 4, 11, "verified",
        "Professionally serviced last year. Running fine.",
    ),
    (
        "Garbage Disposal", "garbage_disposal", "Marlow", "MD-600", 3, 12, "reported",
        "Works normally.",
    ),
    (
        "Smart Thermostat", "thermostat", "Lumen", "LT-2", 3, 10, "reported",
        "Works normally.",
    ),
    # --- needs a professional: the triage should refuse DIY ---
    (
        "Gas Furnace", "furnace", "Halden", "HF-95G", 14, 20, "reported",
        "The igniter clicks several times before lighting. There's been an occasional smell of gas near the furnace closet.",
    ),
    (
        "Gas Water Heater", "water_heater", "Halden", "HW-50G", 11, 12, "reported",
        "No service record in years. Visible corrosion at the base of the tank.",
    ),
    (
        "Central Air Conditioner", "hvac", "Halden", "HC-3T", 12, 15, "reported",
        "Cooling has been noticeably weaker this summer.",
    ),
    (
        "Main Electrical Panel", "electrical_panel", "Voltrix", "VX-200", 28, 40, "reported",
        "The kitchen breaker feels warm to the touch and has tripped a few times.",
    ),
    (
        "Asphalt Shingle Roof", "roof", None, None, 17, 25, "reported",
        "A few curled shingles on the south slope after the last storm.",
    ),
    (
        "Garage Door Opener", "garage_door_opener", "Kestrel", "KG-1", 10, 15, "reported",
        "The door sometimes reverses on its way down.",
    ),
    # --- not covered by any triage rule: should come back "not assessed" ---
    (
        "Basement Sump Pump", "sump_pump", "Marlow", "MS-33", 7, 10, "reported",
        "Runs after heavy rain. No known problems.",
    ),
]


def load_demo_inventory(db: Session, home: Home) -> int:
    """Adds any demo items the home doesn't already have (matched by name)
    and returns how many were added."""
    existing_names = {name for (name,) in db.query(Equipment.name).filter_by(home_id=home.id).all()}
    added = 0
    now = datetime.utcnow()
    for name, category, manufacturer, model, age_years, lifespan, confidence, notes in DEMO_INVENTORY:
        if name in existing_names:
            continue
        db.add(
            Equipment(
                home_id=home.id,
                name=name,
                category=category,
                manufacturer=manufacturer,
                model=model,
                install_date=now - timedelta(days=int(365.25 * age_years)),
                expected_lifespan_years=lifespan,
                confidence=ConfidenceLevel(confidence),
                notes=notes,
            )
        )
        added += 1
    db.commit()
    return added
