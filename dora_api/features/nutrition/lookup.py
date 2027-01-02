"""Unified food lookup — one search across every enabled nutrition source.

The owner's ask: "slick lookup functionality that tells you what source items
in the list come from, possibility to start typing barcodes and it matches on
that." So:

- **Every result carries its source**, because three catalogues can disagree
  about a banana and hiding which one answered would be dishonest (P3). The
  picker badges each row.
- **Digits are treated as a barcode.** A typed EAN matches the local catalogue
  first, then Open Food Facts — exact matches always outrank text hits.
- **Sources that fail are reported, not swallowed.** A search that quietly
  returned half its sources because OFF timed out would look like "no result"
  and send the user off to type a number by hand.

Local (imported USDA datasets) is searched first and always answers offline.
Live sources are best-effort with short timeouts; the response says which ones
were asked and which failed.

Nothing here writes. A live result is a *suggestion* with no database row until
the user picks it — `resolve_food` is the explicit, human-confirmed step that
persists one (P12 No-invent: a fuzzy name match is never a saved link).
"""
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http.client import HTTPException
from typing import List, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

from sqlalchemy import case, func, or_, select

from dora_api.domain.entities.nutrition_food import (
    NUTRITION_SOURCE_LABELS,
    NUTRITION_SOURCE_OFF,
    NUTRITION_SOURCE_USDA_API,
    NutritionFood,
)
from dora_api.features.help.version_info import CURRENT_VERSION
from dora_api.features.nutrition.nutrients import (
    NUTRIENT_ATTRS, USDA_NUTRIENT_ATTRS, USDA_NUTRIENT_RANK, off_values, to_float,
)
from dora_api.persistence.field import EntityField as Field
from dora_api.features.nutrition.household_measures import portions_by_food
from dora_api.features.nutrition.text_matching import plural, search_spellings

_LOGGER = logging.getLogger(__name__)

_OFF_PRODUCT_URL = (
    "https://world.openfoodfacts.org/api/v2/product/{ean}.json"
    "?fields=code,product_name,generic_name,brands,nutriments"
)
_OFF_SEARCH_URL = (
    "https://world.openfoodfacts.org/cgi/search.pl"
    "?search_simple=1&action=process&json=1&page_size=10"
    "&fields=code,product_name,generic_name,brands,nutriments&search_terms={terms}"
)
_USDA_SEARCH_URL = "https://api.nal.usda.gov/fdc/v1/foods/search"

# Live sources get a short leash. A pantry app's food picker is a
# type-and-see-results interaction; a 10s stall to reach a web service is worse
# than saying "that source didn't answer".
_LIVE_TIMEOUT_SECONDS = 6
# Short — the user is watching a type-ahead, not a batch job.
_RETRY_DELAY_SECONDS = 0.6
_TRANSIENT_STATUSES = frozenset({429, 500, 502, 503, 504})
_MAX_RESULTS = 40
_MAX_LOCAL_RESULTS = 25

# Real EANs/UPCs. Anything else that's all digits is treated as text — "500"
# is a search for something weighing 500g, not a barcode.
_BARCODE_LENGTHS = (8, 12, 13, 14)


class FoodServiceError(Exception):
    """A live food service didn't give a usable answer: busy, unreachable, a
    dropped connection, or a page where data should be. `transient` is whether
    asking again shortly could help."""

    def __init__(self, reason: str, *, status: int | None = None, transient: bool = False):
        super().__init__(reason)
        self.status = status
        self.transient = transient


def _user_agent(purpose: str) -> str:
    # OFF asks callers to identify themselves with name/version + purpose;
    # same convention as `features/data/off_lookup.py` and the importer.
    return f"DashyDora/{CURRENT_VERSION} ({purpose}; +https://openfoodfacts.org)"


