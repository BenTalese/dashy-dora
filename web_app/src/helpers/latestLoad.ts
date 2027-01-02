import { readonly, ref } from 'vue';

/**
 * One cached collection (R-016, R-062, R-101): loaded once, shared by
 * concurrent callers, and written only by an answer that is still current.
 *
 * An answer is out of date when a newer request has started, or when a local
 * write began or finished after it was asked for. A superseded request waits
 * for the newer one; one overtaken by a write asks again.
 *
 * Call `noteWrite` just before sending a write and again once it has settled.
 * Don't `await` a refresh between the two.
 */
export function createLatestLoad<T>(fetch: () => Promise<T>, apply: (value: T) => void) {
    /** True once an answer has been applied; stays true while stale. */
    const loaded = ref(false);
    let stale = false;
    let newest = 0;
    let writes = 0;
    let inflight: Promise<void> | null = null;

    async function run(request: number): Promise<void> {
        for (;;) {
            const writesBefore = writes;
            let value: T;
            try {
                value = await fetch();
            } catch (err) {
                if (request !== newest) return;
                throw err;
            }
            if (request !== newest) return;
            if (writesBefore !== writes) continue;
            apply(value);
            loaded.value = true;
            stale = false;
            return;
        }
    }

    async function settledAsync(): Promise<void> {
        while (inflight) await inflight;
    }

    /** Ask again now, whatever is cached. */
    function refreshAsync(): Promise<void> {
        const request = ++newest;
        const current = run(request).finally(() => {
            if (inflight === current) inflight = null;
        });
        inflight = current;
        return settledAsync();
    }

    /** Ask only when nothing is cached or the cache is stale. */
    function ensureLoadedAsync(): Promise<void> {
        if (loaded.value && !stale) return Promise.resolve();
        return inflight ? settledAsync() : refreshAsync();
    }

    function noteWrite(): void {
        writes += 1;
    }

    /** What is cached no longer matches the server. */
    function invalidate(): void {
        writes += 1;
        stale = true;
    }

    /** Ask again after a write that worked. If that fails the write still
     *  stands, and the next `ensureLoadedAsync` asks again. */
    async function refreshAfterWriteAsync(): Promise<void> {
        invalidate();
        await refreshAsync().catch(() => undefined);
    }

    /** Take an answer the caller already has, such as the one a save returned. */
    function accept(value: T): void {
        newest += 1;
        inflight = null;
        apply(value);
        loaded.value = true;
        stale = false;
    }

    /** Forget everything, including an answer still on its way (sign-out). */
    function reset(): void {
        newest += 1;
        inflight = null;
        loaded.value = false;
        stale = false;
    }

    return {
        loaded: readonly(loaded),
        refreshAsync,
        ensureLoadedAsync,
        refreshAfterWriteAsync,
        accept,
        noteWrite,
        invalidate,
        reset,
    };
}

/**
 * The same rule for re-reading one row: the read that started last wins.
 * `begin` starts a read and returns whether it is still the newest.
 */
export function createRowReads() {
    const newest = new Map<string, number>();

    function begin(id: string): () => boolean {
        const mine = (newest.get(id) ?? 0) + 1;
        newest.set(id, mine);
        return () => newest.get(id) === mine;
    }

    return { begin };
}

/** Runs jobs one at a time, in the order they were asked for. */
export function createQueue() {
    let last: Promise<unknown> = Promise.resolve();

    return <T>(job: () => Promise<T>): Promise<T> => {
        const run = last.then(job);
        last = run.catch(() => undefined);
        return run;
    };
}
