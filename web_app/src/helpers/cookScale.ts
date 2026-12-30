/**
 * What cook mode multiplies the recipe by. Two ways to set it, both for this
 * cook only: the headcount, or one ingredient's amount ("I'm using 500ml of
 * the 600ml cream"), which wins while it is set.
 */
import { formatQuantity, formatQuantityRange } from 'src/helpers/formatQuantity';
import { scaleQuantity } from 'src/helpers/scaleQuantity';
import type { Recipe, RecipeIngredient } from 'src/models/recipe';

/** The ingredient the cook fixed, and the amount they typed. */
export type ScaleAnchor = { ingredientId: string; amount: number };

export type CookScale = { factor: number; anchor: ScaleAnchor | null };

/** A range scales from its low end, which is what it counts as everywhere. */
export function resolveCookScale(
    recipe: Pick<Recipe, 'servings' | 'ingredients'> | null,
    cookingFor: number,
    anchor: ScaleAnchor | null,
): CookScale {
    if (anchor) {
        const base = recipe?.ingredients.find(
            (i) => i.recipe_ingredient_id === anchor.ingredientId,
        )?.quantity;
        if (base && base > 0) return { factor: anchor.amount / base, anchor };
    }
    // With no servings there is nothing to divide a headcount by, so the recipe
    // stands as written.
    const servings = recipe?.servings;
    const usable = !!servings && servings > 0 && Number.isFinite(cookingFor) && cookingFor > 0;
    return { factor: usable ? cookingFor / servings : 1, anchor: null };
}

/** An ingredient's amount for this cook. Shared by the ingredients panel and
 *  the spoken "Ingredients" answer. */
export function cookQuantityLabel(
    ingredient: Pick<RecipeIngredient, 'recipe_ingredient_id' | 'quantity' | 'quantity_max' | 'unit'>,
    scale: CookScale,
): string {
    const { quantity, quantity_max: quantityMax, unit } = ingredient;
    if (scale.anchor?.ingredientId === ingredient.recipe_ingredient_id) {
        return formatQuantity(scale.anchor.amount, unit);
    }
    const options = { wholeCounts: scale.anchor === null };
    return formatQuantityRange(
        scaleQuantity(quantity, scale.factor, unit, options),
        scaleQuantity(quantityMax, scale.factor, unit, options),
        unit,
    );
}