@dataclass
class FoodResult:
    """One candidate. `id` is set only for rows that already exist locally;
    live suggestions carry None until the user picks one."""
    source: str
    source_ref: str
    name: str
    id: Optional[str] = None
    brand: Optional[str] = None
    barcode: Optional[str] = None
    # One attribute per entry in `nutrients.NUTRIENTS`; keep the two in step.
    # (Declared rather than generated so callers and tests can reach a nutrient
    # by name; the *copies* between this and NutritionFood are loop-driven off
    # NUTRIENT_ATTRS, which is where the drift used to be.)
    kcal_per_100g: Optional[float] = None
    protein_g_per_100g: Optional[float] = None
    carbs_g_per_100g: Optional[float] = None
    sugars_g_per_100g: Optional[float] = None
    fat_g_per_100g: Optional[float] = None
    saturated_fat_g_per_100g: Optional[float] = None
    fibre_g_per_100g: Optional[float] = None
    sodium_mg_per_100g: Optional[float] = None
    trans_fat_g_per_100g: Optional[float] = None
    monounsaturated_fat_g_per_100g: Optional[float] = None
    polyunsaturated_fat_g_per_100g: Optional[float] = None
    cholesterol_mg_per_100g: Optional[float] = None
    potassium_mg_per_100g: Optional[float] = None
    calcium_mg_per_100g: Optional[float] = None
    iron_mg_per_100g: Optional[float] = None
    magnesium_mg_per_100g: Optional[float] = None
    zinc_mg_per_100g: Optional[float] = None
    vitamin_a_ug_per_100g: Optional[float] = None
    vitamin_c_mg_per_100g: Optional[float] = None
    vitamin_d_ug_per_100g: Optional[float] = None
    vitamin_e_mg_per_100g: Optional[float] = None
    vitamin_b12_ug_per_100g: Optional[float] = None
    folate_ug_per_100g: Optional[float] = None
    portions: List[dict] = field(default_factory=list)
    # Why this row is where it is in the list. Also lets the UI mark an exact
    # barcode hit differently from a name guess.
    match: str = "name"          # barcode | name
    exact: bool = False

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "source": self.source,
            "source_label": NUTRITION_SOURCE_LABELS.get(self.source, self.source),
            "source_ref": self.source_ref,
            "name": self.name,
            "brand": self.brand,
            "barcode": self.barcode,
            **{attr: getattr(self, attr) for attr in NUTRIENT_ATTRS},
            "portions": self.portions,
            "match": self.match,
            "exact": self.exact,
        }


def looks_like_barcode(query: str) -> bool:
    text = query.strip()
    return text.isdigit() and len(text) in _BARCODE_LENGTHS


def search_foods(repository, setting, query: str) -> dict:  # noqa: ANN001
    """Fan out across every enabled source and merge. Local first (always
    answers, even offline), then live sources best-effort."""
    text = (query or "").strip()
    if len(text) < 2:
        return {
            "query": text, "is_barcode": False, "results": [],
            "sources_queried": [], "sources_failed": [],
        }

    is_barcode = looks_like_barcode(text)
    results: List[FoodResult] = []
    queried: List[str] = []
    failed: List[dict] = []

    local = _search_local(repository, text, is_barcode)
    results.extend(local)
    # Which local datasets actually hold rows is what `sources_queried` should
    # report — an empty dataset wasn't meaningfully "asked".
    queried.extend(sorted({r.source for r in local}))

    if is_barcode and bool(getattr(setting, "nutrition_off_lookup_enabled", True)):
        # Don't re-ask OFF for a barcode already cached locally — the local row
        # is the same product and answers instantly.
        if not any(r.match == "barcode" and r.source == NUTRITION_SOURCE_OFF for r in results):
            queried.append(NUTRITION_SOURCE_OFF)
            try:
                off = _off_by_barcode(text)
                if off:
                    results.append(off)
            except Exception as exc:  # noqa: BLE001
                failed.append(_failure(NUTRITION_SOURCE_OFF, exc))

    if not is_barcode and bool(getattr(setting, "nutrition_off_lookup_enabled", True)):
        queried.append(NUTRITION_SOURCE_OFF)
        try:
            results.extend(_off_by_text(text))
        except Exception as exc:  # noqa: BLE001
            failed.append(_failure(NUTRITION_SOURCE_OFF, exc))

    api_key = (getattr(setting, "nutrition_usda_api_key", "") or "").strip()
    if api_key and not is_barcode:
        queried.append(NUTRITION_SOURCE_USDA_API)
        try:
            results.extend(_usda_api_search(text, api_key))
        except Exception as exc:  # noqa: BLE001
            failed.append(_failure(NUTRITION_SOURCE_USDA_API, exc))

    return {
        "query": text,
        "is_barcode": is_barcode,
        "results": [r.to_dict() for r in _rank(results, text)[:_MAX_RESULTS]],
        "sources_queried": queried,
        "sources_failed": failed,
    }


