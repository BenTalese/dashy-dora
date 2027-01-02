// @vitest-environment jsdom
/** An emptied servings box used to commit 0, which took the meal off the plan. */
import { mount } from '@vue/test-utils';
import { Quasar } from 'quasar';
import { describe, expect, it } from 'vitest';

import NumberStepper from 'src/components/NumberStepper.vue';

async function typeAndBlur(text: string) {
    const w = mount(NumberStepper, {
        props: { modelValue: 4, min: 0, editable: true },
        global: { plugins: [Quasar], stubs: { BaseButton: true, 'q-icon': true } },
    });
    const input = w.find('input');
    input.element.value = text;
    await input.trigger('blur');
    return { shown: input.element.value, emitted: w.emitted('update:modelValue') };
}

describe('NumberStepper typed values', () => {
    it('treats an emptied box as no change', async () => {
        expect(await typeAndBlur('')).toEqual({ shown: '4', emitted: undefined });
    });

    it('still commits a typed 0', async () => {
        expect(await typeAndBlur('0')).toEqual({ shown: '0', emitted: [[0]] });
    });
});
