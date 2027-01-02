import { acceptHMRUpdate, defineStore } from 'pinia';
import { createLatestLoad, createQueue } from 'src/helpers/latestLoad';
import AppSettingsApiService, {
    type AppSettings, type UpdateAppSettingsCommand,
} from 'src/services/api/appSettingsApiService';
import { readonly, ref } from 'vue';

const api = new AppSettingsApiService();

/** The install's admin settings row, loaded once per session and shared by the
 *  admin settings pages (finalisation 13-R9 / 13-R36: each page used to GET
 *  `/app-settings` on mount). Writes go through `saveAsync`, which keeps the
 *  cached row equal to what the server answered. */
export const useAppSettingsStore = defineStore('appSettings', () => {
    const settings = ref<AppSettings | null>(null);
    const row = createLatestLoad(() => api.getAsync(), (answer) => { settings.value = answer; });

    /** Concurrent first loads share one request; a failed load rejects and
     *  leaves the cache empty so the next page mount tries again. */
    const ensureLoadedAsync = row.ensureLoadedAsync;

    /** The row, loading it first if needed. */
    const loadAsync = async (): Promise<AppSettings> => {
        await ensureLoadedAsync();
        return settings.value as AppSettings;
    };

    const queued = createQueue();
    /** Saves go one at a time, so each answer includes every save before it. */
    const saveAsync = (command: UpdateAppSettingsCommand): Promise<AppSettings> =>
        queued(async () => {
            const answer = await api.updateAsync(command);
            row.accept(answer);
            return answer;
        });

    /** Re-read the row after something other than `saveAsync` changed it
     *  (onboarding's Finish writes it server-side, 14-D2). */
    const refreshAsync = async (): Promise<AppSettings> => {
        await row.refreshAsync();
        return settings.value as AppSettings;
    };

    /** Drop everything at sign-out. */
    const reset = (): void => {
        row.reset();
        settings.value = null;
    };

    return { settings: readonly(settings), ensureLoadedAsync, loadAsync, saveAsync, refreshAsync, reset };
});

if (import.meta.hot) {
    import.meta.hot.accept(acceptHMRUpdate(useAppSettingsStore, import.meta.hot));
}
