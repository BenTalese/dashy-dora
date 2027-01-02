/** "a", "a and b", "a, b, and c". */
export function oxfordJoin(names: string[]): string {
    if (names.length <= 1) return names[0] ?? '';
    if (names.length === 2) return `${names[0]} and ${names[1]}`;
    return `${names.slice(0, -1).join(', ')}, and ${names[names.length - 1]}`;
}

/** What an add to the list really did, naming whatever didn't go on. */
export function describeListAdds(
    items: ReadonlyArray<{ id: string; name: string }>,
    result: { added: number; already_on_list: number; failed_ids: string[] },
): string {
    const failed = items.filter((i) => result.failed_ids.includes(i.id)).map((i) => i.name);
    const landed = items.filter((i) => !result.failed_ids.includes(i.id)).map((i) => i.name);
    const parts: string[] = [];
    if (result.added > 0 && result.already_on_list > 0) {
        parts.push(
            `Added ${result.added} to your list. ${result.already_on_list} `
            + `${result.already_on_list === 1 ? 'was' : 'were'} already there.`,
        );
    } else if (result.added > 0) {
        parts.push(`Added ${oxfordJoin(landed)} to your list.`);
    } else if (result.already_on_list > 0) {
        parts.push(`${oxfordJoin(landed)} ${landed.length === 1 ? 'is' : 'are'} already on your list.`);
    }
    if (failed.length > 0) parts.push(`I couldn't add ${oxfordJoin(failed)}.`);
    return parts.join(' ');
}
