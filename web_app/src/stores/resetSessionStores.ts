import { useAlertPrefsStore } from 'src/stores/alertPrefsStore';
import { useAlertStore } from 'src/stores/alertStore';
import { useAppSettingsStore } from 'src/stores/appSettingsStore';
import { useLocationStore } from 'src/stores/locationStore';
import { useMealPlanStore } from 'src/stores/mealPlanStore';
import { useMealPlanTemplateSetStore } from 'src/stores/mealPlanTemplateSetStore';
import { useMealPlanTemplateStore } from 'src/stores/mealPlanTemplateStore';
import { useMealSlotStore } from 'src/stores/mealSlotStore';
import { useNutritionMatchingStore } from 'src/stores/nutritionMatchingStore';
import { useProductStore } from 'src/stores/productStore';
import { useRecipeStore } from 'src/stores/recipeStore';
import { useRecipeVocabStore } from 'src/stores/recipeVocabStore';
import { useShoppingListStore } from 'src/stores/shoppingListStore';
import { useStockGroupStore } from 'src/stores/stockGroupStore';
import { useStockItemStore } from 'src/stores/stockItemStore';
import { useStockLevelStore } from 'src/stores/stockLevelStore';
import { useStoresStore } from 'src/stores/storesStore';
import { useSuggestionStore } from 'src/stores/suggestionStore';
import { useUnlinkedIngredientsStore } from 'src/stores/unlinkedIngredientsStore';

/** Empty every store but the auth one at sign-out, dropping answers still on
 *  their way. `resetSessionStores.spec.ts` fails when a new store isn't here.
 *
 *  Called by name inside the function: several of these import the auth store,
 *  so they may not be initialised yet when this module is. */
export function resetSessionStores(): void {
    useAlertPrefsStore().reset();
    useAlertStore().reset();
    useAppSettingsStore().reset();
    useLocationStore().reset();
    useMealPlanStore().reset();
    useMealPlanTemplateSetStore().reset();
    useMealPlanTemplateStore().reset();
    useMealSlotStore().reset();
    useNutritionMatchingStore().reset();
    useProductStore().reset();
    useRecipeStore().reset();
    useRecipeVocabStore().reset();
    useShoppingListStore().reset();
    useStockGroupStore().reset();
    useStockItemStore().reset();
    useStockLevelStore().reset();
    useStoresStore().reset();
    useSuggestionStore().reset();
    useUnlinkedIngredientsStore().reset();
}
