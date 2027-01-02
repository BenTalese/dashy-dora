"""Shopping, product and waste writes that must leave other records right.

From the 2027-01 review: a receipt's total moved with later shops, two devices
put one item on a list twice, a second size took the first size's price, and so
on.
"""
from datetime import date, datetime, timedelta, timezone
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
import requests

from dora_api.app import app, db
from dora_api.domain.entities.barcode import Barcode
from dora_api.domain.entities.meal_plan_entry import MealPlanEntry
from dora_api.domain.entities.product import Product
from dora_api.domain.entities.stock_item_price_observation import (
    StockItemPriceObservation)
from dora_api.features.recipes.recipe_cost import _unit_price_map
from dora_api.features.shopping_lists import manage_shopping_list_lines
from dora_api.features.stock_items.update_stock_item import UpdateStockItemHandler
from dora_api.persistence.sqlalchemy_repository import SqlAlchemyRepository
from tests.factories import make_stock_item

BASE = "http://localhost:5170/api"
LISTS = f"{BASE}/shopping-lists"


@pytest.fixture(autouse=True)
def _running_api(api):
    yield


def _level(sequence: int) -> str:
    levels = requests.get(f"{BASE}/stock-levels").json()["items"]
    return next(l["stock_level_id"] for l in levels if l["sequence"] == sequence)


def _item(sequence: int = 0) -> str:
    return make_stock_item(
        stock_level_id=_level(sequence), name=f"I-{uuid4().hex[:8]}")["stock_item_id"]


def _level_of(item_id: str) -> str:
    return requests.get(f"{BASE}/stock-items/{item_id}/detail").json()["stock_level_id"]


