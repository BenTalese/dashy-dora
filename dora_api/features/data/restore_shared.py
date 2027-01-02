"""What a backup holds and how each part goes back: the section catalogue
shared by the create, inspect and restore endpoints.

`SECTIONS` lists every table a backup carries, parents before children.
`NOT_BACKED_UP` lists every table it doesn't, and why. A new table goes in one
or the other; `test_backup_coverage.py` fails until it does.

How a link behaves on restore comes from the schema, not from a map here: a
nullable link whose target is missing is cleared, a required one drops the row,
each with a warning. Only what the schema can't say is written down below.
"""
import base64
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Callable, Iterable, Iterator
from uuid import UUID

from sqlalchemy import Boolean, Date, DateTime, LargeBinary, UniqueConstraint, select
from sqlalchemy_utils import UUIDType

from dora_api.app import db
from dora_api.persistence.aware import as_utc


# ── Duplicate keys ──────────────────────────────────────────────────────
# What makes a backup row "the same" as one already here under another id.
# None means the row has no natural identity, so it never matches: two unnamed
# shopping lists are two lists.

def _text(value: Any) -> str:
    return str(value or "").strip().lower()


def _name_key(row: dict[str, Any]) -> Any:
    return _text(row.get("name")) or None


def _location_key(row: dict[str, Any]) -> Any:
    name = _name_key(row)
    parent = row.get("parent_id")
    return (name, str(parent) if parent else None) if name else None


def _product_key(row: dict[str, Any]) -> Any:
    # Real-world products have a stockcode-per-store; treat that pair as
    # the natural key. Fall back to name for rows missing stockcode (manually
    # entered products). FU-189 carve-out: `merchant_stockcode` is the
    # producer's SKU code, retained verbatim.
    stockcode = _text(row.get("merchant_stockcode"))
    store = row.get("store_id")
    if stockcode and store:
        return ("sku", str(store), stockcode)
    name = _name_key(row)
    return ("name", name) if name else None


def _username_key(row: dict[str, Any]) -> Any:
    return _text(row.get("username")) or None


def _start_date_key(row: dict[str, Any]) -> Any:
    # A plan is the plan for its week; planner weeks have no name.
    start = row.get("start_date")
    return str(start) if start else None


def _food_key(row: dict[str, Any]) -> Any:
    # The dataset's own id, which survives a re-download.
    return (str(row.get("source")), str(row.get("source_ref")))


def _product_id_key(row: dict[str, Any]) -> Any:
    return str(row.get("product_id"))


def _preferred_buy_key(row: dict[str, Any]) -> Any:
    label = _text(row.get("label"))
    return (str(row.get("stock_item_id")), label) if label else None


def _price_watch_key(row: dict[str, Any]) -> Any:
    return (str(row.get("user_id")), str(row.get("product_id")))


def _suggestion_key(row: dict[str, Any]) -> Any:
    return (str(row.get("kind")), str(row.get("dedup_key")))


def _source_label_key(row: dict[str, Any]) -> Any:
    return _text(row.get("label")) or None


def _singleton_key(_: dict[str, Any]) -> Any:
    # AppSetting is a single-row table. Any existing row makes any incoming
    # row a "duplicate": the user already has app settings.
    return "singleton"


# ── Which rows of a big table to dump ───────────────────────────────────

def _linked_food_ids():
    items = db.metadata.tables["StockItem"]
    return select(items.c.nutrition_food_id).where(items.c.nutrition_food_id.is_not(None))


def _linked_foods():
    return db.metadata.tables["NutritionFood"].c.id.in_(_linked_food_ids())


def _portions_of_linked_foods():
    return db.metadata.tables["NutritionPortion"].c.nutrition_food_id.in_(_linked_food_ids())


# ── Section catalogue ───────────────────────────────────────────────────

PANTRY = "Pantry"
SHOPPING = "Shopping and prices"
RECIPES = "Recipes"
MEAL_PLANS = "Meal plans"
ALERTS = "Alerts"
OPTIONAL = "Optional"


