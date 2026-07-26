"""
ZIP code -> county FIPS crosswalk (small, illustrative subset).

A full national ZIP-to-county crosswalk (Census's ZCTA-to-county
relationship file) has on the order of 30,000+ rows -- too large to
hand-embed here, and this development environment's network policy blocks
outbound access to census.gov, so it could not be downloaded live either.
This file covers only the zip codes this codebase actually seeds or
exercises in evals/tests. Extend it (or swap in the full Census crosswalk
file) before relying on this for zip codes outside that set -- an unmapped
zip returns None, which every caller must already handle as "no FIPS
available, skip the FIPS-keyed lookups this tick" rather than guessing.

FIPS codes below are standard 5-digit state+county codes for well-known
major counties, from general knowledge of FIPS assignments -- not
live-fetched from the Census crosswalk file itself. Verify before treating
as authoritative.
"""

ZIP_TO_FIPS: dict[str, str] = {
    "10001": "36061",  # New York County (Manhattan), NY
    "30301": "13121",  # Fulton County, GA
    "55401": "27053",  # Hennepin County, MN
    "60614": "17031",  # Cook County, IL
    "62704": "17167",  # Sangamon County, IL
    "70112": "22071",  # Orleans Parish, LA
    "85001": "04013",  # Maricopa County, AZ
}


def zip_to_fips(zip_code: str | None) -> str | None:
    """Static crosswalk lookup. Returns None for any zip not in the table above."""
    if not zip_code:
        return None
    return ZIP_TO_FIPS.get(zip_code)
