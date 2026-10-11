"""
Real (non-mocked) external integrations.

Unlike everything in mock_tools.py, these functions make actual network
calls to public third-party services and are labeled `LIVE:` rather than
`MOCKED:` so it's never ambiguous which tools hit the network. Every
function here can fail for reasons outside this app's control (the
service is down, rate-limited, or unreachable) -- callers must treat that
failure as a distinct outcome from "the service responded with no
results," never silently collapse the two. See each function's docstring
for its specific failure-handling contract.

IMPORTANT -- endpoint verification: this file's endpoint URLs and query
parameter names were written from public API documentation available at
implementation time, not live-verified against current docs -- the
development sandbox this was built in blocks outbound access to
saferproducts.gov, fema.gov, ncei.noaa.gov, and data.energystar.gov at
the network-policy level (every request returns 403 from the egress
proxy before reaching the real host). Verify each endpoint against
current API docs before relying on this in a live demo or production;
each function below flags its specific confidence level in a comment.
"""

import csv
import gzip
import io
import logging
import re
import time
from datetime import datetime, timedelta

import requests
from sodapy import Socrata

logger = logging.getLogger(__name__)

REQUEST_TIMEOUT_SECONDS = 5

# A bare "python-requests/x.y" User-Agent gets blocked or challenged outright
# by some .gov WAFs (a very common cause of a live API call failing from a
# script when the same endpoint works fine in a browser) -- send something
# that identifies this app instead.
_REQUEST_HEADERS = {"User-Agent": "HomeLedger/1.0 (home-management platform; real-data integration)"}


def _get_with_retry(url: str, *, params: dict | None = None, timeout: float, retries: int = 1) -> requests.Response:
    """GETs a URL, retrying once (after a short backoff) on a connection/timeout
    failure before giving up -- a single transient blip against a public
    government API shouldn't be indistinguishable from the service genuinely
    being down. Deliberately does NOT retry an actual HTTP error response
    (raise_for_status()) -- that's a real answer from the server, not
    flakiness. Raises on final failure; every call site already catches
    requests.RequestException around this."""
    for attempt in range(retries + 1):
        try:
            response = requests.get(url, params=params, headers=_REQUEST_HEADERS, timeout=timeout)
            response.raise_for_status()
            return response
        except (requests.ConnectionError, requests.Timeout):
            if attempt < retries:
                time.sleep(0.5)
                continue
            raise