@dataclass(frozen=True)
class Section:
    backup_key: str          # output key inside the JSON document
    table_name: str          # physical table name in db.metadata
    label: str               # human label for the UI
    category: str            # display grouping
    default_on: bool = True
    duplicate_key_fn: Callable[[dict[str, Any]], Any] | None = None
    # Columns to drop on export AND skip on restore. Used for password
    # hashes and any other "exported should never be a credential" data.
    excluded_columns: frozenset[str] = field(default_factory=frozenset)
    # Flagged on the API access / backup page so an admin sees that a backup
    # carries data Dora doesn't want written to disk casually (accounts,
    # system settings, pricing history). Not blocked: a full-fidelity dump is
    # a legitimate migration need. Just visible.
    sensitive: bool = False
    # Has a duplicate key, but travels with its parent rather than being
    # offered in the restore tree.
    rides_along: bool = False
    # A CHECK needs at least one of these, so a row that loses its last one is
    # dropped rather than inserted.
    needs_one_of: tuple[str, ...] = ()
    # Limits the dump to the rows worth carrying.
    dump_filter: Callable[[], Any] | None = None
    # Limits the duplicate lookup to existing rows whose value for this column
    # is in the file, for a table too big to read whole.
    match_column: str | None = None
    # Only ever matched to an existing row, never inserted.
    match_only: bool = False

    @property
    def pickable(self) -> bool:
        """Whether the restore tree offers this section's rows one by one.
        Link and line tables ride along with their parents (CHILD_LINKS)."""
        return self.duplicate_key_fn is not None and not self.rides_along


