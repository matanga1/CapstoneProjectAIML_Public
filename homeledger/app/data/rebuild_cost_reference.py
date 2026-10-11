"""
National dwelling rebuild/replacement cost reference.

Source: the National Association of Home Builders' 2026 Cost of
Construction Survey (national average construction cost, excluding land --
the right basis for an insurance replacement-cost comparison, since land
doesn't burn down) and HomeAdvisor's 2026 cost-to-build range. Figures
below were pulled via web search snippets of each source's current page,
not a full page fetch -- this sandbox's network policy blocks direct
access to both sites the same way it blocked the government APIs in
real_data_tools.py and Angi in repair_cost_estimates.py. Verify against
the live pages before relying on this for anything beyond a sanity-check
range; both sources update at least annually.

This is a single national figure, not adjusted by region, home size, or
construction quality -- HomeLedger's Home model has no square-footage
field to scale a per-sqft rate against, and regional cost-of-construction
swings 2-3x across the country, so treat this the same way
mock_tools.get_rebuild_cost_estimate's own randomized draw already should
be treated: a plausibility check against a real-world prior, not a
substitute for an actual local estimate. A mocked estimate outside this
range isn't necessarily wrong, just worth a second look.

A real regional dollar breakdown would sharpen that "typical range"
considerably, and NAHB's own survey does publish one -- but every
secondary source quoting it during this app's development gave
conflicting, unsourced regional figures for the same NAHB survey (one
gave a Northeast range of $275-$550/sqft, another $250-$350, a third
$210-$275, none traceable to NAHB's own table). Rather than ship a
regional dollar table built on numbers this sandbox couldn't verify,
lookup_rebuild_cost_reference() instead accepts the home's real Census
region (see app/data/census_regions.py, a stable federal classification,
not a priced figure) and surfaces it alongside the same verified
national range with an explicit regional-variance note -- real context
the Coverage agent can reason with, without a fabricated number standing
in for one this sandbox can't confirm.
"""

REBUILD_COST_REFERENCE: dict = {
    "typical_low_usd": 138937,
    "typical_high_usd": 531294,
    "average_usd": 428215,
    "source": (
        "NAHB 2026 Cost of Construction Survey (national average for a ~2,657 sqft finished home, "
        "excludes land) / HomeAdvisor 2026 cost-to-build range"
    ),
}


def lookup_rebuild_cost_reference(region: str | None = None) -> dict:
    """Static lookup -- NAHB 2026 / HomeAdvisor 2026 national rebuild cost reference. Only
    the national range is a verified number (see module docstring for why no regional
    dollar table exists); when `region` is given (one of the four Census regions from
    app/data/census_regions.py), it's echoed back with a plain-language variance note
    instead of a fabricated regional figure."""
    result = dict(REBUILD_COST_REFERENCE)
    if region:
        result["region"] = region
        result["region_note"] = (
            f"This home is in the {region} Census region. Construction costs vary roughly "
            "2-3x across US regions (NAHB's own survey shows this), but no verified "
            "regional dollar breakdown is available here -- weigh that real variance "
            "qualitatively rather than assuming the national range above applies evenly."
        )
    return result
