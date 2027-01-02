import { readonly, ref } from 'vue';
import type { HealthInfo } from 'src/services/api/healthApiService';

/**
 * Load a server setting once and share the answer (M42 in the 2027-01-02 code
 * review; twelve composables each had a copy that kept a failed first answer
 * until a reload). A failure leaves the defaults in place and the next use asks
 * again. Only the latest request may write (R-101).
 */
export function createSettingLoader<T>(options: {
    fetch: () => Promise<T>;
    apply: (answer: T) => void;
    /** Put the setting back to its defaults when it couldn't be read. Without
     *  this, whatever was last known stays. */
    onFailure?: () => void;
}) {
    /** True once the first answer, or the first failure, is in. */
    const loaded = ref(false);
    let request = 0;
    let current: Promise<void> | null = null;

    async function run(mine: number): Promise<void> {
        try {
            const answer = await options.fetch();
            if (mine === request) options.apply(answer);
        } catch {
            if (mine === request) {
                current = null;
                options.onFailure?.();
            }
        } finally {
            if (mine === request) loaded.value = true;
        }
    }

    /** Ask once. Never rejects. */
    function load(): Promise<void> {
        current ??= run(++request);
        return current;
    }

    /** Ask again now, after the setting or the server changed. */
    function refresh(): Promise<void> {
        current = run(++request);
        return current;
    }

    return { loaded: readonly(loaded), load, refresh };
}

/**
 * The same for a setting published on `/api/health`, which every policy shares.
 * The service is imported when first asked: it pulls in axios and Quasar, which
 * need `window`, and several of these modules are also read by plain node tests.
 */
export function createHealthSetting(apply: (info: HealthInfo) => void) {
    let fresh = false;
    const loader = createSettingLoader<HealthInfo>({
        fetch: async () => {
            const health = await import('src/services/api/healthApiService');
            if (fresh) health.invalidateHealthInfo();
            fresh = false;
            return await new health.default().getInfoAsync();
        },
        apply,
    });

    return {
        loaded: loader.loaded,
        load: loader.load,
        refresh: (): Promise<void> => {
            fresh = true;
            return loader.refresh();
        },
    };
}
