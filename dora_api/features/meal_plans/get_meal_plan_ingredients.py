import logging
from dataclasses import dataclass
from datetime import date
from typing import Iterable, List, Sequence
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from dora_api.domain.entities.meal_plan import MealPlan
from dora_api.domain.entities.meal_plan_entry import MealPlanEntry
from dora_api.domain.entities.recipe import Recipe
from dora_api.domain.entities.recipe_ingredient import RecipeIngredient
from dora_api.domain.entities.stock_item import StockItem
from dora_api.domain.stock_status import is_low_stock, is_missing
from dora_api.domain.units import convert, normalise_unit
from dora_api.features.app_settings.access import money_features_enabled
from dora_api.features.app_settings.clock import household_today
from dora_api.features.recipes._parse_recipe_from_text import name_beside_amount
from dora_api.features.recipes.recipe_cost import estimate_cost_for_ingredients
from dora_api.features.routers import MEAL_PLAN_ROUTER
from dora_api.infrastructure.api_response import not_found, ok
from dora_api.infrastructure.decorators import has_request_body
from dora_api.infrastructure.utils import get_request_body
from dora_api.persistence.field import EntityField
from dora_api.persistence.sqlalchemy_repository import SqlAlchemyRepository
from dora_api.infrastructure.ports import Repository

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class MealPlanIngredientDto:
    stock_item_id: UUID
    stock_item_name: str
    total_quantity: float | None
    unit: str | None
    used_in_recipe_ids: List[UUID]
    # Owner feedback 2026-08-27 — the shared add-to-list picker files optional
    # ingredients into their own unticked section, so the aggregate has to say
    # which items are optional. Aggregation means one stock item can arrive
    # from several ingredient rows across several recipes: it is optional only
    # when *every* contributing row was optional. One required row anywhere in
    # the week makes the item required (the same "required wins" rule the
    # recipe picker already applies within a single recipe — we would rather
    # over-stock than under-stock).
    is_optional: bool


@dataclass(frozen=True, slots=True)
class UnlinkedIngredientDto:
    """An ingredient row with no linked stock item, so it cannot become a
    shopping-list line. FU-505 surfaced these from the auto-generate endpoint;
    the picker-driven add (owner feedback 2026-08-27) replaced that call, so
    the aggregate has to carry them instead or the guarantee is silently
    lost."""
    recipe_name: str
    ingredient_name: str
    # Owner 2026-09-12 — *"make the [free-text] ingredient rows the same as the
    # other ingredient sections: highlight source meals on hover and show
    # quantity required."* Both need data this DTO didn't carry: the recipe id
    # is what the planner highlights meals by, and the amount is what the other
    # rows put in their caption. Scaled to the plan's servings, exactly as the
    # linked rows are, so the two lists quote the same week.
    recipe_id: UUID
    quantity: float | None
    unit: str | None


@dataclass(frozen=True, slots=True)
class MealPlanIngredientsDto:
    """Envelope. Was a bare list until 2026-08-27; `unlinked` cannot be
    expressed per-item (those rows have no stock item to hang off)."""
    items: List[MealPlanIngredientDto]
    unlinked: List[UnlinkedIngredientDto]
    # Owner 2026-09-12 — *"change text to '# low - # out'. We don't necessarily
    # need to buy low items. Also no cost estimate shown? Should be one for
    # low/out ingredients, and one for the meals planned."* All four are
    # server-derived: the bands are a cross-entity read of the stock levels
    # behind the aggregate, and the two figures come from the app's one pricing
    # ladder (R-003), never from a client adding rows up.
    low_count: int = 0
    out_count: int = 0
    #: What the low/out items would cost to buy, and what the whole selection's
    #: ingredients are worth. Both None when money features are off (R-058) or
    #: when nothing in the set could be priced.
    to_buy_cost: float | None = None
    meals_cost: float | None = None


_INCOMPATIBLE = object()


def _in_unit(quantity: float, unit: str | None, target: str | None):
    """`quantity` of `unit` expressed in the item's first-seen `target` unit, so
    500 g + 1 kg totals 1500 g rather than 501. `_INCOMPATIBLE` when the two
    can't be added (different dimensions, or a unit the table doesn't know).
    A row or item with no unit adds as-is, as it always did."""
    if unit is None or target is None or normalise_unit(unit) == normalise_unit(target):
        return quantity
    converted = convert(quantity, unit, target)
    return _INCOMPATIBLE if converted is None else converted


def entries_to_shop_for(
    entries: Sequence[MealPlanEntry], today: date,
) -> List[MealPlanEntry]:
    """The entries whose ingredients are still needed. A past meal needs no
    shopping, whether it was cooked or not, and the later days of a batch eat
    what its one cook already made."""
    cooked_batch_ids = {
        e.cook_batch_id for e in entries
        if e.cook_batch_id is not None and e.consumed_at is not None
    }
    return [
        e for e in entries
        if e.consumed_at is None
        and e.scheduled_for >= today
        and e.cook_batch_id not in cooked_batch_ids
    ]


