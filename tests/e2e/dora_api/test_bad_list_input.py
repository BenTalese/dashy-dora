"""M58 / L4: bad query values, numbers and names are a 400 in the usual
problem shape, on every list and every request body."""
import pytest
import requests

from tests.support import assert_problem

BASE = "http://localhost:5170/api"

# (list, id filter field)
LISTS = [
    ("stock-items", "stock_item_id"),
    ("stock-levels", "stock_level_id"),
    ("stores", "store_id"),
    ("products", "product_id"),
    ("recipes", "recipe_id"),
    ("recipe-collections", "recipe_collection_id"),
    ("meal-plans", "meal_plan_id"),
    ("users", "user_id"),
]


@pytest.mark.parametrize(("path", "id_field"), LISTS)
@pytest.mark.parametrize("query", [
    "filter={id_field}:eq:not-an-id",
    "filter={id_field}:ct:abc",
    "page=99999999999999999999999",
    "sort=bogus:asc",
])
def test__list__BadQueryValue__BadRequest(api, path, id_field, query):
    resp = requests.get(f"{BASE}/{path}?{query.format(id_field=id_field)}")

    assert_problem(resp, 400)


@pytest.mark.parametrize("query", [
    "stock-levels?filter=sequence:eq:lots",
    "stock-levels?filter=sequence:gt:99999999999999999999999",
    "stock-items?filter=is_essential:eq:banana",
    "stock-items?filter=expiry_date:lt:soon",
    "stock-items?filter=stock_level_last_updated:gt:2027-13-45",
    "stores?filter=image:eq:x",
])
def test__list__FilterValueOfTheWrongType__BadRequest(api, query):
    assert_problem(requests.get(f"{BASE}/{query}"), 400)


@pytest.mark.parametrize("on", ["0001-01-01", "9999-12-31"])
def test__budget_status__FarAwayDate__BadRequest(api, on):
    assert_problem(requests.get(f"{BASE}/budget/status", params={"on": on}), 400)


@pytest.mark.parametrize("number", ["1e999", "-1e999", "NaN", '"inf"'])
def test__request_body__NonFiniteNumber__BadRequest(api, number):
    resp = requests.patch(
        f"{BASE}/budget/settings", data=f'{{"amount": {number}}}',
        headers={"Content-Type": "application/json"},
    )

    assert_problem(resp, 400, field="amount")


def test__request_body__WholeNumberTooLargeToStore__BadRequest(api):
    resp = requests.post(f"{BASE}/recipes", json={"name": "Huge", "servings": 10**20})

    assert_problem(resp, 400, field="servings")


@pytest.mark.parametrize(("path", "extra"), [
    ("stock-groups", {}),
    ("stores", {}),
    ("meal-slots", {}),
    ("locations", {"kind": "zone"}),
    ("cuisines", {}),
])
def test__create__BlankName__CantBeEmpty(api, path, extra):
    body = assert_problem(
        requests.post(f"{BASE}/{path}", json={"name": "   ", **extra}), 400, field="name",
    )

    assert body["errors"]["name"][0]["msg"] == "Can't be empty."
