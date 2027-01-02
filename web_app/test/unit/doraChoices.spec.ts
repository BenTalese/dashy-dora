import { describe, expect, it } from 'vitest';
import { matchChoice } from 'src/services/doraChoices';
import { describeListAdds } from 'src/services/doraListAdds';

const MILKS = [
    { id: '1', name: 'Oat milk', detail: 'Fridge' },
    { id: '2', name: 'Soy milk', detail: 'Pantry' },
    { id: '3', name: 'Milk', detail: 'Fridge' },
];
const idsFor = (typed: string) => matchChoice(typed, MILKS).map((c) => c.id);

describe('matchChoice', () => {
    it.each([
        ['the oat one', ['1']],
        ['Milk', ['3']],
        ['in the pantry', ['2']],
        ['fridge', ['1', '3']],
        ['what can i cook', []],
        ['the', []],
    ])('%j picks %j', (typed, ids) => {
        expect(idsFor(typed)).toEqual(ids);
    });
});

describe('describeListAdds', () => {
    const items = [{ id: 'a', name: 'Flour' }, { id: 'b', name: 'Eggs' }];

    it('only claims what went on, and names what did not', () => {
        expect(describeListAdds(items, { added: 2, already_on_list: 0, failed_ids: [] }))
            .toBe('Added Flour and Eggs to your list.');
        expect(describeListAdds(items, { added: 1, already_on_list: 0, failed_ids: ['b'] }))
            .toBe("Added Flour to your list. I couldn't add Eggs.");
        expect(describeListAdds(items, { added: 1, already_on_list: 1, failed_ids: [] }))
            .toBe('Added 1 to your list. 1 was already there.');
        expect(describeListAdds(items, { added: 0, already_on_list: 0, failed_ids: ['a', 'b'] }))
            .toBe("I couldn't add Flour and Eggs.");
    });
});