@dataclass(frozen=True, slots=True)
class RecipeDemand:
    """What a set of planned meals asks of one recipe. `cooks` is how many times
    it gets made: once per meal, and once for a whole linked batch."""
    servings: int
    cooks: int


def demand_by_recipe(
    meals: Iterable[tuple[UUID, int, object | None]],
) -> dict[UUID, RecipeDemand]:
    """Sum `(recipe_id, servings, batch key or None)` meals per recipe."""
    servings: dict[UUID, int] = {}
    standalone: dict[UUID, int] = {}
    batches: dict[UUID, set] = {}
    for recipe_id, meal_servings, batch in meals:
        servings[recipe_id] = servings.get(recipe_id, 0) + meal_servings
        if batch is None:
            standalone[recipe_id] = standalone.get(recipe_id, 0) + 1
        else:
            batches.setdefault(recipe_id, set()).add(batch)
    return {
        recipe_id: RecipeDemand(
            servings = total,
            cooks = standalone.get(recipe_id, 0) + len(batches.get(recipe_id, ())),
        )
        for recipe_id, total in servings.items()
    }


def aggregate_meal_plan_ingredients(
    repository, demand: dict[UUID, RecipeDemand],
) -> MealPlanIngredientsDto:
    """Aggregate per-recipe demand into per-stock-item quantities, scaling each
    recipe's ingredient amounts by `servings / recipe.servings`. A recipe that
    doesn't say how many it serves has nothing to scale by, so it counts whole,
    once per cook. The single source of this scaling math (F34, R-003) — used by
    both the saved-plan ingredients endpoint and the sequential-builder
    preview."""
    if not demand:
        return MealPlanIngredientsDto(items=[], unlinked=[])

    aggregated: dict[UUID, dict] = {}
    unlinked: List[UnlinkedIngredientDto] = []
    recipes_by_id = {
        r.id: r
        for r in repository
        .get(Recipe)
        .include(Recipe.Fields.INGREDIENTS)
            .then_include(RecipeIngredient.Fields.STOCK_ITEM)
        .all(EntityField(Recipe, "id").in_(list(demand)))
    }
    for recipe_id, wanted in demand.items():
        recipe = recipes_by_id.get(recipe_id)
        if not recipe:
            continue
        scale = wanted.servings / recipe.servings if recipe.servings else wanted.cooks
        for ingredient in recipe.ingredients or []:
            # An *unlinked* ingredient (paste-imported, never matched to a
            # pantry item — IMPL_PLAN_RECIPE_IMPORTER §Chunk 4) has no stock
            # item to aggregate against. This used to read `.id` off None and
            # 500 the whole endpoint, so both this preview and a saved plan's
            # ingredients died outright if any recipe in the selection had one
            # unlinked row. It still can't become a line — a shopping list is
            # a list of *stock items*, and "1 cup of something" isn't one — but
            # since 2026-08-27 it is *reported* rather than silently dropped,
            # so the add-to-list picker can name what it couldn't take.
            if ingredient.stock_item is None:
                unlinked.append(UnlinkedIngredientDto(
                    recipe_name = recipe.name,
                    ingredient_name = (name_beside_amount(
                        ingredient.raw_text, ingredient.quantity, ingredient.unit,
                    ) or "").strip() or "(unnamed ingredient)",
                    recipe_id = recipe_id,
                    quantity = (
                        ingredient.quantity * scale
                        if ingredient.quantity is not None else None
                    ),
                    unit = ingredient.unit,
                ))
                continue
            existing = aggregated.setdefault(ingredient.stock_item.id, {
                "stock_item_name": ingredient.stock_item.name,
                "total_quantity": 0.0 if ingredient.quantity is not None else None,
                "unit": ingredient.unit,
                "used_in_recipe_ids": set(),
                "is_optional": True,
                "mixed_units": False,
            })
            quantity = (
                _in_unit(ingredient.quantity * scale, ingredient.unit, existing["unit"])
                if ingredient.quantity is not None else None
            )
            if quantity is _INCOMPATIBLE or existing["mixed_units"]:
                # 500 g and 2 cups of the same item have no honest single
                # total; one number in the first row's unit would understate it.
                existing["mixed_units"] = True
                existing["total_quantity"] = None
            elif quantity is not None and existing["total_quantity"] is not None:
                existing["total_quantity"] += quantity
            elif quantity is not None:
                existing["total_quantity"] = quantity
            if existing["unit"] is None:
                existing["unit"] = ingredient.unit
            existing["used_in_recipe_ids"].add(recipe_id)
            # Required wins: one non-optional row anywhere clears the flag.
            if not ingredient.is_optional:
                existing["is_optional"] = False

    return MealPlanIngredientsDto(
        items = [
            MealPlanIngredientDto(
                stock_item_id = stock_item_id,
                stock_item_name = data["stock_item_name"],
                total_quantity = data["total_quantity"],
                unit = data["unit"],
                used_in_recipe_ids = list(data["used_in_recipe_ids"]),
                is_optional = data["is_optional"],
            )
            for stock_item_id, data in aggregated.items()
        ],
        unlinked = unlinked,
    )


