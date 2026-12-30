"""Owner feedback 2026-08-27 — the meal-plan ingredient aggregate gained two
facts the shared add-to-list picker needs: whether an item is *optional* across
the whole week, and which ingredient rows couldn't be turned into list lines at
all.

Both are aggregation rules rather than per-row echoes, which is exactly why they
belong to the server (R-003) and why they're pinned here: "optional" only holds
when every contributing row was optional, and an unlinked row must be *reported*
rather than silently skipped — FU-505's guarantee, which used to be delivered by
the auto-generate endpoint the picker replaced.

Drives `aggregate_meal_plan_ingredients` against a fake repository — no DB, no
HTTP. The endpoints are covered end-to-end by
`tests/e2e/dora_api/test_meal_plan_preview.py`.
"""
from types import SimpleNamespace
from uuid import uuid4

from dora_api.features.meal_plans.get_meal_plan_ingredients import (
    RecipeDemand, aggregate_meal_plan_ingredients, demand_by_recipe)


def _stock_item(name):
    return SimpleNamespace(id=uuid4(), name=name)


def _ingredient(stock_item, *, quantity=1.0, unit="g", is_optional=False,
                raw_text=None):
    return SimpleNamespace(
        stock_item=stock_item, quantity=quantity, unit=unit,
        is_optional=is_optional, raw_text=raw_text,
    )


class _FakeRepository:
    """Answers the one query shape the aggregator makes:
    `.get(Recipe).include(...).then_include(...).all(id.in_(ids))`."""

    def __init__(self, recipes_by_id):
        self._recipes = recipes_by_id

    def get(self, _entity):
        return self

    def include(self, _field):
        return self

    def then_include(self, _field):
        return self

    def all(self, id_filter):
        return [self._recipes[i] for i in id_filter.values if i in self._recipes]


def _recipe(name, ingredients, *, servings=1):
    return SimpleNamespace(
        id=uuid4(), name=name, servings=servings, ingredients=ingredients,
    )


def _aggregate(recipes, servings_by_id):
    """One planned meal per recipe, at the given servings."""
    return _aggregate_meals(
        recipes, [(recipe_id, servings, None) for recipe_id, servings in servings_by_id.items()],
    )


def _aggregate_meals(recipes, meals):
    repo = _FakeRepository({r.id: r for r in recipes})
    return aggregate_meal_plan_ingredients(repo, demand_by_recipe(meals))


# ── is_optional — "required wins" across the whole week ────────────────────


def test__optional_in_every_recipe__stays_optional():
    parsley = _stock_item("parsley")
    a = _recipe("soup", [_ingredient(parsley, is_optional=True)])
    b = _recipe("stew", [_ingredient(parsley, is_optional=True)])

    result = _aggregate([a, b], {a.id: 1, b.id: 1})

    assert [i.is_optional for i in result.items] == [True]


def test__required_in_one_recipe__whole_item_is_required():
    """The week has to buy it, so the picker must tick it by default — an
    optional garnish in one meal doesn't make it optional in the other."""
    parsley = _stock_item("parsley")
    garnish = _recipe("soup", [_ingredient(parsley, is_optional=True)])
    core = _recipe("salsa verde", [_ingredient(parsley, is_optional=False)])

    result = _aggregate([garnish, core], {garnish.id: 1, core.id: 1})

    assert [i.is_optional for i in result.items] == [False]


def test__required_row_seen_after_optional_row__still_required():
    """Order-independence: the flag starts True and can only be cleared, so a
    late required row can't be overwritten by an earlier optional one."""
    parsley = _stock_item("parsley")
    both = _recipe("two rows", [
        _ingredient(parsley, is_optional=True),
        _ingredient(parsley, is_optional=False),
    ])

    result = _aggregate([both], {both.id: 1})

    assert [i.is_optional for i in result.items] == [False]


# ── unlinked rows — reported, not dropped ─────────────────────────────────


