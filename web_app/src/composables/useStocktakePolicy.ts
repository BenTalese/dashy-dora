import { computed, ref } from 'vue';
import { createHealthSetting } from 'src/composables/createSettingLoader';

// Install-wide stocktake defaults, read from /api/health (2026-08-28).
// `newItemsOptIn` is the position the create-stock-item dialog's Stocktake
// toggle starts in — the server applies the same value when the field is
// omitted, so the switch shows what will actually happen rather than a
// client-side guess (R-003: the default is the server's fact).
//
// Module-level state so the health probe runs once per session and every
// caller shares the same reactive answer — mirrors useReconcilePolicy /
// useCookingPolicy. The admin Stocktake settings page calls
// `refreshStocktakePolicy()` after a save so the dialog picks up the new
// default without a full reload.

const newItemsOptIn = ref<boolean>(true); // default matches the server

const setting = createHealthSetting((info) => {
    const server = info.stocktake_policy;
    if (!server) return;
    newItemsOptIn.value = !!server.new_items_opt_in;
});

/** Force-reload from the server. The admin Stocktake settings page calls this
 *  after saving so a changed default reaches the create dialog immediately. */
export function refreshStocktakePolicy(): Promise<void> {
    return setting.refresh();
}

export function useStocktakePolicy() {
    void setting.load();
    return {
        newItemsOptIn: computed(() => newItemsOptIn.value),
        stocktakePolicyLoaded: setting.loaded,
        refreshStocktakePolicy,
    };
}
