"""A recipe's revision: a fingerprint of its content as stored (R-103).

The recipe page saves by resending whole lists (ingredients, sections, steps,
tags, tools) from the copy it loaded, so two people editing one recipe would
overwrite each other. The detail DTO carries this revision, and a PATCH that
names the revision it started from is refused when the recipe has changed.

Content only: cooking, the meal pool, favouriting and version grouping
(`NON_EDIT_FIELDS`) leave it alone.
"""
import hashlib
from uuid import UUID

from sqlalchemy import func, select

from dora_api.app import db
from dora_api.domain.entities.recipe import Recipe
from dora_api.features.recipes.recipe_section_access import get_sections_for_recipe
from dora_api.features.recipes.recipe_step_access import get_steps_for_recipe
from dora_api.features.recipes.recipe_step_image_access import get_step_image_metadata_for_recipe
from dora_api.features.recipes.recipe_tag_access import get_tag_ids_for_recipe
from dora_api.features.recipes.recipe_tool_access import get_tool_ids_for_recipe


def recipe_revision(recipe: Recipe) -> str:
    """`recipe.ingredients` must be loaded."""
    payload = repr((
        _own_fields(recipe),
        _photo_size(recipe.id),
        _ingredients(recipe),
        [(str(row["id"]), row["sequence"], row["name"]) for row in get_sections_for_recipe(recipe.id)],
        _steps(recipe.id),
        [(str(row["id"]), row["sequence"]) for row in get_step_image_metadata_for_recipe(recipe.id)],
        _sorted_ids(get_tag_ids_for_recipe(recipe.id)),
        _sorted_ids(get_tool_ids_for_recipe(recipe.id)),
    ))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _own_fields(recipe: Recipe) -> tuple:
    # The FK columns, not the relationships: those are `noload`, so they read
    # as None unless the query included them.
    return (
        recipe.name,
        str(recipe._category_id),  # noqa: SLF001
        str(recipe._cuisine_id),  # noqa: SLF001
        str(recipe._recipe_collection_id),  # noqa: SLF001
        recipe.cook_time_minutes,
        recipe.prep_time_minutes,
        recipe.difficulty,
        recipe.instructions,
        recipe.notes,
        recipe.servings,
        recipe.source,
        recipe.time_of_day,
        recipe.kcal,
        recipe.steps_mode,
    )


def _photo_size(recipe_id: UUID) -> int | None:
    """Stands in for the photo's bytes, which are too big to load on every read."""
    table = db.metadata.tables["Recipe"]
    return db.session.execute(
        select(func.length(table.c.image)).where(table.c.id == recipe_id)
    ).scalar()


def _ingredients(recipe: Recipe) -> list[tuple]:
    return sorted(
        (
            ingredient.sequence,
            str(ingredient.id),
            str(ingredient._stock_item_id),  # noqa: SLF001
            ingredient.raw_text,
            ingredient.label,
            ingredient.quantity,
            ingredient.quantity_max,
            ingredient.unit,
            ingredient.notes,
            str(ingredient.section_id),
            ingredient.is_optional,
            ingredient.nutrition_ignored,
            str(ingredient.preferred_buy_id),
            str(ingredient.selected_product_id),
        )
        for ingredient in (recipe.ingredients or [])
    )


def _steps(recipe_id: UUID) -> list[tuple]:
    # Saving the steps gives them new ids, so a parent is named by its place.
    rows = get_steps_for_recipe(recipe_id)
    place = {row["id"]: index for index, row in enumerate(rows)}
    return [
        (
            place.get(row["parent_step_id"]),
            row["sequence"],
            row["text"],
            row["hint"],
            str(row["section_id"]),
            row["timer_minutes"],
            _sorted_ids(row["ingredient_ids"]),
            _sorted_ids(row["tool_ids"]),
        )
        for row in rows
    ]


def _sorted_ids(ids: list[UUID]) -> list[str]:
    return sorted(str(entry) for entry in ids)
