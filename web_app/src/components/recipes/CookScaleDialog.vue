<template>
    <!-- "I'm using 500ml of the 600ml cream": one amount in, every other
         amount follows. Nothing is saved to the recipe. -->
    <BaseDialog
        v-model="open"
        :title="`Scale by ${name}`"
        closable
        card-style="min-width: 300px; max-width: 420px"
    >
        <q-form @submit.prevent="submit">
            <q-card-section>
                <q-input
                    v-model.number="amount"
                    autofocus
                    outlined
                    type="number"
                    inputmode="decimal"
                    min="0"
                    step="any"
                    label="Amount to use"
                    :suffix="unit ?? undefined"
                    :error="showError"
                    error-message="Enter an amount above 0."
                    @focus="selectAll"
                />
                <div class="text-caption dora-text-muted">
                    The other amounts change to match, just for this cook.
                </div>
            </q-card-section>
            <q-card-actions align="right">
                <BaseButton variant="ghost" label="Cancel" v-close-popup />
                <BaseButton variant="primary" type="submit" label="Scale" />
            </q-card-actions>
        </q-form>
    </BaseDialog>
</template>

<script lang="ts" setup>
    import { ref, watch } from 'vue';

    import BaseButton from 'src/components/BaseButton.vue';
    import BaseDialog from 'src/components/BaseDialog.vue';

    const props = defineProps<{
        name: string;
        unit: string | null;
        /** The amount showing now, which the field opens on. */
        current: number | null;
    }>();
    const open = defineModel<boolean>({ required: true });
    const emit = defineEmits<{ scale: [amount: number] }>();

    // A `type="number"` input hands back '' when emptied.
    const amount = ref<number | string | null>(null);
    const showError = ref(false);

    watch(open, (isOpen) => {
        if (!isOpen) return;
        amount.value = props.current;
        showError.value = false;
    });
    watch(amount, () => { showError.value = false; });

    function selectAll(event: Event) {
        (event.target as HTMLInputElement | null)?.select();
    }

    function submit() {
        const value = amount.value;
        if (typeof value !== 'number' || !Number.isFinite(value) || value <= 0) {
            showError.value = true;
            return;
        }
        if (value !== props.current) emit('scale', value);
        open.value = false;
    }
</script>