def test__unlinked_ingredient__is_reported_with_its_recipe():
    linked = _stock_item("flour")
    recipe = _recipe("pancakes", [
        _ingredient(linked),
        _ingredient(None, raw_text="1 cup of something"),
    ])

    result = _aggregate([recipe], {recipe.id: 1})

    assert [i.stock_item_name for i in result.items] == ["flour"]
    assert len(result.unlinked) == 1
    assert result.unlinked[0].recipe_name == "pancakes"
    # The planner prints the amount beside the name, so the name leaves it out.
    assert result.unlinked[0].ingredient_name == "something"


def test__unlinked_ingredient_with_no_raw_text__gets_a_placeholder_name():
    """A nameless row still has to be nameable in the dialog's list."""
    recipe = _recipe("mystery", [_ingredient(None, raw_text="   ")])

    result = _aggregate([recipe], {recipe.id: 1})

    assert result.items == []
    assert [u.ingredient_name for u in result.unlinked] == ["(unnamed ingredient)"]


def test__empty_demand__returns_an_empty_envelope():
    result = _aggregate([], {})

    assert result.items == []
    assert result.unlinked == []


# ── the existing scaling contract still holds through the envelope ─────────


def test__quantities_still_scale_by_servings():
    flour = _stock_item("flour")
    recipe = _recipe("bread", [_ingredient(flour, quantity=100.0)], servings=2)

    result = _aggregate([recipe], {recipe.id: 6})

    assert result.items[0].total_quantity == 300.0


# ── no servings on the recipe — whole, once per cook ──────────────────────


def test__no_servings__planned_for_four__asks_for_the_recipe_once():
    flour = _stock_item("flour")
    recipe = _recipe("cake", [_ingredient(flour, quantity=250.0)], servings=None)

    assert _aggregate([recipe], {recipe.id: 4}).items[0].total_quantity == 250.0


def test__no_servings__two_meals__asks_for_it_twice():
    flour = _stock_item("flour")
    recipe = _recipe("cake", [_ingredient(flour, quantity=250.0)], servings=None)

    result = _aggregate_meals([recipe], [(recipe.id, 4, None), (recipe.id, 4, None)])

    assert result.items[0].total_quantity == 500.0


def test__no_servings__linked_batch__is_one_cook():
    flour = _stock_item("flour")
    recipe = _recipe("cake", [_ingredient(flour, quantity=250.0)], servings=None)

    result = _aggregate_meals([recipe], [
        (recipe.id, 2, "batch"), (recipe.id, 2, "batch"), (recipe.id, 2, None),
    ])

    assert result.items[0].total_quantity == 500.0


def test__demand_by_recipe__sums_servings_and_counts_cooks():
    a, b = uuid4(), uuid4()

    assert demand_by_recipe([(a, 2, "x"), (a, 3, "x"), (a, 1, "y"), (a, 1, None), (b, 4, None)]) == {
        a: RecipeDemand(servings=7, cooks=3),
        b: RecipeDemand(servings=4, cooks=1),
    }


# ── units — converted into the first row's unit, never added raw ──────────


def test__aggregate__GramsThenKilograms__TotalsInGrams():
    flour = _stock_item("flour")
    a = _recipe("bread", [_ingredient(flour, quantity=500.0, unit="g")])
    b = _recipe("cake", [_ingredient(flour, quantity=1.0, unit="kg")])

    result = _aggregate([a, b], {a.id: 1, b.id: 1})

    assert result.items[0].total_quantity == 1500.0
    assert result.items[0].unit == "g"


def test__aggregate__DifferentDimensions__TotalIsNone():
    """500 g and 2 cups have no honest single number without a density."""
    flour = _stock_item("flour")
    a = _recipe("bread", [_ingredient(flour, quantity=500.0, unit="g")])
    b = _recipe("cake", [_ingredient(flour, quantity=2.0, unit="cup")])
    c = _recipe("scones", [_ingredient(flour, quantity=100.0, unit="g")])

    result = _aggregate([a, b, c], {a.id: 1, b.id: 1, c.id: 1})

    assert result.items[0].total_quantity is None
