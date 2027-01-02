"""C-9.8 — web-push subscription endpoints + the push job.

`send_alerts_push` is driven directly (the scheduler is disabled in
test env). Pushes are captured via the `_send_push` test seam — no
real VAPID keys, no real Mozilla/FCM round-trip. The seam matches the
production `send_push(endpoint=, p256dh=, auth=, payload=)` signature.
"""
import uuid
from datetime import date, datetime, timedelta, timezone
from uuid import UUID

import pytest
import requests

from dora_api.app import app
from dora_api.domain.entities.alert_interaction import AlertInteraction
from dora_api.domain.entities.push_subscription import PushSubscription
from dora_api.features.alerts.send_alerts_push import send_alerts_push
from dora_api.infrastructure.push_sender import PushGoneError
from dora_api.persistence.field import EntityField
from dora_api.persistence.sqlalchemy_repository import SqlAlchemyRepository

BASE = "http://localhost:5170/api"


@pytest.fixture(autouse=True)
def _cleanup_push_state():
    """Each test in this module leaves a fresh slate for the next:
    drop every PushSubscription row + any push-stamps on the user's
    interactions. Keeps tests independent without rebuilding the DB."""
    yield
    with app.app_context():
        repo = SqlAlchemyRepository()
        for sub in repo.get(PushSubscription).all():
            repo.remove(sub)
        for row in repo.get(AlertInteraction).all():
            if row.last_pushed_at is not None:
                row.last_pushed_at = None
        repo.save_changes()


def _me_user_id() -> UUID:
    me = requests.get(f"{BASE}/auth/me").json()
    return UUID(me["user_id"])


def _any_stock_level_id() -> str:
    levels = requests.get(f"{BASE}/stock-levels").json().get("items") or []
    return levels[0]["stock_level_id"]


def _create_expired_item(name: str) -> str:
    # Expired yesterday: inside the user's alert discard window (the seeded
    # default is 14 days), so the push job sees it.
    today = date.fromisoformat(requests.get(f"{BASE}/meal-plans/today").json()["today"])
    resp = requests.post(
        f"{BASE}/stock-items",
        json={
            "name": name,
            "stock_level_id": _any_stock_level_id(),
            "expiry_date": (today - timedelta(days=1)).isoformat(),
        },
    )
    assert resp.status_code in (200, 201), resp.text
    return resp.json()["stock_item_id"]


def _delete_item(item_id: str) -> None:
    resp = requests.delete(f"{BASE}/stock-items/{item_id}")
    assert resp.status_code in (200, 204), resp.text


def _subscribe(endpoint: str) -> None:
    resp = requests.post(
        f"{BASE}/alerts/push/subscribe",
        json={
            "endpoint": endpoint,
            "keys": {"p256dh": "test-p256dh-" + uuid.uuid4().hex,
                      "auth": "test-auth-" + uuid.uuid4().hex[:16]},
            "user_agent": "pytest/1.0",
        },
    )
    assert resp.status_code == 204, resp.text


def _captured_sender():
    """Captures `(endpoint, p256dh, auth, payload)` per call."""
    calls: list[dict] = []
    def _capture(**kwargs):
        calls.append(kwargs)
    return calls, _capture


def _subscriptions_for(user_id: UUID) -> list[PushSubscription]:
    with app.app_context():
        repo = SqlAlchemyRepository()
        return repo.get(PushSubscription).all(
            EntityField(PushSubscription, PushSubscription.Fields.USER_ID).eq(user_id)
        )


def _pushed_keys_for(user_id: UUID) -> set[str]:
    with app.app_context():
        repo = SqlAlchemyRepository()
        rows = repo.get(AlertInteraction).all(
            EntityField(AlertInteraction, AlertInteraction.Fields.USER_ID).eq(user_id)
        )
        return {r.alert_key for r in rows if r.last_pushed_at is not None}


