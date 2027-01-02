"""Which pantry item an imported ingredient is, or None.

An import saves the link it finds, so this only answers when the two names are
plainly the same thing; everything else stays unlinked for the "Unlinked
ingredients" page (R-043). In order:

1. the names are the same, whatever the case;
2. they are the same once plurals, size and prep words are set aside
   ("2 large onions, diced" and "Onion");
3. one of them also states a kind the other leaves open ("unsalted butter" and
   "Butter"), and only one pantry item fits.

Any other word left over means a different food: "butter" is not "Peanut
butter", and "coconut milk" is not "Milk".
"""
import re
from dataclasses import dataclass
from typing import Iterable, List

from dora_api.domain.entities.stock_item import StockItem
from dora_api.features.nutrition.text_matching import singular
from dora_api.features.recipes._parse_recipe_from_text import ingredient_name

# How sure the match is, out of 100 (`ImportedIngredientDto.match_score`).
_SAME_NAME = 100
_SAME_WORDS = 95
_KIND_LEFT_OPEN = 85

# Say how it is cut, how big or how good, never which food it is. Words that
# can change the food stay out: "minced beef", "crushed tomatoes", "dried
# basil".
_SET_ASIDE = frozenset({
    "small", "medium", "large", "extra large", "big", "jumbo", "ripe",
    "fresh", "freshly", "good quality", "best quality",
    "heaped", "heaping", "level", "rounded", "scant", "generous", "about", "approx",
    "chopped", "diced", "sliced", "grated", "peeled", "trimmed", "halved",
    "quartered", "cubed", "softened", "melted", "beaten", "washed", "rinsed", "drained",
    "finely", "roughly", "thinly", "thickly", "coarsely", "lightly",
    "handful", "bunch", "dash", "splash", "drizzle", "optional",
})

# A kind of the same food. Two different kinds ("salted", "unsalted") don't
# match each other.
_KINDS = frozenset({
    "salted", "unsalted", "plain", "all purpose", "extra virgin", "virgin", "light",
    "organic", "free range", "lean", "boneless", "skinless", "whole",
    "full cream", "full fat", "low fat", "reduced fat", "skim", "skimmed", "semi skimmed",
    "thickened", "sea", "table", "kosher", "cooking",
})

# The part of the plant a recipe counts, for a food the pantry holds by name.
_PARTS = {
    "garlic clove": "garlic", "clove garlic": "garlic", "garlic bulb": "garlic",
    "celery stalk": "celery", "celery stick": "celery", "stalk celery": "celery",
    "stick celery": "celery", "basil leaf": "basil", "mint leaf": "mint",
    "parsley leaf": "parsley", "coriander leaf": "coriander", "thyme leaf": "thyme",
    "thyme sprig": "thyme", "sprig thyme": "thyme", "rosemary sprig": "rosemary",
    "sprig rosemary": "rosemary",
}

_TINNED_RE = re.compile(r"\b(?:tins?|cans?|canned)\b", re.I)
# "oil for frying", "lemon wedges to serve", "butter plus extra to grease".
_PURPOSE_RE = re.compile(r"\b(?:for|to|plus)\b.*$", re.I)
_WORD_RE = re.compile(r"[^\W_]+")


def _phrases_re(phrases: Iterable[str]) -> re.Pattern[str]:
    longest_first = sorted(phrases, key=len, reverse=True)
    return re.compile(r"\b(?:" + "|".join(map(re.escape, longest_first)) + r")\b")


_SET_ASIDE_RE = _phrases_re(_SET_ASIDE)
_KINDS_RE = _phrases_re(_KINDS)


@dataclass(frozen=True, slots=True)
class IngredientMatch:
    stock_item: StockItem
    score: int


@dataclass(frozen=True, slots=True)
class _Name:
    """A name reduced to what it is (`food`) and which kind (`kinds`)."""
    food: str
    kinds: frozenset[str]


def _plain(text: str) -> str:
    return " ".join(text.lower().split())


def _reduce(text: str) -> _Name | None:
    words = " ".join(w for w in _WORD_RE.findall(text.lower()) if not w[0].isdigit())
    words = _SET_ASIDE_RE.sub(" ", words)
    kinds = frozenset(_KINDS_RE.findall(words))
    food = " ".join(singular(w) for w in _KINDS_RE.sub(" ", words).split())
    return _Name(_PARTS.get(food, food), kinds) if food else None


def _comma_last(text: str) -> str:
    """"Tomatoes, tinned" the way it is said: "tinned Tomatoes"."""
    head, comma, tail = text.partition(",")
    return f"{tail} {head}" if comma else text


def _spoken_names(raw_text: str) -> List[str]:
    """The ways to read an ingredient row, most specific first."""
    name = re.sub(r"\([^)]*\)", " ", ingredient_name(raw_text))
    name = _PURPOSE_RE.sub("", name) or name
    readings = [_comma_last(name), name.partition(",")[0]]
    if _TINNED_RE.search(raw_text):
        readings = [f"tinned {_TINNED_RE.sub(' ', reading)}" for reading in readings] + readings
    return readings


class PantryIndex:
    """The pantry's names, reduced once for a whole recipe."""

    def __init__(self, stock_items: Iterable[StockItem]) -> None:
        self._by_name: dict[str, StockItem] = {}
        self._by_food: dict[str, list[tuple[_Name, StockItem]]] = {}
        for item in sorted(stock_items, key=lambda i: (i.name, str(i.id))):
            self._by_name.setdefault(_plain(item.name), item)
            reduced = _reduce(_TINNED_RE.sub("tinned", _comma_last(item.name)))
            if reduced is not None:
                self._by_food.setdefault(reduced.food, []).append((reduced, item))

    def match(self, raw_text: str) -> IngredientMatch | None:
        for text in (raw_text, ingredient_name(raw_text)):
            same_name = self._by_name.get(_plain(text))
            if same_name is not None and not _TINNED_RE.search(raw_text):
                return IngredientMatch(same_name, _SAME_NAME)

        for reading in _spoken_names(raw_text):
            wanted = _reduce(reading)
            found = self._match_reduced(wanted) if wanted is not None else None
            if found is not None:
                return found
        return None

    def _match_reduced(self, wanted: _Name) -> IngredientMatch | None:
        candidates = self._by_food.get(wanted.food, [])
        for name, item in candidates:
            if name.kinds == wanted.kinds:
                return IngredientMatch(item, _SAME_WORDS)
        open_kind = [
            item for name, item in candidates
            if name.kinds < wanted.kinds or wanted.kinds < name.kinds
        ]
        if len(open_kind) == 1:
            return IngredientMatch(open_kind[0], _KIND_LEFT_OPEN)
        return None
