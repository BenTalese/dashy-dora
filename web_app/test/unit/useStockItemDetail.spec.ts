// @vitest-environment jsdom
// One failed lookup used to leave the stock item page on its skeleton for good
// (M41 in the 2027-01-02 code review).
import { flushPromises, mount } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import { expect, it, vi } from 'vitest';
import { defineComponent, h } from 'vue';

const getDetailAsync = vi.hoisted(() => vi.fn());

vi.mock('vue-router', () => ({
    useRoute: () => ({ params: { id: 's1' }, query: {} }),
    useRouter: () => ({ push: vi.fn() }),
    onBeforeRouteLeave: vi.fn(),
    onBeforeRouteUpdate: vi.fn(),
}));
vi.mock('quasar', async (original) => ({
    ...(await original<object>()),
    useQuasar: () => ({ screen: { lt: { sm: false } }, notify: vi.fn() }),
}));
// Every request but the item's own fails.
vi.mock('src/services/api/axiosHttpClient', async (original) => {
    const fail = () => Promise.reject(new Error('offline'));
    return {
        ...(await original<object>()),
        default: class { get = fail; getAsync = fail; post = fail; },
    };
});
vi.mock('src/services/api/stockItemApiService', () => ({
    default: class {
        getDetailAsync = getDetailAsync;
        getAllAsync = () => Promise.reject(new Error('offline'));
    },
}));

import { provideStockItemDetail } from 'src/composables/useStockItemDetail';

it('shows the item when the lookups beside it fail', async () => {
    setActivePinia(createPinia());
    vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    getDetailAsync.mockResolvedValue({ stock_item_id: 's1', name: 'Milk', products: [], substitutes: [] });

    let page!: ReturnType<typeof provideStockItemDetail>;
    mount(defineComponent({
        setup() { page = provideStockItemDetail(() => 's1'); return () => h('div'); },
    }));
    await flushPromises();

    expect(page.detail.value?.name).toBe('Milk');
    expect(page.loading.value).toBe(false);
    expect(page.loadError.value).toBeNull();
});
