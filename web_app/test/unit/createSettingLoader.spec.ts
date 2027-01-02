import { describe, expect, it, vi } from 'vitest';

import { createSettingLoader } from 'src/composables/createSettingLoader';

describe('createSettingLoader', () => {
    it('asks once while it works, and again on the next use after a failure', async () => {
        const apply = vi.fn();
        const fetch = vi.fn().mockRejectedValueOnce(new Error('502')).mockResolvedValue('AUD');
        const setting = createSettingLoader({ fetch, apply });

        await setting.load();
        expect(apply).not.toHaveBeenCalled();
        await setting.load();
        await setting.load();

        expect(fetch).toHaveBeenCalledTimes(2);
        expect(apply).toHaveBeenCalledTimes(1);
    });

    it('ignores an older answer that lands after a refresh', async () => {
        let answerOld!: (value: string) => void;
        const applied: string[] = [];
        const fetch = vi.fn()
            .mockReturnValueOnce(new Promise<string>((resolve) => { answerOld = resolve; }))
            .mockResolvedValueOnce('new');
        const setting = createSettingLoader({ fetch, apply: (value: string) => applied.push(value) });

        const old = setting.load();
        await setting.refresh();
        answerOld('old');
        await old;

        expect(applied).toEqual(['new']);
    });
});
