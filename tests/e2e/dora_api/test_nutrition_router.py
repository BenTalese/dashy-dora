"""e2e for /api/nutrition — the unified food lookup and source status.

The unit suite (`tests/test_nutrition_lookup.py`) pins ranking and source
fan-out with the network stubbed. What only a real request can prove is the
**repository query path**: `contains` / `Or` / `in_` against real
`NutritionFood` + `NutritionPortion` rows, the auth posture, and that portions
are batch-loaded onto results rather than coming back empty (the mapping has no
relationship object by design, so a missed join fails silently as "no portions"
and would quietly make every recipe ingredient unconvertible).
"""
from datetime import datetime, timezone
from urllib.error import HTTPError
from uuid import uuid4

import pytest
import requests

from dora_api.app import app, db
from dora_api.domain.entities.nutrition_food import (
    NUTRITION_SOURCE_USDA_SR_LEGACY, NutritionFood,
)
from dora_api.domain.entities.nutrition_portion import NutritionPortion
from dora_api.persistence.sqlalchemy_repository import SqlAlchemyRepository
from tests.factories import make_stock_item
from tests.support import assert_problem

BASE = "http://localhost:5170/api"
LOOKUP = f"{BASE}/nutrition/lookup"
SOURCES = f"{BASE}/nutrition/sources"
IMPORT = f"{BASE}/nutrition/datasets/import"


def _offline(repo) -> None:  # noqa: ANN001
    """Switch off the live sources for the duration of a test.

    Without this every text lookup reaches Open Food Facts for real — which
    makes the suite network-dependent, slow, and quietly different depending on
    whether the machine is online. The live-source fan-out is pinned with stubs
    in `tests/test_nutrition_lookup.py`; here we're testing the local query
    path, so the network stays out of it.
    """
    from dora_api.features.app_settings.access import get_or_create_app_setting
    setting = get_or_create_app_setting(repo)
    setting.nutrition_off_lookup_enabled = False
    setting.nutrition_usda_api_key = ""
    repo.save_changes()


def _seed_foods() -> dict:
    """Insert a small catalogue directly. Ids are returned so assertions can
    target rows rather than depending on whatever else the seed left behind."""
    ids = {}
    with app.app_context():
        repo = SqlAlchemyRepository()
        _offline(repo)
        now = datetime.now(timezone.utc)

        banana = NutritionFood(
            id=uuid4(), source=NUTRITION_SOURCE_USDA_SR_LEGACY, source_ref=f"b-{uuid4().hex[:8]}",
            name="Bananas, raw", kcal_per_100g=89.0, protein_g_per_100g=1.09,
            imported_at=now,
        )
        powder = NutritionFood(
            id=uuid4(), source=NUTRITION_SOURCE_USDA_SR_LEGACY, source_ref=f"p-{uuid4().hex[:8]}",
            name="Bananas, dehydrated, or banana powder", kcal_per_100g=346.0,
            imported_at=now,
        )
        beans = NutritionFood(
            id=uuid4(), source=NUTRITION_SOURCE_USDA_SR_LEGACY, source_ref=f"c-{uuid4().hex[:8]}",
            name="Baked beans, tomato sauce", kcal_per_100g=80.0,
            barcode="9300675024235", imported_at=now,
        )
        for food in (banana, powder, beans):
            repo.add(food)
        repo.add(NutritionPortion(
            id=uuid4(), nutrition_food_id=banana.id,
            amount=1, measure="medium", gram_weight=118.0,
        ))
        repo.save_changes()
        ids = {
            "banana": str(banana.id),
            "powder": str(powder.id),
            "beans": str(beans.id),
        }
    return ids


#region ---------------- auth posture ----------------


def test__nutrition__Anonymous__401OnLookupAndSources(api):
    anon = requests.Session()
    assert_problem(anon.get(f"{LOOKUP}?q=banana"), 401)
    assert_problem(anon.get(SOURCES), 401)


def test__dataset_import__UnknownDataset__IsRejectedAndNamesWhatWasSent(api):
    """The admin gate itself is pinned by test_route_auth_enforcement; this
    covers the request-shape guard behind it.

    **Asserting the echoed name is the whole point.** The original version of
    this test asserted only "400", and passed for two years' worth of the wrong
    reason: the endpoint never registered a request-body schema, so the body was
    always `None`, every dataset name became `''`, and the *download button was
    dead in production* while the test stayed green. A 400 assertion that
    doesn't check *why* can't tell a working guard from a broken pipe.
    """
    resp = requests.post(IMPORT, json={"source": "not-a-dataset"})
    assert_problem(resp, 400)
    assert "not-a-dataset" in resp.json()["title"], resp.text


