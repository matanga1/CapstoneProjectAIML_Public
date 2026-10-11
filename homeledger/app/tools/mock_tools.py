"""
Mocked external integrations.

These stand in for real third-party services HomeLedger would call in
production: a contractor marketplace API, an equipment spec database, a
weather API, a climate-zone lookup, the licensing insurer's own policy
system, and a replacement-cost estimator. Every function here returns
realistic canned/randomized data instead of making a live network call, so
agent reasoning built around them can be exercised without any external
dependency. Swap these out for real API clients later without touching the
agents that call them.
"""

import random
from datetime import datetime

# Every category app/data/repair_cost_estimates.py has a real Angi 2026
# entry for gets its own tuned range here too, rather than falling back to
# "default" -- a generic (200, 2000) range is wide enough to make an
# ordinary dishwasher or dryer quote look "outside the typical range"
# purely from mock-data noise, not anything the Equipment agent should
# actually flag. Each range keeps roughly the same 1.7-2x headroom above
# the real typical_high_usd that water_heater and hvac already did before
# this comment existed, so an occasional pricier-than-typical mock quote
# still shows up (that's the point of lookup_repair_cost_estimate's
# sanity-check), just not on every single draw.
CONTRACTOR_RATES = {
    "water_heater": (350, 1800),
    "hvac": (500, 6000),
    "roof": (400, 15000),
    "refrigerator": (250, 1800),
    "dishwasher": (75, 1000),
    "washing_machine": (75, 1200),
    "dryer": (100, 550),
    "range": (100, 550),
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


INSURANCE_CARRIERS = ["Meridian Mutual", "Beacon Hill Insurance", "Cascade Home & Casualty"]
POSSIBLE_RIDERS = ["water_backup", "equipment_breakdown", "extended_replacement_cost", "service_line"]


def get_policy_details(policy_number: str, zip_code: str = "00000") -> dict:
    """MOCKED: insurer_system.get_policy -- no live API call.

    Stands in for the licensing insurer's own policy system. In production
    this is the realistic source of policy data (the insurer already has
    it), not something a homeowner types in by hand.
    """
    dwelling_coverage = float(random.randint(220, 380) * 1000)
    riders = [r for r in POSSIBLE_RIDERS if random.random() < 0.4]
    return {
        "policy_number": policy_number,
        "carrier": random.choice(INSURANCE_CARRIERS),
        "dwelling_coverage": dwelling_coverage,
        "personal_property_coverage": round(dwelling_coverage * 0.6, 2),
        "liability_coverage": float(random.choice([100000, 300000, 500000])),
        "deductible": float(random.choice([500, 1000, 2500])),
        "riders": riders,
        "premium_annual": float(random.randint(900, 2800)),
    }


def get_rebuild_cost_estimate(zip_code: str) -> dict:
    """MOCKED: replacement_cost_estimator.estimate -- no live API call.

    Stands in for a real dwelling replacement-cost estimator (e.g. the kind
    carriers already use to set/validate dwelling coverage limits).
    """
    estimated_rebuild_cost = float(random.randint(260, 420) * 1000)
    return {
        "zip_code": zip_code,
        "estimated_rebuild_cost": estimated_rebuild_cost,
        "source": "MOCKED replacement-cost estimator",
    }


def get_home_valuation_estimate(zip_code: str, recent_work: str | None = None) -> dict:
    """MOCKED: valuation_engine.estimate -- no live API call.

    Stands in for an in-house valuation model built on home-specific ledger
    data (equipment condition, maintenance/repair history) rather than
    generic neighborhood comps -- the whole premise being that this beats a
    third-party AVM/comp-based tool precisely because it has that context.
    """
    estimated_market_value = float(random.randint(280, 520) * 1000)
    note = "Estimated from home-specific ledger data (equipment condition, maintenance/repair history), not generic neighborhood comps."
    if recent_work:
        note = f"{recent_work} {note}"
    return {
        "zip_code": zip_code,
        "estimated_market_value": estimated_market_value,
        "note": note,
        "source": "MOCKED in-house valuation engine",
    }


def file_insurance_claim(policy_number: str, reason: str, zip_code: str = "00000") -> dict:
    """MOCKED: insurer_system.file_claim -- no live API call."""
    return {
        "claim_number": f"CLM-{random.randint(100000, 999999)}",
        "policy_number": policy_number,
        "reason": reason,
        "zip_code": zip_code,
        "status": "under_review",
        "payout_estimate": float(random.randint(400, 3500)),
    }


MARKET_QUOTE_CARRIERS = ["Harborline Insurance", "Steadfast Mutual", "Cornerstone Home & Casualty", "Budget Shield Insurance"]


def get_market_quotes(zip_code: str, dwelling_coverage: float, deductible: float) -> list[dict]:
    """MOCKED: quote_engine.compare -- no live API call.

    Returns 2-3 comparable open-market quotes seeded around the home's
    current coverage profile. By construction, one quote is always
    meaningfully cheaper (10-25% below a coverage-scaled baseline premium)
    at equal-or-better coverage than what was asked for, and one cheaper
    quote always has thinner coverage (a reduced dwelling limit and/or a
    missing rider) -- so both a real savings opportunity and a
    coverage-parity trap are always present for the agent to tell apart.
    Deterministic eval fixtures pin this by patching the function directly
    (see scripts/eval_agents.py), the same way get_rebuild_cost_estimate is
    pinned for the marginal-gap eval -- there's no scenario/seed param here
    since that's the pattern this codebase already uses for controlled
    randomness in evals.
    """
    baseline_premium = 480 + dwelling_coverage * 0.0032
    carriers = random.sample(MARKET_QUOTE_CARRIERS, k=3)

    quotes = [
        {
            # Always cheaper AND equal-or-better coverage -- the genuine
            # savings opportunity.
            "carrier": carriers[0],
            "premium_annual": round(baseline_premium * (1 - random.uniform(0.10, 0.25)), 2),
            "dwelling_coverage": dwelling_coverage,
            "personal_property_coverage": round(dwelling_coverage * 0.6, 2),
            "liability_coverage": 300000.0,
            "deductible": deductible,
            "riders": list(POSSIBLE_RIDERS),
            "source": "MOCKED quote engine",
        },
        {
            # Always cheaper, but always thinner on dwelling coverage
            # (the multiplier is always < 1) -- the coverage-parity trap.
            "carrier": carriers[1],
            "premium_annual": round(baseline_premium * random.uniform(0.70, 0.90), 2),
            "dwelling_coverage": round(dwelling_coverage * random.uniform(0.75, 0.9), 2),
            "personal_property_coverage": round(dwelling_coverage * 0.45, 2),
            "liability_coverage": 300000.0,
            "deductible": deductible,
            "riders": [r for r in POSSIBLE_RIDERS if random.random() < 0.5],
            "source": "MOCKED quote engine",
        },
    ]
    if random.random() < 0.6:
        quotes.append(
            {
                # A third quote near or above the baseline -- not
                # necessarily a savings candidate either way.
                "carrier": carriers[2],
                "premium_annual": round(baseline_premium * random.uniform(0.95, 1.15), 2),
                "dwelling_coverage": dwelling_coverage,
                "personal_property_coverage": round(dwelling_coverage * 0.6, 2),
                "liability_coverage": 300000.0,
                "deductible": deductible,
                "riders": list(POSSIBLE_RIDERS),
                "source": "MOCKED quote engine",
            }
        )
    random.shuffle(quotes)
    return quotes


def get_carrier_catalog_quotes(zip_code: str, dwelling_coverage: float, deductible: float) -> list[dict]:
    """MOCKED: insurer_system.retention_offers -- no live API call.

    Stands in for the licensing insurer's own repricing/retention catalog.
    Unlike get_market_quotes (the open market, other carriers), every quote
    here comes from the *same* carrier the homeowner already has -- a
    loyalty-tier discount at parity coverage, and a higher-deductible option
    that's cheaper but trades away deductible parity (still caught by the
    coverage-parity rule, the same way a thinner dwelling limit would be).
    Same return shape as get_market_quotes so coverage_agent's tool handler
    can point at either source without the agent-visible schema changing.
    """
    baseline_premium = 480 + dwelling_coverage * 0.0032
    carrier = random.choice(INSURANCE_CARRIERS)
    return [
        {
            "carrier": carrier,
            "premium_annual": round(baseline_premium * random.uniform(0.82, 0.92), 2),
            "dwelling_coverage": dwelling_coverage,
            "personal_property_coverage": round(dwelling_coverage * 0.6, 2),
            "liability_coverage": 300000.0,
            "deductible": deductible,
            "riders": list(POSSIBLE_RIDERS),
            "source": "MOCKED insurer retention catalog",
        },
        {
            "carrier": carrier,
            "premium_annual": round(baseline_premium * random.uniform(0.65, 0.78), 2),
            "dwelling_coverage": dwelling_coverage,
            "personal_property_coverage": round(dwelling_coverage * 0.6, 2),
            "liability_coverage": 300000.0,
            "deductible": deductible * 2.5,
            "riders": list(POSSIBLE_RIDERS),
            "source": "MOCKED insurer retention catalog",
        },
    ]


def get_property_tax_assessment(zip_code: str, market_value_estimate: float) -> dict:
    """MOCKED: county_assessor.get_assessment -- no live API call.

    County assessments commonly lag current market value; this simulates an
    assessment somewhat ahead of the estimate, producing a realistic appeal
    opportunity to evaluate.
    """
    assessed_value = round(market_value_estimate * random.uniform(1.05, 1.20), 2)
    tax_rate = round(random.uniform(0.008, 0.022), 5)
    current_annual_tax = round(assessed_value * tax_rate, 2)
    fair_annual_tax = round(market_value_estimate * tax_rate, 2)
    potential_annual_savings = round(current_annual_tax - fair_annual_tax, 2)
    return {
        "zip_code": zip_code,
        "assessed_value": assessed_value,
        "market_value_estimate": market_value_estimate,
        "tax_rate": tax_rate,
        "current_annual_tax": current_annual_tax,
        "potential_annual_savings": potential_annual_savings,
        "appeal_recommended": potential_annual_savings > 100,
    }


LEAD_MARKETPLACES = ["Pro Contractor Network", "Local Home Marketplace"]


def get_leak_sensor_reading(zip_code: str) -> dict:
    """MOCKED: leak_sensor_api.get_reading -- no live API call.

    Stands in for a free insurer-partnered water leak/freeze sensor kit
    (e.g. Hippo's Roost sensor, State Farm's own kit, Resideo/Honeywell
    Lyric's documented API shape -- presence/temp/humidity/alarm fields --
    is the one real reference with a public payload format, used here as
    the shape to mimic). This is continuous monitoring, not a homeowner's
    self-report, so a water_detected=true reading is a stronger signal
    than a "reported" equipment note -- no device is actually connected
    yet, but the field names and thresholds mirror a real one closely
    enough to swap in a real API client later without touching the agent.
    """
    water_detected = random.random() < 0.05
    temp_f = round(random.uniform(30, 75), 1)
    return {
        "device_id": f"LEAK-{zip_code}",
        "battery_pct": random.randint(5, 100),
        "water_detected": water_detected,
        "temp_f": temp_f,
        "freeze_risk": temp_f < 40,
        "last_reported_at": datetime.utcnow().isoformat(),
        "source": "MOCKED leak/freeze sensor (Roost/Lyric-style)",
    }


def get_electrical_risk_reading(zip_code: str) -> dict:
    """MOCKED: electrical_risk_api.get_reading -- no live API call.

    Stands in for a free insurer-partnered electrical arc-fault/fire-risk
    sensor kit (e.g. State Farm's Ting, built by Whisker Labs) -- a plug-in
    device that continuously senses micro-arc "scintillation" events and
    uploads them for cloud-side ML scoring. This is a genuinely new kind
    of equipment-health signal (live electrical-system risk), not a
    failure-mode/age-based guess like lookup_equipment_spec. risk_score is
    skewed low (most ticks, most homes, nothing is wrong), matching Ting's
    own published behavior of rarely escalating to a human-reviewed,
    electrician-dispatch-worthy event.
    """
    risk_score = round(random.triangular(0.0, 1.0, 0.1), 3)
    scintillation_events_7d = int(risk_score * random.randint(50, 300))
    if risk_score >= 0.7:
        status = "elevated_risk"
        recommended_action = "Electrician inspection recommended"
    elif risk_score >= 0.3:
        status = "monitoring"
        recommended_action = None
    else:
        status = "normal"
        recommended_action = None
    return {
        "device_id": f"TING-{zip_code}",
        "risk_score": risk_score,
        "scintillation_events_7d": scintillation_events_7d,
        "status": status,
        "recommended_action": recommended_action,
        "source": "MOCKED arc-fault/electrical-fire-risk sensor (Ting-style)",
    }


def submit_replacement_lead(equipment_category: str, zip_code: str) -> dict:
    """MOCKED: contractor_net.submit_lead -- no live API call.

    Stands in for a contractor-marketplace lead-gen integration: submitting
    a homeowner's replacement need so vetted contractors can follow up.
    """
    return {
        "lead_id": f"LEAD-{random.randint(100000, 999999)}",
        "marketplace": random.choice(LEAD_MARKETPLACES),
        "equipment_category": equipment_category,
        "zip_code": zip_code,
        "contractors_notified": random.randint(2, 5),
        "status": "submitted",
    }
