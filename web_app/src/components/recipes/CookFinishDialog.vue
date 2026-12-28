<template>
    <!-- Cook mode's finish flow (FU-942, split out of `RecipeCookMode.vue`).
         The page opens it through `show()` — which builds the rows from the
         recipe and this cook's swaps at that moment — and leaves cook mode on
         `finished`.

         Owner feedback 2026-09-01: *"The finished cooking
         modal looks genuinely terrible."*

         It was a `q-list` of rows each stacking four things vertically — a
         name, a coloured level chip, a three-way segmented control, and
         then a full-width "Override to a specific level" select beside a
         labelled cart button. Two controls said the same thing in
         different vocabularies (an *action* — down one / out / unchanged —
         and a *destination* level), and the chip was a third reading of
         the same fact.

         So the row is the destination and nothing else: the household's
         stock levels as one segmented control per ingredient, with the
         item's **current** level preselected. Leaving a row alone is
         therefore "unchanged" — which is what actually happens most cooks,
         and the old default of "down one" quietly wrote a level change to
         every ingredient of every recipe you finished. The dot goes with
         the chip and the select: the selected segment already *is* the
         level indicator, and a dot beside it would be the same fact twice
         (owner's call). Name, states and cart sit on one line.

         Owner feedback 2026-09-03: *"The level picker looks horrible,
         let's move to showing the stock level picker from the overview
         rows. Would look better and consistent."* The segmented control
         was a *second vocabulary* for a question the app already asks one
         way everywhere else — the coloured square + level menu on a stock
         row. It also scaled badly: a household with five levels put five
         labelled segments on every ingredient line. Same control now,
         extracted as `StockLevelPicker`. The level *name* the segments
         used to print comes back as the row's own caption, because a
         colour alone is not a legible answer in a list you read top to
         bottom. -->
    <BaseDialog v-model="open" title="Finished cooking?" closable card-style="min-width: 360px; max-width: 720px">
        <q-card-section v-if="finishRows.length === 0" class="dora-text-muted">
            This recipe has no ingredients to adjust.
        </q-card-section>
        <q-card-section v-else class="q-pt-none">
            <div class="text-body2 q-mb-sm">
                Update stock levels of the ingredients you used.
            </div>
            <StockLevelRows :rows="finishRows" @select="select">
                <!-- Owner feedback 2026-09-03: the shared `AddToListButton` is
                     the sanctioned path. It resolves the target (prompting on
                     2+ drafts), shows on-list state, and toggles back off. -->
                <template #action="{ row }">
                    <AddToListButton variant="row" :stock-item-id="row.stockItemId" />
                </template>
            </StockLevelRows>
        </q-card-section>
        <!-- The meal count only exists in a batch-cooking household
             (FU-615 — `batch_features_enabled`). In a "fresh" household
             there is no pool to add to, so the field was asking a question
             with no consequence. Owner: *"fix the wording (I previously in
             some commit got it reworded from pool because I hated that
             wording)"* — so this says leftovers, and it is a stepper
             rather than a bare number field, which is the shape the rest
             of the app uses for a small count you nudge.

             Owner feedback 2026-09-03: *"could be styled consistently with
             how this sort of input is done in the meal planner"*. The
             meal-plan builder's servings control is the compact inline
             shape; this was a bordered 44px pill, which is the right
             weight for cook mode's header (wet hands, mid-cook) but not
             for a settled row inside a dialog. Both are now the shared
             `NumberStepper` and differ only by which shape they ask for. -->
        <q-card-section v-if="batchEnabled" class="q-pt-md">
            <div class="finish-meals">
                <div class="finish-meals__copy">
                    <div class="text-body2">Extra servings for later</div>
                    <div class="text-caption dora-text-muted">
                        Leave at 0 if you ate the lot.
                    </div>
                </div>
                <NumberStepper
                    v-model="finishMealsCooked"
                    :min="0"
                    decrement-label="One fewer serving"
                    increment-label="One more serving"
                >
                    <BaseTooltip>Servings kept for later</BaseTooltip>
                </NumberStepper>
            </div>
        </q-card-section>
        <template #actions>
            <BaseButton variant="ghost" label="Cancel" @click="open = false" />
            <BaseButton variant="primary" label="Done" :loading="finishing" @click="confirmFinish" />
        </template>
    </BaseDialog>
</template>

