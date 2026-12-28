"""Reading order for photographed recipes. The engine is optional, so these
work on hand-placed boxes: a 20px-high line every 30px, 10px per character."""
import pytest

from dora_api.features.ocr.ocr_layout import TextBox, boxes_from_quads, text_from_boxes

pytestmark = pytest.mark.unit


def _column(left: int, top: int, lines: list[str]) -> list[TextBox]:
    return [
        TextBox(text, left, top + i * 30, left + 10 * len(text), top + i * 30 + 20)
        for i, text in enumerate(lines)
    ]


def test__two_columns_under_a_title__read_one_after_the_other():
    title = TextBox("Roast chicken with lemon and thyme for the whole family", 0, 0, 700, 20)
    left = _column(0, 60, ["Ingredients", "2 lemons", "50g butter", "Sea salt"])
    right = _column(300, 60, ["Method", "1. Heat the oven.", "2. Rub in the butter.", "3. Roast."])
    # Fed in the shuffled order an engine might return.
    shuffled = [box for pair in zip(left, right) for box in pair] + [title]
    assert text_from_boxes(shuffled).split("\n") == [
        title.text,
        "Ingredients", "2 lemons", "50g butter", "Sea salt",
        "Method", "1. Heat the oven.", "2. Rub in the butter.", "3. Roast.",
    ]


def test__name_and_amount_table__is_read_across():
    names = _column(0, 0, ["可乐", "生抽", "姜片", "盐"])
    amounts = _column(500, 0, ["1罐", "2勺", "3片", "适量"])
    assert text_from_boxes(names + amounts).split("\n") == [
        "可乐  1罐", "生抽  2勺", "姜片  3片", "盐  适量"]


def test__wrapped_sentence__is_joined__and_a_new_step_is_not():
    boxes = _column(0, 0, [
        "1. Heat the oil in a saucepan and add",
        "the onion.",
        "2. Stir in the garlic.",
    ])
    assert text_from_boxes(boxes).split("\n") == [
        "1. Heat the oil in a saucepan and add the onion.", "2. Stir in the garlic."]


def test__ingredient_rows__are_not_glued_together():
    boxes = _column(0, 0, ["4 garlic cloves, bashed", "small bunch of thyme",
                           "800g potatoes, cut into", "wedges"])
    assert text_from_boxes(boxes).split("\n") == [
        "4 garlic cloves, bashed", "small bunch of thyme", "800g potatoes, cut into wedges"]


def test__tilted_photo__is_straightened_before_pairing_lines():
    # Two lines, each in two fragments, on a page that drops 1px in 20: the
    # right half of line one sits level with the left half of line two.
    def quad(x, y, width):
        return [[x, y + x / 20], [x + width, y + (x + width) / 20],
                [x + width, y + 20 + (x + width) / 20], [x, y + 20 + x / 20]]
    quads = [quad(0, 0, 200), quad(600, 0, 200), quad(0, 30, 200), quad(600, 30, 200)]
    boxes = boxes_from_quads(quads, ["flour", "200g", "sugar", "100g"])
    assert text_from_boxes(boxes).split("\n") == ["flour  200g", "sugar  100g"]


def test__no_text__is_empty():
    assert text_from_boxes(boxes_from_quads([], [])) == ""
