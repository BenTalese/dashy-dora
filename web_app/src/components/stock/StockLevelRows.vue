<template>
    <!-- "What level is each of these at now?" as a list: the level swatch, the
         item, its level in words, and whatever the caller puts at the end of
         the row. Shared by cook mode's finish dialog and the recipe page's
         stock dialog. It never writes: both callers apply on confirm. -->
    <div class="stock-level-rows">
        <div v-for="row in rows" :key="row.stockItemId" class="stock-level-rows__row">
            <StockLevelPicker
                :level-id="row.selectedLevelId"
                :label="`Stock level for ${row.name}`"
                @select="emit('select', row.stockItemId, $event)"
            />
            <div class="stock-level-rows__name">
                <div>{{ row.name }}</div>
                <div class="stock-level-rows__level text-caption">
                    {{ levelNameFor(row.selectedLevelId) }}
                </div>
            </div>
            <slot name="action" :row="row" />
        </div>
    </div>
</template>

<script setup lang="ts">
    import StockLevelPicker from 'src/components/stock/StockLevelPicker.vue';
    import type { StockLevelRow } from 'src/composables/useStockLevelRows';
    import { useStockLevelStore } from 'src/stores/stockLevelStore';

    defineProps<{ rows: StockLevelRow[] }>();
    const emit = defineEmits<{
        (e: 'select', stockItemId: string, stockLevelId: string): void;
    }>();

    const stockLevelStore = useStockLevelStore();

    /** The picker is a colour swatch, and a colour on its own is not an answer
     *  in a list you read row by row, so the row says the word. */
    function levelNameFor(levelId: string | undefined): string {
        if (!levelId) return 'No level set';
        return stockLevelStore.levelById.get(levelId)?.name ?? '';
    }
</script>

<style scoped lang="scss">
    .stock-level-rows {
        max-height: 50vh;
        overflow-y: auto;
        border: 1px solid var(--border-default);
        border-radius: var(--radius-md);
    }
    .stock-level-rows__row {
        display: flex;
        align-items: center;
        gap: var(--space-3);
        // The level swatch wears a dashed uncertainty ring that bleeds 5px
        // past the button; the vertical padding keeps it off the divider.
        padding: var(--space-3);
        border-bottom: 1px solid var(--divider);
    }
    .stock-level-rows__row:last-child {
        border-bottom: none;
    }
    .stock-level-rows__name {
        flex: 1 1 auto;
        min-width: 0;
        font-weight: 500;
        overflow-wrap: anywhere;
    }
    .stock-level-rows__level {
        font-weight: 400;
        color: var(--text-secondary);
    }
</style>
