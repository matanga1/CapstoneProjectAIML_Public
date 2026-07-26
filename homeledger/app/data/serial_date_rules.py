"""
Serial-number-to-manufacture-date decode rules.

This table has no public dataset source -- it is compiled manually from
general knowledge of publicly published decode guides (manufacturer
service documentation, established appliance-repair reference sites), not
freshly verified against those sources in this session (no network access
-- see real_data_tools.py's module docstring). Every manufacturer's serial
scheme has changed at least once across its product history, so even a
correctly-implemented pattern below is a best-effort estimate, never a
verified-grade fact. Verify against current manufacturer documentation
before relying on any single rule for a real decision.

Ten brands are documented below per the spec this was built from, but
decode_manufacture_date() only actually implements three (Rheem, A.O.
Smith, GE) -- the ones with a genuinely simple, confidently-recalled
pattern. The rest have real notes on why they're not implemented rather
than a fabricated rule; expand this table as real user equipment data
shows which brands actually matter for a given pilot's homes, verifying
each one's current scheme before adding it.
"""

from datetime import date

# A=Jan, B=Feb, ... skipping "I" (commonly excluded across these schemes
# to avoid confusion with the digit 1), through L=Dec.
_MONTH_LETTER_CODE = {
    "A": 1, "B": 2, "C": 3, "D": 4, "E": 5, "F": 6,
    "G": 7, "H": 8, "J": 9, "K": 10, "L": 11, "M": 12,
}

# GE's own year-letter cipher, one 12-year cycle -- reused across
# multiple cycles historically, so decoding the letter alone gives a
# position within *a* cycle, not a specific year. See the "low"-confidence
# branch below.
_GE_YEAR_LETTER_CODE = {
    "R": 0, "S": 1, "T": 2, "V": 3, "W": 4, "X": 5,
    "A": 6, "B": 7, "C": 8, "D": 9, "F": 10, "G": 11,
}

SERIAL_DATE_RULES: dict[str, dict] = {
    "rheem": {
        "pattern": "first 4 digits are MMYY",
        "notes": (
            "Rheem/Ruud-manufactured water heaters (including some GE-branded units actually "
            "built by Rheem) commonly encode manufacture date as MMYY in the first 4 characters "
            "of the serial, e.g. '0619XXXXXX' -> June 2019. Implemented below."
        ),
    },
    "aosmith": {
        "pattern": "first letter is month (A=Jan..L=Dec, no I), next 2 digits are year",
        "notes": (
            "A.O. Smith and brands it manufactures (State, American, Reliance) commonly encode "
            "date this way on water heaters, e.g. 'G05XXXXXXX' -> July 2005. Implemented below."
        ),
    },
    "ge": {
        "pattern": "2-letter cipher: [year-letter][month-letter], one 12-year cycle",
        "notes": (
            "GE's own letter cipher for many decades of appliance serials. The month letter "
            "decodes cleanly; the year letter repeats every 12 years, so resolving an exact year "
            "(not just a position in a cycle) requires knowing the equipment's approximate era "
            "from another source (install date range, product-line introduction year). "
            "Implemented below, capped at confidence='low' for exactly this reason."
        ),
    },
    "whirlpool": {
        "pattern": None,
        "notes": (
            "Scheme has changed multiple times across product lines and eras; not confidently "
            "decodable from the serial alone without cross-referencing Whirlpool's own lookup by "
            "exact product line. Not implemented -- decode_manufacture_date() returns unknown."
        ),
    },
    "lg": {
        "pattern": None,
        "notes": "Scheme varies by product line/factory. Not implemented -- verify against LG's own documentation before implementing.",
    },
    "samsung": {
        "pattern": None,
        "notes": "Not implemented, same reasoning as LG -- verify against Samsung's own documentation before implementing.",
    },
    "carrier": {
        "pattern": None,
        "notes": "HVAC date codes vary significantly by product line and decade. Not implemented.",
    },
    "trane": {
        "pattern": None,
        "notes": "Not implemented, same reasoning as Carrier.",
    },
    "lennox": {
        "pattern": None,
        "notes": "Not implemented, same reasoning as Carrier.",
    },
    "bradfordwhite": {
        "pattern": None,
        "notes": "Not implemented -- consult Bradford White's own published guidance directly before implementing.",
    },
}


def _normalize_manufacturer(manufacturer: str) -> str:
    return (manufacturer or "").strip().lower().replace(" ", "").replace(".", "").replace(",", "")


def decode_manufacture_date(manufacturer: str, serial: str) -> dict:
    """Manual rules table -- NOT a public dataset. See module docstring.

    Always returns {"estimated_date": iso-date-string-or-None,
    "confidence": "low"|"medium"|None, "source": "manual rule"} (plus an
    optional "note" key on the low-confidence GE case). Never raises --
    an unrecognized manufacturer, an unimplemented one, or a serial that
    doesn't match the expected pattern all fall through to
    confidence=None, which callers should treat identically to "unknown,"
    the same weight as no evidence at all -- never as strong as a
    verified spec-plate reading, and weaker than even a homeowner's
    "reported" self-observation, since it's an inference from a serial
    string rather than a direct observation.
    """
    key = _normalize_manufacturer(manufacturer)
    serial = (serial or "").strip()

    if key == "rheem" and len(serial) >= 4 and serial[:4].isdigit():
        month, year2 = int(serial[0:2]), int(serial[2:4])
        if 1 <= month <= 12:
            year = 2000 + year2 if year2 < 70 else 1900 + year2
            return {"estimated_date": date(year, month, 1).isoformat(), "confidence": "medium", "source": "manual rule"}

    if key == "aosmith" and len(serial) >= 3 and serial[0].upper() in _MONTH_LETTER_CODE and serial[1:3].isdigit():
        month = _MONTH_LETTER_CODE[serial[0].upper()]
        year2 = int(serial[1:3])
        year = 2000 + year2 if year2 < 70 else 1900 + year2
        return {"estimated_date": date(year, month, 1).isoformat(), "confidence": "medium", "source": "manual rule"}

    if (
        key == "ge"
        and len(serial) >= 2
        and serial[0].upper() in _GE_YEAR_LETTER_CODE
        and serial[1].upper() in _MONTH_LETTER_CODE
    ):
        month = _MONTH_LETTER_CODE[serial[1].upper()]
        return {
            "estimated_date": None,
            "confidence": "low",
            "source": "manual rule",
            "note": (
                f"GE year-letter '{serial[0].upper()}' repeats every 12 years -- cross-reference "
                f"the equipment's approximate era to resolve which cycle. Decoded month: {month}."
            ),
        }

    return {"estimated_date": None, "confidence": None, "source": "manual rule"}
