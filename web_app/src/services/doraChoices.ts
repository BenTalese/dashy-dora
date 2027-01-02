import type { ChoiceCandidate } from 'src/services/api/assistantApiService';

const FILLER = new Set(['the', 'a', 'an', 'my', 'one', 'please', 'in']);

function wordsOf(text: string): string[] {
    return text.toLowerCase().split(/[^\p{L}\p{N}]+/u).filter((w) => w.length > 0);
}

/**
 * The candidates a typed answer to "Which one?" could mean. Every word typed
 * has to be in the name or the detail, whole or as its first three letters or
 * more. An exact name wins outright. Empty means it wasn't an answer.
 */
export function matchChoice(
    typed: string, candidates: readonly ChoiceCandidate[],
): ChoiceCandidate[] {
    const said = wordsOf(typed);
    const exact = candidates.filter((c) => wordsOf(c.name).join(' ') === said.join(' '));
    if (exact.length > 0) return exact;
    const wanted = said.filter((w) => !FILLER.has(w));
    if (wanted.length === 0) return [];
    return candidates.filter((c) => {
        const words = wordsOf(`${c.name} ${c.detail ?? ''}`);
        return wanted.every((w) => words.some(
            (word) => word === w || (w.length >= 3 && word.startsWith(w)),
        ));
    });
}
