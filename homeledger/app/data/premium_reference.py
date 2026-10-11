"""
National average homeowners insurance premium reference.

Source: Insurance.com's 2026 homeowners insurance report, which states a
national average of $2,872/year for $300,000 in dwelling coverage.

Sourcing caveat, stated plainly rather than papered over: the
authoritative source here would be NAIC's own Homeowners Report (what
insurers themselves cite), but this sandbox's network access couldn't
reach naic.org to verify it directly, and secondary sources citing NAIC
data during this app's development gave conflicting state-by-state
numbers -- one source's Wisconsin-to-Louisiana range didn't match
others' figures for the same two states. Rather than publish a
state-by-state table built on numbers this sandbox can't independently
verify, this stays a single national figure with a clearly stated basis
($300k dwelling coverage). Verify against NAIC's own Homeowners Report,
or Insurance.com's current page, before relying on this for anything
beyond a sanity-check range -- both update at least annually.

Used the same way repair_cost_estimates.py and rebuild_cost_reference.py
are: a real-world prior to judge whether a policy's own premium, or a
mocked "cheaper" quote, is plausible -- not a quote, not a guarantee.
"""

NATIONAL_AVERAGE_PREMIUM: dict = {
    "average_annual_usd": 2872,
    "dwelling_coverage_basis_usd": 300000,
    "source": "Insurance.com 2026 homeowners insurance report (national average, $300k dwelling coverage basis)",
}


def lookup_premium_reference() -> dict:
    """Static lookup -- a single national average premium figure, not
    adjusted by state or region (see module docstring for why)."""
    return dict(NATIONAL_AVERAGE_PREMIUM)
