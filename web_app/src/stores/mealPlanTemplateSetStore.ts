import { acceptHMRUpdate, defineStore } from 'pinia';
import { createLatestLoad } from 'src/helpers/latestLoad';
import type { MealPlanTemplateSetSummary } from 'src/models/mealPlanTemplateSet';
import MealPlanTemplateSetApiService, {
    type CreateMealPlanTemplateSetCommand,
    type UpdateMealPlanTemplateSetCommand,
} from 'src/services/api/mealPlanTemplateSetApiService';
import type { Ref } from 'vue';
import { ref } from 'vue';

const api = new MealPlanTemplateSetApiService();

export const useMealPlanTemplateSetStore = defineStore('mealPlanTemplateSet', () => {
    const sets: Ref<MealPlanTemplateSetSummary[]> = ref([]);

    const list = createLatestLoad(() => api.getAllAsync(), (items) => { sets.value = items; });
    const getSetsAsync = list.refreshAsync;

    const createAsync = async (command: CreateMealPlanTemplateSetCommand) => {
        await api.createAsync(command);
        await list.refreshAfterWriteAsync();
    };

    const updateAsync = async (id: string, command: UpdateMealPlanTemplateSetCommand) => {
        await api.updateAsync(id, command);
        await list.refreshAfterWriteAsync();
    };

    const deleteAsync = async (id: string) => {
        await api.deleteAsync(id);
        await list.refreshAfterWriteAsync();
    };

    /** Drop everything at sign-out. */
    const reset = (): void => {
        list.reset();
        sets.value = [];
    };

    return { sets, getSetsAsync, createAsync, updateAsync, deleteAsync, reset };
});

if (import.meta.hot) {
    import.meta.hot.accept(acceptHMRUpdate(useMealPlanTemplateSetStore, import.meta.hot));
}
