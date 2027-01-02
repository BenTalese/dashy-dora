/**
 * The admin settings pages' one load / draft / save / revert loop (finalisation
 * 13-R9; thirteen pages each hand-copied it). `draft` holds the editable copy
 * of the named fields; `save(patch, success)` sends only the fields that
 * changed, toasts through `useSettingsSave`, and then settles those fields on
 * the saved value, whether it worked or not. Anything typed since is kept,
 * including in the field being saved. The row itself lives in `appSettingsStore`, so the
 * pages share one GET per session.
 */
import { computed, onMounted, reactive, ref } from 'vue';
import type { AppSettings } from 'src/services/api/appSettingsApiService';
import { useSettingsSave } from 'src/composables/useSettingsSave';
import { useAppSettingsStore } from 'src/stores/appSettingsStore';

export function useAppSettingDrafts<K extends keyof AppSettings>(
    initial: Pick<AppSettings, K>,
) {
    const store = useAppSettingsStore();
    const { notifySuccess, notifyError } = useSettingsSave();
    const keys = Object.keys(initial) as K[];
    const draft = reactive({ ...initial }) as Pick<AppSettings, K>;
    const ready = ref(false);
    /** Saves on their way, per field: a switch flipped back before the first
     *  save lands still has to be sent, though it matches the saved row. */
    const sending = new Map<K, number>();
    const busy = ref(0);
    const saving = computed(() => busy.value > 0);

    function savedValue<F extends K>(key: F): AppSettings[F] {
        return store.settings ? (store.settings[key] as AppSettings[F]) : initial[key];
    }

    /** Put every draft back to the saved row. */
    function reset(): void {
        for (const key of keys) draft[key] = savedValue(key);
    }

    async function load(): Promise<void> {
        try {
            await store.ensureLoadedAsync();
            reset();
        } catch (err) {
            notifyError("Couldn't load these settings.", err);
        } finally {
            ready.value = true;
        }
    }

    /** Settle fields on the saved row, leaving any edited since they were sent. */
    function settle(fields: K[], sent: Partial<Pick<AppSettings, K>>): void {
        for (const key of fields) {
            if (draft[key] === sent[key]) draft[key] = savedValue(key);
        }
    }

    /** Save the fields in `patch` that differ from the saved row. Resolves
     *  true when saved (or nothing changed), false when the save failed and
     *  those drafts were reverted. `afterSave` refreshes whatever cache reads
     *  the setting (a `/health` policy, the feature flags). */
    async function save(
        patch: Partial<Pick<AppSettings, K>>,
        success: string,
        afterSave?: () => unknown,
    ): Promise<boolean> {
        const given = Object.keys(patch) as K[];
        const changed = given.filter((key) => patch[key] !== savedValue(key) || sending.has(key));
        // The draft can still read differently from the value sent (untrimmed).
        for (const key of given) draft[key] = patch[key] as AppSettings[K];
        if (changed.length === 0) return true;
        // Optimistic: a toggle shows its new state while the save is in flight.
        const command: Partial<Pick<AppSettings, K>> = {};
        for (const key of changed) command[key] = patch[key];
        busy.value += 1;
        for (const key of changed) sending.set(key, (sending.get(key) ?? 0) + 1);
        let failure: unknown = null;
        try {
            await store.saveAsync(command);
        } catch (err) {
            failure = err ?? new Error('save failed');
        }
        for (const key of changed) {
            const left = sending.get(key)! - 1;
            if (left > 0) sending.set(key, left);
            else sending.delete(key);
        }
        settle(changed, command);
        if (failure) {
            busy.value -= 1;
            notifyError('Could not save your change.', failure);
            return false;
        }
        notifySuccess(success);
        // Saved either way: a refresh that fails must not say otherwise.
        try {
            await afterSave?.();
        } catch (err) {
            console.warn('refresh after a settings save failed', err);
        } finally {
            busy.value -= 1;
        }
        return true;
    }

    onMounted(load);

    return { draft, ready, saving, save, reset, savedValue };
}