def check_recalls(manufacturer: str, model: str | None = None, product_type: str | None = None) -> dict:
    """LIVE: CPSC SaferProducts.gov Recalls API -- real network call, no key required.

    Confidence note: the query pattern below (RecallTitle keyword search,
    format=json) matches this spec's own example URL, which is the
    strongest available source given this sandbox can't reach
    cpsc.gov/Recalls/CPSC-Recalls-Application-Program-Interface-API-Information
    to confirm current parameter names directly -- verify before relying
    on this for a live demo.

    Returns {"recalls": [...], "lookup_succeeded": bool}. Deliberately not a
    bare list[dict] as an earlier draft of this spec sketched: a returned
    empty list is structurally ambiguous between "no recalls found" (a
    clean negative result) and "the API was unreachable" (this function
    caught a timeout/connection/HTTP error and gave up), and those two
    outcomes must never be collapsed -- one means "equipment looks clear,"
    the other means "we don't actually know." lookup_succeeded=False on
    any failure (timeout, connection error, non-2xx response, or an
    unparseable body); callers must check it, not just whether "recalls"
    is empty. Never raises -- always returns this shape, with a warning
    logged on failure.
    """
    search_term = manufacturer if not product_type else f"{manufacturer} {product_type}"
    params = {"RecallTitle": search_term, "format": "json"}

    try:
        response = _get_with_retry(
            "https://www.saferproducts.gov/RestWebServices/Recall",
            params=params,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        raw_recalls = response.json()
    except (requests.RequestException, ValueError) as exc:
        logger.warning("check_recalls: CPSC SaferProducts.gov request failed (%s): %s", type(exc).__name__, exc)
        return {"recalls": [], "lookup_succeeded": False}

    if not isinstance(raw_recalls, list):
        logger.warning("check_recalls: unexpected CPSC response shape (not a list); treating as a failed lookup")
        return {"recalls": [], "lookup_succeeded": False}

    normalized = []
    for item in raw_recalls:
        if model and model.lower() not in (item.get("Title") or "").lower():
            # A model filter narrows an already-fetched manufacturer-level
            # result set client-side -- the API itself is only searched by
            # RecallTitle keyword above.
            continue
        products = item.get("Products") or [{}]
        remedies = item.get("Remedies") or [{}]
        hazards = item.get("Hazards") or [{}]
        normalized.append(
            {
                "recall_number": item.get("RecallNumber"),
                "recall_date": item.get("RecallDate"),
                "product_name": products[0].get("Name") if products else None,
                "manufacturer": manufacturer,
                "hazard": hazards[0].get("Name") if hazards else item.get("Description"),
                "remedy": remedies[0].get("Name") if remedies else None,
                "url": item.get("URL"),
            }
        )
    return {"recalls": normalized, "lookup_succeeded": True}


_HAZARD_RISK_FAILURE = {
    "flood_risk": None,
    "wildfire_risk": None,
    "wind_risk": None,
    "winter_weather_risk": None,
    "lookup_succeeded": False,
}


def _escape_single_quotes(value: str) -> str:
    """Escapes a value for interpolation into a SQL-like where clause (SoQL,
    ArcGIS REST query syntax) the way both dialects expect -- doubling a
    literal single quote rather than closing the string early. Neither
    Socrata's SoQL nor ArcGIS's REST query API supports parameterized/bound
    queries from this client, so this is the actual injection defense for
    county_fips/manufacturer/model values interpolated into `where` below,
    not just a cosmetic escape."""
    return (value or "").replace("'", "''")


def get_hazard_risk(county_fips: str) -> dict:
    """LIVE: FEMA National Risk Index API -- real network call, no key required.

    Confidence note: the LOWEST-confidence endpoint in this file. FEMA's
    National Risk Index is published as a downloadable dataset plus a
    hosted ArcGIS feature service; the service URL and field names below
    are a best-effort reconstruction from public NRI documentation, not
    live-verified -- this sandbox cannot reach fema.gov or the ArcGIS
    service to confirm either. Verify the service URL and field names
    against the current National Risk Index Data Resources page
    (hazards.fema.gov / fema.gov/national-risk-index) before relying on
    this for a live demo.

    Returns {"flood_risk", "wildfire_risk", "wind_risk", "winter_weather_risk",
    "lookup_succeeded"}. Risk values are FEMA's qualitative risk ratings
    (e.g. "Very Low".."Very High") when the field is present, None
    otherwise. lookup_succeeded=False only on an actual request failure --
    a county with no matching NRI record (rare, but some territories/county
    equivalents aren't scored) returns lookup_succeeded=True with all risk
    fields None, since that's a real "no data for this county" result, not
    a failed lookup.
    """
    try:
        response = _get_with_retry(
            "https://services.arcgis.com/XG15cJAlne2vxtgt/arcgis/rest/services/"
            "National_Risk_Index_Counties/FeatureServer/0/query",
            params={
                "where": f"STCOFIPS='{_escape_single_quotes(county_fips)}'",
                "outFields": "RFLD_RISKR,CFLD_RISKR,WFIR_RISKR,HRCN_RISKR,WNTW_RISKR",
                "f": "json",
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        logger.warning("get_hazard_risk: FEMA National Risk Index request failed (%s): %s", type(exc).__name__, exc)
        return dict(_HAZARD_RISK_FAILURE)

    features = payload.get("features") if isinstance(payload, dict) else None
    if not features:
        return {
            "flood_risk": None,
            "wildfire_risk": None,
            "wind_risk": None,
            "winter_weather_risk": None,
            "lookup_succeeded": True,
        }

    attrs = features[0].get("attributes", {})
    return {
        "flood_risk": attrs.get("RFLD_RISKR") or attrs.get("CFLD_RISKR"),
        "wildfire_risk": attrs.get("WFIR_RISKR"),
        "wind_risk": attrs.get("HRCN_RISKR"),
        "winter_weather_risk": attrs.get("WNTW_RISKR"),
        "lookup_succeeded": True,
    }


def _parse_noaa_damage(raw: str) -> float | None:
    """NOAA encodes property damage as e.g. '25.00K' or '1.50M'; parse to a plain float."""
    raw = (raw or "").strip()
    if not raw:
        return None
    multiplier = 1
    if raw[-1] in ("K", "M", "B"):
        multiplier = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}[raw[-1]]
        raw = raw[:-1]
    try:
        return float(raw) * multiplier
    except ValueError:
        return None


def get_recent_storm_events(county_fips: str, lookback_days: int = 365) -> dict:
    """LIVE: NOAA NCEI Storm Events Database -- real network call, no key required.

    Confidence note: the most structurally fragile lookup in this file.
    NOAA publishes Storm Events as yearly gzipped bulk CSV files under a
    plain HTML directory index (ncei.noaa.gov/pub/data/swdi/stormevents/csvfiles/),
    not a clean JSON REST endpoint -- filenames include a data-processing
    date stamp that changes as NOAA reprocesses each year's file, so this
    fetches the directory listing first to find the current filename
    rather than hardcoding one. Column names (STATE_FIPS, CZ_TYPE, CZ_FIPS,
    EVENT_TYPE, BEGIN_DATE_TIME, DAMAGE_PROPERTY) match the Storm Events
    Database's long-standing documented schema, but neither the directory
    HTML structure nor the schema was live-verified against a real session
    -- verify before depending on this for a demo.

    Returns {"events": [...], "lookup_succeeded": bool}. Each event:
    {event_type, date, damage_property_usd}. Only county-level records
    (CZ_TYPE == "C") are included -- NOAA also reports zone-level records
    that don't key to a FIPS county, which this deliberately excludes.
    """
    if not county_fips or len(county_fips) != 5:
        return {"events": [], "lookup_succeeded": False}
    state_fips, cz_fips = county_fips[:2], county_fips[2:]
    cutoff = datetime.utcnow() - timedelta(days=lookback_days)
    year = datetime.utcnow().year

    try:
        listing = _get_with_retry(
            "https://www.ncei.noaa.gov/pub/data/swdi/stormevents/csvfiles/",
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        match = re.search(rf"StormEvents_details-ftp_v1\.0_d{year}_c\d{{8}}\.csv\.gz", listing.text)
        if match is None:
            logger.warning("get_recent_storm_events: no %s storm-events file found in NOAA directory listing", year)
            return {"events": [], "lookup_succeeded": False}
        filename = match.group(0)

        csv_response = _get_with_retry(
            f"https://www.ncei.noaa.gov/pub/data/swdi/stormevents/csvfiles/{filename}",
            timeout=REQUEST_TIMEOUT_SECONDS * 3,  # a bulk file, larger than the other lookups here
        )
        raw_csv = gzip.decompress(csv_response.content).decode("utf-8", errors="replace")
    except (requests.RequestException, OSError) as exc:
        logger.warning("get_recent_storm_events: NOAA NCEI request failed (%s): %s", type(exc).__name__, exc)
        return {"events": [], "lookup_succeeded": False}

    events = []
    for row in csv.DictReader(io.StringIO(raw_csv)):
        if (row.get("STATE_FIPS") or "").strip().zfill(2) != state_fips:
            continue
        if row.get("CZ_TYPE") != "C" or (row.get("CZ_FIPS") or "").strip().zfill(3) != cz_fips:
            continue
        try:
            event_date = datetime.strptime(row.get("BEGIN_DATE_TIME", ""), "%d-%b-%y %H:%M:%S")
        except ValueError:
            continue
        if event_date < cutoff:
            continue
        events.append(
            {
                "event_type": row.get("EVENT_TYPE"),
                "date": event_date.date().isoformat(),
                "damage_property_usd": _parse_noaa_damage(row.get("DAMAGE_PROPERTY", "")),
            }
        )
    return {"events": events, "lookup_succeeded": True}


# Socrata 4x4 dataset identifiers on data.energystar.gov, one per product
# category ENERGY STAR certifies separately. UNVERIFIED PLACEHOLDERS -- a
# Socrata dataset ID is an opaque, non-mnemonic string (e.g. "abcd-1234")
# that cannot be productively guessed the way a URL path or query param
# name sometimes can, and this sandbox cannot reach data.energystar.gov to
# look up the real ones. Browse data.energystar.gov, find the dataset for
# each category actually needed, and replace the values below -- until
# then, lookup_energy_star_spec() short-circuits to None for every
# product_type rather than send a request to a fabricated ID.
ENERGY_STAR_DATASET_IDS: dict[str, str] = {
    "water_heater": "TODO-VERIFY",
    "central_air_conditioner": "TODO-VERIFY",
    "furnace": "TODO-VERIFY",
    "heat_pump": "TODO-VERIFY",
    "dishwasher": "TODO-VERIFY",
    "clothes_washer": "TODO-VERIFY",
    "refrigerator": "TODO-VERIFY",
}


def lookup_energy_star_spec(product_type: str, manufacturer: str, model: str) -> dict | None:
    """LIVE: ENERGY STAR data.energystar.gov Socrata API -- real network call, no key required.

    A real upgrade path for mock_tools.lookup_equipment_spec, not a
    replacement for it: that mock returns lifespan/failure-mode guesses for
    arbitrary manufacturer/model pairs (necessarily mocked -- no public
    dataset has that), while this returns real ENERGY STAR certification
    data, but only for the subset of equipment that's actually ENERGY STAR
    certified. Callers should call both and treat them as separate kinds
    of answer, never merge one into the other or silently fall back.

    Returns a dict with certification/efficiency/date info if a match is
    found; None if not. Per the spec this was built from: "most
    non-ENERGY-STAR or older equipment won't be in this database -- this
    is expected and not an error," so unlike check_recalls, this function
    deliberately does NOT carry a separate lookup_succeeded flag -- a
    genuine no-match and a request failure are both just None here. That
    asymmetry is intentional (see Task 7's system-prompt note: absence of
    a match isn't itself informative either way), but it does mean a
    misconfigured dataset ID and a real "not certified" result are both
    silently None -- see ENERGY_STAR_DATASET_IDS above, which is exactly
    why those are explicit TODO-VERIFY placeholders rather than a guess
    dressed up as a real ID.

    Confidence note on dataset row field names (brand_name, model_number,
    date_certified, etc.): a best-effort reconstruction of plausible
    ENERGY STAR product-dataset column names, not live-verified -- expect
    to adjust these once a real dataset ID and a real sample row are in
    hand.
    """
    dataset_id = ENERGY_STAR_DATASET_IDS.get(product_type)
    if not dataset_id or dataset_id == "TODO-VERIFY":
        logger.warning(
            "lookup_energy_star_spec: no verified Socrata dataset ID configured for product_type=%r -- "
            "see ENERGY_STAR_DATASET_IDS in app/tools/real_data_tools.py",
            product_type,
        )
        return None

    client = Socrata("data.energystar.gov", None, timeout=REQUEST_TIMEOUT_SECONDS)
    try:
        results = client.get(
            dataset_id,
            where=(
                f"upper(brand_name)=upper('{_escape_single_quotes(manufacturer)}') AND "
                f"upper(model_number)=upper('{_escape_single_quotes(model)}')"
            ),
            limit=1,
        )
    except Exception as exc:
        # sodapy wraps the underlying requests/urllib3 errors inconsistently
        # across failure modes (timeout, connection error, malformed
        # dataset ID all surface differently) -- caught broadly here on
        # purpose so a bad dataset ID or a network blip degrades to "no
        # match" rather than crashing the agent loop, consistent with
        # every other function in this file never raising outward.
        logger.warning("lookup_energy_star_spec: ENERGY STAR request failed (%s): %s", type(exc).__name__, exc)
        return None
    finally:
        client.close()

    if not results:
        return None

    row = results[0]
    return {
        "certified": True,
        "efficiency_rating": row.get("energy_star_most_efficient") or row.get("uef") or row.get("energy_factor"),
        "certification_date": row.get("date_certified") or row.get("date_available_on_market"),
        "source": f"ENERGY STAR data.energystar.gov ({dataset_id})",
    }