def _failure(source: str, exc: Exception) -> dict:
    """A failed source carries its human label, like every result does — the
    picker was rendering the raw id ("Couldn't reach off")."""
    return {
        "source": source,
        "source_label": NUTRITION_SOURCE_LABELS.get(source, source),
        "error": str(exc),
    }


def _rank(results: List[FoodResult], query: str) -> List[FoodResult]:
    """Exact barcode hits, then local name matches, then everything else. A
    food with no kcal can't contribute to a rollup, so it sinks.
    `_search_local` orders by the same facts before it cuts the list."""
    spellings = _ranked_spellings(query)
    whole_words = tuple(s + end for s in spellings for end in (" ", ","))

    def name_band(name: str) -> int:
        if name in spellings or name.startswith(whole_words):
            return 0
        return 1 if name.startswith(spellings) else 2

    def key(result: FoodResult):
        name = (result.name or "").lower()
        return (
            0 if result.match == "barcode" else 1,
            0 if result.id else 1,               # already-local beats live
            name_band(name),
            0 if result.kcal_per_100g is not None else 1,
            len(name),                            # shorter = less qualified = usually the generic one
            name,
        )

    return sorted(results, key=key)


def _ranked_spellings(text: str) -> tuple[str, ...]:
    """Every spelling that counts as "the name starts with what was typed":
    what was typed, and the singular and plural of its last word."""
    one, *_ = spellings = search_spellings(text)
    head, _, last = one.rpartition(" ")
    return tuple({
        " ".join(text.lower().split()), *spellings,
        f"{head} {plural(last)}".strip(),
    })


def _search_local(repository, text: str, is_barcode: bool) -> List[FoodResult]:  # noqa: ANN001
    """The best `_MAX_LOCAL_RESULTS` local matches. Ordered before the cut: a
    common word matches hundreds of rows, and the database's own order can
    leave the plain food out."""
    has_barcode = func.lower(NutritionFood.barcode) == text.lower()
    query = select(NutritionFood)
    if is_barcode:
        query = query.where(has_barcode)
    else:
        name = func.lower(NutritionFood.name)
        spellings = _ranked_spellings(text)
        whole_word = or_(name.in_(spellings), *(
            name.startswith(s + end, autoescape=True) for s in spellings for end in (" ", ",")
        ))
        prefix = or_(*(name.startswith(s, autoescape=True) for s in spellings))
        query = query.where(or_(
            has_barcode,
            *(name.contains(s, autoescape=True) for s in search_spellings(text)),
        )).order_by(
            case((has_barcode, 0), (whole_word, 1), (prefix, 2), else_=3),
            case((NutritionFood.kcal_per_100g.is_(None), 1), else_=0),
            func.length(NutritionFood.name),
            NutritionFood.name,
        )
    foods = list(repository.session.execute(query.limit(_MAX_LOCAL_RESULTS)).scalars())
    if not foods:
        return []

    portions_by_food = _portions_for(repository, [f.id for f in foods])
    results = []
    for food in foods:
        matched_barcode = bool(food.barcode) and food.barcode == text
        results.append(FoodResult(
            id = str(food.id),
            source = food.source,
            source_ref = food.source_ref,
            name = food.name,
            brand = food.brand,
            barcode = food.barcode,
            **{attr: getattr(food, attr, None) for attr in NUTRIENT_ATTRS},
            portions = portions_by_food.get(food.id, []),
            match = "barcode" if matched_barcode else "name",
            exact = matched_barcode or food.name.strip().lower() == text.lower(),
        ))
    return results