def test__dataset_import__ValidBody__ReachesTheHandler(api):
    """A real dataset name must get past the request-shape guard. Sending a
    deliberately unreachable URL keeps the test hermetic: the import starts, the
    worker fails on its own, and what's proven here is that the *body arrived*
    (the failure text names the URL, not an empty dataset)."""
    resp = requests.post(IMPORT, json={
        "source": "usda_sr_legacy",
        "url": "http://127.0.0.1:9/never-served.zip",
    })
    assert resp.status_code == 200, resp.text
    sr_legacy = next(
        s for s in resp.json()["sources"] if s["id"] == "usda_sr_legacy"
    )
    assert sr_legacy["phase"] in {"downloading", "parsing", "error"}


def test__resolve_food__AlreadyLocal__ReturnsTheStoredRow(api):
    """Proves the request body actually reaches this endpoint.

    Same defect class as the import button: `resolve` read its body via
    `get_request_body()` without registering a schema, so every request became
    "source and source_ref are required" and **no live suggestion could ever be
    linked to a stock item**. Resolving an already-local row keeps it hermetic —
    the branch returns before any network call.
    """
    _seed_foods()
    with app.app_context():
        repo = SqlAlchemyRepository()
        food = next(
            f for f in repo.get(NutritionFood).all() if f.name == "Bananas, raw"
        )
        source, source_ref, food_id = food.source, food.source_ref, str(food.id)

    resp = requests.post(f"{BASE}/nutrition/foods/resolve", json={
        "source": source, "source_ref": source_ref,
    })
    assert resp.status_code == 200, resp.text
    assert resp.json()["id"] == food_id


def test__resolve_food__MissingFields__RejectedByTheSchema(api):
    assert_problem(requests.post(f"{BASE}/nutrition/foods/resolve", json={}), 400)


def test__resolve_food__SourceRefLongerThanTheColumn__RejectedByTheSchema(api):
    # `NutritionFood.source_ref` is String(64); the request used to allow 100,
    # which Postgres refuses on insert (500) instead of a 400 here.
    resp = requests.post(f"{BASE}/nutrition/foods/resolve", json={
        "source": "off", "source_ref": "9" * 65,
    })
    assert_problem(resp, 400, field="source_ref")


#endregion

#region ---------------- sources ----------------


def test__sources__ReportsBothDatasetsWithTheirDefaultUrls(api):
    body = requests.get(SOURCES).json()

    datasets = {s["id"]: s for s in body["sources"] if s["kind"] == "dataset"}
    assert set(datasets) == {"usda_foundation", "usda_sr_legacy"}
    for dataset in datasets.values():
        assert dataset["default_url"].startswith("https://")
        assert dataset["phase"] in {"idle", "downloading", "parsing", "saving", "done", "error"}
    # OFF is a source too, and needs no key — just permission.
    assert any(s["id"] == "off" and s["kind"] == "web" for s in body["sources"])


def test__sources__DatasetAvailability__TracksRowsNotAFlag(api):
    _seed_foods()
    body = requests.get(SOURCES).json()

    sr_legacy = next(s for s in body["sources"] if s["id"] == "usda_sr_legacy")
    assert sr_legacy["available"] is True
    assert sr_legacy["food_count"] >= 3


#endregion

#region ---------------- lookup ----------------


def test__lookup__ShortQuery__ReturnsNothingWithoutAskingAnySource(api):
    _seed_foods()   # also takes the live sources offline
    body = requests.get(f"{LOOKUP}?q=b").json()

    assert body["results"] == []
    assert body["sources_queried"] == []


def test__lookup__NameSubstring__MatchesLocalCatalogue(api):
    _seed_foods()
    body = requests.get(f"{LOOKUP}?q=banana").json()

    names = [r["name"] for r in body["results"]]
    assert "Bananas, raw" in names
    assert "Bananas, dehydrated, or banana powder" in names


def test__lookup__EveryResultCarriesSourceAndLabel(api):
    _seed_foods()
    body = requests.get(f"{LOOKUP}?q=banana").json()

    for result in body["results"]:
        assert result["source"]
        assert result["source_label"]


