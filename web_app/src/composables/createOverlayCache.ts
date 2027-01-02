import { createLatestLoad } from 'src/helpers/latestLoad';
import { readonly, ref, type Ref } from 'vue';

/**
 * A module-level cache for a per-stock-item overlay (the pantry belief, the
 * planned demand): one fetch shared by the overview's rows and the detail
 * page, invalidated by the store's level write path (finalisation 07-R6; the
 * two overlays were copies of one 58-line module). A failed load is non-fatal:
 * the overlay just doesn't render, and the recorded level is unaffected.
 */
export function createOverlayCache<R, T>(options: {
    fetch: () => Promise<R>;
    entries: (result: R) => Record<string, T> | undefined;
    /** Whether the overlay is on for this user; always on when omitted. */
    enabled?: (result: R) => boolean;
}) {
    const result = ref<R | null>(null) as Ref<R | null>;
    const load = createLatestLoad(options.fetch, (fetched) => { result.value = fetched; });

    async function loadAsync(force = false): Promise<void> {
        try {
            await (force ? load.refreshAsync() : load.ensureLoadedAsync());
        } catch {
            result.value = null;
            load.invalidate();
        }
    }

    function isEnabled(): boolean {
        if (result.value === null) return false;
        return options.enabled ? options.enabled(result.value) : true;
    }

    function entryFor(stockItemId: string): T | null {
        if (result.value === null || !isEnabled()) return null;
        return options.entries(result.value)?.[stockItemId] ?? null;
    }

    /** Drop the loaded result too — on sign-out it belongs to someone else. */
    function clear(): void {
        load.reset();
        result.value = null;
    }

    return {
        result: readonly(result),
        loaded: load.loaded,
        isEnabled,
        loadAsync,
        entryFor,
        /** The next `loadAsync` refetches, as does a load already running. */
        invalidate: load.invalidate,
        clear,
    };
}
