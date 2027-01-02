"""Which level "That's right" means on a Review row."""
from uuid import UUID

from dora_api.domain.entities.stock_item import StockItem
from dora_api.domain.entities.stock_level import StockLevel
from dora_api.domain.stock_status import StockStatus, level_for_status
from dora_api.features.stock_items.pantry_belief import PantryBelief


def agreed_level_id(
    item: StockItem, belief: PantryBelief | None, levels: list[StockLevel],
) -> UUID | None:
    """The level Dora believes, or the recorded one when they don't differ
    (or Dora has no belief to agree with)."""
    recorded_id = item._stock_level_id
    if belief is None:
        return recorded_id
    if recorded_id is not None and not belief.differs_from_recorded:
        return recorded_id
    believed = level_for_status(levels, StockStatus(belief.believed_sequence))
    return believed.id if believed is not None else recorded_id
