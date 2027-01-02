// A share has to reach the cookbook route's own query (M46 in the 2027-01-02
// code review).
import { describe, expect, it } from 'vitest';
import { createMemoryHistory, createRouter } from 'vue-router';
import { shareTargetUrl } from 'src/helpers/shareTargetUrl';

describe('shareTargetUrl', () => {
    it('hands the shared fields to the cookbook route', () => {
        const opened = new URL('https://dora.test/?share_title=Pie+%26+mash&share_text=&share_url=https%3A%2F%2Fx.test%2F%3Fa%3D1%26b%3D2#/cookbook');
        const moved = new URL(shareTargetUrl(opened)!, opened);
        expect(moved.search).toBe('');

        const router = createRouter({
            history: createMemoryHistory(),
            routes: [{ path: '/cookbook', component: {} }],
        });
        const route = router.resolve(moved.hash.slice(1));
        expect(route.path).toBe('/cookbook');
        expect(route.query).toEqual({
            share_title: 'Pie & mash', share_text: '', share_url: 'https://x.test/?a=1&b=2',
        });
    });

    it('leaves any other address alone', () => {
        expect(shareTargetUrl({ pathname: '/', search: '' })).toBeNull();
        expect(shareTargetUrl({ pathname: '/', search: '?utm_source=x' })).toBeNull();
    });
});