<script lang="ts" setup>
    import { useQuasar } from 'quasar';
    import { ref } from 'vue';

    import AddToListButton from 'src/components/AddToListButton.vue';
    import BaseButton from 'src/components/BaseButton.vue';
    import BaseDialog from 'src/components/BaseDialog.vue';
    import BaseTooltip from 'src/components/BaseTooltip.vue';
    import NumberStepper from 'src/components/NumberStepper.vue';
    import type { SessionSwap } from 'src/components/recipes/CookIngredientsPanel.vue';
    import StockLevelRows from 'src/components/stock/StockLevelRows.vue';
    import { useCookingPolicy } from 'src/composables/useCookingPolicy';
    import { useStockLevelRows } from 'src/composables/useStockLevelRows';
    import type { Recipe } from 'src/models/recipe';
    import RecipeApiService from 'src/services/api/recipeApiService';
    import { isAlreadyNotified, toastCaption } from 'src/services/errorHandling/apiErrorHandler';
    import { useRecipeStore } from 'src/stores/recipeStore';
    import { ICONS } from 'src/style/icons';

    const props = defineProps<{
        recipe: Recipe | null;
        /** This cook's substitutions (keyed by the original stock item). */
        swaps: Map<string, SessionSwap>;
    }>();

    const emit = defineEmits<{
        /** The cook was recorded; the page leaves cook mode. */
        (e: 'finished'): void;
    }>();

    const open = defineModel<boolean>({ default: false });

    const $q = useQuasar();
    const recipeStore = useRecipeStore();
    const recipeApiService = new RecipeApiService();
    const { batchEnabled } = useCookingPolicy();

    // ── Finish flow ──────────────────────────────────────────────────────
    // Owner feedback 2026-09-01 — a row is now just "which level is this at
    // now?", with the item's current level preselected. The old shape carried
    // an *action* (`down_one` / `out` / `unchanged`) **and** a destination
    // override select **and** a colour chip: three vocabularies for one fact,
    // which is what made the modal read as packed. Selecting the level the
    // item is already on is the no-op, so "unchanged" needs no option of its
    // own — and it is the default, where the old flow defaulted to writing a
    // level drop onto every ingredient of every recipe you finished.
    const finishing = ref(false);
    const finishMealsCooked = ref<number>(0);
    const { rows: finishRows, setRows, select, applyAsync } = useStockLevelRows();

    function buildFinishRows() {
        // finish ranges over every ingredient on the recipe,
        // applying any session swaps. The user no longer ticks ingredients
        // mid-cook; cooking the recipe implies using all of them.
        //
        // IMPL_PLAN_RECIPE_IMPORTER §Chunk 4 — unlinked ingredients
        // (stock_item_id === null) can't participate in the finish flow
        // (no stock item to decrement). They're skipped here; the cook
        // still succeeds for the linked ingredients.
        setRows((props.recipe?.ingredients ?? []).flatMap((ing) => {
            if (ing.stock_item_id === null) return [];
            // After a session swap the level we touch is the substitute's.
            const swap = props.swaps.get(ing.stock_item_id);
            return [{
                stockItemId: swap?.substituteId ?? ing.stock_item_id,
                fallbackName: swap?.substituteName ?? ing.stock_item_name ?? ing.raw_text ?? '',
            }];
        }));
    }

    /** Open the dialog on rows built from the recipe and swaps as they are
     *  now. Rebuilt on every call, so a second "finish" starts fresh. */
    function show() {
        buildFinishRows();
        open.value = true;
    }

    async function confirmFinish() {
        finishing.value = true;
        try {
            // Tag each finish-driven level change as a `cook` consumption so
            // the server persists a ConsumptionEvent (the depletion leg of the
            // loop). It only records one when the level actually drops, and a
            // row left on its level isn't written at all.
            const recipeId = props.recipe?.recipe_id;
            await applyAsync({
                consumption_source: 'cook',
                ...(recipeId ? { consumption_recipe_id: recipeId } : {}),
            });

            let mealsCooked = 0;
            const recipe = props.recipe;
            if (recipe) {
                mealsCooked = Math.max(0, Math.floor(finishMealsCooked.value || 0));
                // The POST alone, not `recipeStore.cookAsync`: that one also
                // refetches the recipe, and a failed refetch after a landed
                // POST would leave the dialog open for a retry that counts
                // the cook twice. Only the POST failing keeps it open; the
                // cookbook list is marked stale and refetches on next visit.
                let cooked: { available_meals: number };
                try {
                    cooked = await recipeApiService.cookAsync(recipe.recipe_id, mealsCooked);
                } catch (err) {
                    if (!isAlreadyNotified(err)) {
                        $q.notify({
                            type: 'negative',
                            message: "Couldn't record this cook.",
                            caption: toastCaption(err) || 'Try again in a moment.',
                        });
                    }
                    return;
                }
                recipeStore.setAvailableMeals(recipe.recipe_id, cooked.available_meals);
                recipeStore.invalidateRecipes();
            }

            // Celebration. Copy reads off `meals_cooked` per L337 / DEC-5.
            $q.notify({
                type: 'positive',
                timeout: 4000,
                // A fresh household never sets aside meals, so "all eaten" only
                // makes sense where saving some was an option.
                message: !batchEnabled.value
                    ? 'Enjoy your meal.'
                    : mealsCooked === 0
                        ? 'All eaten. Hope it was good.'
                        : `You saved ${mealsCooked} meal${mealsCooked === 1 ? '' : 's'}.`,
                icon: ICONS.check_circle,
            });
            open.value = false;
            emit('finished');
        } finally {
            finishing.value = false;
        }
    }

    defineExpose({ show });
</script>

<style scoped lang="scss">
    .finish-meals {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: var(--space-4);
        flex-wrap: wrap;
    }
</style>