# Order matters: the dump and the restore both walk this list top to bottom,
# so parents must precede children.
SECTIONS: tuple[Section, ...] = (
    Section("stock_groups", "StockGroup", "Stock groups", PANTRY, duplicate_key_fn=_name_key),
    Section("stock_levels", "StockLevel", "Stock levels", PANTRY, duplicate_key_fn=_name_key),
    Section("stock_locations", "StockLocation", "Stock locations", PANTRY, duplicate_key_fn=_location_key),
    Section("stores", "Store", "Stores", SHOPPING, duplicate_key_fn=_name_key),
    Section(
        "users", "User", "User accounts (no passwords)", OPTIONAL, False,
        _username_key,
        # Never ship credentials. Restoring users without hashes means they
        # can't log in until an admin resets them. That's the explicit
        # trade-off for being able to back up account preferences.
        excluded_columns=frozenset({"password_hash"}),
        sensitive=True,
    ),
    # Only the foods pantry items link to: a whole dataset is hundreds of
    # thousands of rows and can be downloaded again.
    Section(
        "nutrition_foods", "NutritionFood", "Linked nutrition foods", PANTRY,
        duplicate_key_fn=_food_key, rides_along=True,
        dump_filter=_linked_foods, match_column="source_ref",
    ),
    Section(
        "nutrition_portions", "NutritionPortion", "Linked nutrition portions", PANTRY,
        dump_filter=_portions_of_linked_foods,
    ),
    Section("saved_products", "Product", "Saved products", SHOPPING, duplicate_key_fn=_product_key),
    Section(
        "product_offers", "ProductOffer", "Current prices", SHOPPING,
        duplicate_key_fn=_product_id_key, rides_along=True,
    ),
    Section("stock_items", "StockItem", "Stock items", PANTRY, duplicate_key_fn=_name_key),
    Section("product_stock_item_links", "StockItemProduct", "Product ↔ stock-item links", SHOPPING),
    Section("stock_item_substitutes", "StockItemSubstitute", "Stock-item substitutes", PANTRY),
    Section(
        "preferred_buys", "PreferredBuy", "Preferred buys", SHOPPING,
        duplicate_key_fn=_preferred_buy_key, rides_along=True,
    ),
    # Real-world barcodes (FU-056 hybrid: can attach to a Product, a
    # StockItem, or both).
    Section("barcodes", "Barcode", "Barcodes", SHOPPING, needs_one_of=("product_id", "stock_item_id")),
    Section("stock_level_changes", "StockLevelChange", "Stock level history", PANTRY),
    Section("waste_events", "StockItemWasteEvent", "Waste history", PANTRY),
    Section("expiry_events", "StockItemExpiryEvent", "Expiry history", PANTRY),
    Section("shopping_lists", "ShoppingList", "Shopping lists", SHOPPING, duplicate_key_fn=_name_key),
    Section(
        "shopping_list_items", "ShoppingListLine", "Shopping list items", SHOPPING,
        needs_one_of=("stock_item_id", "product_id", "display_name_snapshot"),
    ),
    Section("shopping_list_attachments", "ShoppingListAttachment", "Receipt photos", SHOPPING),
    Section("price_observations", "StockItemPriceObservation", "Logged prices", SHOPPING),
    Section(
        "shopping_list_templates", "ShoppingListTemplate", "Shopping list templates", SHOPPING,
        duplicate_key_fn=_name_key,
    ),
    Section(
        "shopping_list_template_lines", "ShoppingListTemplateLine", "Template lines", SHOPPING,
        needs_one_of=("stock_item_id", "product_id"),
    ),
    Section("recipe_collections", "RecipeCollection", "Recipe collections", RECIPES, duplicate_key_fn=_name_key),
    Section("cuisines", "Cuisine", "Cuisines", RECIPES, duplicate_key_fn=_name_key),
    Section("categories", "Category", "Recipe categories", RECIPES, duplicate_key_fn=_name_key),
    Section("dietary_tags", "DietaryTag", "Dietary tags", RECIPES, duplicate_key_fn=_name_key),
    Section("tools", "Tool", "Kitchen tools", RECIPES, duplicate_key_fn=_name_key),
    Section("recipes", "Recipe", "Recipes", RECIPES, duplicate_key_fn=_name_key),
    Section("recipe_sections", "RecipeSection", "Recipe sections", RECIPES),
    Section(
        "recipe_ingredients", "RecipeIngredient", "Recipe ingredients", RECIPES,
        needs_one_of=("stock_item_id", "raw_text"),
    ),
    Section("recipe_dietary_tags", "RecipeTag", "Recipe ↔ dietary-tag links", RECIPES),
    Section("recipe_tools", "RecipeTool", "Recipe ↔ tool links", RECIPES),
    Section("recipe_steps", "RecipeStep", "Recipe steps", RECIPES),
    Section("recipe_step_ingredients", "RecipeStepIngredient", "Recipe step ↔ ingredient links", RECIPES),
    Section("recipe_step_tools", "RecipeStepTool", "Recipe step ↔ tool links", RECIPES),
    Section("recipe_step_images", "RecipeStepImage", "Recipe step photos", RECIPES),
    Section("cook_events", "CookEvent", "Cooking history", RECIPES),
    Section("consumption_events", "ConsumptionEvent", "Usage history", PANTRY),
    Section("meal_slots", "MealSlot", "Meal slots", MEAL_PLANS, duplicate_key_fn=_name_key),
    Section(
        "meal_plan_templates", "MealPlanTemplate", "Meal plan templates", MEAL_PLANS,
        duplicate_key_fn=_name_key,
    ),
    Section("meal_plan_template_entries", "MealPlanTemplateEntry", "Meal plan template entries", MEAL_PLANS),
    Section(
        "meal_plan_template_sets", "MealPlanTemplateSet", "Meal plan template sets", MEAL_PLANS,
        duplicate_key_fn=_name_key,
    ),
    Section("meal_plan_template_set_items", "MealPlanTemplateSetItem", "Meal plan template set items", MEAL_PLANS),
    Section("meal_plans", "MealPlan", "Meal plans", MEAL_PLANS, duplicate_key_fn=_start_date_key),
    Section("cook_batches", "CookBatch", "Batch cooks", MEAL_PLANS),
    Section("meal_plan_entries", "MealPlanEntry", "Meal plan entries", MEAL_PLANS),
    Section("meal_plan_receipts", "MealPlanReconcileReceipt", "Meal check-ins", MEAL_PLANS),
    Section(
        "price_watches", "PriceAlert", "Price watches", ALERTS,
        duplicate_key_fn=_price_watch_key, rides_along=True,
    ),
    Section("alert_preferences", "AlertPreference", "Alert choices", ALERTS),
    Section(
        "suggestion_choices", "DoraSuggestionSuppression", "Dismissed suggestions", ALERTS,
        duplicate_key_fn=_suggestion_key, rides_along=True,
    ),
    # A source is an API key. Its hash stays out like a password's: a restored
    # one would bring a revoked key back to life. So the label only finds the
    # key already here, to hang its store mappings on.
    Section(
        "ingestion_sources", "IngestionSource", "API key names (no keys)", SHOPPING,
        duplicate_key_fn=_source_label_key, rides_along=True, match_only=True,
        excluded_columns=frozenset({"key_hash"}),
    ),
    Section("ingestion_store_mappings", "IngestionStoreMapping", "API store mappings", SHOPPING),
    # ── Optional (off by default) ──
    Section(
        "app_settings", "AppSetting", "System settings", OPTIONAL, False,
        _singleton_key,
        # FU-387: never ship operational secrets in a backup. The encrypted
        # ones need the install's `DORA_SECRET_ENCRYPTION_KEY`, so ciphertext
        # alone isn't compromise, but backup-plus-key is. The VAPID public key
        # is no secret, but half a key pair is a broken one. Restoring an
        # install re-enters these in Settings.
        excluded_columns=frozenset({
            "smtp_password_encrypted",
            "vapid_private_key_encrypted",
            "vapid_public_key",
            "nutrition_usda_api_key",
        }),
        sensitive=True,
    ),
    # FU-625 / 18-D5: each user's assistant provider settings (base URL,
    # model) ride along with their account. The API key never does (FU-387
    # defence-in-depth), and `verified` resets to its default so the Mode
    # picker offers a provider only after it answers a probe on this install.
    Section(
        "user_llm_providers", "UserLlmProvider", "Assistant providers (no API keys)",
        OPTIONAL, False,
        excluded_columns=frozenset({
            "api_key_encrypted",
            "verified",
            "verified_at",
        }),
    ),
    Section(
        "product_historic_offers", "ProductHistoricOffer", "Historic product offers", OPTIONAL, False,
        sensitive=True,
    ),
)