def _list(**body) -> str:
    resp = requests.post(LISTS, json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()["shopping_list_id"]


def _add(list_id: str, **body) -> requests.Response:
    return requests.post(f"{LISTS}/{list_id}/lines", json=body)


def _detail(list_id: str) -> dict:
    return requests.get(f"{LISTS}/{list_id}").json()


def _buy(list_id: str, item_id: str, **fields) -> None:
    line_id = _add(list_id, stock_item_id=item_id).json()["line_id"]
    resp = requests.patch(
        f"{LISTS}/{list_id}/lines/{line_id}", json={"is_ticked": True, **fields})
    assert resp.status_code in (200, 204), resp.text
    assert requests.post(f"{LISTS}/{list_id}/finish").status_code == 200


def _product(name: str, **overrides) -> requests.Response:
    return requests.post(f"{BASE}/products", json={
        "name": name, "store_name": "Woolworths", "merchant_stockcode": None,
        "brand": None, "price_now": 2.0, "is_active": True, "is_available": True,
        "size": "1 L", "size_unit": "L", "size_value": 1.0, **overrides,
    })


def test__delete_list__ActiveWithTickedItem__LeavesTheStockLevel():
    item_id, list_id = _item(2), _list()
    line_id = _add(list_id, stock_item_id=item_id).json()["line_id"]
    requests.patch(f"{LISTS}/{list_id}/lines/{line_id}", json={"is_ticked": True})
    assert _level_of(item_id) == _level(0)

    assert requests.delete(f"{LISTS}/{list_id}").status_code == 204

    assert _level_of(item_id) == _level(0)


def test__finished_list__LaterShop__LeavesItsTotalAlone():
    item_id = _item()
    first = _list()
    _buy(first, item_id)
    before = _detail(first)["totals"]["total_price"]

    _buy(_list(), item_id, actual_unit_price=9.5)

    assert _detail(first)["totals"]["total_price"] == before


def test__finished_list__OfferChangesLater__KeepsThePriceOfTheDay():
    name = f"P-{uuid4().hex[:8]}"
    product_id = _product(name, price_now=3.0).json()["id"]
    item_id, list_id = _item(), _list()
    line_id = _add(
        list_id, stock_item_id=item_id, selected_product_id=product_id).json()["line_id"]
    requests.patch(f"{LISTS}/{list_id}/lines/{line_id}", json={"is_ticked": True})
    requests.post(f"{LISTS}/{list_id}/finish")
    before = _detail(list_id)["totals"]["total_price"]

    assert _product(name, price_now=8.0).json()["offer_appended"] is True

    assert (before, _detail(list_id)["totals"]["total_price"]) == (3.0, 3.0)


def test__add_line__LocksTheListBeforeReadingIt(monkeypatch):
    """The list is held before the "already on it" read, so nothing can land
    between that read and the insert."""
    order: list[str] = []
    lock = manage_shopping_list_lines.serialise_on
    repository_class = manage_shopping_list_lines.SqlAlchemyRepository
    get = repository_class.get

    def _lock(repository, entity_type, entity_id):
        order.append("lock")
        lock(repository, entity_type, entity_id)

    def _get(self, entity_type):
        order.append(entity_type.__name__)
        return get(self, entity_type)

    item_id, list_id = _item(), _list()
    monkeypatch.setattr(manage_shopping_list_lines, "serialise_on", _lock)
    monkeypatch.setattr(repository_class, "get", _get)

    assert _add(list_id, stock_item_id=item_id).status_code == 200

    after_lock = order[order.index("lock"):]
    assert "ShoppingListLine" in after_lock
    assert "ShoppingListLine" not in order[:order.index("lock")]
    assert "ShoppingList" not in order[:order.index("lock")]


@pytest.mark.parametrize("field", ["selected_product_id", "planned_store_id"])
def test__add_line__UnknownProductOrStore__NotFound(field):
    list_id = _list()

    resp = _add(list_id, stock_item_id=_item(), **{field: str(uuid4())})

    assert resp.status_code == 404, resp.text
    assert _detail(list_id)["lines"] == []


def test__list_label__UsesTheHouseholdDay():
    previous = requests.get(f"{BASE}/app-settings").json()["timezone"]
    now = datetime.now(timezone.utc)
    zone = next(
        z for z in ("Pacific/Kiritimati", "Pacific/Pago_Pago")
        if now.astimezone(ZoneInfo(z)).date() != now.date()
    )
    requests.patch(f"{BASE}/app-settings", json={"timezone": zone})
    try:
        list_id = _list()
        rows = requests.get(LISTS).json()
        rows = rows["items"] if isinstance(rows, dict) else rows
        row = next(r for r in rows if r["shopping_list_id"] == list_id)
        assert row["effective_date"] == now.astimezone(ZoneInfo(zone)).date().isoformat()
    finally:
        requests.patch(f"{BASE}/app-settings", json={"timezone": previous})


def test__create_product__AnotherSize__IsAnotherProduct():
    name = f"Milk-{uuid4().hex[:8]}"
    one_litre = _product(name).json()

    two_litre = _product(name, size="2 L", size_value=2.0, price_now=3.5).json()
    same_size = _product(
        name, size="1000 ml", size_unit="ml", size_value=1000, price_now=2.5).json()

    assert two_litre["created"] is True
    assert two_litre["id"] != one_litre["id"]
    assert (same_size["created"], same_size["id"]) == (False, one_litre["id"])


def test__delete_product__KeepsThePantryItemsLineAndBarcode():
    product_id = _product(f"P-{uuid4().hex[:8]}").json()["id"]
    item_id, list_id = _item(), _list()
    line_id = _add(list_id, stock_item_id=item_id, product_id=product_id).json()["line_id"]
    code = f"93{uuid4().int % 10**11:011d}"
    with app.app_context():
        db.session.add(Barcode(
            barcode=code, stock_item_id=UUID(item_id), product_id=UUID(product_id),
            created_at=datetime.now(timezone.utc)))
        db.session.commit()

    assert requests.delete(f"{BASE}/products/{product_id}").status_code == 204

    line = next(l for l in _detail(list_id)["lines"] if l["line_id"] == line_id)
    assert (line["stock_item_id"], line["product_id"]) == (item_id, None)
    with app.app_context():
        barcode = db.session.query(Barcode).filter(Barcode.barcode == code).one()
        assert (str(barcode.stock_item_id), barcode.product_id) == (item_id, None)


def test__delete_product__ItemAlreadyHasItsOwnLine__LeavesOneLine():
    product_id = _product(f"P-{uuid4().hex[:8]}").json()["id"]
    item_id, list_id = _item(), _list()
    nested = _add(list_id, stock_item_id=item_id, product_id=product_id).json()["line_id"]
    own = _add(list_id, stock_item_id=item_id).json()["line_id"]
    assert nested != own

    assert requests.delete(f"{BASE}/products/{product_id}").status_code == 204

    assert [l["line_id"] for l in _detail(list_id)["lines"]] == [own]


def test__correct_price__TypingASize__MakesTheBoughtPriceCount():
    """Finishing a list logs "1 ea" of unknown size; correcting it to 2 kg gives
    the item a price per kilo."""
    item_id = _item()
    _buy(_list(), item_id, actual_unit_price=6.0)
    url = f"{BASE}/stock-items/{item_id}/price-observations"
    with app.app_context():
        observation = db.session.query(StockItemPriceObservation).filter(
            StockItemPriceObservation.stock_item_id == UUID(item_id)).one()
        assert observation.is_sizeless
        observation_id = observation.id

    resp = requests.put(f"{url}/{observation_id}", json={
        "total_price": 6.0, "total_measure": 2, "unit": "kg"})

    assert resp.status_code == 204, resp.text
    with app.app_context():
        assert not db.session.get(StockItemPriceObservation, observation_id).is_sizeless


def _recipe(item_id: str) -> str:
    resp = requests.post(f"{BASE}/recipes", json={
        "name": f"R-{uuid4().hex[:8]}", "servings": 2,
        "ingredients": [{"stock_item_id": item_id, "quantity": 100, "unit": "g"}],
    })
    assert resp.status_code == 201, resp.text
    return resp.json()["recipe_id"]


def test__generate_from_plan_week__OnlyShopsForMealsStillToCook():
    """A day gone by needs nothing, and neither do the later days of a batch
    whose one cook is done, even when that cook was before the week asked for."""
    today = date.fromisoformat(requests.get(f"{BASE}/meal-plans/today").json()["today"])
    past, leftover, upcoming = _item(2), _item(2), _item(2)
    leftover_recipe = _recipe(leftover)

    def entry(recipe_id: str, days: int, **extra) -> dict:
        return {
            "recipe_id": recipe_id, "servings": 2, "slot": "Dinner",
            "scheduled_for": (today + timedelta(days=days)).isoformat(), **extra,
        }

    resp = requests.post(f"{BASE}/meal-plans", json={
        "start_date": today.isoformat(), "entries": [
            entry(_recipe(past), 0),
            entry(leftover_recipe, 0, cook_key="batch"),
            entry(leftover_recipe, 2, cook_key="batch"),
            entry(_recipe(upcoming), 1),
        ]})
    assert resp.status_code == 201, resp.text
    with app.app_context():
        for row in db.session.query(MealPlanEntry).filter(MealPlanEntry.scheduled_for == today):
            if str(row._recipe_id) == leftover_recipe:
                row.scheduled_for = today - timedelta(days=2)
                row.consumed_at = datetime.now(timezone.utc)
            else:
                row.scheduled_for = today - timedelta(days=1)
        db.session.commit()

    resp = requests.post(f"{LISTS}/auto-generate", json={
        "sources": {"meal_plan_week": (today - timedelta(days=1)).isoformat()}})

    assert resp.status_code == 200, resp.text
    on_list = {line["stock_item_id"] for line in resp.json()["lines"]}
    assert upcoming in on_list
    assert not on_list & {past, leftover}


def test__placeholder_price__IsNotAPrice():
    """A companion-sent product waits at 0.00 until its first price arrives."""
    product_id = _product(f"P-{uuid4().hex[:8]}").json()["id"]
    item_id, list_id = _item(), _list()
    resp = requests.post(
        f"{BASE}/stock-items/{item_id}/products", json={"product_id": product_id})
    assert resp.status_code in (200, 201, 204), resp.text
    _add(list_id, stock_item_id=item_id)
    with app.app_context():
        repository = SqlAlchemyRepository()
        assert _unit_price_map(repository, [UUID(item_id)])[0]
        product = repository.get(Product).include("current_offer").by_id(UUID(product_id))
        product.current_offer.price_now = 0.0
        db.session.commit()
        assert not _unit_price_map(repository, [UUID(item_id)])[0]

    assert [o["price_now"] for o in _detail(list_id)["lines"][0]["offers"]] == [None]


def test__bulk_waste__RepeatedId__IsOneEvent():
    item_id = _item(1)

    resp = requests.post(f"{BASE}/waste/events/bulk", json={
        "stock_item_ids": [item_id, item_id], "reason": "expired"})

    assert resp.status_code in (200, 201), resp.text
    events = requests.get(f"{BASE}/waste/events?limit=200").json()["events"]
    assert sum(1 for e in events if e["stock_item_id"] == item_id) == 1


def test__bulk_waste__FailurePartWay__SavesNothing(monkeypatch):
    first, second = _item(1), _item(1)
    for item_id in (first, second):
        requests.patch(f"{BASE}/stock-items/{item_id}", json={"expiry_date": "2027-01-01"})
    handle = UpdateStockItemHandler.handle

    def _fail_on_second(self, request, stock_item_id, **kwargs):
        if str(stock_item_id) == second:
            raise RuntimeError("boom")
        return handle(self, request, stock_item_id, **kwargs)

    monkeypatch.setattr(UpdateStockItemHandler, "handle", _fail_on_second)
    resp = requests.post(f"{BASE}/waste/events/bulk", json={
        "stock_item_ids": [first, second], "reason": "expired"})

    assert resp.status_code == 500
    events = requests.get(f"{BASE}/waste/events?limit=200").json()["events"]
    assert not [e for e in events if e["stock_item_id"] in (first, second)]


def test__template_name__OnlySpaces__Refused():
    resp = requests.post(f"{BASE}/shopping-list-templates", json={"name": "   "})
    assert resp.status_code in (400, 422), resp.text
    template_id = requests.post(
        f"{BASE}/shopping-list-templates", json={"name": " Weekly "}).json()["template_id"]
    resp = requests.patch(
        f"{BASE}/shopping-list-templates/{template_id}", json={"name": "  "})
    assert resp.status_code in (400, 422), resp.text
