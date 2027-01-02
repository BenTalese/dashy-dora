import { acceptHMRUpdate, defineStore } from 'pinia';
import { createLatestLoad } from 'src/helpers/latestLoad';
import type {
    MealPlan, MealPlanIngredients, MealPlanSuggestion,
} from 'src/models/mealPlan';
import MealPlanApiService, {
    type CreateMealPlanCommand,
    type UpdateMealPlanCommand,
} from 'src/services/api/mealPlanApiService';
import type { Ref } from 'vue';
import { ref } from 'vue';
import { usePlannedDemand } from 'src/composables/usePlannedDemand';

const api = new MealPlanApiService();

export const useMealPlanStore = defineStore('mealPlan', () => {
    const mealPlans: Ref<MealPlan[]> = ref([]);
    // Household "today" (ISO) in the install's timezone — server-owned (C-2.K).
    const today: Ref<string | null> = ref(null);

    const list = createLatestLoad(() => api.getAllPagesAsync(), (plans) => { mealPlans.value = plans; });
    const getMealPlansAsync = list.refreshAsync;

    // Planned demand is derived from the plan, so every plan write drops it,
    // whichever surface made the write (FU-851).
    const createMealPlanAsync = async (command: CreateMealPlanCommand) => {
        await api.createAsync(command);
        usePlannedDemand().invalidate();
        await list.refreshAfterWriteAsync();
    };

    const updateMealPlanAsync = async (command: UpdateMealPlanCommand) => {
        await api.updateAsync(command);
        usePlannedDemand().invalidate();
        await list.refreshAfterWriteAsync();
    };

    const deleteMealPlanAsync = async (id: string) => {
        await api.deleteAsync(id);
        usePlannedDemand().invalidate();
        list.noteWrite();
        mealPlans.value = mealPlans.value.filter((p) => p.meal_plan_id !== id);
    };

    const getIngredientsForPlanAsync = async (id: string): Promise<MealPlanIngredients> =>
        await api.getIngredientsAsync(id);

    /** BRIEF_MEAL_PLANNER_RAIL_AND_SHELL §4.4 — the rail's ranked suggestions
     *  for one week. Deliberately NOT cached in the store: the ranking is only
     *  valid for the week it was asked about (it excludes what's already
     *  planned there), so the caller owns the week-scoped cache and the store
     *  stays a pass-through. */
    const getWeekSuggestionsAsync = async (
        weekStart: string,
    ): Promise<MealPlanSuggestion[]> =>
        (await api.getWeekSuggestionsAsync(weekStart)).suggestions;

    const getTodayAsync = async () => {
        today.value = await api.getTodayAsync();
    };

    /** Drop everything at sign-out. */
    const reset = (): void => {
        list.reset();
        mealPlans.value = [];
        today.value = null;
    };

    return {
        mealPlans,
        today,
        getMealPlansAsync,
        createMealPlanAsync,
        updateMealPlanAsync,
        deleteMealPlanAsync,
        getIngredientsForPlanAsync,
        getWeekSuggestionsAsync,
        getTodayAsync,
        reset,
    };
});

if (import.meta.hot) {
    import.meta.hot.accept(acceptHMRUpdate(useMealPlanStore, import.meta.hot));
}