# Tables a backup leaves out, and why.
NOT_BACKED_UP: dict[str, str] = {
    "AuthToken": "Sign-in and password-reset tokens. Short-lived credentials.",
    "PushSubscription": "Tied to one browser and this install's push keys. Each device signs up again.",
    "IdempotencyKey": "Stops an API batch being applied twice. Expires after a week.",
    "AlertInteraction": "Snoozes, dismissals and sent notifications for alerts that are worked out fresh.",
    "MealPlanSwapLedger": "Undo records for budget swaps. The swapped plan itself is backed up.",
    "AuditEvent": "The log of what happened on this server, IP addresses included.",
    "Backup": "The list of backup files on this server's disk.",
}


# ── Links ───────────────────────────────────────────────────────────────

# Columns that hold another row's id without a foreign key in the schema.
UNDECLARED_LINKS: dict[tuple[str, str], str] = {
    ("shopping_list_items", "preferred_buy_id"): "preferred_buys",
    ("shopping_list_items", "restock_from_level_id"): "stock_levels",
    ("shopping_list_template_lines", "preferred_buy_id"): "preferred_buys",
    ("recipe_ingredients", "preferred_buy_id"): "preferred_buys",
    ("meal_plans", "source_template_id"): "meal_plan_templates",
    ("meal_plans", "source_template_set_id"): "meal_plan_template_sets",
    ("meal_plan_template_set_items", "template_id"): "meal_plan_templates",
    ("alert_preferences", "user_id"): "users",
}


@dataclass(frozen=True)
class ChildLink:
    """`child` rows come along when their `parent` is picked on its own.

    `is_content` marks a child that is part of its parent (a list's lines, a
    recipe's steps). If the parent is already here it stays as it is, so the
    backup's version of its contents is skipped: editing a recipe or a week
    writes its rows under new ids, and adding the old ones back would double
    them up. Other children (history, prices) are added to the parent.
    """
    parent: str
    child: str
    column: str
    is_content: bool = True


CHILD_LINKS: tuple[ChildLink, ...] = (
    ChildLink("shopping_lists", "shopping_list_items", "shopping_list_id"),
    ChildLink("shopping_lists", "shopping_list_attachments", "shopping_list_id"),
    ChildLink("shopping_list_templates", "shopping_list_template_lines", "template_id"),
    ChildLink("recipes", "recipe_sections", "recipe_id"),
    ChildLink("recipes", "recipe_ingredients", "recipe_id"),
    ChildLink("recipes", "recipe_steps", "recipe_id"),
    ChildLink("recipes", "recipe_step_images", "recipe_id"),
    ChildLink("recipes", "recipe_dietary_tags", "recipe_id"),
    ChildLink("recipes", "recipe_tools", "recipe_id"),
    ChildLink("recipe_steps", "recipe_step_ingredients", "step_id"),
    ChildLink("recipe_steps", "recipe_step_tools", "step_id"),
    ChildLink("recipes", "cook_events", "recipe_id", is_content=False),
    ChildLink("meal_plans", "cook_batches", "meal_plan_id"),
    ChildLink("meal_plans", "meal_plan_entries", "meal_plan_id"),
    ChildLink("meal_plan_entries", "meal_plan_receipts", "meal_plan_entry_id"),
    ChildLink("meal_plan_templates", "meal_plan_template_entries", "template_id"),
    ChildLink("meal_plan_template_sets", "meal_plan_template_set_items", "set_id"),
    ChildLink("nutrition_foods", "nutrition_portions", "nutrition_food_id"),
    ChildLink("saved_products", "product_offers", "product_id", is_content=False),
    ChildLink("saved_products", "product_historic_offers", "product_id", is_content=False),
    ChildLink("saved_products", "barcodes", "product_id", is_content=False),
    ChildLink("saved_products", "price_watches", "product_id", is_content=False),
    ChildLink("stock_items", "barcodes", "stock_item_id", is_content=False),
    ChildLink("stock_items", "preferred_buys", "stock_item_id", is_content=False),
    ChildLink("stock_items", "price_observations", "stock_item_id", is_content=False),
    ChildLink("stock_items", "stock_level_changes", "stock_item_id", is_content=False),
    ChildLink("stock_items", "waste_events", "stock_item_id", is_content=False),
    ChildLink("stock_items", "expiry_events", "stock_item_id", is_content=False),
    ChildLink("stock_items", "consumption_events", "stock_item_id", is_content=False),
    ChildLink("users", "alert_preferences", "user_id", is_content=False),
    ChildLink("users", "user_llm_providers", "user_id", is_content=False),
)