def test__lookup__PrefixMatch__RanksAboveLongerQualifiedName(api):
    _seed_foods()
    body = requests.get(f"{LOOKUP}?q=banana").json()

    local = [r for r in body["results"] if r["id"]]
    assert local[0]["name"] == "Bananas, raw"


def test__lookup__Portions__AreBatchLoadedOntoResults(api):
    ids = _seed_foods()
    body = requests.get(f"{LOOKUP}?q=banana").json()

    banana = next(r for r in body["results"] if r["id"] == ids["banana"])
    assert banana["portions"] == [
        {"amount": 1.0, "measure": "medium", "gram_weight": 118.0},
    ]


def test__lookup__TypedBarcode__MatchesLocallyAndIsFlaggedExact(api):
    ids = _seed_foods()
    body = requests.get(f"{LOOKUP}?q=9300675024235").json()

    assert body["is_barcode"] is True
    top = body["results"][0]
    assert top["id"] == ids["beans"]
    assert top["match"] == "barcode"
    assert top["exact"] is True


def test__lookup__DigitsThatArentAnEanLength__AreTreatedAsText(api):
    _seed_foods()   # also takes the live sources offline
    body = requests.get(f"{LOOKUP}?q=500").json()

    # "500" is someone searching for a 500g thing, not scanning a barcode.
    assert body["is_barcode"] is False


#endregion

#region ---------------- stock-item link round-trip ----------------


def _make_stock_item(name: str) -> str:
    # `/stock-levels` is enveloped under `items`, like the other list reads.
    levels = requests.get(f"{BASE}/stock-levels").json()["items"]
    created = make_stock_item(stock_level_id=levels[0]["stock_level_id"], name=name)
    return created["stock_item_id"]


def test__stock_item__LinkFood__RoundTripsOntoTheDetail(api):
    ids = _seed_foods()
    item_id = _make_stock_item(f"Bananas {uuid4().hex[:6]}")

    patch = requests.patch(f"{BASE}/stock-items/{item_id}", json={
        "nutrition_food_id": ids["banana"],
    })
    assert patch.status_code in (200, 204), patch.text

    detail = requests.get(f"{BASE}/stock-items/{item_id}/detail").json()
    assert detail["nutrition_food"]["nutrition_food_id"] == ids["banana"]
    assert detail["nutrition_food"]["name"] == "Bananas, raw"
    # The source travels with it so the detail page can say where the numbers
    # came from, same as the picker does.
    assert detail["nutrition_food"]["source_label"] == "USDA SR Legacy"
    assert detail["nutrition_food"]["kcal_per_100g"] == 89.0


def test__stock_item__ClearFlag__UnlinksTheFood(api):
    ids = _seed_foods()
    item_id = _make_stock_item(f"Bananas {uuid4().hex[:6]}")
    requests.patch(f"{BASE}/stock-items/{item_id}", json={
        "nutrition_food_id": ids["banana"],
    })

    resp = requests.patch(f"{BASE}/stock-items/{item_id}", json={
        "clear_nutrition_food": True,
    })
    assert resp.status_code in (200, 204), resp.text

    detail = requests.get(f"{BASE}/stock-items/{item_id}/detail").json()
    assert detail["nutrition_food"] is None


def test__stock_item__UnlinkedItem__ReportsNullNotAnEmptyObject(api):
    item_id = _make_stock_item(f"Plain {uuid4().hex[:6]}")

    detail = requests.get(f"{BASE}/stock-items/{item_id}/detail").json()
    # Null is the honest default — a link only exists because someone
    # confirmed one, so there's nothing to imply otherwise.
    assert detail["nutrition_food"] is None


def test__stock_item__UnrelatedPatch__LeavesTheLinkAlone(api):
    ids = _seed_foods()
    item_id = _make_stock_item(f"Bananas {uuid4().hex[:6]}")
    requests.patch(f"{BASE}/stock-items/{item_id}", json={
        "nutrition_food_id": ids["banana"],
    })

    requests.patch(f"{BASE}/stock-items/{item_id}", json={"is_essential": True})

    detail = requests.get(f"{BASE}/stock-items/{item_id}/detail").json()
    assert detail["nutrition_food"]["nutrition_food_id"] == ids["banana"]


#endregion


