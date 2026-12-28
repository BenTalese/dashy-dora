import { beforeEach, describe, expect, it, vi } from 'vitest';

const { notify, write } = vi.hoisted(() => ({ notify: vi.fn(), write: vi.fn() }));
vi.mock('quasar', () => ({ useQuasar: () => ({ notify }) }));
vi.mock('src/stores/stockItemStore', () => ({
    useStockItemStore: () => ({
        byId: new Map([
            ['eggs', { name: 'Eggs', stock_level_id: 'full' }],
            ['milk', { name: 'Milk', stock_level_id: 'low' }],
        ]),
        updateStockLevelAsync: write,
    }),
}));

import { useStockLevelRows } from 'src/composables/useStockLevelRows';

function setup() {
    const levels = useStockLevelRows();
    levels.setRows([
        { stockItemId: 'eggs', fallbackName: 'eggs, beaten' },
        { stockItemId: 'milk', fallbackName: 'milk' },
        { stockItemId: 'eggs', fallbackName: 'egg wash' },
    ]);
    return levels;
}

describe('useStockLevelRows', () => {
    beforeEach(() => {
        write.mockReset().mockResolvedValue(undefined);
        notify.mockReset();
    });

    it('gives an item used twice one row, on its current level', () => {
        const levels = setup();
        expect(levels.rows.value.map((r) => [r.name, r.selectedLevelId])).toEqual([
            ['Eggs', 'full'], ['Milk', 'low'],
        ]);
    });

    it('writes only the rows that moved', async () => {
        const levels = setup();
        levels.select('eggs', 'low');
        levels.select('milk', 'low');
        expect(await levels.applyAsync()).toEqual({ changed: 1, failed: 0 });
        expect(write.mock.calls).toEqual([[{ stock_item_id: 'eggs', stock_level_id: 'low' }]]);
    });

    it('keeps going past a failure, says so, and retries only what failed', async () => {
        const levels = setup();
        levels.select('eggs', 'low');
        levels.select('milk', 'full');
        write.mockRejectedValueOnce(new Error('offline'));
        expect(await levels.applyAsync()).toEqual({ changed: 1, failed: 1 });
        expect(notify).toHaveBeenCalledOnce();
        write.mockClear();
        await levels.applyAsync();
        expect(write.mock.calls.map(([c]) => (c as { stock_item_id: string }).stock_item_id)).toEqual(['eggs']);
    });
});