# Links whose target comes along from the file when a row using it is picked.
PULL_IN: frozenset[tuple[str, str]] = frozenset({
    ("stock_items", "stock_location_id"),
    ("stock_items", "stock_group_id"),
    ("stock_items", "stock_level_id"),
    ("stock_items", "usual_store_id"),
    ("stock_items", "nutrition_food_id"),
    ("stock_locations", "parent_id"),
    ("recipes", "recipe_collection_id"),
    ("recipes", "cuisine_id"),
    ("recipes", "category_id"),
    ("shopping_list_items", "product_id"),
    ("shopping_list_template_lines", "product_id"),
    ("saved_products", "store_id"),
    ("recipe_dietary_tags", "dietary_tag_id"),
    ("recipe_tools", "tool_id"),
    ("recipe_step_tools", "tool_id"),
    ("meal_plan_template_set_items", "template_id"),
})


# ── Lookups derived from the catalogue ──────────────────────────────────

SECTION_BY_BACKUP_KEY: dict[str, Section] = {s.backup_key: s for s in SECTIONS}
BACKUP_KEY_BY_TABLE_NAME: dict[str, str] = {s.table_name: s.backup_key for s in SECTIONS}
CONTENT_LINKS: dict[str, ChildLink] = {c.child: c for c in CHILD_LINKS if c.is_content}


def table_for(backup_key: str):
    return db.metadata.tables[SECTION_BY_BACKUP_KEY[backup_key].table_name]


def link_targets(backup_key: str) -> dict[str, str]:
    """Each link column of a section and the section it points at."""
    targets = {
        column.name: BACKUP_KEY_BY_TABLE_NAME[fk.column.table.name]
        for column in table_for(backup_key).columns
        for fk in column.foreign_keys
    }
    targets.update({
        column: target for (section, column), target in UNDECLARED_LINKS.items()
        if section == backup_key
    })
    return targets


def unique_column_sets(backup_key: str) -> list[tuple[str, ...]]:
    """Column sets the database allows once each. A link table's primary key
    counts, because re-pointing its links can land on a pair already there."""
    table = table_for(backup_key)
    sets = [
        tuple(c.name for c in constraint.columns)
        for constraint in table.constraints if isinstance(constraint, UniqueConstraint)
    ]
    sets += [tuple(c.name for c in index.columns) for index in table.indexes if index.unique]
    if is_link_table(backup_key):
        sets.append(tuple(primary_key_columns(table)))
    return sets


def validate_catalogue() -> None:
    """Fail at import, not at restore time, if the rules above name a section
    or column that no longer exists (finalisation 18-R1)."""
    links = [(c.child, c.column, c.parent) for c in CHILD_LINKS]
    links += [(section, column, None) for section, column in PULL_IN]
    links += [(section, column, target) for (section, column), target in UNDECLARED_LINKS.items()]
    for section, column, target in links:
        if section not in SECTION_BY_BACKUP_KEY:
            raise ValueError(f"'{section}' is not a backup section.")
        actual = link_targets(section).get(column)
        if actual is None or column not in table_for(section).columns:
            raise ValueError(f"'{section}.{column}' is not a link to another section.")
        if target is not None and target != actual:
            raise ValueError(f"'{section}.{column}' points at '{actual}', not '{target}'.")
    for section in SECTIONS:
        for column in (*section.excluded_columns, *section.needs_one_of):
            if column not in table_for(section.backup_key).columns:
                raise ValueError(f"'{section.backup_key}.{column}' does not exist.")


