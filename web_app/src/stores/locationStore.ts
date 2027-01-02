import { acceptHMRUpdate, defineStore } from 'pinia';
import type { LocationNode } from 'src/models/location';
import LocationApiService, {
    type CreateLocationCommand,
    type UpdateLocationCommand
} from 'src/services/api/locationApiService';
import { forgetDeletedLocations } from 'src/composables/useStockFilters';
import { createLatestLoad } from 'src/helpers/latestLoad';
import { describeApiError } from 'src/services/errorHandling/apiErrorHandler';
import { useStockItemStore } from 'src/stores/stockItemStore';
import { computed, readonly, ref } from 'vue';

const api = new LocationApiService();

export const useLocationStore = defineStore('location', () => {
    // Tree of zones. Each LocationNode has nested `children` for areas/sections
    // and `items` for direct stock items.
    const tree = ref<LocationNode[]>([]);
    const loading = ref(false);
    const loadError = ref<string | null>(null);

    const list = createLatestLoad(
        () => api.getTreeAsync(),
        (nodes) => { tree.value = nodes; },
    );

    /** A failed load lands in `loadError` rather than rejecting. */
    const reportedAsync = async (load: () => Promise<void>): Promise<void> => {
        loading.value = true;
        loadError.value = null;
        try {
            await load();
        } catch (err) {
            loadError.value = describeApiError(err) || "Couldn't load your locations.";
        } finally {
            loading.value = false;
        }
    };

    /** An explicit refetch (post-mutation, pull-to-refresh). */
    const refreshAsync = () => reportedAsync(list.refreshAsync);

    /** R-016: lazy hydration, for when a page needs the tree populated but
     *  doesn't care about a forced refresh. */
    const ensureLoadedAsync = (): Promise<void> =>
        (list.loaded.value ? Promise.resolve() : reportedAsync(list.ensureLoadedAsync));

    const createAsync = async (command: CreateLocationCommand) => {
        await api.createAsync(command);
        await refreshAsync();
    };

    const updateAsync = async (locationId: string, command: UpdateLocationCommand) => {
        await api.updateAsync(locationId, command);
        await refreshAsync();
    };

    /** The server un-locates every item in the deleted subtree, so the
     *  stock rows refetch (only if `/stock` has loaded them — otherwise they
     *  arrive fresh on first load) and a stock filter naming any of those
     *  locations is dropped (it would otherwise match nothing, invisibly).
     *  The delete has succeeded by the time the refreshes run, so a refresh
     *  failure must not reject to the caller as if the delete failed:
     *  `refreshAsync` records its own `loadError`, the stock refetch is
     *  swallowed (the list self-heals on the next load). */
    const deleteAsync = async (locationId: string) => {
        const removedIds = new Set(subtreeIds(locationId));
        await api.deleteAsync(locationId);
        forgetDeletedLocations(removedIds);
        await Promise.all([
            refreshAsync(),
            useStockItemStore().refreshIfLoadedAsync().catch(() => undefined),
        ]);
    };

    // Walks the tree to find a node by id. Returns null if not found.
    const findNode = (locationId: string): LocationNode | null => {
        const stack: LocationNode[] = [...tree.value];
        while (stack.length) {
            const node = stack.pop()!;
            if (node.location_id === locationId) return node;
            for (const child of node.children) stack.push(child);
        }
        return null;
    };

    const subtreeIds = (locationId: string): string[] => {
        const root = findNode(locationId);
        if (!root) return [locationId];
        const ids: string[] = [];
        const stack: LocationNode[] = [root];
        while (stack.length) {
            const node = stack.pop()!;
            ids.push(node.location_id);
            for (const child of node.children) stack.push(child);
        }
        return ids;
    };

    // Parent and name per node, built once per tree load: `breadcrumb` runs
    // once per stock row, so it must not walk the whole tree each time.
    const lookups = computed(() => {
        const parent = new Map<string, string | null>();
        const name = new Map<string, string>();
        const stack: LocationNode[] = [...tree.value];
        while (stack.length) {
            const node = stack.pop()!;
            parent.set(node.location_id, node.parent_id);
            name.set(node.location_id, node.name);
            for (const child of node.children) stack.push(child);
        }
        return { parent, name };
    });

    // Returns the names from root → target so the UI can show
    // "Pantry > Middle shelf > Left side".
    const breadcrumb = (locationId: string): string[] => {
        const { parent, name } = lookups.value;
        const path: string[] = [];
        let cursor: string | null | undefined = locationId;
        let safety = 16;
        while (cursor && safety-- > 0) {
            const label = name.get(cursor);
            if (label === undefined) break;
            path.unshift(label);
            cursor = parent.get(cursor) ?? null;
        }
        return path;
    };

    /** Drop everything at sign-out. */
    const reset = (): void => {
        list.reset();
        tree.value = [];
        loadError.value = null;
    };

    return {
        // Plain ref (not readonly): consumers walk the tree through helpers
        // typed as mutable LocationNode.
        tree,
        loading: readonly(loading),
        loadError: readonly(loadError),
        refreshAsync,
        ensureLoadedAsync,
        createAsync,
        updateAsync,
        deleteAsync,
        findNode,
        breadcrumb,
        reset,
    };
});

if (import.meta.hot) {
    import.meta.hot.accept(acceptHMRUpdate(useLocationStore, import.meta.hot));
}
