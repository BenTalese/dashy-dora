/**
 * The state behind `StockLevelRows`: one row per stock item, each starting on
 * the item's current level, and a write that sends only the rows that moved.
 */
import { useQuasar } from 'quasar';
import { ref } from 'vue';

import type { UpdateStockItemCommand } from 'src/services/api/stockItemApiService';
import { useStockItemStore } from 'src/stores/stockItemStore';

export type StockLevelRow = {
    stockItemId: string;
    name: string;
    /** Where the item sits now. `undefined` when the stock item hasn't loaded. */
    currentLevelId: string | undefined;
    selectedLevelId: string | undefined;
};

export function useStockLevelRows() {
    const $q = useQuasar();
    const stockItemStore = useStockItemStore();
    const rows = ref<StockLevelRow[]>([]);

    /** An item listed twice gets one row (two pickers would write the same
     *  level); the first name wins. */
    function setRows(items: { stockItemId: string; fallbackName: string }[]) {
        const seen = new Map<string, StockLevelRow>();
        for (const { stockItemId, fallbackName } of items) {
            if (seen.has(stockItemId)) continue;
            const item = stockItemStore.byId.get(stockItemId);
            seen.set(stockItemId, {
                stockItemId,
                name: item?.name ?? fallbackName,
                currentLevelId: item?.stock_level_id,
                selectedLevelId: item?.stock_level_id,
            });
        }
        rows.value = [...seen.values()];
    }

    function select(stockItemId: string, stockLevelId: string) {
        const row = rows.value.find((r) => r.stockItemId === stockItemId);
        if (row) row.selectedLevelId = stockLevelId;
    }

    /** Write the rows that moved. One failed item doesn't take down the rest;
     *  the user is told how many didn't land. Rows that did land settle on
     *  their new level, so a retry sends only the failures. */
    async function applyAsync(
        context: Partial<UpdateStockItemCommand> = {},
    ): Promise<{ changed: number; failed: number }> {
        const moved = rows.value.filter(
            (r) => r.selectedLevelId && r.selectedLevelId !== r.currentLevelId);
        const settled = await Promise.allSettled(moved.map(async (row) => {
            const target = row.selectedLevelId!;
            await stockItemStore.updateStockLevelAsync({
                ...context, stock_item_id: row.stockItemId, stock_level_id: target,
            });
            row.currentLevelId = target;
        }));
        const failed = settled.filter((r) => r.status === 'rejected').length;
        if (failed > 0) {
            $q.notify({
                type: 'negative',
                message: `Couldn't update ${failed} stock level${failed === 1 ? '' : 's'}.`,
                caption: 'Check them on the Stock page.',
            });
        }
        return { changed: moved.length - failed, failed };
    }

    return { rows, setRows, select, applyAsync };
}
