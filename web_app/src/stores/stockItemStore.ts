import { acceptHMRUpdate, defineStore } from 'pinia';
import { invalidateBuyVerdict } from 'src/composables/useBuyVerdict';
import { nameCollator } from 'src/composables/useMoney';
import { usePantryBeliefs } from 'src/composables/usePantryBeliefs';
import { usePlannedDemand } from 'src/composables/usePlannedDemand';
import { createLatestLoad, createRowReads } from 'src/helpers/latestLoad';
import { isLowStockSequence, isOutOfStockSequence, needsRestockSequence } from 'src/helpers/stockStatus';
import { Notify } from 'quasar';
import type { StockItem } from 'src/models/stockItem';
import type {
    CreateStockItemCommand,
    UpdateStockItemCommand,
    UpdateStockItemResponse
} from 'src/services/api/stockItemApiService';
import StockItemApiService from 'src/services/api/stockItemApiService';
import { useRecipeStore } from 'src/stores/recipeStore';
import { useShoppingListStore } from 'src/stores/shoppingListStore';
import { useStockLevelStore } from 'src/stores/stockLevelStore';
import type { Ref } from 'vue';
import { computed, readonly, ref } from 'vue';

const stockItemApiService = new StockItemApiService();

type RowFields = { [K in keyof StockItem]?: StockItem[K] | undefined };
type LevelFields = Pick<
    RowFields,
    'stock_level_id' | 'stock_level_sequence' | 'is_out_of_stock' | 'is_low_stock' | 'needs_restock'
>;

/** How long a burst of level writes settles before loaded overlays refetch. */
const OVERLAY_REFRESH_DELAY_MS = 300;

