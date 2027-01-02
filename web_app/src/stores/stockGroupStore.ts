import { acceptHMRUpdate, defineStore } from 'pinia';
import { createLatestLoad } from 'src/helpers/latestLoad';
import type { StockGroup } from 'src/models/stockGroup';
import StockGroupApiService from 'src/services/api/stockGroupApiService';
import type { Ref } from 'vue';
import { readonly, ref } from 'vue';

const api = new StockGroupApiService();

/** The household's stock groups, loaded once and shared (finalisation 05-R13;
 *  the overview, the create dialog, the item page and onboarding each fetched
 *  their own). Writes go through here so the cache is marked stale. */
export const useStockGroupStore = defineStore('stockGroup', () => {
    const stockGroups: Ref<StockGroup[]> = ref([]);
    const list = createLatestLoad(() => api.getAllAsync(), (groups) => { stockGroups.value = groups; });
    const refreshAsync = list.refreshAsync;

    /** R-016 — lazy hydration; concurrent first loads share one request. */
    const ensureLoadedAsync = list.ensureLoadedAsync;

    const createAsync = async (name: string) => {
        const created = await api.createAsync({ name });
        list.invalidate();
        return created;
    };

    const renameAsync = async (id: string, name: string) => {
        await api.updateAsync(id, { name });
        list.invalidate();
    };

    const deleteAsync = async (id: string) => {
        const result = await api.deleteAsync(id);
        list.invalidate();
        return result;
    };

    /** Drop everything at sign-out. */
    const reset = (): void => {
        list.reset();
        stockGroups.value = [];
    };

    return {
        stockGroups: readonly(stockGroups),
        refreshAsync,
        ensureLoadedAsync,
        createAsync,
        renameAsync,
        deleteAsync,
        reset,
    };
});

if (import.meta.hot) {
    import.meta.hot.accept(acceptHMRUpdate(useStockGroupStore, import.meta.hot));
}
