"""What a backup holds, and that all of it comes back (H1, FU-1018)."""
import json
import uuid
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import Boolean, Date, DateTime, Float, Integer, LargeBinary, insert, select
from sqlalchemy_utils import UUIDType

from dora_api.app import app, db
from dora_api.features.data.backup import GetBackupHandler
from dora_api.features.data.restore_backup import (
    RestoreBackupHandler,
    RestoreBackupRequest,
    RestoreSummary,
)
from dora_api.features.data.restore_shared import (
    NOT_BACKED_UP,
    SECTIONS,
    UNDECLARED_LINKS,
    link_targets,
    table_for,
)
from dora_api.persistence.sqlalchemy_repository import SqlAlchemyRepository

NOW = datetime(2027, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
# UUID columns that are neither a key nor a link.
NOT_A_LINK = {("recipes", "version_group_id")}


@pytest.fixture
def empty_db(api):
    with app.app_context():
        _wipe()
        yield


def _wipe() -> None:
    for table in reversed(db.metadata.sorted_tables):
        db.session.execute(table.delete())
    db.session.commit()


def _insert(table_name: str, **values) -> uuid.UUID:
    table = db.metadata.tables[table_name]
    if "id" in table.columns:
        values.setdefault("id", uuid.uuid4())
    db.session.execute(insert(table).values(**values))
    db.session.commit()
    return values.get("id")


def _backup(sections: list[str] | None = None) -> dict:
    keys = frozenset(sections or [s.backup_key for s in SECTIONS])
    return json.loads(json.dumps(GetBackupHandler(SqlAlchemyRepository()).handle(None, keys).payload))


def _restore(backup: dict, **request) -> RestoreSummary:
    result = RestoreBackupHandler().handle(RestoreBackupRequest(backup=backup, **request))
    assert isinstance(result, RestoreSummary), result
    return result


def _rows(table_name: str) -> list[dict]:
    return [dict(r) for r in db.session.execute(select(db.metadata.tables[table_name])).mappings()]


def _sample(column) -> object:
    if isinstance(column.type, Boolean):
        return True
    if isinstance(column.type, Integer):
        return 3
    if isinstance(column.type, Float):
        return 2.5
    if isinstance(column.type, DateTime):
        return NOW
    if isinstance(column.type, Date):
        return date(2027, 1, 4)
    if isinstance(column.type, LargeBinary):
        return b"\x00\xff\x10 photo"
    return f"Crème {column.name}"[: column.type.length]


def _seed_every_section() -> None:
    """Two rows in every section, every column filled and every link set, so a
    column or link that doesn't survive shows up as a difference."""
    ids: dict[str, list[uuid.UUID]] = {}
    for section in SECTIONS:
        table, links = table_for(section.backup_key), link_targets(section.backup_key)
        ids[section.backup_key] = []
        for n in range(2):
            row = {}
            for column in table.columns:
                target = links.get(column.name)
                if target == section.backup_key:
                    row[column.name] = ids[target][0] if n else None
                elif target is not None:
                    row[column.name] = ids[target][n]
                elif isinstance(column.type, UUIDType):
                    row[column.name] = uuid.uuid4()
                else:
                    value = _sample(column)
                    row[column.name] = f"{value}"[:-1] + str(n) if isinstance(value, str) else value
            if section.backup_key == "stock_item_substitutes":
                if n:
                    continue
                row["stock_item_a_id"], row["stock_item_b_id"] = sorted(ids["stock_items"], key=str)
            _insert(section.table_name, **row)
            ids[section.backup_key].append(row.get("id"))


def test__backup__every_table_is_a_section_or_on_the_exclusion_list():
    sections = {s.table_name for s in SECTIONS}
    assert sections.isdisjoint(NOT_BACKED_UP)
    assert sections | set(NOT_BACKED_UP) == set(db.metadata.tables)


def test__backup__every_link_points_at_an_earlier_section():
    order = [s.backup_key for s in SECTIONS]
    for section in SECTIONS:
        links = link_targets(section.backup_key)
        for column in table_for(section.backup_key).columns:
            if isinstance(column.type, UUIDType) and column.name != "id":
                known = column.name in links or (section.backup_key, column.name) in NOT_A_LINK
                assert known, f"{section.backup_key}.{column.name} needs an entry in UNDECLARED_LINKS"
        for column, target in links.items():
            assert order.index(target) <= order.index(section.backup_key), (section.backup_key, column)
    assert {key for key, _ in UNDECLARED_LINKS} <= set(order)


def test__backup__no_secret_columns():
    left_out = {(s.table_name, c) for s in SECTIONS for c in s.excluded_columns}
    secretive = ("password", "secret", "token", "api_key", "private_key", "key_hash", "encrypted")
    for section in SECTIONS:
        for column in table_for(section.backup_key).columns:
            if column.name == "password_changed_at":
                continue
            if any(word in column.name for word in secretive):
                assert (section.table_name, column.name) in left_out, (section.table_name, column.name)


def test__restore__onto_an_empty_database__brings_back_every_row(empty_db):
    _seed_every_section()
    before = {s.backup_key: _rows(s.table_name) for s in SECTIONS}
    assert all(before.values())
    backup = _backup()
    assert {**_backup(), "exported_at": None} == {**backup, "exported_at": None}

    _wipe()
    # API keys are made by hand on the new install; only the name matches.
    new_key_ids = [
        _insert("IngestionSource", label=row["label"], key_hash=f"new-{n}", created_at=NOW)
        for n, row in enumerate(before["ingestion_sources"])
    ]
    summary = _restore(backup)

    assert summary.warnings == []
    for section in SECTIONS:
        if section.match_only:
            continue
        dropped = section.excluded_columns
        expected = [{k: v for k, v in r.items() if k not in dropped} for r in before[section.backup_key]]
        if section.backup_key == "ingestion_store_mappings":
            for row, key_id in zip(expected, new_key_ids):
                row["source_id"] = key_id
        actual = [
            {k: v for k, v in r.items() if k not in dropped} for r in _rows(section.table_name)
        ]
        assert sorted(actual, key=repr) == sorted(expected, key=repr), section.backup_key

    again = _restore(backup)
    assert sum(again.created.values()) == 0, again.created


def test__backup__carries_only_linked_foods_and_matches_them_by_dataset_id(empty_db):
    linked = _insert("NutritionFood", source="usda", source_ref="1", name="Apple")
    _insert("NutritionFood", source="usda", source_ref="2", name="Pear")
    _insert("NutritionPortion", nutrition_food_id=linked, amount=1.0, measure="cup", gram_weight=125.0)
    _insert("StockItem", name="Apples", nutrition_food_id=linked)
    backup = _backup()
    assert [f["source_ref"] for f in backup["nutrition_foods"]] == ["1"]
    assert len(backup["nutrition_portions"]) == 1

    _wipe()
    downloaded = _insert("NutritionFood", source="usda", source_ref="1", name="Apple, raw")
    _restore(backup)
    assert _rows("StockItem")[0]["nutrition_food_id"] == downloaded
    assert len(_rows("NutritionFood")) == 1
    assert _rows("NutritionPortion") == []


def test__restore__missing_link_targets__clears_or_skips_with_a_warning(empty_db):
    food = _insert("NutritionFood", source="usda", source_ref="1", name="Apple")
    item = _insert("StockItem", name="Apples", nutrition_food_id=food)
    recipe = _insert("Recipe", name="Pie", is_favourite=False, created_at=NOW)
    _insert("RecipeIngredient", recipe_id=recipe, stock_item_id=item, raw_text="2 apples")
    _insert("RecipeIngredient", recipe_id=recipe, stock_item_id=item)
    plan = _insert("MealPlan", start_date=date(2027, 1, 4))
    _insert("MealPlanEntry", meal_plan_id=plan, recipe_id=recipe, scheduled_for=date(2027, 1, 4), slot="Dinner")
    backup = _backup()

    _wipe()
    summary = _restore({k: v for k, v in backup.items() if k != "nutrition_foods"})
    assert _rows("StockItem")[0]["nutrition_food_id"] is None
    assert summary.warnings == [
        "Stock items: 1 row restored with a link removed. Linked nutrition foods not on this install.",
    ]

    _wipe()
    summary = _restore({k: v for k, v in backup.items() if k != "stock_items"})
    # The line with its own text stands alone; the one that was only a link can't.
    assert [r["raw_text"] for r in _rows("RecipeIngredient")] == ["2 apples"]
    assert sorted(summary.warnings) == [
        "Recipe ingredients: 1 row restored with a link removed. Stock items not on this install.",
        "Recipe ingredients: 1 row skipped. Stock items not on this install.",
    ]

    _wipe()
    summary = _restore({k: v for k, v in backup.items() if k != "recipes"})
    assert _rows("MealPlanEntry") == []
    assert "Meal plan entries: 1 row skipped. Recipes not on this install." in summary.warnings


def test__restore__unnamed_lists_and_weeks_are_not_duplicates_of_each_other(empty_db):
    recipe = _insert("Recipe", name="Pie", is_favourite=False, created_at=NOW)
    for day in (4, 11):
        plan = _insert("MealPlan", start_date=date(2027, 1, day))
        _insert("MealPlanEntry", meal_plan_id=plan, recipe_id=recipe,
                scheduled_for=date(2027, 1, day), slot="Dinner")
        _insert("ShoppingList", created_at=NOW)
    backup = _backup()

    _wipe()
    _insert("ShoppingList", created_at=NOW)
    _insert("MealPlan", start_date=date(2027, 1, 11))
    summary = _restore(backup)

    assert summary.created["shopping_lists"] == 2
    # The week of the 11th is already planned here and stays as it is.
    assert summary.created["meal_plans"] == 1
    assert [e["scheduled_for"] for e in _rows("MealPlanEntry")] == [date(2027, 1, 4)]


def test__restore__barcode_and_substitute_clashes_do_not_abort(empty_db):
    low, high = uuid.UUID(int=1), uuid.UUID(int=2)
    _insert("StockItem", id=low, name="Butter")
    _insert("StockItem", id=high, name="Margarine")
    _insert("StockItemSubstitute", stock_item_a_id=low, stock_item_b_id=high, created_at=NOW,
            ratio_quantity_in=1.0, ratio_unit_in="cup", ratio_quantity_out=2.0, ratio_unit_out="tbsp")
    _insert("Barcode", barcode="9300", stock_item_id=low, created_at=NOW)
    backup = _backup()

    _wipe()
    butter = _insert("StockItem", id=uuid.UUID(int=9), name="Butter")
    _insert("Barcode", barcode="9300", stock_item_id=butter, created_at=NOW)
    summary = _restore(backup)

    assert summary.skipped["barcodes"] == 1
    pair = _rows("StockItemSubstitute")[0]
    assert (pair["stock_item_a_id"], pair["stock_item_b_id"]) == (high, butter)
    assert (pair["ratio_quantity_in"], pair["ratio_unit_in"]) == (2.0, "tbsp")


def test__restore__a_recipe_edited_since_the_backup_keeps_its_own_contents(empty_db):
    """Saving a recipe writes its ingredients under new ids, so adding the
    backup's ones back doubled them up."""
    recipe = _insert("Recipe", name="Pie", is_favourite=False, created_at=NOW)
    _insert("RecipeIngredient", recipe_id=recipe, raw_text="2 apples")
    _insert("CookEvent", recipe_id=recipe, recipe_name="Pie", meals_cooked=1, occurred_at=NOW)
    backup = _backup()
    for name in ("RecipeIngredient", "CookEvent"):
        db.session.execute(db.metadata.tables[name].delete())
    _insert("RecipeIngredient", recipe_id=recipe, raw_text="3 apples")

    summary = _restore(backup)

    assert [r["raw_text"] for r in _rows("RecipeIngredient")] == ["3 apples"]
    assert summary.created["cook_events"] == 1
    assert summary.warnings == []


def test__restore__an_older_file_with_fewer_sections_and_children_first(empty_db):
    zone, shelf, item, pie, stew = (str(uuid.uuid4()) for _ in range(5))
    lines = [(pie, "flour"), (stew, "beef"), (pie, "butter"), (stew, "stock"), (pie, "apples")]
    summary = _restore({
        "schema_version": 1,
        "stock_locations": [
            {"id": shelf, "name": "Shelf", "parent_id": zone},
            {"id": zone, "name": "Pantry", "parent_id": None},
        ],
        "stock_items": [{"id": item, "name": "Rice", "stock_location_id": shelf}],
        "recipes": [
            {"id": recipe, "name": name, "is_favourite": False, "created_at": NOW.isoformat()}
            for recipe, name in ((pie, "Pie"), (stew, "Stew"))
        ],
        # From before ingredients had a `sequence`: file order is the order.
        "recipe_ingredients": [
            {"id": str(uuid.uuid4()), "recipe_id": recipe, "raw_text": text} for recipe, text in lines
        ],
    })

    assert summary.warnings == []
    assert {r["name"]: str(r["parent_id"]) for r in _rows("StockLocation")}["Shelf"] == zone
    assert str(_rows("StockItem")[0]["stock_location_id"]) == shelf
    assert {(str(r["recipe_id"]), r["sequence"]): r["raw_text"] for r in _rows("RecipeIngredient")} == {
        (pie, 0): "flour", (pie, 1): "butter", (pie, 2): "apples", (stew, 0): "beef", (stew, 1): "stock",
    }


def test__restore__picked_recipe_brings_its_contents_and_vocabulary(empty_db):
    _seed_every_section()
    backup = _backup()
    recipe = backup["recipes"][0]["id"]

    _wipe()
    _restore(backup, mode="partial", selection={"recipes": [recipe]})

    for table in ("Recipe", "RecipeSection", "RecipeStep", "RecipeStepImage", "Cuisine", "DietaryTag",
                  "RecipeTag", "RecipeStepTool", "CookEvent"):
        assert len(_rows(table)) == 1, table
    assert _rows("MealPlan") == []