_NOW = datetime(2026, 6, 17, 10, 0, tzinfo=timezone.utc)


# ── Endpoint tests ─────────────────────────────────────────────────────


def test__push_subscribe__creates_row_then_upserts(api):
    user_id = _me_user_id()
    endpoint = f"https://test.push/endpoint/{uuid.uuid4().hex}"
    _subscribe(endpoint)

    rows = _subscriptions_for(user_id)
    matching = [r for r in rows if r.endpoint == endpoint]
    assert len(matching) == 1, "subscribe should create exactly one row"

    # Re-subscribing the same endpoint upserts (no second row).
    _subscribe(endpoint)
    rows = _subscriptions_for(user_id)
    matching = [r for r in rows if r.endpoint == endpoint]
    assert len(matching) == 1, "re-subscribe of same endpoint should upsert"


def test__push_unsubscribe__removes_row_and_is_idempotent(api):
    user_id = _me_user_id()
    endpoint = f"https://test.push/endpoint/{uuid.uuid4().hex}"
    _subscribe(endpoint)
    assert any(r.endpoint == endpoint for r in _subscriptions_for(user_id))

    resp = requests.post(
        f"{BASE}/alerts/push/unsubscribe",
        json={"endpoint": endpoint},
    )
    assert resp.status_code == 204, resp.text
    assert not any(r.endpoint == endpoint for r in _subscriptions_for(user_id))

    # Idempotent — a second call against the same (gone) endpoint is a no-op.
    resp = requests.post(
        f"{BASE}/alerts/push/unsubscribe",
        json={"endpoint": endpoint},
    )
    assert resp.status_code == 204, resp.text


def test__push_vapid_public_key__returns_404_when_unconfigured(api):
    # In the test env DORA_VAPID_* env vars aren't set → the endpoint
    # advertises "channel not configured" via a 404, so the SPA renders
    # the toggle as disabled-with-caption (R-014).
    resp = requests.get(f"{BASE}/alerts/push/vapid-public-key")
    assert resp.status_code == 404, resp.text


# ── Job tests ──────────────────────────────────────────────────────────


def test__push_job__sends_actionable_alerts_to_all_subscribed_devices(api):
    user_id = _me_user_id()
    endpoint_a = f"https://test.push/device-a/{uuid.uuid4().hex}"
    endpoint_b = f"https://test.push/device-b/{uuid.uuid4().hex}"
    _subscribe(endpoint_a)
    _subscribe(endpoint_b)
    name = f"push-fanout-{uuid.uuid4().hex[:8]}"
    # An expired-back-in-2020 item also reads as out_of_stock at the
    # seed's first level, so it may produce multiple actionable alerts
    # for the same stock item. The fanout invariant is per-alert-per-
    # device; assert both devices saw the same set of alert_ids.
    _create_expired_item(name)

    calls, sender = _captured_sender()
    sent = send_alerts_push(now=_NOW, _send_push=sender)
    assert sent >= 2, calls

    matching = [c for c in calls if name in c["payload"]["body"]]
    by_endpoint: dict[str, set[str]] = {}
    for c in matching:
        by_endpoint.setdefault(c["endpoint"], set()).add(c["payload"]["alert_id"])

    assert endpoint_a in by_endpoint and endpoint_b in by_endpoint, (
        f"both devices should have received pushes; got endpoints {list(by_endpoint)}"
    )
    assert by_endpoint[endpoint_a] == by_endpoint[endpoint_b], (
        "both devices should see the same set of alert_ids for the new item; "
        f"a={by_endpoint[endpoint_a]} b={by_endpoint[endpoint_b]}"
    )
    # Stamped on the ledger so a second run won't re-push the same key.
    assert _pushed_keys_for(user_id)


