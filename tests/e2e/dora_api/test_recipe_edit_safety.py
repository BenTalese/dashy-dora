"""What a recipe save must not lose: someone else's edit, the order of the
ingredients, the links a step has, and the level change of a cook that outlived
its recipe (full review 2027-01-02: M7, M9, M15, M58)."""
from uuid import uuid4

import requests

from tests.factories import make_stock_item

BASE = "http://localhost:5170/api"
RECIPES = f"{BASE}/recipes"


def _detail(recipe_id: str) -> dict:
    resp = requests.get(f"{RECIPES}/{recipe_id}")
    assert resp.status_code == 200, resp.text
    return resp.json()


def _patch(recipe_id: str, **body) -> requests.Response:
    return requests.patch(f"{RECIPES}/{recipe_id}", json=body)


def _make_recipe() -> dict:
    resp = requests.post(RECIPES, json={
        "name": f"Edit safety {uuid4().hex[:8]}",
        "steps_mode": "structured",
        "sections": [{"client_id": "sec", "sequence": 0, "name": "Sauce"}],
        "ingredients": [
            {"raw_text": "flour", "quantity": 1, "client_id": "a", "section_client_id": "sec"},
            {"raw_text": "butter", "quantity": 2, "client_id": "b"},
            {"raw_text": "milk", "quantity": 3, "client_id": "c"},
        ],
        "steps": [{
            "client_id": "s", "sequence": 0, "text": "Mix.",
            "ingredient_client_ids": ["a", "c"], "section_client_id": "sec",
        }],
    })
    assert resp.status_code == 201, resp.text
    return _detail(resp.json()["recipe_id"])


def _page_rows(detail: dict) -> dict:
    """What the recipe page resends on every save, whatever the method mode."""
    return {
        "ingredients": [
            {
                "raw_text": i["raw_text"], "quantity": i["quantity"],
                "client_id": i["recipe_ingredient_id"], "section_client_id": i["section_id"],
            }
            for i in detail["ingredients"]
        ],
        "sections": [
            {"client_id": s["section_id"], "sequence": s["sequence"], "name": s["name"]}
            for s in detail["sections"]
        ],
    }


def test__update_recipe__SavedInAnotherMethodMode__StepsKeepTheirLinks(api):
    before = _make_recipe()
    rows = _page_rows(before)
    rows["ingredients"][0]["quantity"] = 5

    resp = _patch(before["recipe_id"], steps_mode="freeform", **rows)
    assert resp.status_code == 204, resp.text

    after = _detail(before["recipe_id"])
    assert after["ingredients"][0]["quantity"] == 5
    step = after["steps"][0]
    texts = {i["recipe_ingredient_id"]: i["raw_text"] for i in after["ingredients"]}
    assert [texts[i] for i in step["ingredient_ids"]] == ["flour", "milk"]
    assert step["section_id"] == after["sections"][0]["section_id"]


def test__update_recipe__IngredientsReordered__OrderIsKept(api):
    before = _make_recipe()
    rows = _page_rows(before)
    rows["ingredients"] = [
        rows["ingredients"][2], {"raw_text": "salt"}, rows["ingredients"][0], rows["ingredients"][1],
    ]
    assert _patch(before["recipe_id"], **rows).status_code == 204
    assert [i["raw_text"] for i in _detail(before["recipe_id"])["ingredients"]] == [
        "milk", "salt", "flour", "butter",
    ]


def test__update_recipe__ChangedSinceTheCallerLoadedIt__IsRefused(api):
    opened = _make_recipe()
    recipe_id, revision = opened["recipe_id"], opened["revision"]

    # What happened to a recipe isn't a change to it.
    assert _patch(recipe_id, is_favourite=True).status_code == 204
    assert requests.post(f"{RECIPES}/{recipe_id}/cook", json={"meals_cooked": 1}).status_code == 200
    assert _detail(recipe_id)["revision"] == revision

    first = _page_rows(opened)
    first["ingredients"].append({"raw_text": "theirs"})
    assert _patch(recipe_id, expected_revision=revision, **first).status_code == 204

    mine = _page_rows(opened)
    mine["ingredients"].append({"raw_text": "mine"})
    refused = _patch(recipe_id, expected_revision=revision, **mine)
    assert refused.status_code == 409, refused.text
    assert _detail(recipe_id)["ingredients"][-1]["raw_text"] == "theirs"

    # Choosing to save over it sends no revision.
    assert _patch(recipe_id, **mine).status_code == 204
    assert _detail(recipe_id)["ingredients"][-1]["raw_text"] == "mine"