def _add_foods(rows: list[dict]) -> None:
    with app.app_context():
        repo = SqlAlchemyRepository()
        _offline(repo)
        for row in rows:
            repo.add(NutritionFood(
                id=uuid4(), source=NUTRITION_SOURCE_USDA_SR_LEGACY, kcal_per_100g=50.0, **row))
        repo.save_changes()


def test__lookup__ManyRowsMatch__ThePlainFoodIsNotCutOff(api):
    _add_foods([
        {"source_ref": f"z-{i}", "name": f"Soup, zorbit and noodle, variety {i}"} for i in range(40)
    ] + [
        {"source_ref": "z-plain", "name": "Zorbits, raw"},
        {"source_ref": "z-prefix", "name": "Zorbitade"},
    ])

    names = [r["name"] for r in requests.get(LOOKUP, params={"q": "zorbit"}).json()["results"]]
    assert names[:2] == ["Zorbits, raw", "Zorbitade"]


def test__lookup__Singular__FindsAPluralThatIsSpeltDifferently(api):
    _add_foods([{"source_ref": "q-1", "name": "Quonkberries, raw"}])

    for query in ("quonkberry", "quonkberries"):
        names = [r["name"] for r in requests.get(LOOKUP, params={"q": query}).json()["results"]]
        assert names == ["Quonkberries, raw"], query


@pytest.mark.parametrize("error", [
    HTTPError("https://x", 429, "Too Many Requests", None, None),
    HTTPError("https://x", 503, "Service Unavailable", None, None),
    ConnectionResetError("reset by peer"),
])
def test__resolve_food__ServiceBusyOrDropped__SaysSoInsteadOf500(api, monkeypatch, error):
    from dora_api.features.nutrition import lookup

    def fail(*_args, **_kwargs):
        raise error

    monkeypatch.setattr(lookup, "urlopen", fail)
    monkeypatch.setattr(lookup, "_RETRY_DELAY_SECONDS", 0)
    resp = requests.post(f"{BASE}/nutrition/foods/resolve", json={
        "source": "off", "source_ref": "9300675099999",
    })
    assert resp.status_code == 422, resp.text
    assert resp.json()["errors"][""][0]["msg"] == (
        "Open Food Facts isn't answering right now. Try again in a minute.")


#region ---------------- dataset persistence (FU-639) ----------------


def test__replace_dataset__PortionsSurviveTheRepositoryIdReassignment(api):
    """The import wrote 14,449 portions pointing at ids that never existed.

    `repository.add()` assigns a **fresh** id to every entity it stores, so the
    `NutritionFood.id` values the parser generated were discarded on the way in
    — while the portions it had already built still referenced them. Result: a
    foreign-key violation on the first flush, and a download button that
    downloaded, parsed, and then threw the whole dataset away. Nothing caught it
    because the parser tests never touch a database and the seeded e2e fixtures
    read `food.id` *after* adding.

    This drives the real persistence path and asserts the link survives.
    """
    from dora_api.features.nutrition.dataset_import import (
        ParsedPortion, _replace_dataset,
    )

    source = NUTRITION_SOURCE_USDA_SR_LEGACY
    ref_a, ref_b = f"fk-{uuid4().hex[:8]}", f"fk-{uuid4().hex[:8]}"
    foods = [
        NutritionFood(id=uuid4(), source=source, source_ref=ref_a,
                      name="FK Probe Flour", kcal_per_100g=364.0),
        NutritionFood(id=uuid4(), source=source, source_ref=ref_b,
                      name="FK Probe Banana", kcal_per_100g=89.0),
    ]
    portions = [
        ParsedPortion(fdc_id=ref_a, amount=1, measure="cup", gram_weight=125.0),
        ParsedPortion(fdc_id=ref_b, amount=1, measure="medium", gram_weight=118.0),
    ]

    with app.app_context():
        _replace_dataset(SqlAlchemyRepository(), source, foods, portions)

        repo = SqlAlchemyRepository()
        stored = {f.source_ref: f for f in repo.get(NutritionFood).all()}
        assert ref_a in stored and ref_b in stored
        stored_ids = {f.id for f in stored.values()}
        rows = repo.get(NutritionPortion).all()
        # Every portion resolves to a food that is actually in the table.
        assert rows, "no portions were stored at all"
        assert all(p.nutrition_food_id in stored_ids for p in rows)
        # And each one landed against its own food, not just *a* food.
        by_food = {p.nutrition_food_id: p.measure for p in rows}
        assert by_food[stored[ref_a].id] == "cup"
        assert by_food[stored[ref_b].id] == "medium"


