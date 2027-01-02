import { acceptHMRUpdate, defineStore } from 'pinia';
import { createLatestLoad, createQueue } from 'src/helpers/latestLoad';
import type { AlertKind, AlertPref } from 'src/models/alert';
import AlertApiService from 'src/services/api/alertApiService';
import { describeApiError } from 'src/services/errorHandling/apiErrorHandler';
import { computed, readonly, ref } from 'vue';

const api = new AlertApiService();

// Per-user alert preferences (C-9.2): enable/disable a kind. That is the whole
// model — the tier override was cut at Step-0 Q3, since a per-user "is this
// actionable?" was an answer the stock rows could never see (B2).
// Server-owned and server-applied — GET /alerts
// already reflects these, so the badge/list need no client recompute (R-003).
// This store is the thin cache the (C-9.3) manage panel binds to; it lands
// here so that chunk is pure UI. Every mutation returns the full refreshed
// set, so the store stays in lock-step with the server without a re-fetch.
export const useAlertPrefsStore = defineStore('alertPrefs', () => {
    const prefs = ref<AlertPref[]>([]);
    const loading = ref(false);
    const loadError = ref<string | null>(null);

    const byKind = computed<Record<string, AlertPref>>(() =>
        Object.fromEntries(prefs.value.map((p) => [p.kind, p])));

    const list = createLatestLoad(async () => (await api.getPrefsAsync()).prefs, (items) => { prefs.value = items; });

    const refreshAsync = async () => {
        loading.value = true;
        loadError.value = null;
        try {
            await list.refreshAsync();
        } catch (err) {
            loadError.value = describeApiError(err) || "Couldn't load your alert settings.";
        } finally {
            loading.value = false;
        }
    };

    const queued = createQueue();
    /** One at a time, so each answer includes every change before it. */
    const setEnabled = (kind: AlertKind, enabled: boolean): Promise<void> =>
        queued(async () => list.accept((await api.updatePrefAsync({ kind, enabled })).prefs));

    /** Drop everything at sign-out. */
    const reset = (): void => {
        list.reset();
        prefs.value = [];
        loadError.value = null;
    };

    return {
        prefs: readonly(prefs),
        loading: readonly(loading),
        loadError: readonly(loadError),
        byKind,
        refreshAsync,
        setEnabled,
        reset,
    };
});

if (import.meta.hot) {
    import.meta.hot.accept(acceptHMRUpdate(useAlertPrefsStore, import.meta.hot));
}
