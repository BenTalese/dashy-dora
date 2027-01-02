"""What the assistant says and does, checked against the data (FU-1032)."""
from datetime import date, timedelta
from uuid import uuid4

import requests

from dora_api.app import app
from dora_api.features.assistant import confirm_actions, tools

BASE = "http://localhost:5170/api"


def _item(name: str, **extra) -> str:
    level = requests.get(f"{BASE}/stock-levels").json()["items"][0]["stock_level_id"]
    resp = requests.post(f"{BASE}/stock-items", json={"name": name, "stock_level_id": level, **extra})
    assert resp.status_code == 201, resp.text
    return resp.json()["stock_item_id"]


def _recipe(name: str, **extra) -> str:
    resp = requests.post(f"{BASE}/recipes", json={"name": name, **extra})
    assert resp.status_code == 201, resp.text
    return resp.json()["recipe_id"]


def _only_open_list() -> str:
    """One open list with no name of its own, so it goes by its date."""
    for summary in requests.get(f"{BASE}/shopping-lists").json():
        if summary["status"] != "done":
            requests.delete(f"{BASE}/shopping-lists/{summary['shopping_list_id']}")
    resp = requests.post(f"{BASE}/shopping-lists", json={})
    assert resp.status_code == 201, resp.text
    return resp.json()["shopping_list_id"]


def _run(tool: str, args: dict):
    with app.test_request_context():
        return tools.run_tool(tool, args)


def _propose(action: str, args: dict) -> dict:
    resp = requests.post(f"{BASE}/assistant/propose", json={"type": action, "args": args})
    assert resp.status_code == 200, resp.text
    return resp.json()["pending_action"]


def _confirm(plan: dict) -> dict:
    resp = requests.post(f"{BASE}/assistant/confirm",
                         json={"type": plan["type"], "payload": plan["payload"]})
    assert resp.status_code == 200, resp.text
    return resp.json()


def test__find_location__lists_what_is_there(api):
    location = requests.post(f"{BASE}/locations", json={"name": "Zz cellar", "kind": "zone"})
    assert location.status_code == 201, location.text
    _item("Zz cider", stock_location_id=location.json()["location_id"])

    row, = _run("find_location", {"name": "zz cellar"})

    assert row["item_count"] == 1
    assert [i["name"] for i in row["items"]] == ["Zz cider"]


def test__search_stock__total_is_not_capped_at_the_rows_shown(api):
    for n in range(30):
        _item(f"Zzcount {n}")

    answer = tools.rows_for_model(_run("search_stock", {"keywords": "zzcount"}))

    assert answer["total_rows"] == 30
    assert answer["rows_shown"] == len(answer["rows"]) == 25


def test__stock_item_detail__a_finished_list_does_not_count(api):
    item = _item("Zz crackers")
    list_id = _only_open_list()
    requests.post(f"{BASE}/shopping-lists/{list_id}/lines", json={"stock_item_id": item})
    assert _run("stock_item_detail", {"name": "Zz crackers"})[0]["on_shopping_lists_count"] == 1

    finished = requests.post(f"{BASE}/shopping-lists/{list_id}/finish", json={})
    assert finished.status_code < 300, finished.text

    assert _run("stock_item_detail", {"name": "Zz crackers"})[0]["on_shopping_lists_count"] == 0


def test__suggest_recipes__free_from_sees_an_unlinked_ingredient(api):
    _recipe("Zzfree satay", ingredients=[{"raw_text": "100g peanuts"}])
    _recipe("Zzfree soup", ingredients=[{"raw_text": "1 carrot"}])

    rows = _run("suggest_recipes", {"keywords": "zzfree", "ingredient_exclude": ["peanut"]})

    assert [r["name"] for r in rows] == ["Zzfree soup"]


def test__plan_meal__goes_in_the_week_asked_for(api):
    """It used to go in the latest earlier plan when that week had none."""
    _recipe("Zz goulash")
    today = date.fromisoformat(requests.get(f"{BASE}/meal-plans/today").json()["today"])
    thursday = today + timedelta(days=7 * 20 - today.weekday() + 3)
    monday = thursday - timedelta(days=3)

    def plans_that_week() -> list[dict]:
        plans = requests.get(f"{BASE}/meal-plans?limit=500").json()["items"]
        return [p for p in plans if monday.isoformat() <= p["start_date"] <= (monday + timedelta(days=6)).isoformat()]

    assert plans_that_week() == []
    for day in (thursday, thursday + timedelta(days=1)):
        plan = _propose("plan_meal_for_date", {"meal_name": "Zz goulash", "date": day.isoformat()})
        assert plan["status"] == "ready", plan
        assert "None" not in plan["summary"]
        answer = _confirm(plan)
        assert answer["ok"] is True, answer
        assert str(day.day) in answer["answer"]

    week, = plans_that_week()
    assert week["start_date"] == monday.isoformat()
    assert sorted(e["scheduled_for"] for e in week["entries"]) == [
        thursday.isoformat(), (thursday + timedelta(days=1)).isoformat(),
    ]