def _portions_for(repository, food_ids) -> dict:  # noqa: ANN001
    """The result page's portions, as plain dicts for the DTO (one batch query
    through `household_measures.portions_by_food`)."""
    return {
        food_id: [
            {"amount": p.amount, "measure": p.measure, "gram_weight": p.gram_weight}
            for p in rows
        ]
        for food_id, rows in portions_by_food(repository, list(food_ids or [])).items()
    }


def _fetch_json(url: str, purpose: str) -> dict:
    """One retry on a *transient* failure, then give up and report.

    Open Food Facts' search endpoint flaps: the same query answers 200, then
    503, then 200 again within seconds (observed 2026-08-15 — it's what made
    the food picker look broken). A single retry turns most of that flapping
    into a normal result; anything that survives it is reported to the user as
    a failed source rather than silently swallowed, which is the honest half of
    this design and stays unchanged.

    Only retried once, and only for transient statuses — a 404 or a bad payload
    won't get better by asking again, and a picker that stalls for three
    round-trips is its own kind of broken.
    """
    last_error: Exception | None = None
    for attempt in range(2):
        try:
            return _fetch_json_once(url, purpose)
        except FoodServiceError as exc:
            last_error = exc
            if not exc.transient or attempt == 1:
                raise
            time.sleep(_RETRY_DELAY_SECONDS)
    raise last_error  # unreachable; keeps the type checker honest


def _fetch_json_once(url: str, purpose: str) -> dict:
    request = Request(url, headers={
        "User-Agent": _user_agent(purpose),
        "Accept": "application/json",
    })
    try:
        with urlopen(request, timeout=_LIVE_TIMEOUT_SECONDS) as response:  # noqa: S310
            raw = response.read().decode("utf-8", errors="replace")
    except HTTPError as exc:
        raise FoodServiceError(
            f"the service answered {exc.code}", status=exc.code,
            transient=exc.code in _TRANSIENT_STATUSES,
        ) from exc
    except (OSError, HTTPException) as exc:
        # A URLError wrapping anything but a timeout is no route at all (no
        # DNS, connection refused). The rest are connections that were dropped.
        unreachable = isinstance(exc, URLError) and not isinstance(exc.reason, TimeoutError)
        raise FoodServiceError(
            f"couldn't reach the service ({exc})", transient=not unreachable,
        ) from exc
    try:
        body = json.loads(raw)
    except json.JSONDecodeError as exc:
        # OFF answers overload with an HTML "temporarily unavailable" page,
        # which used to surface as a raw JSONDecodeError traceback.
        raise FoodServiceError("the service returned a page instead of data") from exc
    if not isinstance(body, dict):
        raise FoodServiceError("unexpected response shape")
    return body


def _off_result(product: dict) -> Optional[FoodResult]:
    name = (
        (product.get("product_name") or "").strip()
        or (product.get("generic_name") or "").strip()
    )
    if not name:
        return None
    nutriments = product.get("nutriments") or {}
    return FoodResult(
        source = NUTRITION_SOURCE_OFF,
        source_ref = (product.get("code") or "").strip(),
        name = name,
        brand = (product.get("brands") or "").strip() or None,
        barcode = (product.get("code") or "").strip() or None,
        # OFF's key names + the sodium g→mg conversion live in `nutrients.py`.
        **off_values(nutriments),
    )


def _off_by_barcode(ean: str) -> Optional[FoodResult]:
    try:
        body = _fetch_json(_OFF_PRODUCT_URL.format(ean=quote(ean)), "nutrition lookup")
    except FoodServiceError as exc:
        if exc.status == 404:  # How it answers for a barcode it doesn't have.
            return None
        raise
    if body.get("status") != 1:
        return None
    result = _off_result(body.get("product") or {})
    if result is not None:
        result.match = "barcode"
        result.exact = True
    return result


def _off_by_text(text: str) -> List[FoodResult]:
    body = _fetch_json(_OFF_SEARCH_URL.format(terms=quote(text)), "nutrition lookup")
    results = []
    for product in (body.get("products") or []):
        parsed = _off_result(product)
        # Text search over OFF returns plenty of products with no energy value
        # at all; those can't feed a rollup, so they're not offered.
        if parsed is not None and parsed.kcal_per_100g is not None:
            results.append(parsed)
    return results


