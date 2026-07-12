import re
from datetime import datetime
from typing import Optional

_YEAR_ONLY = re.compile(r"^\d{4}$")


def parse_flexible_date(value: Optional[str]) -> Optional[datetime]:
    """Parses a date string that may not be a strict ISO date -- in
    particular, a homeowner telling an agent "it was installed around 2020"
    can end up as install_date="2020" rather than "2020-01-01". Falls back to
    January 1st for a bare year, and to None (rather than raising) for
    anything else unparseable, since a crashed tool call is worse than a
    missing date for a field that's advisory in the first place."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        pass
    if _YEAR_ONLY.match(value.strip()):
        return datetime(int(value.strip()), 1, 1)
    return None
