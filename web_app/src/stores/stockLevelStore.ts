import { acceptHMRUpdate, defineStore } from 'pinia';
import { createLatestLoad } from 'src/helpers/latestLoad';
import { STOCKED_SEQUENCE } from 'src/helpers/stockStatus';
import type { StockLevel } from 'src/models/stockLevel';
import StockLevelApiService from 'src/services/api/stockLevelApiService';
import type { Ref } from 'vue';
import { computed, readonly, ref } from 'vue';

const stockLevelApiService = new StockLevelApiService();

export const useStockLevelStore = defineStore('stockLevel', () => {
    //#region Stock Levels

    const stockLevels: Ref<StockLevel[]> = ref([]);
    const list = createLatestLoad(
        () => stockLevelApiService.getAllPagesAsync(),
        (items) => { stockLevels.value = [...items].sort((sl1, sl2) => sl1.sequence - sl2.sequence); },
    );
    const getStockLevelsAsync = list.refreshAsync;

    /** R-016 — lazy hydration. Returns the cached collection if it's already
     *  populated, dedupes concurrent first-time loads. Force a refetch by
     *  calling `getStockLevelsAsync` directly. */
    const ensureLoadedAsync = list.ensureLoadedAsync;

    /** The most-stocked level ("Restock" / "Mark stocked" set this). Matched by
     *  sequence, never by name or list position (R-003). */
    const stockedLevel = computed(() => stockLevels.value.find((l) => l.sequence === STOCKED_SEQUENCE) ?? null);

    /** Level by id, for per-row lookups (a list renders one per item). */
    const levelById = computed(() => new Map(stockLevels.value.map((l) => [l.stock_level_id, l])));

    //#endregion Stock Levels

    /** Drop everything at sign-out. */
    const reset = (): void => {
        list.reset();
        stockLevels.value = [];
    };

    return {
        stockLevels: readonly(stockLevels),
        levelById,
        stockedLevel,
        getStockLevelsAsync,
        ensureLoadedAsync,
        reset,
    };
});

if (import.meta.hot) {
    import.meta.hot.accept(acceptHMRUpdate(useStockLevelStore, import.meta.hot));
}
