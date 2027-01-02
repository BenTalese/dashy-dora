"""Taking planned portions out of a recipe's meal pool, and knowing how many
were really there to take. `bump_pool` floors at zero without saying so, and a
later "Didn't cook" may only give back what was taken."""
from typing import Any

from dora_api.features.recipes.pool import bump_pool


def drain_pool(recipe_id: Any, wanted: int, *, connection: Any = None) -> int:
    """Take up to `wanted` portions and return how many the pool had."""
    if wanted <= 0:
        return 0
    # A zero bump returns the count and holds the row, so a cook finishing at
    # the same moment waits for this transaction.
    available = bump_pool(recipe_id, 0, connection=connection)
    taken = min(wanted, available)
    if taken:
        bump_pool(recipe_id, -taken, connection=connection)
    return taken
