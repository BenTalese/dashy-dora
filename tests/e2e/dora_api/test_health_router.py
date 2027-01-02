import requests

#region ---------------- setup ----------------

base_route = 'http://localhost:5170/api/health'

#endregion setup

#region ---------------- health_check tests ----------------


def test__health_check__ApiIsHealthy__GetsOkayResponse(api):
    _Response = requests.get(base_route)

    # the health endpoint now returns a status document
    # ({ok, profile, schema_version, features}) rather than a bare `True`.
    assert _Response.status_code == 200
    assert _Response.headers['Content-Type'] == 'application/json'
    assert _Response.json()['ok'] is True


def test__health_check__reports_db_reachability(api, monkeypatch):
    """19-D3 — `db` says whether the server can reach its database; the
    probe itself stays 200 either way."""
    assert requests.get(base_route).json()["db"] == "ok"

    from dora_api.app import app, db

    def _boom(*_a, **_k):
        raise RuntimeError("db down")
    with app.app_context():
        engine = db.engine
    # Undone before the fixtures clean up, which need the database back.
    with monkeypatch.context() as patch:
        patch.setattr(engine, "connect", _boom)
        resp = requests.get(base_route)
    assert resp.status_code == 200
    assert resp.json()["db"] == "unreachable"


def test__health_check__reports_db_schema_version_alongside_code_head(api):
    """FU-570 — the probe reports the connected DB's *actual* alembic
    revision (`schema_version_db`) next to the code-side head
    (`schema_version`), so a stale DB no longer misleads diagnosis. In the
    e2e env the DB is built via create_all and never alembic-stamped, so
    `schema_version_db` is null — the pinned contract is that the key is
    present (add-not-remove) and reports the DB's reality, not the code head."""
    body = requests.get(base_route).json()
    assert "schema_version" in body, body
    assert "schema_version_db" in body, body
    # create_all'd e2e DB carries no alembic_version row.
    assert body["schema_version_db"] is None, body


def test__health_check__publishes_the_product_search_url_for_every_user(api):
    """Members can't read `/app-settings`, so the Product Search nav entry
    never appeared for them; the URL rides `/health` (finalisation 13-R4)."""
    url = "https://companion.example/search"
    assert requests.patch(
        "http://localhost:5170/api/app-settings", json={"product_search_url": url},
    ).status_code == 200
    try:
        assert requests.get(base_route).json()["products_policy"] == {"search_url": url}
    finally:
        requests.patch("http://localhost:5170/api/app-settings", json={"product_search_url": ""})


def test__health_check__locale_policy_carries_the_household_timezone(api):
    """The SPA's "Today" / "Tomorrow" fell back to the device clock because
    `locale_policy` had no zone; it now carries the household's IANA name."""
    settings = "http://localhost:5170/api/app-settings"
    assert requests.patch(settings, json={"timezone": "Europe/Berlin"}).status_code == 200
    assert requests.get(base_route).json()["locale_policy"]["timezone"] == "Europe/Berlin"


def test__health_check__flags_whether_the_public_url_is_set(api):
    """Scheduled mail can't borrow a request Origin, so an unset public URL
    means dead links; `/health` lets the admin page warn about it."""
    settings = "http://localhost:5170/api/app-settings"
    assert requests.patch(settings, json={"public_url": ""}).status_code == 200
    assert requests.get(base_route).json()["features"]["public_url_configured"] is False
    assert requests.patch(
        settings, json={"public_url": "https://dora.example"},
    ).status_code == 200
    assert requests.get(base_route).json()["features"]["public_url_configured"] is True


#endregion health_check tests