def _usda_api_search(text: str, api_key: str) -> List[FoodResult]:
    query = urlencode({
        "query": text,
        "pageSize": 15,
        # Generic foods only — Branded is what OFF already covers by barcode,
        # and mixing it in floods the list with near-duplicate supermarket SKUs.
        "dataType": "Foundation,SR Legacy",
        "api_key": api_key,
    })
    return _parse_usda_foods(_fetch_json(f"{_USDA_SEARCH_URL}?{query}", "nutrition lookup"))


def resolve_food(repository, setting, source: str, source_ref: str) -> Optional[NutritionFood]:  # noqa: ANN001
    """Turn a picked suggestion into a persisted row, and return it.

    Called when the user *confirms* a link, not while they browse. The payload
    is deliberately re-fetched from the source rather than trusted from the
    client: the client sends only (source, source_ref), so a tampered request
    can't write arbitrary nutrition numbers into the catalogue.

    Raises `FoodServiceError` when the source doesn't answer.
    """
    existing = repository.get(NutritionFood).where(
        Field(NutritionFood, NutritionFood.Fields.SOURCE).eq(source)
        & Field(NutritionFood, NutritionFood.Fields.SOURCE_REF).eq(source_ref)
    ).all()
    if existing:
        return existing[0]

    result: Optional[FoodResult] = None
    if source == NUTRITION_SOURCE_OFF:
        if not bool(getattr(setting, "nutrition_off_lookup_enabled", True)):
            return None
        result = _off_by_barcode(source_ref)
    elif source == NUTRITION_SOURCE_USDA_API:
        api_key = (getattr(setting, "nutrition_usda_api_key", "") or "").strip()
        if not api_key:
            return None
        result = _usda_api_food(source_ref, api_key)

    if result is None or result.kcal_per_100g is None:
        return None

    food = NutritionFood(
        id = uuid4(),
        source = result.source,
        source_ref = result.source_ref or source_ref,
        name = result.name,
        brand = result.brand,
        barcode = result.barcode,
        **{attr: getattr(result, attr, None) for attr in NUTRIENT_ATTRS},
        imported_at = datetime.now(timezone.utc),
    )
    repository.add(food)
    repository.save_changes()
    return food


def _usda_api_food(fdc_id: str, api_key: str) -> Optional[FoodResult]:
    body = _fetch_json(
        f"{_USDA_SEARCH_URL}?{urlencode({'query': fdc_id, 'pageSize': 5, 'api_key': api_key})}",
        "nutrition lookup",
    )
    for food in (body.get("foods") or []):
        if str(food.get("fdcId")) == str(fdc_id):
            return next(iter(_parse_usda_foods({"foods": [food]})), None)
    return None


def _parse_usda_foods(body: dict) -> List[FoodResult]:
    """Shared parse for both the search and single-food paths. Matches
    nutrients on (name, unit) exactly as the bulk importer does — "Energy"
    comes back as both kcal and kJ, so the unit is load-bearing, not
    decoration."""
    results = []
    for food in (body.get("foods") or []):
        description = (food.get("description") or "").strip()
        fdc_id = food.get("fdcId")
        if not description or fdc_id is None:
            continue
        values = {}
        ranks: dict = {}
        for nutrient in (food.get("foodNutrients") or []):
            name = (nutrient.get("nutrientName") or "").strip().lower()
            unit = (nutrient.get("unitName") or "").strip().lower()
            amount = to_float(nutrient.get("value"))
            if amount is None:
                continue
            # Same (name, unit) table the bulk CSV importer matches on.
            attr = USDA_NUTRIENT_ATTRS.get((name, unit))
            if attr:
                # Earliest key in a nutrient's precedence list wins (energy
                # 1008 over the Atwater rows), whatever order they arrive in.
                rank = USDA_NUTRIENT_RANK[(name, unit)]
                if rank <= ranks.get(attr, rank):
                    values[attr] = amount
                    ranks[attr] = rank
        if "kcal_per_100g" not in values:
            continue
        results.append(FoodResult(
            source = NUTRITION_SOURCE_USDA_API,
            source_ref = str(fdc_id),
            name = description,
            brand = (food.get("brandOwner") or "").strip() or None,
            **values,
        ))
    return results
