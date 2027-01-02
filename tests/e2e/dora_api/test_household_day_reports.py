"""M30 / R-021: report days are the household's, not UTC's."""
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import requests

from dora_api.app import app
from dora_api.domain.entities.cook_event import CookEvent
from dora_api.features.app_settings.household_date import household_date
from dora_api.persistence.sqlalchemy_repository import SqlAlchemyRepository

BASE = "http://localhost:5170/api"


@pytest.fixture
def household_zone(api) -> ZoneInfo:
    """A zone whose calendar day differs from UTC's right now."""
    name = "Pacific/Kiritimati" if datetime.now(UTC).hour >= 10 else "Pacific/Pago_Pago"
    resp = requests.patch(f"{BASE}/app-settings", json={"timezone": name})
    assert resp.status_code in (200, 204), resp.text
    return ZoneInfo(name)


@pytest.mark.parametrize(("instant", "zone", "day"), [
    (datetime(2027, 1, 1, 21, 0), "Australia/Sydney", date(2027, 1, 2)),
    (datetime(2027, 1, 2, 3, 0, tzinfo=UTC), "America/New_York", date(2027, 1, 1)),
])
def test__household_date__StoredUtcInstant__HouseholdDay(instant, zone, day):
    assert household_date(instant, ZoneInfo(zone)) == day


def test__range_window__StartIsTheHouseholdDay(household_zone):
    body = requests.get(f"{BASE}/reports/range-window", params={"range": "30d"}).json()

    start, end = date.fromisoformat(body["start"]), date.fromisoformat(body["end"])
    assert end == datetime.now(household_zone).date()
    assert end - start == timedelta(days=30)


def test__meals_cooked__CookedJustNow__LandsOnTheHouseholdToday(household_zone):
    with app.app_context():
        repo = SqlAlchemyRepository()
        repo.add(CookEvent(
            recipe_id=None, recipe_name="Toast", meals_cooked=1,
            cooked_by_user_id=None, occurred_at=datetime.now(UTC),
        ))
        repo.save_changes()

    body = requests.get(f"{BASE}/reports/meals-cooked", params={"range": "30d"}).json()

    last = body["timeline"][-1]
    assert last["date"] == datetime.now(household_zone).date().isoformat()
    assert last["cook_count"] >= 1
