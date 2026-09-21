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


def lookup_rebuild_cost_reference() -> dict:
    """Static lookup -- NAHB 2026 / HomeAdvisor 2026 national rebuild cost reference. No
    parameters: this is a single national figure, not looked up per zip code (see module
    docstring for why)."""
    return dict(REBUILD_COST_REFERENCE)
