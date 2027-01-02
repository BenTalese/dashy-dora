// @vitest-environment jsdom
/** The list on screen only ever takes the newest read (R-101), and a read that
 *  overlapped a tick can't put the tick back. */
import { flushPromises, mount } from '@vue/test-utils';
import type { ShoppingListDetail } from 'src/models/shoppingList';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { defineComponent, h } from 'vue';

import {
    provideShoppingListDetail, type ShoppingListDetailContext,
} from 'src/composables/useShoppingListDetail';

const m = vi.hoisted(() => ({
    getDetailAsync: vi.fn(),
    updateLineAsync: vi.fn(),
}));

vi.mock('quasar', async (importOriginal) => ({
    ...(await importOriginal<Record<string, unknown>>()),
    useQuasar: () => ({ notify: vi.fn() }),
}));
vi.mock('vue-router', () => ({ useRoute: () => ({ params: { id: 'list-1' } }) }));
vi.mock('src/stores/shoppingListStore', () => ({
    useShoppingListStore: () => ({ refreshAsync: vi.fn() }),
}));
vi.mock('src/composables/useMoneyEnabled', () => ({
    useMoneyEnabled: () => ({ moneyEnabled: { value: false } }),
}));
vi.mock('src/composables/useBuyVerdictEnabled', () => ({
    useBuyVerdictEnabled: () => ({ buyVerdictEnabled: { value: false } }),
}));
vi.mock('src/services/api/shoppingListApiService', () => ({
    default: class {
        getDetailAsync = m.getDetailAsync;
        updateLineAsync = m.updateLineAsync;
    },
}));

function answer(isTicked: boolean) {
    return {
        status: 'active',
        lines: [{ line_id: 'line-1', is_ticked: isTicked, deferred_by_budget: false }],
    } as unknown as ShoppingListDetail;
}

/** Each call waits for the test to settle it, in any order. */
function queued<T>(mock: ReturnType<typeof vi.fn>) {
    const calls: Array<(value: T) => void> = [];
    mock.mockImplementation(() => new Promise<T>((resolve) => { calls.push(resolve); }));
    return calls;
}

function setup(): ShoppingListDetailContext {
    let ctx!: ShoppingListDetailContext;
    mount(defineComponent({
        setup() {
            ctx = provideShoppingListDetail();
            return () => h('div');
        },
    }));
    return ctx;
}

const ticked = (ctx: ShoppingListDetailContext) => ctx.detail.value?.lines[0]?.is_ticked;

describe('useShoppingListDetail', () => {
    beforeEach(() => {
        vi.clearAllMocks();
    });

    it('keeps the newer answer when an older one lands last', async () => {
        const reads = queued<ShoppingListDetail>(m.getDetailAsync);
        const ctx = setup();
        void ctx.refreshDetailQuietly();
        void ctx.refreshDetailQuietly();

        reads[1]!(answer(true));
        await flushPromises();
        reads[0]!(answer(false));
        await flushPromises();

        expect(ticked(ctx)).toBe(true);
    });

    it('drops a read that overlapped a tick, and reads again once it is saved', async () => {
        const reads = queued<ShoppingListDetail>(m.getDetailAsync);
        const writes = queued<void>(m.updateLineAsync);
        const ctx = setup();
        void ctx.load();
        reads[0]!(answer(false));
        await flushPromises();

        void ctx.refreshDetailQuietly();
        ctx.detail.value!.lines[0]!.is_ticked = true;
        void ctx.updateLineAsync('list-1', 'line-1', { is_ticked: true });
        reads[1]!(answer(false));
        await flushPromises();
        expect(ticked(ctx)).toBe(true);

        writes[0]!();
        await flushPromises();
        expect(reads).toHaveLength(3);
        reads[2]!(answer(true));
        await flushPromises();
        expect(ticked(ctx)).toBe(true);
    });
});
