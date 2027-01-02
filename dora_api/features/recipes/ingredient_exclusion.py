"""The one "free from X" test, shared by the recipe list and the assistant.

People use this for allergies, so it reads everything an ingredient says about
itself: the linked pantry item, the recipe's own name for it, and the imported
text. An unlinked "100g peanuts" counts.
"""
import re
from typing import Iterable

from dora_api.domain.entities.recipe_ingredient import RecipeIngredient


def _singular(term: str) -> str | None:
    if len(term) > 4 and term.endswith("ies"):
        return term[:-3] + "y"
    if term.endswith("oes"):
        return term[:-2]
    if len(term) > 3 and term.endswith("s") and not term.endswith("ss"):
        return term[:-1]
    return None


def exclusion_pattern(raw_terms: Iterable[str]) -> re.Pattern[str] | None:
    """Matches any of the terms anywhere in a text. A plural also matches its
    singular at the end of a word: "eggs" finds "1 egg" but not "eggplant".
    None when there is nothing to exclude."""
    parts: list[str] = []
    for raw in raw_terms:
        term = raw.strip().lower()
        if not term:
            continue
        parts.append(re.escape(term))
        singular = _singular(term)
        if singular:
            parts.append(re.escape(singular) + r"\b")
    return re.compile("|".join(parts), re.IGNORECASE) if parts else None


def ingredient_mentions(ingredient: RecipeIngredient, pattern: re.Pattern[str]) -> bool:
    """`stock_item` must be loaded."""
    texts = (
        ingredient.stock_item.name if ingredient.stock_item is not None else None,
        ingredient.label,
        ingredient.raw_text,
    )
    return any(pattern.search(text) for text in texts if text)