# ── Reading what is already here ────────────────────────────────────────

_LOOKUP_CHUNK = 500


def _chunks(values: Iterable[Any]) -> Iterator[list[Any]]:
    ordered = list(values)
    for start in range(0, len(ordered), _LOOKUP_CHUNK):
        yield ordered[start:start + _LOOKUP_CHUNK]


def existing_ids(backup_key: str, wanted: Iterable[str]) -> set[str]:
    """Which of these ids are in the section's table."""
    table = table_for(backup_key)
    found: set[str] = set()
    for chunk in _chunks(set(wanted)):
        rows = db.session.execute(
            select(table.c.id).where(table.c.id.in_([UUID(v) for v in chunk]))
        ).scalars()
        found.update(str(v) for v in rows)
    return found


def existing_duplicate_keys(
    backup_key: str, match_values: Iterable[Any] = (),
) -> dict[Any, str | None]:
    """Duplicate key to the id of the row that has it, or None when several do
    (no single row to point a child at). `match_values` are the file's values
    for the section's `match_column`."""
    section = SECTION_BY_BACKUP_KEY[backup_key]
    table = table_for(backup_key)
    columns = [c for c in table.columns if not isinstance(c.type, LargeBinary)]
    query = select(*columns)
    queries = [query] if section.match_column is None else [
        query.where(table.c[section.match_column].in_(chunk)) for chunk in _chunks(set(match_values))
    ]
    by_key: dict[Any, str | None] = {}
    for statement in queries:
        for row in db.session.execute(statement).mappings():
            key = section.duplicate_key_fn(row)
            if key is not None:
                by_key[key] = None if key in by_key else str(row["id"])
    return by_key


# ── Row helpers ─────────────────────────────────────────────────────────

def parents_first(backup_key: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rows of a self-referencing table (a location under a location, a
    sub-step under a step) ordered so every parent precedes its children.
    Rows in a cycle, which the app never writes, go last."""
    self_links = [c for c, target in link_targets(backup_key).items() if target == backup_key]
    if not self_links:
        return rows
    ordered: list[dict[str, Any]] = []
    pending = list(rows)
    while pending:
        waiting = {r.get("id") for r in pending}
        blocked = [r for r in pending if any(r.get(c) in waiting for c in self_links)]
        if len(blocked) == len(pending):
            return ordered + pending
        ordered += [r for r in pending if not any(r.get(c) in waiting for c in self_links)]
        pending = blocked
    return ordered


def number_ingredients(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A backup from before ingredients had a `sequence` holds each recipe's in
    order, so that order becomes the number."""
    next_number: Counter = Counter()
    numbered = []
    for row in rows:
        recipe = row.get("recipe_id")
        numbered.append({"sequence": next_number[recipe], **row})
        next_number[recipe] += 1
    return numbered


def decode_value(value: Any, column_type: Any) -> Any:
    """Reverse the encoding done by backup.py. Falls through unrecognised
    types so future column kinds don't silently get corrupted: they just
    arrive as-is from the JSON.
    """
    if value is None:
        return None
    if isinstance(column_type, UUIDType):
        return UUID(value) if not isinstance(value, UUID) else value
    if isinstance(column_type, DateTime):
        parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
        # A backup taken from SQLite holds naive instants (it drops tzinfo on
        # read); they are UTC, and an aware value is what a Postgres
        # `timestamptz` needs to store them as such (R-098).
        return as_utc(parsed) if column_type.timezone else parsed
    if isinstance(column_type, Date):
        return date.fromisoformat(value) if isinstance(value, str) else value
    if isinstance(column_type, LargeBinary):
        return base64.b64decode(value) if isinstance(value, str) else value
    if isinstance(column_type, Boolean):
        return bool(value)
    return value


def primary_key_columns(table) -> list[str]:
    return [c.name for c in table.primary_key.columns]


def is_link_table(backup_key: str) -> bool:
    """A pure many-to-many table: its primary key is its two links."""
    return len(primary_key_columns(table_for(backup_key))) > 1


def row_id(backup_key: str, row: dict[str, Any]) -> str:
    """One string per row, the form the restore tree sends back."""
    return "|".join(str(row.get(c)) for c in primary_key_columns(table_for(backup_key)))


validate_catalogue()
