"""POST /api/recipes/import-from-content — parse a pasted recipe.

IMPL_PLAN_RECIPE_IMPORTER §Chunk 5 — replaces the pre-Chunk-5
``POST /api/recipes/import-from-url`` fetcher. The server no longer
makes outbound HTTP requests: the user hands us the recipe text
(Ctrl+A / Ctrl+C / Ctrl+V from the recipe page in their browser, a social
post's caption, or a photo read by ``features/ocr``) and we parse it locally. Closes:

* **FU-104** (URL importer legal posture) — no companion split needed;
  the fetch moved to the user's browser via paste, so the operator of a
  hosted Dora instance no longer touches third-party sites.
* **FU-199** (SSRF in import-from-url) — closed by construction. There
  is no outbound HTTP call in this file; there is no host / redirect /
  scheme to validate.

Flow:

1. Client posts ``{content, source_url?}``.
2. ``parse_recipe_from_text`` (Chunks 2-3) turns ``content`` into an
   ``ImportedRecipeDto``.
3. This handler resolves cuisine + category vocab against existing
   rows (read-only; no creation) and links each ingredient that is plainly
   one of the user's ``StockItem`` rows (``_match_imported_ingredient``).
4. ``source_url`` is stamped onto the DTO as metadata. Never fetched.

Saving still goes through ``POST /api/recipes`` and its own
``RecipeIngredientRequest`` shape — Chunk 4 made that route
accept either ``stock_item_id`` (linked) or ``raw_text`` (unlinked),
so an ingredient with no clear match round-trips as unlinked all the
way through save.
"""
import dataclasses
import logging
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from dora_api.domain.entities.category import Category
from dora_api.domain.entities.cuisine import Cuisine
from dora_api.domain.entities.stock_item import StockItem
from dora_api.features.recipes._match_imported_ingredient import PantryIndex
from dora_api.features.recipes._parse_recipe_from_text import parse_recipe_from_text
from dora_api.features.recipes.imported_recipe_dtos import (
    ImportedIngredientDto,
    ImportedRecipeDto,
)
from dora_api.features.routers import RECIPE_ROUTER
from dora_api.infrastructure.api_response import ok
from dora_api.infrastructure.decorators import has_request_body
from dora_api.infrastructure.utils import get_request_body
from dora_api.persistence.sqlalchemy_repository import SqlAlchemyRepository
from dora_api.infrastructure.ports import Repository


_LOGGER = logging.getLogger(__name__)


class ImportFromContentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # The recipe text — a Ctrl+A/C+V from a recipe website. Parser
    # tolerates page nav, story preamble, meta block, ingredient list,
    # instructions, and footer noise (see the corpus tests).
    content: str = Field(min_length=1, max_length=200_000)
    # Optional URL the user pasted into "Where's this from?". Stamped
    # on the response as metadata; NEVER fetched. Blank string is
    # equivalent to null.
    source_url: str = Field(default="", max_length=2048)


class ImportRecipeFromContentHandler:
    def __init__(self, repository: Repository) -> None:
        self.repository = repository

    def handle(self, content: str, source_url: str) -> ImportedRecipeDto:
        parsed = parse_recipe_from_text(content)

        # Cuisine + category: match by name against existing vocab rows.
        # Parser leaves these null today (Class A / Class B extraction
        # doesn't currently pull a cuisine hint from the text). Kept
        # here in case a future parser pass surfaces one — the match
        # logic is cheap and the surface shape stays consistent with
        # the pre-Chunk-5 importer.
        cuisine_id = self._match_vocab(Cuisine, parsed.cuisine_name)
        category_id = self._match_vocab(Category, parsed.category_name)

        pantry = PantryIndex(self.repository.get(StockItem).all())
        matched_ingredients: list[ImportedIngredientDto] = []
        for ingredient in parsed.ingredients:
            match = pantry.match(ingredient.raw_text)
            if match is not None:
                ingredient = dataclasses.replace(
                    ingredient,
                    stock_item_id=match.stock_item.id,
                    stock_item_name=match.stock_item.name,
                    match_score=match.score,
                )
            matched_ingredients.append(ingredient)

        # Return a new DTO with the resolved vocab ids + matched
        # ingredients + stamped source_url. Everything else (name,
        # times, steps, instructions, is_degraded, total_time_minutes)
        # comes through from the parser unchanged.
        return dataclasses.replace(
            parsed,
            cuisine_id=cuisine_id,
            category_id=category_id,
            ingredients=matched_ingredients,
            source_url=source_url,
        )

    def _match_vocab(self, entity_type, name: str | None) -> UUID | None:
        """Case-insensitive lookup of an existing vocab row by name.
        Returns None on no match — the importer never creates vocab
        rows (the user picks/creates one in the editor on save)."""
        if not name:
            return None
        target = name.strip().lower()
        for row in self.repository.get(entity_type).all():
            if row.name.strip().lower() == target:
                return row.id
        return None


@RECIPE_ROUTER.route("import-from-content", methods=["POST"])
@has_request_body(ImportFromContentRequest)
def import_from_content():
    request_body: ImportFromContentRequest = get_request_body()
    handler = ImportRecipeFromContentHandler(SqlAlchemyRepository())
    result = handler.handle(request_body.content, request_body.source_url)
    _LOGGER.info(
        "Imported recipe %r from pasted content (%d chars) with %d ingredients "
        "(%d matched, %d unlinked)",
        result.name,
        len(request_body.content),
        len(result.ingredients),
        sum(1 for i in result.ingredients if i.stock_item_id is not None),
        sum(1 for i in result.ingredients if i.stock_item_id is None),
    )
    return ok(result)