def test__questions__name_an_unnamed_list_by_its_date(api):
    item = _item("Zz unnamed oats")
    _recipe("Zz unnamed porridge", ingredients=[{"stock_item_id": item, "quantity": 1, "unit": "g"}])
    list_id = _only_open_list()
    label = next(
        s["display_name"] for s in requests.get(f"{BASE}/shopping-lists").json()
        if s["shopping_list_id"] == list_id
    )

    add = _propose("add_recipe_to_list", {"recipe_name": "Zz unnamed porridge", "missing_only": False})
    assert add["status"] == "ready", add
    assert label in add["summary"]
    assert label in _confirm(add)["answer"]

    tick = _propose("tick_shopping_line", {"item_name": "Zz unnamed oats"})
    assert tick["status"] == "ready", tick
    assert label in tick["summary"]

    assert _run("shopping_list_contents", {"name": label})[0]["list_name"] == label


def test__which_one__each_pick_leads_to_the_next_step(api):
    tag = uuid4().hex[:6]
    wanted = _item(f"Zz {tag} oat milk")
    _item(f"Zz {tag} soy milk")
    for name in ("top", "bottom"):
        requests.post(f"{BASE}/locations", json={"name": f"Zz {tag} {name} shelf", "kind": "zone"})

    which_item = _propose("move_item", {"item_name": tag, "destination": f"{tag}"})
    assert which_item["status"] == "ambiguous"
    assert which_item["summary"].endswith("Which one?")
    assert len(which_item["candidates"]) == 2

    which_place = _propose("move_item", {**which_item["args"], which_item["choice_key"]: wanted})
    assert which_place["status"] == "ambiguous"
    assert which_place["choice_key"] == "location_id"
    top = next(c for c in which_place["candidates"] if "top" in c["name"])

    ready = _propose("move_item", {**which_place["args"], which_place["choice_key"]: top["id"]})
    assert ready["status"] == "ready", ready
    assert ready["payload"]["stock_item_id"] == wanted
    assert _confirm(ready)["ok"] is True


def test__confirm_add__names_what_did_not_go_on(api):
    """An item deleted between the question and Confirm isn't "Done"."""
    gone, kept = _item("Zz gone"), _item("Zz kept")
    list_id = _only_open_list()
    requests.delete(f"{BASE}/stock-items/{gone}")

    def confirm(ids: list[str], names: list[str]) -> dict:
        return _confirm({"type": "add_recipe_to_list", "payload": {
            "shopping_list_id": list_id, "list_name": "Weekly", "recipe_name": "x",
            "stock_item_ids": ids, "ingredient_names": names,
        }})

    assert confirm([gone], ["Zz gone"]) == {"ok": False, "answer": "I couldn't add Zz gone."}
    assert confirm([gone, kept], ["Zz gone", "Zz kept"]) == {
        "ok": True, "answer": "Done. Added 1 item to Weekly. I couldn't add Zz gone.",
    }


def test__compare_prices__a_product_with_no_price_yet_is_not_the_cheapest(api):
    """An ingested product with no offer carries a 0.00 placeholder."""
    store = requests.get(f"{BASE}/stores").json()["items"][0]
    key = requests.post(f"{BASE}/ingestion-sources", json={"label": "zz"}).json()["key"]
    ingested = requests.post(f"{BASE}/ingest", headers={"Authorization": f"Bearer {key}"}, json={
        "products": [
            {"ref": ref, "name": f"Zz {ref} tea", "store_id": store["store_id"], "merchant_stockcode": f"ZZ-{ref}"}
            for ref in ("priced", "unpriced")
        ],
        "offers": [{"product_ref": "priced", "price_now": 4.5, "observed_at": "2026-06-17T10:00:00+00:00"}],
    })
    assert ingested.status_code == 200, ingested.text
    item = _item("Zz teabags")
    for row in ingested.json()["accepted"]:
        if row["kind"] == "product":
            linked = requests.post(f"{BASE}/stock-items/{item}/products", json={"product_id": row["id"]})
            assert linked.status_code < 300, linked.text

    answer, = _run("compare_prices", {"item_name": "Zz teabags"})
    assert answer["cheapest_price"] == 4.5
    assert [r["product_name"] for r in answer["rows"]] == ["Zz priced tea"]

    prices = {r["name"]: r["price_now"] for r in _run("search_products", {"keywords": "zz tea"})}
    assert prices == {"Zz priced tea": 4.5, "Zz unpriced tea": None}
