"""DietaryTag CRUD (C-4 Chunk 2) — the user-configurable dietary / allergen
/ nutritional tag vocabulary (replaces the in-code catalogue). Each tag has a
grouping `category` label (e.g. "Allergen-free") used to cluster the picker.
Shares its behaviour with the other vocabularies through
`features/_vocabulary.py`; this module owns the DTO, the category and the routes.

Endpoints:

  GET    /api/dietary-tags        — list all (with recipe counts), ordered
  POST   /api/dietary-tags        — create
  PATCH  /api/dietary-tags/<id>   — rename / recategorise
  DELETE /api/dietary-tags/<id>   — delete (RecipeTag links cascade away)
"""
import logging
from dataclasses import dataclass
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from dora_api.domain.entities.dietary_tag import DietaryTag
from dora_api.features._vocabulary import (VocabularyHandler,
                                           VocabularyNameRequest,
                                           counts_by_link_table)
from dora_api.features.routers import DIETARY_TAG_ROUTER
from dora_api.infrastructure.api_response import (business_rule_violation,
                                                  created, not_found, ok)
from dora_api.infrastructure.decorators import has_request_body
from dora_api.infrastructure.utils import get_request_body
from dora_api.persistence.sqlalchemy_repository import SqlAlchemyRepository

_LOGGER = logging.getLogger(__name__)

_RECIPE_COUNTS = counts_by_link_table("RecipeTag", "dietary_tag_id")


@dataclass(frozen=True, slots=True)
class DietaryTagDto:
    dietary_tag_id: UUID
    name: str
    category: str
    sequence: int
    recipe_count: int


class CreateDietaryTagRequest(VocabularyNameRequest):
    category: str = Field(min_length=1, max_length=255)


class UpdateDietaryTagRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str | None = Field(default=None, min_length=1, max_length=255)
    category: str | None = Field(default=None, min_length=1, max_length=255)


def _handler() -> VocabularyHandler[DietaryTag]:
    return VocabularyHandler(SqlAlchemyRepository(), DietaryTag, _RECIPE_COUNTS)


@DIETARY_TAG_ROUTER.route("", methods=["GET"])
def get_dietary_tags():
    tags = [
        DietaryTagDto(
            dietary_tag_id=entry.id, name=entry.name, category=entry.category,
            sequence=entry.sequence, recipe_count=count,
        )
        for entry, count in _handler().list()
    ]
    return ok(sorted(tags, key=lambda t: (t.sequence, t.category.lower(), t.name.lower())))


@DIETARY_TAG_ROUTER.route("", methods=["POST"])
@has_request_body(CreateDietaryTagRequest)
def create_dietary_tag():
    _Request: CreateDietaryTagRequest = get_request_body()
    _Response = _handler().create(_Request.name, category=_Request.category)
    if _Response.duplicate:
        return business_rule_violation(f"A dietary tag named '{_Request.name}' already exists.")
    _LOGGER.info(f"Created dietary tag {_Response.entry_id} '{_Request.name}'")
    return created(
        _Response.entry_id,
        f"{DIETARY_TAG_ROUTER.name}.{get_dietary_tags.__name__}",
        "dietary_tag_id",
        body={"dietary_tag_id": _Response.entry_id},
    )


@DIETARY_TAG_ROUTER.route("/<uuid:dietary_tag_id>", methods=["PATCH"])
@has_request_body(UpdateDietaryTagRequest)
def update_dietary_tag(dietary_tag_id: UUID):
    _Request: UpdateDietaryTagRequest = get_request_body()
    fields = {} if _Request.category is None else {"category": _Request.category}
    _Response = _handler().update(dietary_tag_id, _Request.name, **fields)
    if _Response.not_found:
        return not_found("DietaryTag", dietary_tag_id)
    if _Response.duplicate:
        return business_rule_violation(f"A dietary tag named '{_Request.name}' already exists.")
    return ok({"dietary_tag_id": dietary_tag_id})


@DIETARY_TAG_ROUTER.route("/<uuid:dietary_tag_id>", methods=["DELETE"])
def delete_dietary_tag(dietary_tag_id: UUID):
    _Response = _handler().delete(dietary_tag_id)
    if _Response.not_found:
        return not_found("DietaryTag", dietary_tag_id)
    _LOGGER.info(f"Deleted dietary tag {dietary_tag_id}; {_Response.recipes_affected} link(s) removed")
    return ok({"recipes_affected": _Response.recipes_affected})
