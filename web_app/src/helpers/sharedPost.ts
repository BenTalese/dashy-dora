/**
 * What did a social app hand over? Sharing or copying a post usually gives a
 * link with little or none of the recipe around it, and Dora never opens
 * links, so the import dialog has to notice and ask for the words instead.
 */

const PLATFORMS: { name: string; hosts: string[] }[] = [
    { name: 'Facebook', hosts: ['facebook.com', 'fb.watch', 'fb.com', 'fb.me'] },
    { name: 'Instagram', hosts: ['instagram.com'] },
    { name: 'RedNote', hosts: ['xiaohongshu.com', 'xhslink.com', 'rednote.com'] },
    { name: 'TikTok', hosts: ['tiktok.com'] },
    { name: 'YouTube', hosts: ['youtube.com', 'youtu.be'] },
    { name: 'Pinterest', hosts: ['pinterest.com', 'pinterest.com.au', 'pin.it'] },
    { name: 'Threads', hosts: ['threads.net', 'threads.com'] },
    { name: 'X', hosts: ['x.com', 'twitter.com'] },
    { name: 'Reddit', hosts: ['reddit.com', 'redd.it'] },
];

const URL_PATTERN = /https?:\/\/[^\s，。、"'<>]+/gi;

export type SharedPost = {
    platform: string;
    url: string;
    /** Too little text around the link to hold a recipe. */
    linkOnly: boolean;
};

function platformOf(url: string): string | null {
    let host: string;
    try {
        host = new URL(url).hostname.toLowerCase();
    } catch {
        return null;
    }
    return PLATFORMS.find((p) => p.hosts.some((h) => host === h || host.endsWith(`.${h}`)))?.name ?? null;
}

/** The social post `text` points at, or null when there is no such link. */
export function readSharedPost(text: string): SharedPost | null {
    for (const url of text.match(URL_PATTERN) ?? []) {
        const platform = platformOf(url);
        if (platform) return { platform, url, linkOnly: !holdsRecipe(withoutLinks(text)) };
    }
    return null;
}

export function withoutLinks(text: string): string {
    return text.replace(URL_PATTERN, '').trim();
}

/** A recipe runs over several lines or mentions several amounts; the teaser an
 *  app wraps around its link does neither. */
function holdsRecipe(text: string): boolean {
    const lines = text.split('\n').filter((line) => line.trim()).length;
    return lines > 2 || text.length >= 200 || (text.match(/\d+/g) ?? []).length >= 3;
}
