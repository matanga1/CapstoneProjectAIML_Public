"""
Homeowners insurance claim frequency/severity reference table.

Source: Insurance Information Institute (III) / ISO, "Facts + Statistics:
Homeowners and Renters Insurance" -- III publishes this annually, and the
figures below (a 2019-2023 5-year average) are illustrative of the shape
of the real data, not a live pull from the current iii.org page -- this
development environment has no network access to verify current figures
(see real_data_tools.py's module docstring for the broader network-access
constraint this session ran under). III updates this page annually;
verify these numbers against the current iii.org page before shipping
anything that depends on their exact values, not just their relative
ordering (wind/hail most frequent, fire/lightning least frequent but by
far the most severe, is a stable pattern across years even if the precise
percentages move).

Used for materiality/context reasoning, not as a probability the Coverage
agent should quote to a homeowner as a guarantee -- these are population
averages, not this specific home's risk.
"""

CLAIM_FREQUENCY_BY_PERIL: dict[str, dict] = {
    "wind_hail": {"annual_frequency_pct": 2.8, "avg_severity_usd": None, "source": "III/ISO, 2019-2023 5yr avg"},
    "water_freezing": {"annual_frequency_pct": 1.5, "avg_severity_usd": 20000, "source": "III/ISO, 2019-2023 5yr avg"},
    "fire_lightning": {"annual_frequency_pct": 0.23, "avg_severity_usd": 88000, "source": "III/ISO, 2019-2023 5yr avg"},
    "theft": {"annual_frequency_pct": 0.12, "avg_severity_usd": None, "source": "III/ISO, 2019-2023 5yr avg"},
}


def lookup_claim_stats(peril: str) -> dict | None:
    """Static table lookup -- Insurance Information Institute / ISO homeowners claims data."""
    return CLAIM_FREQUENCY_BY_PERIL.get(peril)