def test__push_job__skips_fyi_tier_alerts(api):
    # `low_stock` defaults to FYI (PROPOSAL_ALERTS §5). The job filters
    # FYI items out — push is for things that need a response.
    user_id = _me_user_id()
    _subscribe(f"https://test.push/fyi-test/{uuid.uuid4().hex}")
    name = f"push-fyi-{uuid.uuid4().hex[:8]}"
    # Create at the low-stock level (sequence > 0 but < stocked).
    levels = requests.get(f"{BASE}/stock-levels").json()["items"]
    low_level = next((l for l in levels if "low" in l.get("name", "").lower()), levels[0])
    resp = requests.post(f"{BASE}/stock-items", json={
        "name": name,
        "stock_level_id": low_level["stock_level_id"],
    })
    assert resp.status_code in (200, 201), resp.text

    calls, sender = _captured_sender()
    send_alerts_push(now=_NOW, _send_push=sender)
    # The low-stock alert (if it fired) should NOT show up in pushed
    # bodies. Other actionable alerts from previous tests may push;
    # all we assert is that this specific FYI item isn't pushed.
    assert not any(name in c["payload"]["body"] for c in calls)


def test__push_job__dedups_until_alert_clears_and_refires(api):
    user_id = _me_user_id()
    _subscribe(f"https://test.push/dedup/{uuid.uuid4().hex}")
    name = f"push-dedup-{uuid.uuid4().hex[:8]}"
    item_id = _create_expired_item(name)

    calls, sender = _captured_sender()
    send_alerts_push(now=_NOW, _send_push=sender)
    first = len(calls)
    assert first >= 1

    # Second run with the same alert active → no fresh push for this key.
    send_alerts_push(now=_NOW, _send_push=sender)
    second = len(calls)
    if second > first:
        assert not any(
            name in c["payload"]["body"] for c in calls[first:]
        ), "deduped alert should not re-push"

    # Clearing the underlying item drops the key → cleanup pass clears
    # last_pushed_at. A fresh item with the same name produces a new
    # (different-id) key, so the new key has no prior interaction →
    # fresh push.
    _delete_item(item_id)
    send_alerts_push(now=_NOW, _send_push=sender)
    new_item = _create_expired_item(name)
    pre = len(calls)
    send_alerts_push(now=_NOW, _send_push=sender)
    assert len(calls) > pre, "re-fired condition should push fresh"
    _delete_item(new_item)


def test__push_job__prunes_gone_subscriptions(api):
    user_id = _me_user_id()
    gone_endpoint = f"https://test.push/dead/{uuid.uuid4().hex}"
    live_endpoint = f"https://test.push/live/{uuid.uuid4().hex}"
    _subscribe(gone_endpoint)
    _subscribe(live_endpoint)
    name = f"push-prune-{uuid.uuid4().hex[:8]}"
    _create_expired_item(name)

    def _selective_sender(**kwargs):
        if kwargs["endpoint"] == gone_endpoint:
            raise PushGoneError(gone_endpoint)
        # Live endpoint → succeed silently.

    send_alerts_push(now=_NOW, _send_push=_selective_sender)

    rows = _subscriptions_for(user_id)
    endpoints = {r.endpoint for r in rows}
    assert gone_endpoint not in endpoints, "404/410 endpoint should be pruned"
    assert live_endpoint in endpoints, "live endpoint should remain"


def _network_down(**_kwargs):
    raise OSError("network down")


def test__push_job__NothingDelivered__IsRetriedOnTheNextRun(api):
    user_id = _me_user_id()
    _subscribe(f"https://test.push/retry/{uuid.uuid4().hex}")
    name = f"push-retry-{uuid.uuid4().hex[:8]}"
    _create_expired_item(name)

    assert send_alerts_push(now=_NOW, _send_push=_network_down) == 0
    assert _pushed_keys_for(user_id) == set()

    calls, sender = _captured_sender()
    send_alerts_push(now=_NOW, _send_push=sender)
    assert any(name in c["payload"]["body"] for c in calls)


