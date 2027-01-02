import { acceptHMRUpdate, defineStore } from 'pinia';
import { nameCollator } from 'src/composables/useMoney';
import { createLatestLoad, createRowReads } from 'src/helpers/latestLoad';
import type { Recipe, RecipeCollection } from 'src/models/recipe';
import type { CreateRecipeCommand, UpdateRecipeCommand } from 'src/services/api/recipeApiService';
import RecipeApiService from 'src/services/api/recipeApiService';
import type {
    CreateRecipeCollectionCommand,
    UpdateRecipeCollectionCommand
} from 'src/services/api/recipeCollectionApiService';
import RecipeCollectionApiService from 'src/services/api/recipeCollectionApiService';
import type { Ref } from 'vue';
import { usePlannedDemand } from 'src/composables/usePlannedDemand';
import { computed, readonly, ref } from 'vue';

const recipeApiService = new RecipeApiService();
const recipeCollectionApiService = new RecipeCollectionApiService();

export const useRecipeStore = defineStore('recipe', () => {
    const recipes: Ref<Recipe[]> = ref([]);
    const recipeCollections: Ref<RecipeCollection[]> = ref([]);

    // Locale-aware collation from the locale authority (finalisation 20-R7).

    const collator = { compare: (a: string, b: string) => nameCollator().compare(a, b) };

    /** Pages until exhausted — the cookbook does its filtering, searching
     *  and sorting over this collection, so a single 50-row page made
     *  every recipe past the first page invisible on the overview. */
    const recipeList = createLatestLoad(
        () => recipeApiService.getAllPagesAsync(),
        (items) => { recipes.value = [...items].sort((a, b) => collator.compare(a.name, b.name)); },
    );
    const collectionList = createLatestLoad(
        () => recipeCollectionApiService.getAllPagesAsync(),
        (items) => { recipeCollections.value = [...items].sort((a, b) => collator.compare(a.name, b.name)); },
    );
    const recipeReads = createRowReads();

    /** An explicit refetch (post-mutation, pull-to-refresh). */
    const getRecipesAsync = recipeList.refreshAsync;
    const getRecipeCollectionsAsync = collectionList.refreshAsync;

    /** R-016: lazy hydration, for when a page needs the collection populated
     *  but doesn't care about a forced refresh. */
    const ensureLoadedAsync = recipeList.ensureLoadedAsync;
    const ensureCollectionsLoadedAsync = collectionList.ensureLoadedAsync;

    /** Send a recipe write. A list read before it can't replace its result. */
    const writeRecipeAsync = async <T>(send: () => Promise<T>): Promise<T> => {
        recipeList.noteWrite();
        try {
            return await send();
        } finally {
            recipeList.noteWrite();
        }
    };

    /** Mark the collection as no longer matching the server, so the next
     *  `ensureLoadedAsync` refetches instead of returning the cached list.
     *
     *  A recipe DTO is not just the recipe: it carries a whole layer of facts
     *  derived from the pantry — `cookable`, `missing_count`,
     *  `expiring_ingredient_count`, the Zero-Input hint, and in complex
     *  nutrition mode the entire rollup behind `kcal_per_serving` and the
     *  front-of-pack rating. Every one of those moves when a stock item does,
     *  and none of them is visible in a diff of the recipe itself. Before
     *  this, `ensureLoadedAsync` was a permanent cache for the session: link a
     *  food to a stock item, walk to the cookbook, and the cards rendered the
     *  payload fetched before the edit — no rating, no kcal, and the
     *  thresholds filtering on figures that were no longer true. */
    // Every caller that drops the recipe list has just changed a pool, a cook
    // or the stock a recipe reads; planned demand nets the pool against the
    // plan, so it goes stale with it (FU-851).
    const invalidateRecipes = (): void => {
        recipeList.invalidate();
        usePlannedDemand().invalidate();
    };

    const createRecipeAsync = async (command: CreateRecipeCommand): Promise<Recipe> => {
        const entity = await writeRecipeAsync(() => recipeApiService.createAsync(command));
        recipes.value.push(entity);
        recipes.value.sort((a, b) => collator.compare(a.name, b.name));
        // callers (RecipeEditDialog) navigate to the new detail
        // page after create, so we hand back the entity we just resolved.
        return entity;
    };

    const updateRecipeAsync = async (command: UpdateRecipeCommand) => {
        await writeRecipeAsync(() => recipeApiService.updateAsync(command));
        const isNewest = recipeReads.begin(command.recipe_id);
        let updated: Recipe;
        try {
            updated = await recipeApiService.getAsync(command.recipe_id);
        } catch {
            // Saved, just not read back: the next use of the list fetches it.
            const row = recipes.value.find((r) => r.recipe_id === command.recipe_id);
            if (row && command.name !== undefined) row.name = command.name;
            if (row && command.is_favourite !== undefined) row.is_favourite = command.is_favourite;
            recipeList.invalidate();
            return;
        }
        if (!isNewest()) return;
        const idx = recipes.value.findIndex((r) => r.recipe_id === command.recipe_id);
        if (idx >= 0) {
            recipes.value[idx] = updated;
        } else {
            recipes.value.push(updated);
        }
        // A rename moves the row; consumers that read store order (the
        // planner's entry menu, Dora's chat) expect it kept sorted.
        recipes.value.sort((a, b) => collator.compare(a.name, b.name));
    };

    const deleteRecipeAsync = async (recipeId: string) => {
        await writeRecipeAsync(() => recipeApiService.deleteAsync(recipeId));
        recipes.value = recipes.value.filter((r) => r.recipe_id !== recipeId);
    };

    const toggleFavouriteAsync = async (recipe: Recipe) =>
        updateRecipeAsync({ recipe_id: recipe.recipe_id, is_favourite: !recipe.is_favourite });

    /** Patch one row's prepared-meal pool from a response that already
     *  carries it (cook mode's POST), so surfaces reading the list don't
     *  show the old count until the next refetch. */
    const setAvailableMeals = (recipeId: string, availableMeals: number) => {
        recipeList.noteWrite();
        const idx = recipes.value.findIndex((r) => r.recipe_id === recipeId);
        if (idx >= 0) recipes.value[idx] = { ...recipes.value[idx]!, available_meals: availableMeals };
    };

    const adjustMealsAsync = async (recipeId: string, delta: number) => {
        const { available_meals } = await writeRecipeAsync(() => recipeApiService.adjustMealsAsync(recipeId, delta));
        usePlannedDemand().invalidate();
        setAvailableMeals(recipeId, available_meals);
    };

    const createRecipeCollectionAsync = async (command: CreateRecipeCollectionCommand) => {
        await recipeCollectionApiService.createAsync(command);
        await collectionList.refreshAfterWriteAsync();
    };

    const updateRecipeCollectionAsync = async (command: UpdateRecipeCollectionCommand) => {
        await recipeCollectionApiService.updateAsync(command);
        await collectionList.refreshAfterWriteAsync();
    };

    const deleteRecipeCollectionAsync = async (recipeCollectionId: string) => {
        await recipeCollectionApiService.deleteAsync(recipeCollectionId);
        collectionList.noteWrite();
        recipeCollections.value = recipeCollections.value.filter(
            (c) => c.recipe_collection_id !== recipeCollectionId
        );
    };

    /** Drop everything at sign-out. */
    const reset = (): void => {
        recipeList.reset();
        collectionList.reset();
        recipes.value = [];
        recipeCollections.value = [];
    };

    const collectionOptions = computed(() =>
        recipeCollections.value.map((c) => ({ label: c.name, value: c.recipe_collection_id })));

    return {
        // Exposed as a plain ref (not readonly): consumers pass recipes into
        // display components and filter helpers typed as mutable Recipe[].
        recipes,
        /** Lets a consumer tell "still loading" from "loaded and the id doesn't
         *  resolve" (FU-109). Stays true while stale: the list still renders. */
        recipesHydrated: recipeList.loaded,
        recipeCollections: readonly(recipeCollections),
        collectionOptions,
        getRecipesAsync,
        getRecipeCollectionsAsync,
        ensureLoadedAsync,
        ensureCollectionsLoadedAsync,
        invalidateRecipes,
        createRecipeAsync,
        updateRecipeAsync,
        deleteRecipeAsync,
        toggleFavouriteAsync,
        setAvailableMeals,
        adjustMealsAsync,
        createRecipeCollectionAsync,
        updateRecipeCollectionAsync,
        deleteRecipeCollectionAsync,
        reset,
    };
});

if (import.meta.hot) {
    import.meta.hot.accept(acceptHMRUpdate(useRecipeStore, import.meta.hot));
}
