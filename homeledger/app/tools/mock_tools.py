"""
Mocked external integrations.

These stand in for real third-party services HomeLedger would call in
production: a contractor marketplace API, an equipment spec database, a
weather API, and a climate-zone lookup. Every function here returns
realistic canned/randomized data instead of making a live network call, so
agent reasoning built around them can be exercised without any external
dependency. Swap these out for real API clients later without touching the
agents that call them.
"""

import random

CONTRACTOR_RATES = {
    "water_heater": (350, 1800),
    "hvac": (500, 6000),
    "roof": (400, 15000),
    "default": (200, 2000),
}

CONTRACTORS = ["Reliable Home Services", "Metro Plumbing & HVAC", "Ace Equipment Repair"]


def get_contractor_quotes(equipment_category: str, zip_code: str = "00000") -> list[dict]:
    """MOCKED: contractor_net.get_quotes -- no live API call."""
    low, high = CONTRACTOR_RATES.get(equipment_category, CONTRACTOR_RATES["default"])
    mid = (low + high) / 2
    quotes = []
    for contractor in CONTRACTORS:
        quote_low = round(random.uniform(low, mid), 2)
        quote_high = round(random.uniform(mid, high), 2)
        quotes.append(
            {
                "contractor": contractor,
                "zip_code": zip_code,
                "quote_low": quote_low,
                "quote_high": quote_high,
                "eta_days": random.randint(1, 10),
            }
        )
    return quotes


EQUIPMENT_SPECS = {
    ("rheem", "marathon"): {
        "expected_lifespan_years": 12,
        "common_failure_modes": ["tank corrosion", "heating element failure", "thermostat drift"],
        "typical_replacement_cost": 2200,
    },
}


def lookup_equipment_spec(manufacturer: str, model: str) -> dict:
    """MOCKED: spec_db.lookup -- no live API call."""
    key = (manufacturer.strip().lower(), model.strip().lower())
    if key in EQUIPMENT_SPECS:
        return dict(EQUIPMENT_SPECS[key])
    return {
        "expected_lifespan_years": random.randint(8, 15),
        "common_failure_modes": ["general wear", "seal degradation"],
        "typical_replacement_cost": random.randint(500, 3000),
    }


def get_weather_forecast(zip_code: str) -> dict:
    """MOCKED: weather_api.forecast -- no live API call."""
    alerts = []
    if random.random() < 0.3:
        alerts.append(random.choice(["freeze_warning", "heavy_rain", "high_wind"]))
    return {
        "zip_code": zip_code,
        "forecast_days": 10,
        "temp_low_f": random.randint(-5, 40),
        "temp_high_f": random.randint(41, 95),
        "alerts": alerts,
    }


CLIMATE_ZONES = {
    "default": {"zone": "5a", "first_frost_date": "10-15", "last_frost_date": "04-15"},
}


def get_climate_zone(zip_code: str) -> dict:
    """MOCKED: climate_db.zone -- no live API call."""
    return dict(CLIMATE_ZONES.get(zip_code, CLIMATE_ZONES["default"]))
