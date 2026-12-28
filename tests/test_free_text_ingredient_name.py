"""FU-1009: a free text ingredient's name, for surfaces that print its amount
beside it. The amount must not be said twice, and a name that merely starts
with a number must survive."""
import pytest

from dora_api.features.recipes._parse_recipe_from_text import name_beside_amount


@pytest.mark.unit
@pytest.mark.parametrize("raw, quantity, unit, expected", [
    ("1.6kg whole chicken", 1.6, "kg", "whole chicken"),
    ("½ cup sugar", 0.5, "cup", "sugar"),
    ("1⅓ cups milk", 1.333, "cups", "milk"),
    ("2-3 cloves garlic", 2, "cloves", "garlic"),
    ("2 large eggs", 2, None, "large eggs"),
    ("1 cup of rice", 1, "cup", "rice"),
    # The row's amount was edited after the import: its own number wins.
    ("1.6kg whole chicken", 2, "kg", "whole chicken"),
    ("2 onions", 3, None, "onions"),
    # No amount is printed, so the text keeps its own.
    ("1.6kg whole chicken", None, None, "1.6kg whole chicken"),
    ("a pinch of salt", None, None, "a pinch of salt"),
    # Nothing to take off, or a number that is part of the name.
    ("whole chicken", 1.6, "kg", "whole chicken"),
    ("00 flour", 500, "g", "00 flour"),
    ("7up", 2, None, "7up"),
    (None, 1, "g", None),
    ("", 1, "g", ""),
])
def test__name_beside_amount(raw, quantity, unit, expected):
    assert name_beside_amount(raw, quantity, unit) == expected
