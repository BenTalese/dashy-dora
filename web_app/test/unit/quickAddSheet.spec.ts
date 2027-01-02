// @vitest-environment jsdom
/** The sheet never adds to the list it was last open on. */
import { flushPromises, shallowMount } from '@vue/test-utils';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { computed, reactive, ref } from 'vue';

import QuickAddSheet from 'src/components/QuickAddSheet.vue';

const m = vi.hoisted(() => ({
    addItems: vi.fn(),
    ensureListsLoaded: vi.fn(),
    quickAdd: null as unknown as {
        isOpen: { value: boolean };
        presetStockItemId: { value: string | null };
        presetListId: { value: string | null };
        closeQuickAdd: () => void;
    },
}));

vi.mock('quasar', async (importOriginal) => ({
    ...(await importOriginal<Record<string, unknown>>()),
    useQuasar: () => ({ notify: vi.fn() }),
}));
vi.mock('src/composables/useQuickAdd', () => ({ useQuickAdd: () => m.quickAdd }));
vi.mock('src/composables/useShoppingListActions', () => ({
    useShoppingListActions: () => ({ addItems: m.addItems }),
}));
vi.mock('src/composables/useStockItemActions', () => ({ useStockItemActions: () => ({}) }));
vi.mock('src/stores/stockItemStore', () => ({
    useStockItemStore: () => reactive({
        stockItems: [{ stock_item_id: 'milk', name: 'Milk', stock_level_id: null }],
        ensureLoadedAsync: () => Promise.resolve(),
    }),
}));
vi.mock('src/stores/stockLevelStore', () => ({
    useStockLevelStore: () => ({
        levelById: new Map(), stockLevels: [], ensureLoadedAsync: () => Promise.resolve(),
    }),
}));
vi.mock('src/stores/shoppingListStore', () => ({
    useShoppingListStore: () => reactive({
        summaries: computed(() => []), quickAddTargetListId: computed(() => null), membership: computed(() => null),
        ensureLoadedAsync: m.ensureListsLoaded,
    }),
}));
vi.mock('src/services/api/shoppingListApiService', () => ({
    default: class {
        getFrequentlyAddedAsync = () => Promise.resolve([]);
    },
}));

type Sheet = { targetListId: string | null; addItem: (item: { stock_item_id: string }) => Promise<void> };

async function open(presetListId: string | null) {
    m.quickAdd.presetListId.value = presetListId;
    m.quickAdd.isOpen.value = true;
    await flushPromises();
}

describe('QuickAddSheet', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        m.quickAdd = {
            isOpen: ref(false),
            presetStockItemId: ref(null),
            presetListId: ref(null),
            closeQuickAdd: () => { m.quickAdd.isOpen.value = false; },
        };
        m.ensureListsLoaded.mockResolvedValue(undefined);
    });

    it('adds to the list it was opened for while the lists are still loading', async () => {
        const sheet = shallowMount(QuickAddSheet).vm as unknown as Sheet;
        await open('list-a');
        m.quickAdd.closeQuickAdd();
        await flushPromises();

        m.ensureListsLoaded.mockReturnValue(new Promise(() => undefined));
        await open('list-b');
        await sheet.addItem({ stock_item_id: 'milk' });

        expect(m.addItems).toHaveBeenCalledWith('list-b', expect.anything());
    });

    it('adds nowhere when no list could be loaded', async () => {
        const sheet = shallowMount(QuickAddSheet).vm as unknown as Sheet;
        await open('list-a');
        m.quickAdd.closeQuickAdd();
        await flushPromises();

        m.ensureListsLoaded.mockRejectedValue(new Error('offline'));
        await open(null);
        await sheet.addItem({ stock_item_id: 'milk' });

        expect(m.addItems).not.toHaveBeenCalled();
    });
});
