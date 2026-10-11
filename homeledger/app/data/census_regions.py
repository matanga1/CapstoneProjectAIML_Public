"""
U.S. Census Bureau's four-region breakdown, by state.

Source: the Census Bureau's own fixed statistical regions (Northeast,
Midwest, South, West) -- a federal definition that hasn't changed in
decades, unlike the pricing data elsewhere in app/data/. Unlike
repair_cost_estimates.py, rebuild_cost_reference.py, and
premium_reference.py, this file isn't sourcing a number that goes stale
-- it's a stable classification, safe to hardcode directly without the
"pulled via web search snippets, verify before relying on it" caveat
those files carry.

Used to resolve which Census region a home's county_fips falls in (the
first two digits of a county FIPS code are the state FIPS code), so a
real-data tool with only a single national figure can at least tell the
Coverage agent which region a home is in and that the real number varies
meaningfully by region, without inventing a regional dollar figure this
sandbox can't verify. That caveat is real, not hypothetical: NAHB's
construction-cost survey does publish a regional breakdown, but every
secondary source quoting it during this app's development gave
conflicting, unsourced numbers for the same regions -- see
rebuild_cost_reference.py's own note on why no regional dollar table
exists there despite this file being built specifically to support one.
"""

STATE_FIPS_TO_REGION: dict[str, str] = {
    # Northeast (9)
    "09": "Northeast",  # Connecticut
    "23": "Northeast",  # Maine
    "25": "Northeast",  # Massachusetts
    "33": "Northeast",  # New Hampshire
    "34": "Northeast",  # New Jersey
    "36": "Northeast",  # New York
    "42": "Northeast",  # Pennsylvania
    "44": "Northeast",  # Rhode Island
    "50": "Northeast",  # Vermont
    # Midwest (12)
    "17": "Midwest",  # Illinois
    "18": "Midwest",  # Indiana
    "19": "Midwest",  # Iowa
    "20": "Midwest",  # Kansas
    "26": "Midwest",  # Michigan
    "27": "Midwest",  # Minnesota
    "29": "Midwest",  # Missouri
    "31": "Midwest",  # Nebraska
    "38": "Midwest",  # North Dakota
    "39": "Midwest",  # Ohio
    "46": "Midwest",  # South Dakota
    "55": "Midwest",  # Wisconsin
    # South (17, incl. DC)
    "01": "South",  # Alabama
    "05": "South",  # Arkansas
    "10": "South",  # Delaware
    "11": "South",  # District of Columbia
    "12": "South",  # Florida
    "13": "South",  # Georgia
    "21": "South",  # Kentucky
    "22": "South",  # Louisiana
    "24": "South",  # Maryland
    "28": "South",  # Mississippi
    "37": "South",  # North Carolina
    "40": "South",  # Oklahoma
    "45": "South",  # South Carolina
    "47": "South",  # Tennessee
    "48": "South",  # Texas
    "51": "South",  # Virginia
    "54": "South",  # West Virginia
    # West (13)
    "02": "West",  # Alaska
    "04": "West",  # Arizona
    "06": "West",  # California
    "08": "West",  # Colorado
    "15": "West",  # Hawaii
    "16": "West",  # Idaho
    "30": "West",  # Montana
    "32": "West",  # Nevada
    "35": "West",  # New Mexico
    "41": "West",  # Oregon
    "49": "West",  # Utah
    "53": "West",  # Washington
    "56": "West",  # Wyoming
}


def region_for_county_fips(county_fips: str | None) -> str | None:
    """Resolves a 5-digit county FIPS code's Census region from its first
    two digits (the state FIPS code). Returns None for a missing or
    unrecognized code rather than guessing."""
    if not county_fips or len(county_fips) < 2:
        return None
    return STATE_FIPS_TO_REGION.get(county_fips[:2])