#endregion


def test__replace_dataset__LinkedItems__KeepTheirFood(api):
    from dora_api.features.nutrition.dataset_import import ParsedPortion, _replace_dataset

    def release(*rows: tuple[str, str, float]) -> list[NutritionFood]:
        return [
            NutritionFood(id=uuid4(), source="usda_sr_legacy", source_ref=ref, name=name, kcal_per_100g=kcal)
            for ref, name, kcal in rows
        ]

    with app.app_context():
        repo = SqlAlchemyRepository()
        _replace_dataset(repo, "usda_sr_legacy", release(
            ("keep", "Flour", 364.0), ("gone", "Retired food", 100.0),
        ), [ParsedPortion(fdc_id="keep", amount=1, measure="cup", gram_weight=125.0)])
        ids = {f.source_ref: f.id for f in repo.get(NutritionFood).all()}

    kept_item, orphan_item = _make_stock_item("Relink flour"), _make_stock_item("Relink orphan")
    for item, ref in ((kept_item, "keep"), (orphan_item, "gone")):
        requests.patch(f"{BASE}/stock-items/{item}", json={"nutrition_food_id": str(ids[ref])})

    with app.app_context():
        unlinked = _replace_dataset(SqlAlchemyRepository(), "usda_sr_legacy", release(
            ("keep", "Flour, white", 360.0), ("new", "New food", 10.0),
        ), [ParsedPortion(fdc_id="keep", amount=1, measure="cup", gram_weight=130.0)])
        assert unlinked == 1

    def food_of(item: str) -> dict | None:
        return requests.get(f"{BASE}/stock-items/{item}/detail").json()["nutrition_food"]

    assert food_of(kept_item)["name"] == "Flour, white"
    assert food_of(orphan_item) is None
    with app.app_context():
        rows = SqlAlchemyRepository().get(NutritionPortion).all()
        assert [p.gram_weight for p in rows if p.nutrition_food_id == ids["keep"]] == [130.0]


def test__replace_dataset__FailsPartWay__LeavesTheOldFoodsInPlace(api):
    from dora_api.features.nutrition.dataset_import import ParsedPortion, _replace_dataset

    def food(name: str) -> NutritionFood:
        return NutritionFood(id=uuid4(), source="usda_sr_legacy", source_ref="same", name=name, kcal_per_100g=1.0)

    with app.app_context():
        _replace_dataset(SqlAlchemyRepository(), "usda_sr_legacy", [food("Before")], [])
        broken = ParsedPortion(fdc_id="same", amount=1, measure="cup", gram_weight=None)
        with pytest.raises(Exception):
            _replace_dataset(SqlAlchemyRepository(), "usda_sr_legacy", [food("After")], [broken])

        names = [f.name for f in SqlAlchemyRepository().get(NutritionFood).all() if f.source_ref == "same"]
        assert names == ["Before"]


def test__sources__DatasetImportedBeforeCategories__AsksForAReimport(api):
    # FU-750 / FU-645: no categorised row at all means the import predates the
    # food groups and extra nutrients; one categorised row means it doesn't.
    def sr_legacy() -> dict:
        return next(s for s in requests.get(SOURCES).json()["sources"] if s["id"] == "usda_sr_legacy")

    with app.app_context():
        repo = SqlAlchemyRepository()
        repo.add(NutritionFood(id=uuid4(), source="usda_sr_legacy", imported_at=datetime.now(timezone.utc), source_ref=f"old-{uuid4().hex[:8]}",
                                     name="Old row", kcal_per_100g=100.0))
        repo.save_changes()
        already_categorised = db.session.execute(
            db.text("SELECT COUNT(*) FROM \"NutritionFood\" WHERE source = 'usda_sr_legacy' AND food_category IS NOT NULL")
        ).scalar()
    if not already_categorised:
        assert sr_legacy()["needs_reimport"] is True

    with app.app_context():
        repo = SqlAlchemyRepository()
        repo.add(NutritionFood(id=uuid4(), source="usda_sr_legacy", imported_at=datetime.now(timezone.utc), source_ref=f"new-{uuid4().hex[:8]}",
                                     name="New row", kcal_per_100g=100.0, food_category="Vegetables and Vegetable Products"))
        repo.save_changes()
    assert sr_legacy()["needs_reimport"] is False
