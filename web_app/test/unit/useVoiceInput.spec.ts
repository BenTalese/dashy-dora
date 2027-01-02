// @vitest-environment jsdom
// Hands-free listening (M45 in the 2027-01-02 code review): the browser ends a
// session after silence, and that must not switch it off.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createApp, defineComponent, h } from 'vue';

vi.mock('src/composables/useMoney', () => ({ currentLocale: () => 'en-AU' }));

let starts = 0;
let recogniser: { onend: () => void; onerror: (e: { error: string }) => void };

class StandInRecogniser {
    onend = () => undefined;
    onerror = () => undefined;
    constructor() { recogniser = this as never; }
    start() { starts++; }
    stop() { /* the browser answers with onend */ }
}

async function listen() {
    const { useVoiceInput } = await import('src/composables/useVoiceInput');
    let voice!: ReturnType<typeof useVoiceInput>;
    const app = createApp(defineComponent({
        setup() { voice = useVoiceInput({ continuous: true }); return () => h('div'); },
    }));
    app.mount(document.createElement('div'));
    voice.start();
    return voice;
}

describe('useVoiceInput, hands-free', () => {
    beforeEach(() => {
        vi.useFakeTimers();
        starts = 0;
        (window as unknown as Record<string, unknown>).SpeechRecognition = StandInRecogniser;
    });
    afterEach(() => vi.useRealTimers());

    it('keeps listening through silence until it is turned off', async () => {
        const voice = await listen();
        for (let i = 0; i < 20; i++) {
            vi.advanceTimersByTime(7000);
            recogniser.onerror({ error: 'no-speech' });
            recogniser.onend();
        }
        expect(starts).toBe(21);
        expect(voice.listening.value).toBe(true);
        expect(voice.error.value).toBeNull();

        voice.stop();
        recogniser.onend();
        vi.advanceTimersByTime(60_000);
        expect(starts).toBe(21);
        expect(voice.listening.value).toBe(false);
    });

    it('stops when the mic is blocked', async () => {
        const voice = await listen();
        recogniser.onerror({ error: 'not-allowed' });
        recogniser.onend();
        vi.advanceTimersByTime(60_000);
        expect(starts).toBe(1);
        expect(voice.listening.value).toBe(false);
        expect(voice.error.value).toBe('not-allowed');
    });

    it('backs off and gives up when every session fails at once', async () => {
        const voice = await listen();
        for (let i = 0; i < 20; i++) {
            recogniser.onerror({ error: 'network' });
            recogniser.onend();
            vi.advanceTimersByTime(10_000);
        }
        // The first try, then four retries.
        expect(starts).toBe(5);
        expect(voice.listening.value).toBe(false);
        expect(voice.error.value).toBe('network');
    });
});