def test__push_job__LeavesTheDigestsMarksAlone(api):
    """The brief and the deals email keep their "sent" marks in the same table;
    clearing one sends that digest again."""
    from dora_api.features.alerts.send_daily_brief import brief_ledger_key
    from dora_api.features.deals.deals_digest import deals_ledger_key

    user_id = _me_user_id()
    _subscribe(f"https://test.push/digest/{uuid.uuid4().hex}")
    digests = {brief_ledger_key(_NOW.date()), deals_ledger_key(_NOW.date())}
    with app.app_context():
        repo = SqlAlchemyRepository()
        for key in digests:
            repo.add(AlertInteraction(
                user_id=user_id, alert_key=key, created_at=_NOW, last_pushed_at=_NOW,
            ))
        repo.save_changes()

    send_alerts_push(now=_NOW, _send_push=_captured_sender()[1])

    assert digests <= _pushed_keys_for(user_id)


def test__push_job__DeactivatedUser__HearsNothing(api):
    from dora_api.domain.entities.user import User

    user_id = _me_user_id()
    _subscribe(f"https://test.push/parked/{uuid.uuid4().hex}")
    _create_expired_item(f"push-parked-{uuid.uuid4().hex[:8]}")
    with app.app_context():
        repo = SqlAlchemyRepository()
        repo.get(User).by_id(user_id).is_active = False
        repo.save_changes()

    calls, sender = _captured_sender()
    assert send_alerts_push(now=_NOW, _send_push=sender) == 0
    assert calls == []


def _at_household_hour(hour: int) -> datetime:
    from dora_api.features.app_settings.clock import household_timezone
    with app.app_context():
        tz = household_timezone(SqlAlchemyRepository())
    return datetime(2026, 6, 17, hour, 45, tzinfo=tz)


def test__daily_brief__FailedSend__GoesOutOnALaterRunThatEveningOnce(api, monkeypatch):
    from types import SimpleNamespace

    from dora_api.domain.entities.user import User
    from dora_api.features.alerts import send_daily_brief as job

    _subscribe(f"https://test.push/brief/{uuid.uuid4().hex}")
    with app.app_context():
        repo = SqlAlchemyRepository()
        repo.get(User).by_id(_me_user_id()).daily_brief_enabled = True
        repo.save_changes()
    monkeypatch.setattr(job.BuildDailyBriefHandler, "handle", lambda self, **_: SimpleNamespace(
        is_empty=False, title="Tomorrow", body="Dinner: Curry", url="/#/"))

    calls, sender = _captured_sender()
    assert job.send_daily_brief(now=_at_household_hour(19), _send_push=_network_down) == 0
    assert job.send_daily_brief(now=_at_household_hour(20), _send_push=sender) == 1
    assert job.send_daily_brief(now=_at_household_hour(21), _send_push=sender) == 0
    assert len(calls) == 1


def test__deals_email__FailedSend__GoesOutOnALaterRunThatDayOnce(api, monkeypatch):
    from dora_api.domain.entities.user import User
    from dora_api.features.deals import send_deals_email as job
    from dora_api.features.deals.deals_digest import DealLine, DealsDigest

    user_id = _me_user_id()
    send_day = _at_household_hour(7).weekday()
    with app.app_context():
        repo = SqlAlchemyRepository()
        for user in repo.get(User).all():
            user.deals_email_enabled = user.id == user_id
        me = repo.get(User).by_id(user_id)
        me.email_verified = True
        me.send_deals_on_day = send_day
        repo.save_changes()
    line = DealLine("Milk", None, "Coles", None, "$2.00", "$4.00", "$2.00", 50, None)
    monkeypatch.setattr(job, "public_url_ready", lambda: True)
    monkeypatch.setattr(job, "build_digest", lambda *_, **__: DealsDigest([line], "AUD"))

    sent: list[str] = []
    assert job.send_deals_email(now=_at_household_hour(7), _send_email=_network_down) == 0
    assert job.send_deals_email(now=_at_household_hour(8), _send_email=lambda **kw: sent.append(kw["to"])) == 1
    assert job.send_deals_email(now=_at_household_hour(9), _send_email=lambda **kw: sent.append(kw["to"])) == 0
    assert len(sent) == 1


