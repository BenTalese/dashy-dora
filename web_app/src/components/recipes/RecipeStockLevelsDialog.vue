<template>
    <!-- Set the stock level of a recipe's ingredients without leaving the
         recipe, or entering cook mode. Opened from the button beside the
         ingredient list's pencil. -->
    <BaseDialog
        v-model="open"
        title="Stock levels"
        closable
        card-style="min-width: 0; width: min(560px, 92vw)"
    >
        <q-card-section v-if="rows.length === 0" class="dora-text-muted">
            None of these ingredients are linked to your pantry yet.
        </q-card-section>
        <q-card-section v-else>
            <StockLevelRows :rows="rows" @select="select" />
            <div v-if="unlinkedCount > 0" class="text-caption dora-text-muted q-mt-sm">
                {{ unlinkedCount }} free text
                ingredient{{ unlinkedCount === 1 ? ' has' : 's have' }} no stock level.
            </div>
        </q-card-section>
        <template #actions>
            <BaseButton variant="ghost" label="Cancel" @click="open = false" />
            <BaseButton
                variant="primary"
                label="Save"
                :loading="saving"
                :disable="!hasChanges"
                @click="onSave"
            />
        </template>
    </BaseDialog>
</template>

<script setup lang="ts">
    import { computed, ref, watch } from 'vue';

    import BaseButton from 'src/components/BaseButton.vue';
    import BaseDialog from 'src/components/BaseDialog.vue';
    import StockLevelRows from 'src/components/stock/StockLevelRows.vue';
    import { useRecipeDetail } from 'src/composables/useRecipeDetail';
    import { useStockLevelRows } from 'src/composables/useStockLevelRows';

    const open = defineModel<boolean>({ default: false });

    const { form, ingredientLabel, refreshPantryFacts } = useRecipeDetail();
    const { rows, setRows, select, applyAsync } = useStockLevelRows();

    const saving = ref(false);
    const unlinkedCount = computed(() => form.ingredients.filter((i) => !i.stock_item_id).length);
    const hasChanges = computed(() =>
        rows.value.some((r) => r.selectedLevelId && r.selectedLevelId !== r.currentLevelId));

    // Built on open, so it starts from the levels as they are now.
    watch(open, (isOpen) => {
        if (!isOpen) return;
        setRows(form.ingredients.flatMap((i) => (i.stock_item_id
            ? [{ stockItemId: i.stock_item_id, fallbackName: ingredientLabel(i) }]
            : [])));
    });

    async function onSave() {
        saving.value = true;
        try {
            const { changed, failed } = await applyAsync();
            if (changed > 0) void refreshPantryFacts();
            if (failed === 0) open.value = false;
        } finally {
            saving.value = false;
        }
    }
</script>
