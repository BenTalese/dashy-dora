// @vitest-environment jsdom
/**
 * A planner action that fails says so in a toast. An error that escapes the
 * handler replaces the whole page with the error screen, and a reviewed week
 * goes with it.
 */
import { mount } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import type * as Quasar from 'quasar';
import type * as HttpClientModule from 'src/services/api/axiosHttpClient';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { defineComponent, h } from 'vue';

const notify = vi.hoisted(() => vi.fn());
vi.mock('quasar', async (original) => ({
    ...(await original<typeof Quasar>()),
    useQuasar: () => ({ notify, screen: { lt: { md: false } } }),
}));
vi.mock('vue-router', () => ({
    useRoute: () => ({ query: {} }),
    useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));
// The page's first load is not under test: no request ever leaves or answers.
vi.mock('src/services/api/axiosHttpClient', async (original) => {
    const pending = () => new Promise(() => undefined);
    return {
        ...(await original<typeof HttpClientModule>()),
        default: class {
            get = pending;
            post = pending;
            patch = pending;
            delete = pending;
        },
    };
});
vi.mock('src/composables/useConfirm', () => ({
    useConfirm: () => ({ confirm: () => Promise.resolve(true) }),
}));

import MealPlanLighterDialog from 'src/components/MealPlanLighterDialog.vue';
import { useMealPlanner } from 'src/composables/useMealPlanner';
import { localTodayIso, mondayOf } from 'src/helpers/weekDates';
import type { MealPlan, MealPlanEntry } from 'src/models/mealPlan';
import { NormalisedApiError } from 'src/services/api/axiosHttpClient';
import type MealPlanApiService from 'src/services/api/mealPlanApiService';
import { useMealPlanStore } from 'src/stores/mealPlanStore';
import { useMealPlanTemplateStore } from 'src/stores/mealPlanTemplateStore';

const conflict = new NormalisedApiError({
    status: 409, code: 'conflict', message: 'Changed elsewhere.', details: null,
    correlationId: '', isNetworkError: false, method: 'POST', url: '/meal-plans',
});

function planner() {
    let api!: ReturnType<typeof useMealPlanner>;
    mount(defineComponent({
        setup() {
            api = useMealPlanner();
            return () => h('div');
        },
    }));
    return api;
}

const lastToast = () => notify.mock.lastCall?.[0] as { type: string; message: string };

describe('failed planner actions', () => {
    beforeEach(() => {
        notify.mockClear();
        setActivePinia(createPinia());
    });

    it('saving a built week reports the failure and returns false', async () => {
        vi.spyOn(useMealPlanStore(), 'createMealPlanAsync').mockRejectedValue(conflict);
        const saved = await planner().builderBuildPlan([
            { recipe_id: 'r', scheduled_for: localTodayIso(), servings: 2, slot: 'Dinner' },
        ]);
        expect(saved).toBe(false);
        expect(lastToast()).toMatchObject({ type: 'negative', message: 'Could not update the plan.' });
    });

    it('clearing the week reports the failure', async () => {
        const store = useMealPlanStore();
        store.mealPlans = [
            { meal_plan_id: 'p', start_date: mondayOf(localTodayIso()), entries: [] } as unknown as MealPlan,
        ];
        vi.spyOn(store, 'deleteMealPlanAsync').mockRejectedValue(conflict);
        await planner().confirmClearWeek();
        expect(lastToast()).toMatchObject({ type: 'negative', message: 'Could not clear the week.' });
    });

    it('a template library that cannot load reports the failure and returns false', async () => {
        vi.spyOn(useMealPlanTemplateStore(), 'getTemplatesAsync').mockRejectedValue(conflict);
        expect(await planner().loadRecurringSources()).toBe(false);
        expect(lastToast()).toMatchObject({ type: 'negative', message: 'Could not load your templates.' });
    });

    it('a refused lighter swap reports the failure and keeps the dialog open', async () => {
        const w = mount(MealPlanLighterDialog, {
            props: {
                modelValue: false, mealPlanId: 'p',
                entry: { meal_plan_entry_id: 'e', recipe_id: 'r' } as MealPlanEntry,
            },
            global: { stubs: { BaseDialog: true } },
        });
        const vm = w.vm as unknown as {
            api: MealPlanApiService;
            onApply: (candidate: { to_recipe_id: string }) => Promise<void>;
        };
        vm.api.applySwapAsync = () => Promise.reject(conflict);
        await vm.onApply({ to_recipe_id: 'x' });
        expect(lastToast()).toMatchObject({ type: 'negative', message: 'Could not apply the swap.' });
        expect(w.emitted('update:modelValue')).toBeUndefined();
    });
});