def test__push_job__no_op_when_no_subscriptions(api):
    name = f"push-empty-{uuid.uuid4().hex[:8]}"
    _create_expired_item(name)
    calls, sender = _captured_sender()
    sent = send_alerts_push(now=_NOW, _send_push=sender)
    assert sent == 0
    assert calls == []


def test__push_subscribe__NonHttpsEndpoint__Is400AndNothingStored(api):
    from tests.support import assert_problem

    user_id = _me_user_id()
    for endpoint in (
        "http://169.254.169.254/latest/meta-data",
        "ftp://push.example/x",
        "file:///etc/passwd",
        "https:///no-host",
    ):
        resp = requests.post(f"{BASE}/alerts/push/subscribe", json={
            "endpoint": endpoint,
            "keys": {"p256dh": "k", "auth": "a"},
        })
        assert_problem(resp, 400, field="endpoint")
    assert _subscriptions_for(user_id) == []


def test__push_subscribe__EndpointOwnedByAnotherUser__IsRefusedNotReassigned(api):
    from dora_api.domain.entities.user import User
    from tests.support import assert_problem

    endpoint = f"https://test.push/victim/{uuid.uuid4().hex}"
    with app.app_context():
        repo = SqlAlchemyRepository()
        victim = User(
            email=None, password_hash=None, send_deals_on_day=0,
            username=f"victim-{uuid.uuid4().hex[:8]}",
        )
        repo.add(victim)
        repo.save_changes()
        victim_id = victim.id
        now = datetime.now(timezone.utc)
        repo.add(PushSubscription(
            user_id=victim_id, endpoint=endpoint, p256dh="victim-p256dh",
            auth="victim-auth", user_agent="victim", created_at=now, last_seen_at=now,
        ))
        repo.save_changes()

    resp = requests.post(f"{BASE}/alerts/push/subscribe", json={
        "endpoint": endpoint,
        "keys": {"p256dh": "attacker-p256dh", "auth": "attacker-auth"},
    })

    assert_problem(resp, 422)
    with app.app_context():
        row = SqlAlchemyRepository().get(PushSubscription).one(
            EntityField(PushSubscription, PushSubscription.Fields.ENDPOINT).eq(endpoint)
        )
        assert row.user_id == victim_id
        assert row.p256dh == "victim-p256dh"
        assert row.auth == "victim-auth"


def test__push_subscribe__SameBrowserKeysUnderNewUser__MovesTheRow(api):
    """A shared device: same browser subscription (endpoint + key pair),
    now signed in as a different user — that's proof of possession, so the
    row moves rather than erroring."""
    from dora_api.domain.entities.user import User

    endpoint = f"https://test.push/shared/{uuid.uuid4().hex}"
    with app.app_context():
        repo = SqlAlchemyRepository()
        previous = User(
            email=None, password_hash=None, send_deals_on_day=0,
            username=f"prev-{uuid.uuid4().hex[:8]}",
        )
        repo.add(previous)
        repo.save_changes()
        now = datetime.now(timezone.utc)
        repo.add(PushSubscription(
            user_id=previous.id, endpoint=endpoint, p256dh="shared-p256dh",
            auth="shared-auth", user_agent="tablet", created_at=now, last_seen_at=now,
        ))
        repo.save_changes()

    resp = requests.post(f"{BASE}/alerts/push/subscribe", json={
        "endpoint": endpoint,
        "keys": {"p256dh": "shared-p256dh", "auth": "shared-auth"},
    })

    assert resp.status_code == 204, resp.text
    assert any(r.endpoint == endpoint for r in _subscriptions_for(_me_user_id()))
