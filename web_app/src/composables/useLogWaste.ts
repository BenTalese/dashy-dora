import { useQuasar } from 'quasar';
import WasteApiService, { type WasteReason } from 'src/services/api/wasteApiService';
import { isAlreadyNotified, toastCaption } from 'src/services/errorHandling/apiErrorHandler';
import { useStockItemStore } from 'src/stores/stockItemStore';

export type LogWasteTarget = {
    stockItemId: string;
    itemName: string;
    /** The item's expiry before the log, so Undo can put it back. */
    originalExpiry: string | null;
};

/**
 * C-waste single-item log: post the reason-only event, clear the item's
 * expiry, and offer a 5s Undo that reverts both
 * (PROPOSAL_WASTE_MINIMISATION §5).
 *
 * Lifted out of `StockItemRow` when the bell's expired alerts gained a
 * "Log waste" button (owner 2026-10-17), so both surfaces log the same way
 * (R-001). `onChanged` runs after the log and after an Undo, for callers
 * whose view is derived from the expiry (the bell refreshes its alerts).
 *
 * Callers pass a snapshot taken when the user picked the item, not live
 * props: the row may re-render with stale data while the request is in
 * flight, and the Undo closure must remember the original expiry on its own.
 */
export function useLogWaste(onChanged?: () => void | Promise<void>) {
    const $q = useQuasar();
    const wasteApi = new WasteApiService();
    const stockItemStore = useStockItemStore();

    function notifyFailure(message: string, err: unknown): void {
        if (isAlreadyNotified(err)) return;
        $q.notify({ type: 'negative', message, caption: toastCaption(err) });
    }

    /** Resolves false when the expiry couldn't be changed. The log or the undo
     *  it follows has already been saved, so it must not read as failed: a
     *  retry would record the waste twice. */
    async function setExpiryAsync(stockItemId: string, expiry: string | null): Promise<boolean> {
        try {
            await stockItemStore.updateStockItemAsync({ stock_item_id: stockItemId, expiry_date: expiry });
            return true;
        } catch {
            return false;
        }
    }

    async function notifyChangedAsync(): Promise<void> {
        try {
            await onChanged?.();
        } catch (err) {
            console.warn('refresh after a waste log failed', err);
        }
    }

    async function undoAsync(eventId: string, target: LogWasteTarget): Promise<void> {
        try {
            await wasteApi.deleteEventAsync(eventId);
        } catch (err) {
            notifyFailure('Could not undo.', err);
            return;
        }
        const restored = !target.originalExpiry
            || await setExpiryAsync(target.stockItemId, target.originalExpiry);
        await notifyChangedAsync();
        $q.notify(restored
            ? { type: 'positive', message: 'Undone.' }
            : { type: 'warning', message: "Undone, but the expiry date couldn't be put back." });
    }

    async function logWasteAsync(target: LogWasteTarget, reason: WasteReason): Promise<void> {
        const { stockItemId, itemName, originalExpiry } = target;
        let eventId: string;
        try {
            eventId = (await wasteApi.logEventAsync({ stock_item_id: stockItemId, reason })).event_id;
        } catch (err) {
            notifyFailure('Could not log as wasted.', err);
            return;
        }
        const cleared = !originalExpiry || await setExpiryAsync(stockItemId, null);
        await notifyChangedAsync();
        $q.notify({
            type: cleared ? 'info' : 'warning',
            message: cleared
                ? `Logged "${itemName}" as wasted.`
                : `Logged "${itemName}" as wasted, but its expiry date couldn't be cleared.`,
            timeout: 5000,
            actions: [
                {
                    // No `color`: an info toast is a light elevated
                    // surface now, so a white Undo would be invisible on
                    // it. Quasar's default for notification actions is
                    // `var(--q-primary)`, which follows the theme.
                    label: 'Undo',
                    handler: () => { void undoAsync(eventId, target); },
                },
            ],
        });
    }

    return { logWasteAsync };
}
