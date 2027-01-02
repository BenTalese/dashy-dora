// @vitest-environment jsdom
// A waste log that saved must not read as failed (M40 in the 2027-01-02 code
// review): the retry it invited recorded the waste twice.
import { beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({ logEventAsync: vi.fn(), updateStockItemAsync: vi.fn(), notify: vi.fn() }));
vi.mock('quasar', () => ({ useQuasar: () => ({ notify: m.notify }), Notify: { create: vi.fn() } }));
vi.mock('src/services/api/wasteApiService', () => ({
    default: class { logEventAsync = m.logEventAsync; },
}));
vi.mock('src/stores/stockItemStore', () => ({
    useStockItemStore: () => ({ updateStockItemAsync: m.updateStockItemAsync }),
}));

import { useLogWaste } from 'src/composables/useLogWaste';

const TARGET = { stockItemId: 's', itemName: 'Milk', originalExpiry: '2027-01-01' };

describe('useLogWaste', () => {
    beforeEach(() => vi.clearAllMocks());

    it('says logged when only the follow-up fails', async () => {
        m.logEventAsync.mockResolvedValue({ event_id: 'e' });
        m.updateStockItemAsync.mockRejectedValue(new Error('network'));

        await useLogWaste().logWasteAsync(TARGET, 'expired');

        expect(m.notify).toHaveBeenCalledTimes(1);
        expect(m.notify).toHaveBeenCalledWith(expect.objectContaining({
            type: 'warning', message: expect.stringContaining('Logged "Milk" as wasted'),
        }));
    });

    it('says failed when the log itself fails', async () => {
        m.logEventAsync.mockRejectedValue(new Error('network'));

        await useLogWaste().logWasteAsync(TARGET, 'expired');

        expect(m.updateStockItemAsync).not.toHaveBeenCalled();
        expect(m.notify).toHaveBeenCalledWith(expect.objectContaining({ type: 'negative' }));
    });
});
