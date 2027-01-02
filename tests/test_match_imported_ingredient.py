"""Linking an imported ingredient to the pantry. The import saves these links
without asking, so the misses are pinned as hard as the hits."""
from types import SimpleNamespace

import pytest

from dora_api.features.recipes._match_imported_ingredient import PantryIndex

_PANTRY = [
    "Milk", "Coconut milk", "Butter", "Peanut butter", "Cream", "Ice cream", "Sour cream",
    "Rice", "Jasmine Rice", "Rice vinegar", "Flour", "Plain flour", "Self raising flour",
    "Caster sugar", "Brown sugar", "Onions", "Garlic", "Tomatoes", "Tinned tomatoes",
    "Eggs", "Olive oil", "Sesame oil", "Chicken breast", "Beef mince", "Salt", "Tea", "Ham",
]


def _match(row: str, pantry: list[str]) -> str | None:
    items = [SimpleNamespace(id=i, name=name) for i, name in enumerate(pantry)]
    found = PantryIndex(items).match(row)
    return found.stock_item.name if found else None


@pytest.mark.unit
@pytest.mark.parametrize("row, expected", [
    # Both the exact item and a longer name that contains it are in the pantry.
    ("50g butter", "Butter"),
    ("200ml cream", "Cream"),
    ("100g rice", "Rice"),
    ("1 cup milk", "Milk"),
    ("500g FLOUR", "Flour"),
    ("1 tbsp peanut butter", "Peanut butter"),
    ("400ml coconut milk", "Coconut milk"),
    ("2 cups jasmine rice", "Jasmine Rice"),
    ("1 tbsp rice vinegar", "Rice vinegar"),
    ("1,000 g plain flour", "Plain flour"),
    # Plurals, sizes and prep.
    ("1 large onion, finely diced", "Onions"),
    ("3 free-range eggs, beaten", "Eggs"),
    ("2 garlic cloves, minced", "Garlic"),
    ("3 cloves of garlic", "Garlic"),
    ("a pinch of salt", "Salt"),
    ("2 tbsp olive oil (plus extra)", "Olive oil"),
    ("2 tbsp extra-virgin olive oil for frying", "Olive oil"),
    ("50g unsalted butter, softened", "Butter"),
    # A tin is a tin.
    ("1 x 400g tin chopped tomatoes", "Tinned tomatoes"),
    ("2 cans tomatoes", "Tinned tomatoes"),
    ("2 ripe tomatoes", "Tomatoes"),
    ("400ml can coconut milk", "Coconut milk"),
    # Shares letters or a word, and is something else.
    ("1 cup water", None),
    ("1 tsp cream of tartar", None),
    ("1 tbsp peanut oil", None),
    ("1 eggplant", None),
    ("1 cup buttermilk", None),
    ("1 steak", None),
    ("100g hamburger buns", None),
    ("2 chicken thighs", None),
    ("200g minced beef", None),
    ("1 tsp garlic powder", None),
    ("salt and pepper", None),
])
def test__match__full_pantry(row, expected):
    assert _match(row, _PANTRY) == expected


@pytest.mark.unit
@pytest.mark.parametrize("row, pantry, expected", [
    ("50g butter", ["Peanut butter"], None),
    ("50g peanut butter", ["Butter"], None),
    ("50g unsalted butter", ["Butter"], "Butter"),
    ("50g unsalted butter", ["Salted butter"], None),
    # Either would do, so it is the cook's choice.
    ("50g butter", ["Salted butter", "Unsalted butter"], None),
    ("200g flour", ["Plain flour", "Self raising flour"], "Plain flour"),
    ("1 cup rice", ["Jasmine rice"], None),
    ("2 tomatoes", ["Tinned tomatoes"], None),
    ("400g canned tomatoes", ["Tomatoes, tinned"], "Tomatoes, tinned"),
    ("1 cup milk", ["Milk 2L"], "Milk 2L"),
    ("2 cups strawberries", ["Strawberry"], "Strawberry"),
    ("3 鸡蛋", ["鸡蛋"], "鸡蛋"),
    ("1 onion", [], None),
])
def test__match__one_or_two_items(row, pantry, expected):
    assert _match(row, pantry) == expected