@dataclass(frozen=True, slots=True)
class _DemandRow:
    """An aggregated ingredient, shaped for the pricing ladder. `_cost_one`
    asks for exactly these four attributes, so the week's demand can be priced
    by the same code that prices a recipe rather than by a second estimator
    that could disagree with it (R-003)."""
    stock_item_id: UUID
    quantity: float | None
    unit: str | None
    stock_item_name: str


def summarise_demand(repository, dto: MealPlanIngredientsDto) -> MealPlanIngredientsDto:
    """Attach the band counts and the two cost figures to an aggregate.

    Low and out are counted separately on purpose (owner 2026-09-12): a low
    item is one you *may* not need to buy, so folding both into one "to buy"
    number overstated the shop. An item with no stock record at all counts as
    out — there is nothing on the shelf we know about.

    `to_buy_cost` prices only the low/out rows; `meals_cost` prices the whole
    demand, which is what the selected meals are worth to make. Both are
    skipped outright when money features are off, so an install that doesn't
    use them pays for none of this.
    """
    if not dto.items:
        return dto

    levels_by_item = {}
    stock_items = repository.get(StockItem).include(StockItem.Fields.STOCK_LEVEL).all(
        EntityField(StockItem, "id").in_([i.stock_item_id for i in dto.items])
    )
    for item in stock_items:
        levels_by_item[item.id] = item.stock_level

    def band(item: MealPlanIngredientDto) -> str:
        level = levels_by_item.get(item.stock_item_id)
        if is_missing(level):
            return "out"
        return "low" if is_low_stock(level) else "stocked"

    bands = {item.stock_item_id: band(item) for item in dto.items}
    low_count = sum(1 for b in bands.values() if b == "low")
    out_count = sum(1 for b in bands.values() if b == "out")

    to_buy_cost: float | None = None
    meals_cost: float | None = None
    if money_features_enabled(repository):
        rows = [
            _DemandRow(
                stock_item_id=i.stock_item_id,
                quantity=i.total_quantity,
                unit=i.unit,
                stock_item_name=i.stock_item_name,
            )
            for i in dto.items
        ]
        meals_cost = estimate_cost_for_ingredients(repository, rows).estimated_cost
        shopping = [r for r in rows if bands[r.stock_item_id] in ("low", "out")]
        if shopping:
            to_buy_cost = estimate_cost_for_ingredients(repository, shopping).estimated_cost

    return MealPlanIngredientsDto(
        items=dto.items,
        unlinked=dto.unlinked,
        low_count=low_count,
        out_count=out_count,
        to_buy_cost=to_buy_cost,
        meals_cost=meals_cost,
    )


class GetMealPlanIngredientsHandler:
    def __init__(self, repository: Repository) -> None:
        self.repository = repository

    def handle(self, meal_plan_id: UUID) -> MealPlanIngredientsDto | None:
        _Plan = (
            self.repository
            .get(MealPlan)
            .include(MealPlan.Fields.ENTRIES)
            .one(EntityField(MealPlan, "id").eq(meal_plan_id))
        )
        if not _Plan:
            return None

        _Demand = demand_by_recipe(
            (_Entry._recipe_id, _Entry.servings, _Entry.cook_batch_id)
            for _Entry in entries_to_shop_for(
                _Plan.entries or [], household_today(self.repository),
            )
        )

        return summarise_demand(
            self.repository,
            aggregate_meal_plan_ingredients(self.repository, _Demand),
        )


@MEAL_PLAN_ROUTER.route("<uuid:meal_plan_id>/ingredients")
def get_meal_plan_ingredients(meal_plan_id: UUID):
    _Handler = GetMealPlanIngredientsHandler(SqlAlchemyRepository())
    _Result = _Handler.handle(meal_plan_id)
    if _Result is None:
        return not_found(MealPlan.__name__, meal_plan_id)
    _LOGGER.info(
        f"Meal plan {meal_plan_id} has {len(_Result.items)} aggregated ingredients"
        f" ({len(_Result.unlinked)} unlinked)"
    )
    return ok(_Result)


# ───── Preview ingredients for an unsaved selection (C-2.J) ─────────────────

class PreviewRecipeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recipe_id: UUID
    servings: int = Field(default=1, ge=1)
    # Same token as a saved entry's: meals sharing one are a single cook.
    cook_key: str | None = Field(default=None, max_length=64)


class PreviewIngredientsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recipes: List[PreviewRecipeInput] = Field(default_factory=list)


class PreviewIngredientsHandler:
    def __init__(self, repository: Repository) -> None:
        self.repository = repository

    def handle(self, request: PreviewIngredientsRequest) -> MealPlanIngredientsDto:
        demand = demand_by_recipe(
            (r.recipe_id, r.servings, r.cook_key) for r in request.recipes
        )
        return summarise_demand(
            self.repository,
            aggregate_meal_plan_ingredients(self.repository, demand),
        )


@MEAL_PLAN_ROUTER.route("preview-ingredients", methods=["POST"])
@has_request_body(PreviewIngredientsRequest)
def preview_meal_plan_ingredients():
    _Request: PreviewIngredientsRequest = get_request_body()
    _Result = PreviewIngredientsHandler(SqlAlchemyRepository()).handle(_Request)
    return ok(_Result)
