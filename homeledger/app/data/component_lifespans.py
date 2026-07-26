"""
Component lifespan reference table.

Source: NAHB / Bank of America Home Equity "Study of Life Expectancy of
Home Components" (2007) -- the industry-standard reference for typical
residential component lifespans, widely reproduced across home-inspection
and real-estate reference materials. This is the same widely-cited table
those secondary sources draw from; entries below reflect the commonly
reported ranges for that study, not a fresh read of the original NAHB
document in this session (network access to verify the exact published
numbers wasn't available in this environment -- see real_data_tools.py's
module docstring for why). Cite "NAHB 2007" on every entry, and treat this
table as a documented industry prior, not ground truth: an individual
piece of equipment's actual remaining life depends on usage, maintenance,
water quality, climate, and installation quality far more than its
category average does. Use it as a reasonable default when no
equipment-specific data exists (a manufacturer spec lookup, an ENERGY STAR
certification record, or an actual inspection all outrank this table).
"""

COMPONENT_LIFESPANS: dict[str, dict] = {
    "water_heater_electric": {"years_low": 10, "years_high": 15, "source": "NAHB 2007"},
    "water_heater_gas": {"years_low": 8, "years_high": 12, "source": "NAHB 2007"},
    "water_heater_tankless": {"years_low": 20, "years_high": 25, "source": "NAHB 2007"},
    "hvac_furnace": {"years_low": 15, "years_high": 20, "source": "NAHB 2007"},
    "hvac_heat_pump": {"years_low": 16, "years_high": 16, "source": "NAHB 2007"},
    "hvac_central_ac": {"years_low": 10, "years_high": 15, "source": "NAHB 2007"},
    "hvac_boiler": {"years_low": 13, "years_high": 21, "source": "NAHB 2007"},
    "roof_asphalt_shingle": {"years_low": 20, "years_high": 25, "source": "NAHB 2007"},
    "roof_wood_shingle": {"years_low": 25, "years_high": 25, "source": "NAHB 2007"},
    "roof_slate_tile_copper": {"years_low": 50, "years_high": 50, "source": "NAHB 2007"},
    "gutters_aluminum": {"years_low": 20, "years_high": 20, "source": "NAHB 2007"},
    "refrigerator": {"years_low": 9, "years_high": 13, "source": "NAHB 2007"},
    "dishwasher": {"years_low": 9, "years_high": 9, "source": "NAHB 2007"},
    "clothes_washer": {"years_low": 10, "years_high": 10, "source": "NAHB 2007"},
    "clothes_dryer": {"years_low": 10, "years_high": 13, "source": "NAHB 2007"},
    "range_gas": {"years_low": 15, "years_high": 17, "source": "NAHB 2007"},
    "range_electric": {"years_low": 13, "years_high": 15, "source": "NAHB 2007"},
    "garbage_disposal": {"years_low": 12, "years_high": 12, "source": "NAHB 2007"},
    "microwave_built_in": {"years_low": 9, "years_high": 9, "source": "NAHB 2007"},
    "deck_wood": {"years_low": 20, "years_high": 20, "source": "NAHB 2007"},
    "garage_door": {"years_low": 20, "years_high": 30, "source": "NAHB 2007"},
    "garage_door_opener": {"years_low": 10, "years_high": 15, "source": "NAHB 2007"},
    "sump_pump": {"years_low": 10, "years_high": 10, "source": "NAHB 2007"},
    "windows_wood": {"years_low": 30, "years_high": 30, "source": "NAHB 2007"},
    "windows_vinyl": {"years_low": 20, "years_high": 40, "source": "NAHB 2007"},
}


def lookup_lifespan(component_type: str) -> dict | None:
    """Static table lookup -- NAHB/BofA Study of Life Expectancy of Home Components, 2007."""
    return COMPONENT_LIFESPANS.get(component_type)
