// @vitest-environment jsdom
// What the recipe page does with unsaved edits when the server answers: a tap
// that saves on its own, typing during a save, and someone else's edit.
import { flushPromises, mount } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { defineComponent, h } from 'vue';

const api = vi.hoisted(() => ({ get: vi.fn(), patch: vi.fn() }));

vi.mock('vue-router', () => ({
    useRoute: () => ({ params: { id: 'r1' } }),
    useRouter: () => ({ push: vi.fn() }),
}));
vi.mock('quasar', async (original) => ({
    ...(await original<object>()),
    useQuasar: () => ({ screen: { lt: { sm: false } }, notify: vi.fn() }),
}));
vi.mock('src/services/api/recipeApiService', () => ({
    default: class {
        getAsync = api.get;
        updateAsync = api.patch;
    },
}));

import { provideRecipeDetail, type RecipeDetailContext } from 'src/composables/useRecipeDetail';
import { emptyRecipeForm } from 'src/composables/useRecipeEditor';
import { NormalisedApiError } from 'src/services/api/axiosHttpClient';

let server: Record<string, unknown>;

async function openRecipe(): Promise<RecipeDetailContext> {
    let detail!: RecipeDetailContext;
    mount(defineComponent({ setup() { detail = provideRecipeDetail(); return () => h('div'); } }));
    await detail.loadRecipe();
    return detail;
}

function type(detail: RecipeDetailContext, notes: string) {
    detail.form.notes = notes;
    detail.markDirty();
}

beforeEach(() => {
    setActivePinia(createPinia());
    server = { ...emptyRecipeForm(), recipe_id: 'r1', name: 'Soup', notes: 'old', revision: 'rev1' };
    api.get.mockReset().mockImplementation(() => Promise.resolve({ ...server }));
    api.patch.mockReset().mockImplementation((command: object) => {
        Object.assign(server, command, { revision: 'rev2' });
        return Promise.resolve();
    });
});

describe('unsaved edits on the recipe page', () => {
    it('survive a tap that saves on its own, and still name the copy they began from', async () => {
        const detail = await openRecipe();
        type(detail, 'mine');
        Object.assign(server, { is_favourite: true, notes: 'theirs', revision: 'rev9' });
        await detail.refreshPantryFacts();

        expect(detail.recipe.value?.is_favourite).toBe(true);
        expect(detail.form.notes).toBe('mine');
        expect(detail.dirty.value).toBe(true);

        await detail.onSave();
        expect(api.patch.mock.calls[0]![0]).toMatchObject({ notes: 'mine', expected_revision: 'rev1' });
    });

    it('stay unsaved when they were typed during a save', async () => {
        const detail = await openRecipe();
        detail.headerEditing.value = true;
        type(detail, 'first');
        let release!: () => void;
        api.patch.mockImplementationOnce(async (command: object) => {
            await new Promise<void>((resolve) => { release = resolve; });
            Object.assign(server, command, { revision: 'rev2' });
        });
        const saving = detail.onSave();
        await flushPromises();
        type(detail, 'first and second');
        release();
        await saving;

        expect(server.notes).toBe('first');
        expect(detail.form.notes).toBe('first and second');
        expect(detail.dirty.value).toBe(true);
        expect(detail.saveState.value).toBe('idle');
        expect(detail.headerEditing.value).toBe(true);

        await detail.onSave();
        expect(api.patch.mock.calls[1]![0]).toMatchObject({ notes: 'first and second', expected_revision: 'rev2' });
        expect(detail.dirty.value).toBe(false);
        expect(detail.saveState.value).toBe('saved');
    });

    it('are kept when someone else changed the recipe, until the person picks a side', async () => {
        const refuse = () => Promise.reject(new NormalisedApiError({ status: 409 } as never));
        const detail = await openRecipe();
        type(detail, 'mine');
        server.notes = 'theirs';

        api.patch.mockImplementationOnce(refuse);
        await detail.onSave();
        expect(detail.saveState.value).toBe('conflict');
        expect(detail.form.notes).toBe('mine');
        expect(detail.dirty.value).toBe(true);

        await detail.saveOverTheirs();
        expect(api.patch.mock.calls[1]![0]).not.toHaveProperty('expected_revision');
        expect(server.notes).toBe('mine');

        type(detail, 'mine again');
        server.notes = 'theirs again';
        api.patch.mockImplementationOnce(refuse);
        await detail.onSave();
        await detail.loadLatest();
        expect(detail.form.notes).toBe('theirs again');
        expect(detail.dirty.value).toBe(false);
    });
});
