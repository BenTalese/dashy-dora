"""The household's calendar day of a stored instant (R-021)."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

from dora_api.persistence.aware import as_utc


def household_date(instant: datetime, tz: ZoneInfo) -> date:
    """Stored instants are UTC, so a bare `.date()` is the UTC day: yesterday
    for a morning in Sydney. Pair `tz` with `clock.household_timezone`."""
    return as_utc(instant).astimezone(tz).date()
