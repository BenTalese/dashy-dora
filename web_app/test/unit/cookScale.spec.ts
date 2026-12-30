// The multiplier behind cook mode's amounts: headcount or one fixed ingredient.
import { describe, expect, it, vi } from 'vitest';

// `formatQuantity` reads the household locale from `useMoney`, whose policy
// probe would pull axios/Quasar into this node run.
vi.mock('src/services/api/healthApiService', () => ({
    default: class {
        getInfoAsync() {
            return new Promise(() => undefined);
        }
    },
    invalidateHealthInfo: () => undefined,
}));

import { cookQuantityLabel, resolveCookScale } from 'src/helpers/cookScale';
import type { Recipe, RecipeIngredient } from 'src/models/recipe';

const row = (id: string, quantity: number | null, unit: string | null, quantityMax: number | null = null) =>
    ({ recipe_ingredient_id: id, quantity, quantity_max: quantityMax, unit }) as RecipeIngredient;

const cream = row('cream', 600, 'ml');
const flour = row('flour', 250, 'g');
const eggs = row('eggs', 3, null);
const carrots = row('carrots', 1, null, 2);
const salt = row('salt', null, null);

const recipe = (servings: number | null) =>
    ({ servings, ingredients: [cream, flour, eggs, carrots, salt] }) as Pick<Recipe, 'servings' | 'ingredients'>;

describe('resolveCookScale', () => {
    it('scales by headcount over servings', () => {
        expect(resolveCookScale(recipe(4), 6, null)).toEqual({ factor: 1.5, anchor: null });
    });

    it('leaves a recipe with no servings as written', () => {
        expect(resolveCookScale(recipe(null), 4, null).factor).toBe(1);
        expect(resolveCookScale(recipe(0), 4, null).factor).toBe(1);
    });

    it('lets a fixed ingredient win over the headcount', () => {
        const scale = resolveCookScale(recipe(4), 6, { ingredientId: 'cream', amount: 500 });
        expect(scale.factor).toBeCloseTo(5 / 6);
    });

    it('scales by ingredient on a recipe with no servings', () => {
        const scale = resolveCookScale(recipe(null), 4, { ingredientId: 'cream', amount: 300 });
        expect(scale.factor).toBe(0.5);
    });

    it('ignores an anchor with no amount to scale from', () => {
        expect(resolveCookScale(recipe(4), 4, { ingredientId: 'salt', amount: 5 })).toEqual({ factor: 1, anchor: null });
    });
});

describe('cookQuantityLabel', () => {
    it('keeps the ratio when one ingredient is fixed', () => {
        const scale = resolveCookScale(recipe(4), 4, { ingredientId: 'cream', amount: 500 });
        expect(cookQuantityLabel(cream, scale)).toBe('500ml');
        expect(cookQuantityLabel(flour, scale)).toBe('208g');
        expect(cookQuantityLabel(eggs, scale)).toBe('2½');
        expect(cookQuantityLabel(salt, scale)).toBe('');
    });

    it('shows the fixed amount as typed', () => {
        const scale = resolveCookScale(recipe(4), 4, { ingredientId: 'flour', amount: 212.5 });
        expect(cookQuantityLabel(flour, scale)).toBe('212.5g');
    });

    it('rounds counts to whole when scaling by headcount', () => {
        expect(cookQuantityLabel(eggs, resolveCookScale(recipe(6), 5, null))).toBe('3');
    });

    it('scales both ends of a range', () => {
        expect(cookQuantityLabel(carrots, resolveCookScale(recipe(2), 4, null))).toBe('2–4');
    });
});