def test__recipe_revision__MovesWithEveryListThePageResends(api):
    detail = _make_recipe()
    recipe_id = detail["recipe_id"]
    tag = requests.get(f"{RECIPES}/tags").json()["tags"][0]["value"]
    section = {"client_id": detail["sections"][0]["section_id"], "sequence": 0, "name": "Gravy"}
    step = {"client_id": "s", "sequence": 0, "text": "Mix well."}
    seen = [detail["revision"]]
    for body in (
        {"dietary_tag_ids": [tag]}, {"sections": [section]}, {"steps": [step]},
        {"step_images": ["data:image/png;base64,AAAA"]}, {"image": "data:image/png;base64,AAAA"},
    ):
        resp = _patch(recipe_id, **body)
        assert resp.status_code == 204, resp.text
        seen.append(_detail(recipe_id)["revision"])
    assert len(set(seen)) == len(seen)


def test__update_recipe__UnknownSection__IsBadRequest(api):
    recipe_id = _make_recipe()["recipe_id"]
    for body in (
        {"ingredients": [{"raw_text": "flour", "section_client_id": str(uuid4())}]},
        {"steps": [{"client_id": "s", "text": "Mix.", "section_client_id": str(uuid4())}]},
    ):
        resp = _patch(recipe_id, **body)
        assert resp.status_code == 400, resp.text


def test__update_stock_item__CookedRecipeWasDeleted__LevelStillChanges(api):
    levels = sorted(requests.get(f"{BASE}/stock-levels").json()["items"], key=lambda l: l["sequence"])
    item = make_stock_item(stock_level_id=levels[0]["stock_level_id"], name=f"Gone cook {uuid4().hex[:8]}")
    recipe_id = _make_recipe()["recipe_id"]
    assert requests.delete(f"{RECIPES}/{recipe_id}").status_code == 204

    url = f"{BASE}/stock-items/{item['stock_item_id']}"
    resp = requests.patch(url, json={
        "stock_level_id": levels[-1]["stock_level_id"],
        "consumption_source": "cook",
        "consumption_recipe_id": recipe_id,
    })
    assert resp.status_code in (200, 204), resp.text
    assert requests.get(f"{url}/detail").json()["stock_level_id"] == levels[-1]["stock_level_id"]


def test__get_recipes__IngredientExclude__ReadsUnlinkedTextAndLabels(api):
    token = uuid4().hex[:8]
    levels = requests.get(f"{BASE}/stock-levels").json()["items"]
    spread = make_stock_item(stock_level_id=levels[0]["stock_level_id"], name=f"Spread {token}")
    ingredients = {
        "text": {"raw_text": "100g peanuts"},
        "label": {"stock_item_id": spread["stock_item_id"], "label": "Peanut butter"},
        "egg": {"raw_text": "1 egg"},
        "eggplant": {"raw_text": "1 eggplant"},
    }
    for key, ingredient in ingredients.items():
        resp = requests.post(RECIPES, json={"name": f"Free from {key} {token}", "ingredients": [ingredient]})
        assert resp.status_code == 201, resp.text

    def kept(term: str) -> set[str]:
        items = requests.get(f"{RECIPES}?ingredient_exclude={term}&limit=500").json()["items"]
        return {r["name"].split()[2] for r in items if r["name"].endswith(token)}

    assert kept("peanut") == {"egg", "eggplant"}
    assert kept("eggs") == {"text", "label", "eggplant"}