export const useStockItemStore = defineStore('stockItem', () => {
    const stockItems: Ref<StockItem[]> = ref([]);
    // Locale-aware collation from the locale authority (finalisation 20-R7).
    const collator = { compare: (a: string, b: string) => nameCollator().compare(a, b) };

    /** When a level-change PATCH transitions a stock item to Low/Out and
     *  the install-wide auto-add mode says fire (FU-511: `off` never,
     *  `essential_only` iff `is_essential`, `all` always), the server drops
     *  it onto the unambiguous open list and returns
     *  `{ auto_added: { line_id, shopping_list_id } }`. Fire a positive
     *  toast naming the list + the item, and refresh the shopping-list
     *  store so the new line renders everywhere it's watched. Silent
     *  no-op for the 204 no-trigger case. */
    async function handleAutoAddedResponse(
        stockItemId: string,
        result: UpdateStockItemResponse,
    ): Promise<void> {
        if (
            !result || typeof result !== 'object'
            || !('auto_added' in result) || !result.auto_added
        ) {
            return;
        }
        const shoppingListStore = useShoppingListStore();
        await shoppingListStore.refreshAsync();
        const item = stockItems.value.find((si) => si.stock_item_id === stockItemId);
        const itemName = item?.name ?? 'that item';
        const listSummary = shoppingListStore.summaries.find(
            (s) => s.shopping_list_id === result.auto_added!.shopping_list_id,
        );
        const listName = listSummary?.display_name ?? 'your list';
        Notify.create({
            type: 'positive',
            message: `Added ${itemName} to ${listName}.`,
            caption: 'Auto-added because it went low.',
            timeout: 3000,
        });
    }

    /** Every recipe DTO carries pantry-derived facts — cookability, the
     *  missing/expiring counts, the Zero-Input hint, and in complex nutrition
     *  mode the rollup behind the kcal figure and the front-of-pack rating.
     *  A stock write can move any of them, so the recipe list is marked stale
     *  here rather than each recipe surface guessing which writes matter
     *  (R-003). Called from every mutation below, not just the nutrition
     *  link: a level change moves `cookable`, a delete moves `missing_count`.
     *
     *  This only sets a flag — the refetch happens on the next
     *  `ensureLoadedAsync`, so a stocktake run doesn't fire one request per
     *  item. Store lookup is inside the function (not module scope) because
     *  Pinia stores can only be resolved once the active pinia exists. */
    function invalidateDerivedRecipeFacts(): void {
        useRecipeStore().invalidateRecipes();
    }

    /** A level change moves three per-item overlays: the buy verdict (its
     *  need axis), the pantry belief ("override wins") and the planned-demand
     *  grade (Out outranks Low). They are marked stale here, on the one level
     *  write path (R-074), so every caller (the row, the detail page, the
     *  verdict card, the stocktake runner) leaves the same surfaces fresh.
     *  Overlays a surface has already loaded refetch once after a burst of
     *  writes settles, so a stocktake run doesn't fire a request per item. */
    let overlayRefresh: ReturnType<typeof setTimeout> | null = null;
    function invalidateLevelOverlays(stockItemId: string): void {
        invalidateBuyVerdict(stockItemId);
        const beliefs = usePantryBeliefs();
        const demand = usePlannedDemand();
        const reloadBeliefs = beliefs.loaded.value;
        const reloadDemand = demand.loaded.value;
        beliefs.invalidate();
        demand.invalidate();
        if (overlayRefresh) clearTimeout(overlayRefresh);
        overlayRefresh = setTimeout(() => {
            overlayRefresh = null;
            if (reloadBeliefs) void beliefs.loadAsync(true);
            if (reloadDemand) void demand.loadAsync(true);
        }, OVERLAY_REFRESH_DELAY_MS);
    }

    /** A price observation or product link moves what the item costs: the
     *  recipe list's cost figures and the buy verdict's deal axis. Those
     *  writes go straight to the API (they don't change the stock row), so
     *  each write site calls this once. */
    function invalidatePriceFacts(stockItemId: string): void {
        invalidateDerivedRecipeFacts();
        invalidateBuyVerdict(stockItemId);
    }

    /** Item by id, for per-row lookups (a page renders one per row). */
    const byId = computed(() => new Map(stockItems.value.map((si) => [si.stock_item_id, si])));

    /** C-1 Stock Overview Chunk 1 — page until exhausted so a pantry of
     *  >50 items doesn't silently get truncated to the first page
     *  (FU-035). Callers that only need a quick prefix (autocomplete-
     *  style) should hit `getAllAsync` on the service directly. */
    const list = createLatestLoad(
        () => stockItemApiService.getAllPagesAsync(),
        (items) => {
            stockItems.value = [...items].sort((si1, si2) =>
                collator.compare(si1.name, si2.name)
            );
        },
    );

    /** An explicit refetch (post-mutation, pull-to-refresh). */
    const getStockItemsAsync = list.refreshAsync;

    /** R-016 — lazy hydration, for when a page needs the collection populated
     *  but doesn't care about a forced refresh. */
    const ensureLoadedAsync = list.ensureLoadedAsync;

    /** Refetch the list only if it's been loaded. A server-side write that
     *  bypassed the store makes a hydrated list stale; an unhydrated one has
     *  nothing to correct (`ensureLoadedAsync` fetches fresh when `/stock`
     *  first needs it), so pulling the whole pantry would be wasted. */
    const refreshIfLoadedAsync = (): Promise<void> =>
        list.loaded.value ? getStockItemsAsync() : Promise.resolve();

    const rowReads = createRowReads();
    /** Rows with a write on its way, and the level fields the server last
     *  confirmed, which is what a failed write goes back to. */
    const rowWrites = new Map<string, { pending: number; savedLevel: LevelFields | null }>();

    /** Send a write to one row. Answers read before it can't replace the row. */
    async function writeRowAsync<T>(stockItemId: string, send: () => Promise<T>): Promise<T> {
        const row = rowWrites.get(stockItemId) ?? { pending: 0, savedLevel: null };
        rowWrites.set(stockItemId, row);
        row.pending += 1;
        list.noteWrite();
        try {
            return await send();
        } finally {
            list.noteWrite();
            row.pending -= 1;
            if (row.pending === 0) rowWrites.delete(stockItemId);
        }
    }

    /** Replace a loaded row with the server's copy. */
    async function rereadRowAsync(stockItemId: string): Promise<void> {
        const isNewest = rowReads.begin(stockItemId);
        const fresh = await stockItemApiService.getAsync(stockItemId);
        // A write still on its way re-reads the row itself once it lands.
        if (!fresh || !isNewest() || rowWrites.has(stockItemId)) return;
        const index = stockItems.value.findIndex((si) => si.stock_item_id === stockItemId);
        if (index < 0) return;
        const renamed = stockItems.value[index]!.name !== fresh.name;
        stockItems.value[index] = fresh;
        if (renamed) stockItems.value.sort((a, b) => collator.compare(a.name, b.name));
    }

    /** Re-read after a write that worked. If the read fails the row takes what
     *  was sent, and the list is fetched again on its next use; the write is
     *  not reported as failed. */
    async function rereadAfterWriteAsync(stockItemId: string, sent: RowFields): Promise<void> {
        try {
            await rereadRowAsync(stockItemId);
        } catch {
            const row = stockItems.value.find((si) => si.stock_item_id === stockItemId);
            if (row && !rowWrites.has(stockItemId)) Object.assign(row, sent);
            list.invalidate();
        }
    }

    /** The fields of a command that are also fields of the row. */
    function rowFieldsOf(cmd: UpdateStockItemCommand): RowFields {
        const fields = {
            name: cmd.name,
            stock_level_id: cmd.stock_level_id,
            stock_location_id: cmd.clear_stock_location ? null : cmd.stock_location_id,
            stock_group_id: cmd.clear_stock_group ? null : cmd.stock_group_id,
            expiry_date: cmd.expiry_date,
            is_essential: cmd.is_essential,
            is_open: cmd.is_open,
            opened_on: cmd.opened_on,
        };
        return Object.fromEntries(
            Object.entries(fields).filter(([, value]) => value !== undefined),
        ) as RowFields;
    }

    const createStockItemAsync = async (
        stockItemToCreate: CreateStockItemCommand,
    ): Promise<StockItem> => {
        const created = await stockItemApiService.createAsync(stockItemToCreate);
        list.noteWrite();
        stockItems.value.push(created);
        stockItems.value.sort((a, b) => collator.compare(a.name, b.name));
        invalidateDerivedRecipeFacts();
        return created;
    };

    /** The level fields a row carries; the derived ones are read first, so they
     *  move with the id or the swatch shows the old level. */
    function levelFieldsOf(row: StockItem): LevelFields {
        return {
            stock_level_id: row.stock_level_id,
            stock_level_sequence: row.stock_level_sequence,
            is_out_of_stock: row.is_out_of_stock,
            is_low_stock: row.is_low_stock,
            needs_restock: row.needs_restock,
        };
    }

    /** Optimistic stock-level swap, reverted in place if the API rejects.
     *  Offline is read-only (2026-08-23): a network failure rejects like any
     *  other, the previous level is restored, and the error is rethrown so the
     *  caller (or the global handler) tells the user. */
    async function updateStockLevelAsync(stockItemToUpdate: UpdateStockItemCommand) {
        const { stock_item_id } = stockItemToUpdate;
        // Re-looked-up by id each time: the array may change during an await.
        const findRow = () => stockItems.value.find((si) => si.stock_item_id === stock_item_id);
        const cached = findRow();
        // Not hydrated here (the stocktake runner writes before `/stock` has
        // been visited): still the one write path, just nothing to move
        // optimistically.
        const before = cached ? levelFieldsOf(cached) : null;
        const next: LevelFields = { stock_level_id: stockItemToUpdate.stock_level_id! };
        const nextLevel = useStockLevelStore().levelById.get(stockItemToUpdate.stock_level_id!);
        if (nextLevel) {
            next.stock_level_sequence = nextLevel.sequence;
            next.is_out_of_stock = isOutOfStockSequence(nextLevel);
            next.is_low_stock = isLowStockSequence(nextLevel);
            next.needs_restock = needsRestockSequence(nextLevel);
        }
        if (cached) Object.assign(cached, next);

        const result = await writeRowAsync(stock_item_id, async () => {
            const row = rowWrites.get(stock_item_id)!;
            row.savedLevel ??= before;
            try {
                const answer = await stockItemApiService.updateAsync(stockItemToUpdate);
                row.savedLevel = next;
                return answer;
            } catch (err) {
                // A later change to the same row is on screen; leave it there.
                const current = findRow();
                if (row.pending === 1 && current && row.savedLevel) {
                    Object.assign(current, row.savedLevel);
                }
                throw err;
            }
        });
        // Picks up the server-derived fields (timestamps, the attention flag).
        if (cached) await rereadAfterWriteAsync(stock_item_id, next);
        invalidateDerivedRecipeFacts();
        invalidateLevelOverlays(stock_item_id);
        // level transition may have triggered the auto-add hook.
        await handleAutoAddedResponse(stock_item_id, result);
    }

    /** General-purpose update for the detail page (name/notes/location/etc).
     *  Rejects on a network failure like any other error — callers own the
     *  toast and any UI they optimistically moved. */
    const updateStockItemAsync = async (cmd: UpdateStockItemCommand) => {
        const { stock_item_id } = cmd;
        const result = await writeRowAsync(stock_item_id, () => stockItemApiService.updateAsync(cmd));
        await rereadAfterWriteAsync(stock_item_id, rowFieldsOf(cmd));
        invalidateDerivedRecipeFacts();
        // `saveField`-style level changes on the detail page also
        // go through this path (they carry `stock_level_id`), so the
        // auto-add hook can fire here too.
        await handleAutoAddedResponse(stock_item_id, result);
    };

    /** Push the expiry "+N days" (server rule) and refresh the row. Returns
     *  the new ISO expiry date. */
    const pushExpiryAsync = async (stockItemId: string, days: number): Promise<string> => {
        const { expiry_date } = await writeRowAsync(
            stockItemId, () => stockItemApiService.pushExpiryAsync(stockItemId, days));
        await rereadAfterWriteAsync(stockItemId, { expiry_date });
        invalidateDerivedRecipeFacts();
        return expiry_date;
    };

    /** Re-read one row after a write made outside this store (an alert
     *  action, the assistant, a simple-mode buy) and mark the facts derived
     *  from it stale. */
    const refreshStockItemAsync = async (stockItemId: string): Promise<void> => {
        // The derived facts go stale whether or not the row is loaded here.
        invalidateDerivedRecipeFacts();
        invalidateLevelOverlays(stockItemId);
        list.noteWrite();
        // Only GET when there's a loaded row to replace — otherwise the fetch
        // is wasted (and can only fail, e.g. 404 after a delete). `/stock`
        // fetches fresh rows when it hydrates.
        if (!stockItems.value.some((si) => si.stock_item_id === stockItemId)) return;
        await rereadRowAsync(stockItemId);
    };

    const deleteStockItemAsync = async (stockItemID: string) => {
        await stockItemApiService.deleteAsync(stockItemID);
        list.noteWrite();
        stockItems.value = stockItems.value.filter((si) => si.stock_item_id !== stockItemID);
        invalidateDerivedRecipeFacts();
    };

    /** Drop everything at sign-out. */
    const reset = (): void => {
        list.reset();
        stockItems.value = [];
        if (overlayRefresh) clearTimeout(overlayRefresh);
        overlayRefresh = null;
    };

    return {
        byId,
        stockItems: readonly(stockItems),
        loaded: list.loaded,
        getStockItemsAsync,
        ensureLoadedAsync,
        refreshAfterWriteAsync: list.refreshAfterWriteAsync,
        refreshIfLoadedAsync,
        createStockItemAsync,
        updateStockLevelAsync,
        invalidateLevelOverlays,
        invalidatePriceFacts,
        updateStockItemAsync,
        pushExpiryAsync,
        refreshStockItemAsync,
        deleteStockItemAsync,
        reset,
    };
});

if (import.meta.hot) {
    import.meta.hot.accept(acceptHMRUpdate(useStockItemStore, import.meta.hot));
}
