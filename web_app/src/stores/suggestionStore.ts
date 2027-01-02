import { acceptHMRUpdate, defineStore } from 'pinia';
import SuggestionsApiService, {
    type DoraSuggestion,
} from 'src/services/api/suggestionsApiService';
import { computed, readonly, ref } from 'vue';

/** P2-04 — shared store for Dora suggestions.
 *  Generators run server-side on every fetch and filter against the
 *  user's suppression list, so this store doesn't track per-suggestion
 *  state — just the most recent list plus a loading flag. The bubble
 *  badge, chat panel, and dashboard card all read from the same ref. */

const api = new SuggestionsApiService();

export const useSuggestionStore = defineStore('suggestion', () => {
    const suggestions = ref<DoraSuggestion[]>([]);
    const loading = ref(false);
    const lastLoadedAt = ref<number | null>(null);

    const count = computed(() => suggestions.value.length);
    const highCount = computed(
        () => suggestions.value.filter((s) => s.severity === 'high').length,
    );

    // Only the newest request may write; a dismissal counts as one, so a list
    // read before it can't bring the suggestion back.
    let latestRequestId = 0;

    async function refreshAsync(): Promise<void> {
        const requestId = ++latestRequestId;
        loading.value = true;
        try {
            const result = await api.listAsync();
            if (requestId !== latestRequestId) return;
            suggestions.value = result.suggestions;
            lastLoadedAt.value = Date.now();
        } catch {
            if (requestId !== latestRequestId) return;
            // Endpoint may not exist on older backends — degrade silently
            // so the bubble badge / dashboard card just stay hidden.
            suggestions.value = [];
        } finally {
            if (requestId === latestRequestId) loading.value = false;
        }
    }

    /** Remove a single suggestion from the local list — used after the
     *  server-side dismiss/snooze succeeds, so the UI updates without a
     *  full refetch. */
    function removeLocal(kind: string, dedupKey: string) {
        latestRequestId += 1;
        loading.value = false;
        suggestions.value = suggestions.value.filter(
            (s) => !(s.kind === kind && s.dedup_key === dedupKey),
        );
    }

    async function dismissAsync(suggestion: DoraSuggestion): Promise<void> {
        await api.dismissAsync({
            kind: suggestion.kind,
            dedup_key: suggestion.dedup_key,
        });
        removeLocal(suggestion.kind, suggestion.dedup_key);
    }

    async function snoozeAsync(
        suggestion: DoraSuggestion,
        hours = 24,
    ): Promise<void> {
        await api.snoozeAsync({
            kind: suggestion.kind,
            dedup_key: suggestion.dedup_key,
            hours,
        });
        removeLocal(suggestion.kind, suggestion.dedup_key);
    }

    /** Drop everything at sign-out. */
    const reset = (): void => {
        latestRequestId += 1;
        suggestions.value = [];
        loading.value = false;
        lastLoadedAt.value = null;
    };

    return {
        suggestions: readonly(suggestions),
        loading: readonly(loading),
        lastLoadedAt: readonly(lastLoadedAt),
        count,
        highCount,
        refreshAsync,
        dismissAsync,
        snoozeAsync,
        reset,
    };
});

if (import.meta.hot) {
    import.meta.hot.accept(acceptHMRUpdate(useSuggestionStore, import.meta.hot));
}
