// How cook mode writes a scaled quantity (DEC-4). The multiplier itself comes
// from `cookScale.ts`; this file only rounds into amounts a kitchen can use:
//
// - Counted things ("2 eggs", "3 cloves") go to whole numbers, floored at 1,
//   when scaling by headcount. One the recipe already splits keeps its part:
//   ½ onion at half servings is ¼. Scaling by an ingredient is about keeping
//   the ratio, so there they all keep their part: 3 eggs at 5/6 is 2½, not 3.
// - g and ml: whole numbers from 10 up once scaled ("208g", not "208⅓g").
// - kg and L: two decimals, since a tenth of a kilo is 100 g.
// - Everything else snaps to ½, ¼/¾, ⅓/⅔ when close, else one decimal.
//
// The result goes straight to `formatQuantity`, which owns the spacing.

// The countable-unit list is the server's (`units.py` `COUNTABLE_UNITS`,
// singular forms) via the generated table — the client used to carry a
// different list, so "2 rashers" scaled to "2.5" here while the server
// treated a rasher as a counted sub-item (finalisation 20-R4, R-003).
import { COUNTABLE_UNITS, UNIT_TABLE } from 'src/generated/units_table';
import { formatNumber } from 'src/composables/useMoney';

const FRACTION_GLYPHS: ReadonlyArray<readonly [number, string]> = [
    [0.25, '¼'],
    [1 / 3, '⅓'],
    [0.5, '½'],
    [2 / 3, '⅔'],
    [0.75, '¾'],
];

const FRACTION_TOLERANCE = 0.04;
/** From here up, a scaled amount is written without its part. */
const WHOLE_FROM = 10;

export function isCountableUnit(unit: string | null | undefined): boolean {
    if (unit === null || unit === undefined) return true;
    const trimmed = unit.trim().toLowerCase();
    if (!trimmed) return true;
    // The generated list holds singular forms; recipes write plurals
    // ("3 cloves", "2 bunches").
    const singular = trimmed.replace(/(ch|sh|x|z)es$/, '$1').replace(/s$/, '');
    return COUNTABLE_UNITS.has(trimmed) || COUNTABLE_UNITS.has(singular);
}

function nearestFractionGlyph(decimal: number, tolerance: number): string | null {
    for (const [value, glyph] of FRACTION_GLYPHS) {
        if (Math.abs(decimal - value) <= tolerance) return glyph;
    }
    return null;
}

/** A continuous quantity: a kitchen fraction when it is within `tolerance` of
 *  one, otherwise `digits` decimals with trailing zeros trimmed. */
function formatContinuous(
    value: number,
    { tolerance = FRACTION_TOLERANCE, digits = 1 }: { tolerance?: number; digits?: number } = {},
): string {
    if (!Number.isFinite(value) || value <= 0) return '0';
    const whole = Math.floor(value);
    const frac = value - whole;
    const glyph = nearestFractionGlyph(frac, tolerance);
    if (glyph !== null) {
        return whole === 0 ? glyph : `${whole}${glyph}`;
    }
    if (whole > 0 && frac < tolerance) {
        return String(whole);
    }
    const places = 10 ** digits;
    const rounded = Math.round(value * places) / places;
    // The household's decimal mark (D-006, FU-969 (2)): "7,6" under de-DE.
    // An ingredient still in the recipe never reads as "0".
    if (rounded === 0) return `<${formatNumber(1 / places, { digits, grouping: false })}`;
    return formatNumber(rounded, { digits, grouping: false });
}

/** A scaled count that keeps its part, to the nearest kitchen fraction. Never
 *  less than ¼; from 10 up a part of one no longer matters. */
function formatPartCount(value: number): string {
    if (value >= WHOLE_FROM) return String(Math.round(value));
    const whole = Math.floor(value);
    const frac = value - whole;
    let best: readonly [number, string] = [0, ''];
    for (const candidate of [...FRACTION_GLYPHS, [1, ''] as const]) {
        if (Math.abs(frac - candidate[0]) < Math.abs(frac - best[0])) best = candidate;
    }
    const [part, glyph] = best;
    if (part === 1) return String(whole + 1);
    if (whole === 0) return glyph || '¼';
    return `${whole}${glyph}`;
}

/** Scale a recipe quantity by `factor`. `wholeCounts: false` keeps the ratio
 *  for counted things. */
export function scaleQuantity(
    quantity: number | null | undefined,
    factor: number,
    unit: string | null | undefined,
    { wholeCounts = true }: { wholeCounts?: boolean } = {},
): number | string | null {
    if (quantity === null || quantity === undefined) return null;
    const scaled = quantity * factor;

    if (isCountableUnit(unit)) {
        // Unscaled, the recipe's own "½ onion" stands as written (QA2-35).
        if (factor === 1) return quantity;
        return wholeCounts && Number.isInteger(quantity) ? Math.max(1, Math.round(scaled)) : formatPartCount(scaled);
    }

    const canonical = UNIT_TABLE[(unit ?? '').trim().toLowerCase()]?.canonical;
    if (canonical === 'kg' || canonical === 'L') {
        return formatContinuous(scaled, { tolerance: 0.005, digits: 2 });
    }
    if ((canonical === 'g' || canonical === 'ml') && factor !== 1 && scaled >= WHOLE_FROM) {
        return String(Math.round(scaled));
    }
    return formatContinuous(scaled);
}
