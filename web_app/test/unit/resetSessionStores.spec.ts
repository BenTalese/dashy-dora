// @vitest-environment jsdom
// Sign-out must empty every store (L12 in the 2027-01-02 code review): the next
// person on a shared device saw the last one's alerts.
import { createPinia, getActivePinia, setActivePinia } from 'pinia';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({ getAlertsAsync: vi.fn() }));
vi.mock('src/services/api/alertApiService', () => ({
    default: class { getAlertsAsync = m.getAlertsAsync; },
}));

import { useAlertStore } from 'src/stores/alertStore';
import { resetSessionStores } from 'src/stores/resetSessionStores';

const STORE_MODULES = import.meta.glob('../../src/stores/*Store.ts');

describe('resetSessionStores', () => {
    beforeEach(() => setActivePinia(createPinia()));

    it('covers every store except the auth one', () => {
        resetSessionStores();
        const files = Object.keys(STORE_MODULES).filter((path) => !path.endsWith('/authStore.ts'));
        const reset = (getActivePinia() as unknown as { _s: Map<string, unknown> })._s.size;
        expect(reset).toBe(files.length);
    });

    it('empties the alerts and drops an answer still on its way', async () => {
        let answer!: (value: unknown) => void;
        m.getAlertsAsync.mockReturnValue(new Promise((resolve) => { answer = resolve; }));
        const store = useAlertStore();
        const loading = store.refreshAsync();
        resetSessionStores();
        answer({ items: [{ alert_id: 'a' }], snoozed: [], actionable_count: 1, snoozed_count: 0 });
        await loading;
        expect(store.alerts.items).toEqual([]);
        expect(store.badgeCount).toBe(0);
    });
});
