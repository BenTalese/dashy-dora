"""Social captions and photographed pages through the recipe parser: the shapes
a pasted web page never has (emoji bullets, hashtags, missing headings, RedNote
notes in Chinese)."""
import pytest

from dora_api.features.recipes._parse_recipe_from_text import (
    _parse_qty_unit,
    ingredient_name,
    parse_recipe_from_text,
)

pytestmark = pytest.mark.unit


def _rows(result):
    return [(i.quantity, i.unit, i.raw_text) for i in result.ingredients]


def test__facebook_caption__emoji_bullets_and_hashtags():
    result = parse_recipe_from_text("""🍝 The BEST Creamy Tuscan Pasta 🍝

Ingredients (serves 4):
✅ 400g penne
✅ 2 large chicken breasts
✅ 1½ cups cream
✅ Olive oil

How to make it 👇
1️⃣ Boil the pasta until al dente.
2️⃣ Fry the chicken in the oil for 8 mins.
Follow @tastyfood for more
#pasta #easydinner""")
    assert result.name == "The BEST Creamy Tuscan Pasta"
    assert result.servings == 4
    assert _rows(result) == [
        (400.0, "g", "400g penne"),
        (2.0, None, "2 large chicken breasts"),
        (1.5, "cups", "1½ cups cream"),
        (None, None, "Olive oil"),
    ]
    assert [s.text for s in result.steps] == [
        "Boil the pasta until al dente.", "Fry the chicken in the oil for 8 mins."]
    assert not result.is_degraded


def test__caption_without_headings__amounts_are_the_ingredients():
    result = parse_recipe_from_text("""Best banana bread 😍

3 ripe bananas
2 eggs
1 1/2 cups flour
Pinch of salt

Mash the bananas and mix with the eggs.
Bake at 180C for 50 minutes.""")
    assert [i.raw_text for i in result.ingredients] == [
        "3 ripe bananas", "2 eggs", "1 1/2 cups flour", "Pinch of salt"]
    assert [s.text for s in result.steps] == [
        "Mash the bananas and mix with the eggs.", "Bake at 180C for 50 minutes."]


def test__ingredients_on_one_line__split_at_the_amounts():
    result = parse_recipe_from_text(
        "Easy pancakes\nIngredients: 2 eggs, 200g flour, 1 onion, chopped\nMethod: Whisk. Fry.")
    assert [i.raw_text for i in result.ingredients] == ["2 eggs", "200g flour", "1 onion, chopped"]


def test__rednote_note__chinese_headings_amounts_and_share_title():
    result = parse_recipe_from_text("""【红烧肉 - 小明 | 小红书 - 你的生活指南】 😆 abc 😆 https://www.xiaohongshu.com/x
🥘食材：五花肉500克、冰糖30克，生抽2勺
盐 适量
香菜 1把
2-3人份
烹饪时间：1小时20分钟
👩‍🍳步骤👇
1️⃣五花肉切块焯水
2️⃣加水炖煮40分钟
#家常菜""")
    assert result.name == "红烧肉"
    assert result.servings == 2
    assert result.cook_time_minutes == 80
    assert _rows(result) == [
        (500.0, "g", "500 g 五花肉"),
        (30.0, "g", "30 g 冰糖"),
        (2.0, "tbsp", "2 tbsp 生抽"),
        (None, None, "盐 适量"),
        (1.0, None, "1 香菜 (把)"),
    ]
    assert [s.text for s in result.steps] == ["五花肉切块焯水", "加水炖煮40分钟"]


def test__photographed_page__facts_on_one_line_and_undotted_steps():
    result = parse_recipe_from_text("""Roast Chicken with Lemon
SERVES 4 | PREP 15 MINS | COOK 1 HR 20 MINS
Ingredients
1.6kg whole chicken
2 lemons, halved
sea salt
Method
1 Heat the oven to 200C.
2 Roast for 80 minutes.""")
    assert (result.servings, result.prep_time_minutes, result.cook_time_minutes) == (4, 15, 80)
    assert [s.text for s in result.steps] == ["Heat the oven to 200C.", "Roast for 80 minutes."]


def test__caption_with_no_recipe__keeps_its_words():
    result = parse_recipe_from_text("Look at this amazing dinner we had!")
    assert result.is_degraded
    assert result.instructions == "Look at this amazing dinner we had!"


@pytest.mark.parametrize("row, name", [
    ("a pinch of salt", "salt"),
    ("Small bunch of thyme", "thyme"),
    ("3 cloves of garlic", "garlic"),
    ("400g penne", "penne"),
    ("Olive oil", "Olive oil"),
])
def test__ingredient_name__drops_the_amount(row, name):
    assert ingredient_name(row) == name


@pytest.mark.parametrize("line, expected", [
    ("2 large eggs", (2.0, None, None, "large eggs")),
    ("1 garlic clove", (1.0, None, None, "garlic clove")),
    ("1 lemon", (1.0, None, None, "lemon")),
    ("250g red lentils", (250.0, None, "g", "red lentils")),
    ("½ cup milk", (0.5, None, "cup", "milk")),
    ("1 pound mince", (1.0, None, "pound", "mince")),
])
def test__quantity__a_unit_never_eats_the_front_of_a_word(line, expected):
    assert _parse_qty_unit(line) == expected


def test__ingredients_on_one_line__a_comma_inside_a_number_does_not_split():
    result = parse_recipe_from_text("Bread\nIngredients: 1,000 g flour, 2 eggs, 1 tsp salt")
    assert [i.quantity for i in result.ingredients] == [1000.0, 2.0, 1.0]
